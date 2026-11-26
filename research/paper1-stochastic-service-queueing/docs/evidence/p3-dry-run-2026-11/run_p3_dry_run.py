"""Final P3 dry run on the built tree (2026-11-17). No GPU, no network.

Run from the project directory with the workload environment (real tokenizers):

    PYTHONPATH=src:. TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1 .venv-workload/bin/python \
        docs/evidence/p3-dry-run-2026-11/run_p3_dry_run.py <scratch dir outside the repository>

For each of the five campaign v4 configs: load through contract 1.3.0, expand the runs, rebuild
the campaign's workload tree from the shipped slice exactly as ``init-campaign`` does on the pod,
and check what the instruction of 2026-11-17 lists. Writes ``report.json`` and
``schedule-digests.json`` next to this file. Counts and digests only: no prompt id or text is
printed or written (ids enter SHA-256 digests only).
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import itertools
import json
import math
import sys
from collections import Counter
from pathlib import Path

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_contract as nc
from paper1 import nvidia_workload as w
from paper1.nvidia_calibration import (
    cap_cal_source_run_id,
    cap_cal_source_seeds,
    select_cap_cal_prompt_pool_label_free,
)
from paper1.nvidia_contract import ArrivalMode, expand_runs, load_campaign

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CAMPAIGNS = ("nvidia-campaign-v4-pilot", "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b",
             "nvidia-campaign-v4-final", "nvidia-campaign-v4-main")
EXPECTED = {"nvidia-campaign-v4-main": (nc.V4_MAIN_RUNS, nc.V4_MAIN_COMPLETIONS),
            "nvidia-campaign-v4-pilot": (nc.V4_PILOT_RUNS, nc.V4_PILOT_COMPLETIONS)}
GAMMA_DRAWS = 100_000
OPEN = ("POISSON_RHO", "PERIODIC_POISSON", "GAMMA_RENEWAL")
INVENTORIES = {"MEASUREMENT": ("measurement-closed-inventory.jsonl", "measurement-open-skeleton.jsonl"),
               "WARMUP": ("warmup-closed-inventory.jsonl", "warmup-open-skeleton.jsonl")}
INCREMENT_KEYS = ("unit_rate_exponential_increment", "unit_rate_gamma_increment")


def sha(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def rows_by_run(tree: Path, phase: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for name in INVENTORIES[phase]:
        with (tree / "workloads" / name).open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    row = json.loads(line)
                    out.setdefault(row["run_id"], []).append(row)
    for rows in out.values():
        rows.sort(key=lambda r: int(r["attempt_index"]))
    return out


def increment(row: dict) -> float | None:
    for key in INCREMENT_KEYS:
        if key in row:
            return float(row[key])
    return None


def gamma_half_cdf(x: float) -> float:
    """CDF of Gamma(shape 1/2, scale 2) (unit mean): erf(sqrt(x / 2))."""
    return math.erf(math.sqrt(max(x, 0.0) / 2.0))


def gamma_stream_check(run) -> dict:
    draws = list(itertools.islice(
        w.unit_increments(run.run_id, "MEASUREMENT", run.arrival_mode, run.interarrival_shape), GAMMA_DRAWS))
    n = len(draws)
    mean = math.fsum(draws) / n
    scv = math.fsum((v - mean) ** 2 for v in draws) / (n - 1) / mean**2
    target_scv = 1.0 / float(run.interarrival_shape)
    ordered = sorted(draws)
    d_stat = max(max((i + 1) / n - gamma_half_cdf(x), gamma_half_cdf(x) - i / n) for i, x in enumerate(ordered))
    return {
        "draws": n, "shape": run.interarrival_shape, "mean": mean, "scv": scv,
        "mean_within_1pct": abs(mean - 1.0) <= 0.01,
        "scv_within_3pct": abs(scv - target_scv) <= 0.03 * target_scv,
        "ks_statistic": d_stat, "ks_critical_5pct": 1.358 / math.sqrt(n), "ks_critical_1pct": 1.628 / math.sqrt(n),
        "ks_pass_1pct": d_stat < 1.628 / math.sqrt(n),
        "first_draws": draws[:5000],
    }


def main(scratch: Path) -> int:
    scratch = Path(scratch).resolve()
    if ROOT in scratch.parents or scratch == ROOT:
        raise SystemExit("the scratch directory must be outside the repository")
    spec = importlib.util.spec_from_file_location("p3_init", ROOT / "environment/nvidia/prepare-operator-inputs.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    shipped_dir = ROOT / "environment/nvidia/release-assets-v2"
    shipped = json.loads((shipped_dir / "manifest.json").read_bytes())
    report: dict = {
        "schema_version": "paper1-p3-dry-run-v1",
        "shipped_manifest_sha256": hashlib.sha256((shipped_dir / "manifest.json").read_bytes()).hexdigest(),
        "shipped_manifest_schema": shipped["schema_version"], "slice_mode": shipped["slice_mode"],
        "campaigns": {}, "checks": [],
    }
    digests: dict = {}
    failures: list[str] = []

    def check(name: str, ok: bool, **detail) -> None:
        report["checks"].append({"check": name, "passed": bool(ok), **detail})
        if not ok:
            failures.append(name)

    keys_by_campaign: dict[str, set] = {}
    trees: dict[str, Path] = {}
    runs_of: dict[str, list] = {}
    for cid in CAMPAIGNS:
        config = load_campaign(ROOT / "configs" / f"{cid}.toml")
        runs = expand_runs(config)
        runs_of[cid] = runs
        completions = sum(r.completion_target for r in runs)
        keys_by_campaign[cid] = {(r.model_id, r.stage, r.cell_id, r.replicate_seed, r.completion_target) for r in runs}
        helper.init_campaign(campaign_id=cid, root=scratch / "campaigns", workload_root=scratch / "absent",
                             release_path=ROOT / "environment/nvidia/release.json")
        tree = scratch / "campaigns" / cid / "workload"
        trees[cid] = tree
        manifest = json.loads((tree / "manifest.json").read_bytes())
        report["campaigns"][cid] = {
            "schema_version": config.schema_version, "contract_mode": config.resolved_contract_mode.value,
            "runs": len(runs), "completions": completions,
            "attempts": sum(r.attempt_budget for r in runs),
            "runs_by_stage": dict(sorted(Counter(r.stage for r in runs).items())),
            "runs_by_split": dict(sorted(Counter(str(r.split) for r in runs).items())),
            "open_loop_runs": sum(1 for r in runs if r.arrival_mode.value in OPEN),
            "prefix_cache": config.serving.prefix_cache,
            "rebuilt_manifest_sha256": hashlib.sha256((tree / "manifest.json").read_bytes()).hexdigest(),
            "rebuilt_attempt_counts": manifest["attempt_counts"],
            "inventory_sha256": {name: manifest["files"][f"workloads/{name}"]
                                 for names in INVENTORIES.values() for name in names},
        }
        check(f"{cid}: schema 1.3.0", config.schema_version == "1.3.0")
        check(f"{cid}: prefix_cache = false", config.serving.prefix_cache is False)
        if cid in EXPECTED:
            check(f"{cid}: {EXPECTED[cid][0]} runs and {EXPECTED[cid][1]} completions",
                  (len(runs), completions) == EXPECTED[cid], runs=len(runs), completions=completions)
        table = nc.v4_table_for(cid)
        check(f"{cid}: runs are the signed cell table (cells x seeds)",
              len(runs) == sum(len(c.seed_splits) * len(c.generation_modes) for c in table.values()),
              cells=len(table))
        check(f"{cid}: pod rebuild reproduces the shipped label-free keys",
              all(manifest[k] == shipped[k] for k in helper._V4_REPRODUCED_KEYS))

        # arrival schedules (unit rate, before lambda_cap) and request sequences, digested per run
        digests[cid] = {}
        by_phase = {phase: rows_by_run(tree, phase) for phase in INVENTORIES}
        for run in runs:
            entry: dict = {"arrival_mode": run.arrival_mode.value, "rho_nominal": run.rho_nominal,
                           "attempt_budget": run.attempt_budget, "split": str(run.split)}
            for phase, by_run in by_phase.items():
                rows = by_run.get(run.run_id, [])
                incs = [increment(r) for r in rows]
                entry[phase] = {
                    "rows": len(rows),
                    "request_sequence_sha256": sha([[r["attempt_index"], r["prompt_id"], r["output_tokens_max"]] for r in rows]),
                    "unit_rate_schedule_sha256": sha(incs) if all(v is not None for v in incs) and incs else None,
                }
            digests[cid][run.run_id] = entry
        missing = [r.run_id for r in runs if digests[cid][r.run_id]["MEASUREMENT"]["rows"] != r.attempt_budget]
        check(f"{cid}: every run has attempt_budget measurement rows", not missing, runs_short=len(missing))
        open_without = [r.run_id for r in runs if r.arrival_mode.value in OPEN
                        and digests[cid][r.run_id]["MEASUREMENT"]["unit_rate_schedule_sha256"] is None]
        check(f"{cid}: every open-loop run has a unit-rate arrival schedule", not open_without, runs=len(open_without))

        # Gamma streams: mean, SCV, KS on 100 000 draws of each run's own stream; tree rows are its prefix
        for run in runs:
            if run.arrival_mode is not ArrivalMode.GAMMA_RENEWAL:
                continue
            result = gamma_stream_check(run)
            first = result.pop("first_draws")
            tree_incs = [increment(r) for r in by_phase["MEASUREMENT"][run.run_id]]
            result["tree_rows_are_the_stream_prefix"] = tree_incs == first[:len(tree_incs)] if len(tree_incs) <= len(first) else None
            report["campaigns"][cid].setdefault("gamma_runs", {})[run.run_id] = result
            check(f"{run.run_id}: Gamma mean within 1 %, SCV within 3 % of 1/alpha, KS at the 1 % level",
                  result["mean_within_1pct"] and result["scv_within_3pct"] and result["ks_pass_1pct"],
                  mean=result["mean"], scv=result["scv"], ks=result["ks_statistic"])
            check(f"{run.run_id}: tree rows are the first rows of its Gamma stream",
                  result["tree_rows_are_the_stream_prefix"] is not False,
                  compared=len(tree_incs) if result["tree_rows_are_the_stream_prefix"] is not None else 0)

        # request-sequence reuse (E6 and PILOT-E6 against their sources; the sampler-off run too)
        sources = w.request_sequence_sources(runs)
        report["campaigns"][cid]["request_sequence_reuse_runs"] = len(sources)
        by_id = {r.run_id: r for r in runs}
        for run_id, source in sorted(sources.items()):
            run, source_id = by_id[run_id], source.run_id
            mine, theirs = by_phase["MEASUREMENT"][run_id], by_phase["MEASUREMENT"][source_id]
            same_requests = [(r["prompt_id"], r["output_tokens_max"]) for r in mine] == [
                (r["prompt_id"], r["output_tokens_max"]) for r in theirs[:len(mine)]]
            same_warmup = [(r["prompt_id"], increment(r)) for r in by_phase["WARMUP"][run_id]] == [
                (r["prompt_id"], increment(r)) for r in by_phase["WARMUP"][source_id]]
            same_arrivals = [increment(r) for r in mine] == [increment(r) for r in theirs[:len(mine)]]
            expects_same_arrivals = w.reuses_arrival_schedule(run, source)
            check(f"{run_id}: requests and warm-up are those of its source",
                  same_requests and same_warmup and len(mine) <= len(theirs),
                  rows=len(mine), source_rows=len(theirs), same_split=str(run.split) == str(source.split))
            check(f"{run_id}: measurement arrivals {'equal' if expects_same_arrivals else 'differ from'} its source's",
                  same_arrivals == expects_same_arrivals, stage=run.stage)

    # the three phase campaigns partition the study campaign
    union = keys_by_campaign["nvidia-campaign-v4-dev"] | keys_by_campaign["nvidia-campaign-v4-dev-3b"] | keys_by_campaign["nvidia-campaign-v4-final"]
    sizes = sum(len(keys_by_campaign[c]) for c in ("nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final"))
    check("dev + dev-3b + final are exactly the runs of main, without overlap",
          union == keys_by_campaign["nvidia-campaign-v4-main"] and sizes == len(union), union=len(union), sum=sizes)

    # +/- 3 point mark check of the named CAP-CAL sources (C3)
    report["cap_cal_sources"] = {}
    for cid, models in (("nvidia-campaign-v4-dev", ("main7b",)), ("nvidia-campaign-v4-dev-3b", ("external3b",)),
                        ("nvidia-campaign-v4-pilot", ("main7b", "external3b"))):
        bundles = w.load_workload_bundles_from_dir(trees[cid])
        bank_split = cmds._load_bank_split(trees[cid])
        for model in models:
            try:
                _pool, fingerprint = select_cap_cal_prompt_pool_label_free(bundles, model, campaign_id=cid, bank_split=bank_split)
            except Exception as exc:  # noqa: BLE001 - reported as a failed check
                check(f"{cid} {model}: CAP-CAL source passes the +/-3 point mark check", False, error=f"{type(exc).__name__}: {exc}"[:300])
                continue
            first_seed = cap_cal_source_seeds(cid)[0]
            report["cap_cal_sources"][f"{cid}|{model}"] = {
                "source_ref": fingerprint["source_ref"], "rejected_sources": len(fingerprint["rejected_sources"]),
                "mark_share_check": fingerprint["mark_share_check"], "prompt_pool_sha256": fingerprint["prompt_pool_sha256"],
            }
            check(f"{cid} {model}: CAP-CAL source passes the +/-3 point mark check with its first seed",
                  fingerprint["source_ref"] == cap_cal_source_run_id(cid, model, first_seed)
                  and not fingerprint["rejected_sources"], source=fingerprint["source_ref"])

    # E3 prefix property: the first rows of a run do not depend on its attempt budget
    final = load_campaign(ROOT / "configs/nvidia-campaign-v4-final.toml")
    final_runs = expand_runs(final)
    assets = w.load_slice_assets_v4(shipped_dir / "slice")
    ctx = w._context_v4(final, assets, final_runs, frozenset())[0]
    e3 = [r for r in final_runs if r.stage == "E3"]
    bad = 0
    for run in e3:
        short_budget = max(1, run.attempt_budget // 2)
        short = dataclasses.replace(run, attempt_budget=short_budget)
        long_rows = list(w._iter_attempt_rows_v2([run], ctx, phase="MEASUREMENT", open_loop=True))
        short_rows = list(w._iter_attempt_rows_v2([short], ctx, phase="MEASUREMENT", open_loop=True))
        same_warmup = list(w._iter_attempt_rows_v2([short], ctx, phase="WARMUP", open_loop=True)) == list(
            w._iter_attempt_rows_v2([run], ctx, phase="WARMUP", open_loop=True))
        if not (len(long_rows) == run.attempt_budget and short_rows == long_rows[:short_budget] and same_warmup):
            bad += 1
    check("E3 prefix property: halving the attempt budget leaves the first rows and the warm-up unchanged",
          bad == 0 and len(e3) > 0, e3_runs=len(e3), runs_that_differ=bad)

    report["failures"] = failures
    report["passed"] = not failures
    (HERE / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (HERE / "schedule-digests.json").write_text(json.dumps(digests, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"passed": report["passed"], "checks": len(report["checks"]), "failures": failures[:10]}, indent=1))
    for cid, body in report["campaigns"].items():
        print(cid, body["runs"], body["completions"], body["attempts"], body["runs_by_stage"])
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
