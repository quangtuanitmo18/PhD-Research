"""Frozen V10 completed-only residence diagnostic; no live/runtime dependencies.

Run once to create results.json and predictions.jsonl (never replaces files).
The imported numerical core uses only training rows; diagnostics use held-out
outcomes only after all fixed models for that fold have been fitted.
"""

import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from statistics import correlation, fmean, median

from residence_math import (  # Public functions also exercised by independent unit tests.
    FIT_SETTINGS,
    crps,
    dot,
    features,
    fit_model,
    nlpd,
    pit_interval,
    quantile,
)

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
EXPORT = "results/derived/mei-v10-mlx-instrumented-v1"
SOURCE_ROOT = "data/interim/mei-overhead-prepared-20261012-seed11-v10"
EXPORT_PINS = {
    "manifest.json": "7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6",
    "timing-rows.jsonl": "aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194",
    "README.md": "bc47e0acc1447a9683dbc015f1bdb0d3302894058a5a9325590609c4cbc963c4",
}
LEVELS = (50, 80, 90)
STRATA = ("SEQUENTIAL", "BURST")


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def checked_bytes(path, expected):
    raw = path.read_bytes()
    if digest(raw) != expected:
        raise ValueError(f"source digest mismatch: {path}")
    return raw


def require(value, message):
    if not value:
        raise ValueError(message)


def validate_measured(rows):
    require(len(rows) == 72 and len({r["pair_key"] for r in rows}) == 72,
            "expected 72 distinct measured rows")
    require(len({r["prompt_sha256"] for r in rows}) == 72, "repeated measured prompt")
    require(Counter(r["dispatch_mode"] for r in rows) == {"SEQUENTIAL": 24, "BURST": 48},
            "wrong measured strata")
    require(Counter(r["input_tokens"] for r in rows) == {64: 36, 256: 36}, "wrong token support")
    for row in rows:
        require(row["is_setup"] is False and row["phase"] == row["dispatch_mode"],
                "setup or phase leakage")
        require(row["condition"] == "C" and row["evidence_class"] == "mlx-instrumented-v1",
                "wrong evidence population")
        require(row["request_status"] == "COMPLETED" and row["request_error_type"] is None
                and row["complete_engine_trace"] and row["time_complete"], "incomplete response")
        require(row["output_tokens_actual"] == row["output_tokens_max"] == 32
                and row["finish_reason"] == "length" and row["output_length_censored"],
                "output support changed")
        require(all(math.isfinite(row[key]) and row[key] > 0
                    for key in ("S_res_ms", "W_engine_ms", "T_engine_ms")), "invalid timing")
        require(abs(row["T_engine_ms"] - row["S_res_ms"] - row["W_engine_ms"]) < 1e-6,
                "T != W + S")
        if row["dispatch_mode"] == "SEQUENTIAL":
            require((row["C_adm"], row["Q_adm"], row["burst_group"]) == (1, 0, None),
                    "sequential state changed")
        else:
            require(row["C_adm"] + row["Q_adm"] == 4 and row["C_adm"] in (1, 2, 3, 4),
                    "burst support changed")
    for block in range(1, 7):
        subset = [r for r in rows if r["block_index"] == block]
        require(Counter(r["dispatch_mode"] for r in subset) == {"SEQUENTIAL": 4, "BURST": 8},
                "block accounting changed")
        require(len({r["run_id"] for r in subset}) == 1, "multiple C runs in block")
        require({r["order_position"] for r in subset} == [{3}, {2}, {3}, {2}, {1}, {1}][block - 1],
                "C order changed")
        for group in (1, 2):
            burst = [r for r in subset if r["burst_group"] == group]
            require(len(burst) == 4 and {r["C_adm"] for r in burst} == {1, 2, 3, 4},
                    "burst sibling accounting changed")


def load_source(project=PROJECT):
    inventory = {}

    def check(path, expected):
        raw = checked_bytes(project / path, expected)
        inventory[path] = {"sha256": expected, "size_bytes": len(raw)}
        return raw

    exported = {name: check(f"{EXPORT}/{name}", sha) for name, sha in EXPORT_PINS.items()}
    manifest = json.loads(exported["manifest.json"])
    exporter = manifest["exporter"]
    check(exporter["relative_path"], exporter["sha256"])
    source = manifest["source"]
    for key in ("preparation_manifest", "workload", "lifecycle", "aggregate"):
        item = source[key]
        check(f"{SOURCE_ROOT}/{item['path']}", item["sha256"])
    for item in source["c_validation_reports"]:
        check(f"{SOURCE_ROOT}/{item['path']}", item["sha256"])
    for item in source["bundle_manifests"]:
        path = Path(SOURCE_ROOT) / item["path"]
        bundle = json.loads(check(str(path), item["sha256"]))
        require(len(bundle["files"]) == 6, "bundle inventory changed")
        for record in bundle["files"]:
            raw = check(str(path.parent / record["relative_path"]), record["sha256"])
            require(len(raw) == record["size_bytes"], "bundle file size mismatch")
    all_rows = [json.loads(line) for line in exported["timing-rows.jsonl"].splitlines()]
    require(len(all_rows) == 96 and len({r["pair_key"] for r in all_rows}) == 96,
            "expected 96 distinct exported C rows")
    excluded = [r for r in all_rows if r["phase"] == "SETUP"]
    require(len(excluded) == 24 and all(r["is_setup"] for r in excluded), "setup count changed")
    require(Counter(r["block_index"] for r in excluded) == {b: 4 for b in range(1, 7)},
            "setup block accounting changed")
    rows = [r for r in all_rows if r["phase"] != "SETUP"]
    validate_measured(rows)
    return rows, {"inventory": inventory, "excluded_setup_count": 24,
                  "excluded_setup_ids": [r["pair_key"] for r in excluded],
                  "included_ids": [r["pair_key"] for r in rows],
                  "export_population": manifest["population"],
                  "inventory_sha256": digest(canonical(inventory))}


def group_id(row):
    return f"block-{row['block_index']}/burst-{row['burst_group']}"


def make_folds(rows):
    validate_measured(rows)
    folds = []
    for block in range(1, 7):
        training = [r for r in rows if r["block_index"] != block]
        test = [r for r in rows if r["block_index"] == block]
        folds.append({"held_out_block": block, "training_blocks": [b for b in range(1, 7)
                                                                   if b != block],
                      "training_ids": [r["pair_key"] for r in training],
                      "test_ids": [r["pair_key"] for r in test],
                      "training_burst_groups": sorted({group_id(r) for r in training
                                                        if r["burst_group"] is not None}),
                      "test_burst_groups": sorted({group_id(r) for r in test
                                                    if r["burst_group"] is not None}),
                      "training_counts": {"SEQUENTIAL": 20, "BURST": 40},
                      "test_counts": {"SEQUENTIAL": 4, "BURST": 8}})
    return folds


def candidates(stratum):
    result = [("B0_empirical", "empirical", False), ("B1_token_point", "point", False)]
    if stratum == "BURST":
        result.append(("B1_state_point", "point", True))
    result.append(("primary_lognormal", "lognormal", stratum == "BURST"))
    if stratum == "BURST":
        result.append(("ablation_lognormal_no_state", "lognormal", False))
    result.extend((f"sensitivity_{family}", family, stratum == "BURST")
                  for family in ("gamma", "weibull"))
    return result


def predict(row, fit, model, fold):
    y = row["S_res_ms"] / 1000
    vector = features(row, fit["state"])
    fit_id = f"block-{fold['held_out_block']}/{row['dispatch_mode']}/{model}"
    result = {"pair_key": row["pair_key"], "run_id": row["run_id"], "fit_id": fit_id,
              "candidate": model, "stratum": row["dispatch_mode"],
              "held_out_block": fold["held_out_block"], "training_blocks": fold["training_blocks"],
              "observed_seconds": y, "features": vector if fit["family"] != "empirical" else [],
              "feature_names": fit["feature_names"] if fit["family"] != "empirical" else [],
              "fit_converged": fit["converged"], "fit_boundary_hits": fit["boundary_hits"],
              "diagnostic_covariates": {key: row[key] for key in (
                  "input_tokens", "C_adm", "Q_adm", "family", "sequence_index", "block_index",
                  "order_position", "burst_group", "prompt_sha256", "engine_enqueued_ns")},
              "S_seconds": y, "W_seconds": row["W_engine_ms"] / 1000,
              "T_engine_seconds": row["T_engine_ms"] / 1000,
              "client_total_seconds": row["client_total_ms"] / 1000}
    if fit["family"] == "point":
        mean = dot(vector, fit["beta"])
        dist, med = None, mean
    elif fit["family"] == "empirical":
        mean, med = fit["mean"], fit["median"]
        dist = {"family": "empirical", "values": fit["values"]}
    else:
        mean = math.exp(dot(vector, fit["beta"]))
        dist = {"family": fit["family"], "mean": mean, "shape": fit["shape"]}
        med = quantile(dist, .5)
    pit_bounds = pit_interval(dist, y) if dist else None
    result.update({"mean_seconds": mean, "median_seconds": med,
                   "distribution": dist, "negative_point_prediction": mean < 0,
                   "raw_residual_seconds": y - mean,
                   "log_residual": math.log(y / mean) if mean > 0 else None,
                   "crps_seconds": crps(dist, y) if dist else None,
                   "nlpd_per_second": nlpd(dist, y) if dist else None,
                   "pit_interval": pit_bounds,
                   "pit": fmean(pit_bounds) if pit_bounds else None,
                   "intervals": {str(level): [quantile(dist, (1 - level / 100) / 2),
                                              quantile(dist, (1 + level / 100) / 2)]
                                 for level in LEVELS} if dist else {}})
    return result


def score(records):
    n = len(records)
    require(n > 0, "empty score group")
    squared = [(r["mean_seconds"] - r["observed_seconds"]) ** 2 for r in records]
    probabilistic = [r for r in records if r["crps_seconds"] is not None]
    density = [r for r in records if r["nlpd_per_second"] is not None]
    result = {"n": n,
              "mae_median_seconds": fmean(abs(r["median_seconds"] - r["observed_seconds"])
                                           for r in records),
              "rmse_mean_seconds": math.sqrt(fmean(squared)),
              "mse_mean_seconds_squared": fmean(squared),
              "bias_mean_seconds": fmean(r["mean_seconds"] - r["observed_seconds"] for r in records),
              "crps_seconds": fmean(r["crps_seconds"] for r in probabilistic)
              if probabilistic else None,
              "crps_n": len(probabilistic),
              "nlpd_per_second": fmean(r["nlpd_per_second"] for r in density) if density else None,
              "nlpd_n": len(density), "coverage": {},
              "negative_point_predictions": sum(r["mean_seconds"] < 0 for r in records)}
    for level in LEVELS:
        eligible = [r for r in records if str(level) in r["intervals"]]
        if eligible:
            hits = sum(r["intervals"][str(level)][0] <= r["observed_seconds"] <=
                       r["intervals"][str(level)][1] for r in eligible)
            result["coverage"][str(level)] = {
                "hits": hits, "n": len(eligible), "fraction": hits / len(eligible),
                "mean_width_seconds": fmean(r["intervals"][str(level)][1] -
                                             r["intervals"][str(level)][0] for r in eligible)}
    pits = sorted(r["pit"] for r in records if r["pit"] is not None)
    if pits:
        result["pit"] = {"n": len(pits), "sorted_values": pits,
                         "ecdf": [[v, (i + 1) / len(pits)] for i, v in enumerate(pits)],
                         "histogram_10_bins": [sum(min(9, int(p * 10)) == j for p in pits)
                                               for j in range(10)],
                         "ks_discrepancy_no_pvalue": max(max((i + 1) / len(pits) - p,
                                                              p - i / len(pits))
                                                         for i, p in enumerate(pits))}
    else:
        result["pit"] = None
    return result


def safe_correlation(xs, ys):
    if len(xs) < 2 or len(set(xs)) < 2 or len(set(ys)) < 2:
        return None
    return correlation(xs, ys)


def summarize(values):
    return {"n": len(values), "mean": fmean(values), "median": median(values),
            "min": min(values), "max": max(values)}


def residual_diagnostics(records):
    result = {}
    for name in ("input_tokens", "C_adm", "Q_adm", "sequence_index", "block_index",
                 "order_position", "engine_enqueued_ns"):
        xs = [r["diagnostic_covariates"][name] for r in records]
        result[name] = {
            "raw_residual_correlation": safe_correlation(xs, [r["raw_residual_seconds"]
                                                              for r in records]),
            "log_residual_correlation": safe_correlation(xs, [r["log_residual"] for r in records])
            if all(r["log_residual"] is not None for r in records) else None}
    result["fitted_mean"] = {
        "raw_residual_correlation": safe_correlation([r["mean_seconds"] for r in records],
                                                     [r["raw_residual_seconds"] for r in records])}
    bursts = {}
    for r in records:
        c = r["diagnostic_covariates"]
        if c["burst_group"] is not None:
            bursts.setdefault(f"block-{c['block_index']}/burst-{c['burst_group']}", []).append(r)
    result["within_burst"] = {
        key: {"n": len(group), "mean_residual_seconds": fmean(r["raw_residual_seconds"]
                                                              for r in group),
              "residuals_admission_order": [r["raw_residual_seconds"] for r in sorted(
                  group, key=lambda r: r["diagnostic_covariates"]["C_adm"])],
              "mean_pairwise_residual_product_seconds_squared": fmean(
                  a["raw_residual_seconds"] * b["raw_residual_seconds"]
                  for i, a in enumerate(group) for b in group[i + 1:])}
        for key, group in bursts.items()}
    return result


def aggregate_predictions(predictions):
    aggregates = {}
    for stratum in STRATA:
        aggregates[stratum] = {}
        for model, _, _ in candidates(stratum):
            subset = [r for r in predictions if r["stratum"] == stratum and r["candidate"] == model]
            blocks = {str(block): score([r for r in subset if r["held_out_block"] == block])
                      for block in range(1, 7)}
            score_keys = ("mae_median_seconds", "rmse_mean_seconds", "bias_mean_seconds",
                          "crps_seconds", "nlpd_per_second")
            headline = {key: {"equal_block_mean": fmean(b[key] for b in blocks.values()),
                              "block_min": min(b[key] for b in blocks.values()),
                              "block_max": max(b[key] for b in blocks.values())}
                        if all(b[key] is not None for b in blocks.values()) else None
                        for key in score_keys}
            conditional = {}
            for name in ("input_tokens", "C_adm", "Q_adm", "family", "sequence_index",
                         "order_position", "burst_group"):
                values = sorted({r["diagnostic_covariates"][name] for r in subset}, key=str)
                conditional[name] = {str(value): score([r for r in subset
                                                       if r["diagnostic_covariates"][name] == value])
                                     for value in values}
            aggregates[stratum][model] = {
                "pooled_out_of_block": score(subset), "held_out_blocks": blocks,
                "headline_equal_block_scores": headline, "conditional_scores": conditional,
                "residual_diagnostics": residual_diagnostics(subset)}
        baseline = aggregates[stratum]["B0_empirical"]["held_out_blocks"]
        for model in aggregates[stratum].values():
            model["paired_block_minus_B0"] = {
                key: [model["held_out_blocks"][str(b)][key] - baseline[str(b)][key]
                      for b in range(1, 7)]
                if model["held_out_blocks"]["1"][key] is not None else None
                for key in ("mae_median_seconds", "rmse_mean_seconds", "bias_mean_seconds",
                            "crps_seconds")}
    return aggregates


def descriptive_facts(rows):
    result = {}
    for stratum in STRATA:
        subset = [r for r in rows if r["dispatch_mode"] == stratum]
        result[stratum] = {
            "S_seconds": summarize([r["S_res_ms"] / 1000 for r in subset]),
            "W_seconds": summarize([r["W_engine_ms"] / 1000 for r in subset]),
            "T_engine_seconds": summarize([r["T_engine_ms"] / 1000 for r in subset]),
            "client_total_seconds_separate_clock": summarize([r["client_total_ms"] / 1000
                                                              for r in subset]),
            "S_W_correlation": safe_correlation([r["S_res_ms"] for r in subset],
                                                [r["W_engine_ms"] for r in subset]),
            "leave_one_block_out_descriptive_S_mean_seconds": {
                str(b): fmean(r["S_res_ms"] / 1000 for r in subset if r["block_index"] != b)
                for b in range(1, 7)}}
    bursts = {}
    for row in rows:
        if row["dispatch_mode"] == "BURST":
            bursts.setdefault(group_id(row), []).append(row)
    result["burst_completion_horizons"] = {}
    for key, group in bursts.items():
        # Difference within one server launch only; no cross-process timestamp subtraction.
        start = min(r["engine_enqueued_ns"] for r in group)
        horizons = [(r["engine_enqueued_ns"] - start) / 1e9 + r["T_engine_ms"] / 1000
                    for r in group]
        result["burst_completion_horizons"][key] = {
            "finish_seconds_after_first_group_enqueue": summarize(horizons),
            "finish_spread_seconds": max(horizons) - min(horizons),
            "T_engine_seconds": summarize([r["T_engine_ms"] / 1000 for r in group]),
            "C_plus_Q": sorted({r["C_adm"] + r["Q_adm"] for r in group})}
    return result


def build(project=PROJECT):
    rows, provenance = load_source(project)
    folds, fits, predictions, failures, descriptive = make_folds(rows), {}, [], [], {}
    for fold in folds:
        block = fold["held_out_block"]
        for stratum in STRATA:
            train = [r for r in rows if r["block_index"] != block and r["dispatch_mode"] == stratum]
            test = [r for r in rows if r["block_index"] == block and r["dispatch_mode"] == stratum]
            for model, family, state in candidates(stratum):
                fit = fit_model(train, family, state)
                fit_id = f"block-{block}/{stratum}/{model}"
                fit.update({"training_blocks": fold["training_blocks"],
                            "training_ids": [r["pair_key"] for r in train],
                            "evaluation_usage": "out_of_block_only"})
                fits[fit_id] = fit
                if not fit["converged"] or fit["boundary_hits"]:
                    failures.append({"fit_id": fit_id, "converged": fit["converged"],
                                     "boundary_hits": fit["boundary_hits"]})
                predictions.extend(predict(r, fit, model, fold) for r in test)
    for stratum in STRATA:
        subset = [r for r in rows if r["dispatch_mode"] == stratum]
        descriptive[stratum] = {}
        for model, family, state in candidates(stratum):
            fit = fit_model(subset, family, state)
            fit["evaluation_usage"] = "NONE_descriptive_formula_illustration_only"
            fit["training_blocks"] = list(range(1, 7))
            descriptive[stratum][model] = fit
            if not fit["converged"] or fit["boundary_hits"]:
                failures.append({"fit_id": f"descriptive/{stratum}/{model}",
                                 "converged": fit["converged"], "boundary_hits": fit["boundary_hits"]})
    predictions.sort(key=lambda r: (r["held_out_block"], r["stratum"], r["candidate"], r["pair_key"]))
    results = {
        "schema_version": "paper1.v10_engine_residence_diagnostic.v1",
        "outcomes": ["DIAGNOSTIC_EXECUTED", "MODEL_CALIBRATION_UNESTABLISHED"],
        "scope": "EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY", "evidence_class": "mlx-instrumented-v1",
        "qualification": "NOT_QUALIFIED_MAIN", "population": {"measured": 72, "excluded_setup": 24,
                                                              "SEQUENTIAL": 24, "BURST": 48},
        "source": provenance, "analysis_source_sha256": {
            name: digest((HERE / name).read_bytes())
            for name in ("analyze.py", "residence_math.py", "verify.py", "test_analysis.py", "README.md")},
        "fit_settings": FIT_SETTINGS, "fit_failures_or_boundary_hits": failures,
        "fixed_menu": {s: [{"name": n, "family": f, "state": c} for n, f, c in candidates(s)]
                       for s in STRATA},
        "feature_contract": {"x": "(input_tokens-64)/192", "state": "C_adm-1; burst only",
                             "fixed_output_N_M": 32, "output_length_coefficient": "UNIDENTIFIABLE",
                             "excluded_predictors": ["Q_adm", "W", "T", "block", "order", "family",
                                                     "future_history", "output_length"]},
        "coverage_convention": "closed intervals: lower <= observation <= upper",
        "empirical_quantile": "inverse ECDF; median point baseline averages middle order statistics",
        "empirical_pit": "deterministic midpoint of [F(y-),F(y)]; not continuous-uniform PIT",
        "scores_note": "means for RMSE/bias; medians for MAE; seconds and density per second",
        "headline_note": "six block scores equally weighted; RMSE is mean of block RMSEs",
        "failed_fit_policy": "all finite last iterates retained and flagged; never silently omitted",
        "selection": "NONE; no validated winner; no post-hoc calibration",
        "folds": folds, "fits": fits, "scores": aggregate_predictions(predictions),
        "descriptive_all_data_not_evaluation": descriptive,
        "descriptive_facts": descriptive_facts(rows),
        "predictions_count": len(predictions),
        "limitations": ["completed-only cap-censored N=32", "six dependent blocks; thermal unknown",
                        "four setup requests do not establish research warm-up stability",
                        "C+Q=4; no causal concurrency interpretation", "non-NVIDIA single Mac regime",
                        "sequential-before-burst phase confounding", "two input levels only",
                        "no calibrated tail, output-length effect, oracle-online gap or queue claim",
                        "family and conditional calibration adequacy remain unestablished"],
    }
    # A second read detects any input mutation during calculation.
    _, after = load_source(project)
    require(provenance == after, "source changed during analysis")
    return results, predictions


def publish(output=HERE):
    for name in ("results.json", "predictions.jsonl"):
        if (output / name).exists():
            raise FileExistsError(f"no-replace diagnostic: {output / name}")
    results, predictions = build()
    payload = b"".join(canonical(p) for p in predictions)
    results["predictions_sha256"] = digest(payload)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "predictions.jsonl").open("xb") as handle:
        handle.write(payload)
    with (output / "results.json").open("xb") as handle:
        handle.write(canonical(results))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE)
    arguments = parser.parse_args()
    report = publish(arguments.output)
    print(json.dumps({"outcomes": report["outcomes"], "predictions": report["predictions_count"],
                      "fit_failures_or_boundary_hits": report["fit_failures_or_boundary_hits"]}))
