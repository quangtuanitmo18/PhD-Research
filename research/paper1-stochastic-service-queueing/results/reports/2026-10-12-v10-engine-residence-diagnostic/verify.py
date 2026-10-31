"""Read-only provenance, independent aggregation, and deterministic replay check."""

import argparse
import json
import math
from pathlib import Path

import analyze


def verify(directory=analyze.HERE):
    raw_results = (directory / "results.json").read_bytes()
    results = json.loads(raw_results)
    raw_predictions = (directory / "predictions.jsonl").read_bytes()
    analyze.require(analyze.digest(raw_predictions) == results["predictions_sha256"],
                    "prediction digest mismatch")
    analyze.require(raw_results == analyze.canonical(results), "noncanonical results")
    predictions = [json.loads(line) for line in raw_predictions.splitlines()]
    analyze.require(raw_predictions == b"".join(analyze.canonical(r) for r in predictions),
                    "noncanonical predictions")
    for name, expected in results["analysis_source_sha256"].items():
        analyze.checked_bytes(analyze.HERE / name, expected)
    rows, provenance = analyze.load_source()
    analyze.require(results["source"] == provenance, "provenance mismatch")
    analyze.require(results["outcomes"] == ["DIAGNOSTIC_EXECUTED", "MODEL_CALIBRATION_UNESTABLISHED"],
                    "outcome claim changed")
    by_id = {r["pair_key"]: r for r in rows}
    analyze.require(len(predictions) == 456, "prediction population changed")
    keys = {(r["pair_key"], r["candidate"]) for r in predictions}
    expected_keys = {(r["pair_key"], candidate[0]) for r in rows
                     for candidate in analyze.candidates(r["dispatch_mode"])}
    analyze.require(keys == expected_keys and len(keys) == len(predictions),
                    "missing or duplicate candidate/row predictions")
    for record in predictions:
        source = by_id[record["pair_key"]]
        block = source["block_index"]
        analyze.require(record["held_out_block"] == block, "heldout block mismatch")
        analyze.require(record["training_blocks"] == [b for b in range(1, 7) if b != block],
                        "training block leakage")
        fit = results["fits"][record["fit_id"]]
        expected_train = {r["pair_key"] for r in rows if r["block_index"] != block
                          and r["dispatch_mode"] == record["stratum"]}
        analyze.require(set(fit["training_ids"]) == expected_train, "training identity leakage")
        analyze.require(record["observed_seconds"] == source["S_res_ms"] / 1000,
                        "response units mismatch")
        analyze.require(record["diagnostic_covariates"] == {
            key: source[key] for key in record["diagnostic_covariates"]}, "diagnostic metadata mismatch")
    # Deliberately use direct sums here, not analyze.score, for independent bookkeeping.
    for stratum in analyze.STRATA:
        for candidate, _, _ in analyze.candidates(stratum):
            subset = [p for p in predictions if p["stratum"] == stratum
                      and p["candidate"] == candidate]
            summary = results["scores"][stratum][candidate]["pooled_out_of_block"]
            n = len(subset)
            mae = sum(abs(p["median_seconds"] - p["observed_seconds"]) for p in subset) / n
            rmse = math.sqrt(sum((p["mean_seconds"] - p["observed_seconds"]) ** 2
                                 for p in subset) / n)
            bias = sum(p["mean_seconds"] - p["observed_seconds"] for p in subset) / n
            for key, expected in (("mae_median_seconds", mae), ("rmse_mean_seconds", rmse),
                                  ("bias_mean_seconds", bias)):
                analyze.require(math.isclose(summary[key], expected, abs_tol=1e-14),
                                f"independent point score mismatch: {key}")
            for level, interval in summary["coverage"].items():
                hits = sum(p["intervals"][level][0] <= p["observed_seconds"] <=
                           p["intervals"][level][1] for p in subset)
                analyze.require(interval["n"] == n and interval["hits"] == hits,
                                "independent coverage mismatch")
                width = sum(p["intervals"][level][1] - p["intervals"][level][0]
                            for p in subset) / n
                analyze.require(math.isclose(interval["mean_width_seconds"], width, abs_tol=1e-14),
                                "independent width mismatch")
    replay, replay_predictions = analyze.build()
    replay_payload = b"".join(analyze.canonical(r) for r in replay_predictions)
    replay["predictions_sha256"] = analyze.digest(replay_payload)
    analyze.require(replay_payload == raw_predictions, "prediction replay mismatch")
    analyze.require(analyze.canonical(replay) == raw_results, "results replay mismatch")
    return {"status": "VERIFIED", "measured_rows": 72, "setup_excluded": 24, "folds": 6,
            "predictions": len(predictions), "results_sha256": analyze.digest(raw_results),
            "predictions_sha256": analyze.digest(raw_predictions),
            "protected_files_rehashed": len(provenance["inventory"]),
            "fit_failures_or_boundary_hits": results["fit_failures_or_boundary_hits"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=analyze.HERE)
    args = parser.parse_args()
    print(json.dumps(verify(args.directory), sort_keys=True))
