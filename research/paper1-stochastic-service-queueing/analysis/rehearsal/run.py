"""CLI: run the rehearsal, check recovery against the known truth, write tables and figures.

``python -m analysis.rehearsal.run --config fast --out <new dir>``

Writes only under ``--out`` (which must not exist): ``rehearsal-report.json`` (checks, runtime,
config, truth), ``table-r.md``, ``table-r.csv``, ``figure-r1.svg``, ``figure-r2.svg`` and
``package/`` (``evaluate.generate_reproducible_tables_and_figures``). Engineering evidence on
simulated data only: it says nothing about real service times, lengths or variances.
"""

from __future__ import annotations

import dataclasses
import json
import math
import random
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from analysis.rehearsal import headline
from analysis.rehearsal import pipeline as pl
from analysis.rehearsal.truth import MIX_WEIGHTS, Truth, pk_mean_wait
from analysis.workload.slice_p1a import MIX_MARKS

CONFIGS: Final = {"tiny": pl.TINY, "fast": pl.FAST, "full": pl.Config()}
LENGTH_TOLERANCE: Final = 0.10
SERVICE_TOLERANCE: Final = 0.05
DISPERSION_TOLERANCE: Final = 0.15
QUEUE_TOLERANCE: Final = 0.10


def _check(name: str, ok: bool | None, **detail: Any) -> dict[str, Any]:
    return {"check": name, "status": "INFO" if ok is None else ("PASS" if ok else "FAIL"), **detail}


def _truth_mean_n(truth: Truth, workload: str, cap: int) -> float:
    w = MIX_WEIGHTS[workload]
    return math.fsum(
        wf * math.fsum(n * p for n, p in enumerate(truth.length_pmf(f, cap))) for f, wf in w.items() if wf
    )


def recovery_checks(cfg: pl.Config, chain: pl.ChainResult) -> list[dict[str, Any]]:
    import analysis.main.service_model as sm
    from analysis.main.length_model import pmf
    from analysis.main.queue_models import q0_mg1

    truth = cfg.truth
    x0 = {"task_class": pl.TASK_CLASS, "generation_mode": "NATURAL_EOS"}
    z0 = {"c_adm": 1, "q_adm": 0}
    out = []
    sel = chain.selection_report
    out.append(_check("family_selected_is_truth", sel.winning_family.removesuffix("_q") == truth.family,
                      selected=sel.winning_family, truth=truth.family, mean_crps=dict(sel.mean_crps_by_family)))
    svc = sel.winning_model  # the model that was frozen and evaluated
    errs = {}
    for L, cap in MIX_MARKS:
        n = cap // 2
        fit = sm._predict_log_location_median(svc, {**x0, "input_tokens": L}, z0, n)
        errs[f"{L}|{cap}"] = fit / math.exp(truth.eta(L, n)) - 1.0
    out.append(_check("service_location_recovered", all(abs(e) <= SERVICE_TOLERANCE for e in errs.values()),
                      relative_error_by_mark=errs, tolerance=SERVICE_TOLERANCE))
    out.append(_check("service_dispersion_recovered",
                      abs(svc.dispersion / truth.sigma - 1.0) <= DISPERSION_TOLERANCE,
                      fitted=svc.dispersion, truth=truth.sigma, tolerance=DISPERSION_TOLERANCE))
    lm = chain.length_model
    out.append(_check("length_model_converged", bool(lm.converged), converged=lm.converged,
                      iterations=lm.iterations, max_iter=lm.contract.max_iter))
    nerr = {}
    for L, cap in MIX_MARKS:
        fitted = math.fsum(n * p for n, p in enumerate(pmf(lm, {**x0, "input_tokens": L}, z0, cap)))
        train_n = [r["output_tokens"] for r in chain.train
                   if r["generation_mode"] == "NATURAL_EOS" and r["input_tokens"] == L]
        nerr[f"{L}|{cap}"] = {
            "fitted_mean_n": fitted,
            "train_mean_n": sum(train_n) / len(train_n),
            # TRAIN rows cycle F1..F5 equally, i.e. the MIX1 family weights
            "true_mean_n": _truth_mean_n(truth, "MIX1", cap),
        }
    out.append(_check(
        "length_mean_matches_train_data",
        all(abs(v["fitted_mean_n"] / v["train_mean_n"] - 1.0) <= LENGTH_TOLERANCE for v in nerr.values()),
        by_mark=nerr, tolerance=LENGTH_TOLERANCE,
        note="compared with the empirical TRAIN mean (sampling noise excluded); the truth is a mixture "
             "of geometrics, which the hazard model fits only through its log(step) feature",
    ))
    # Production Q0 formula against Pollaczek-Khinchine at the truth's MIX1 moments (a unit check)
    rng = random.Random(7)
    draws = [truth.draw_request("MIX1", rng)[4] for _ in range(20000)]
    es = sum(draws) / len(draws)
    es2 = sum(d * d for d in draws) / len(draws)
    lam = 0.4 / es
    q0 = q0_mg1(lam, es, es2, arrival_mode="POISSON_RHO", s0_supported=True)
    out.append(_check("q0_production_formula_unit_check",
                      q0.mean_wait_s is not None and abs(q0.mean_wait_s - pk_mean_wait(lam, es, es2)) < 1e-9,
                      q0_mean_wait_s=q0.mean_wait_s, pk=pk_mean_wait(lam, es, es2),
                      note="unit check of analysis.main.queue_models.q0_mg1, not a recovery check"))
    out.append(q1_serial_check(cfg, chain))
    return out


def q1_serial_check(cfg: pl.Config, chain: pl.ChainResult) -> dict[str, Any]:
    """Q1-serial with the TRUE service sampler vs the empirical FIFO truth on the same schedule."""
    import analysis.main.evaluate as ev
    import analysis.main.service_model as sm
    from analysis.main.queue_models import simulate_scenario_serial

    truth = cfg.truth
    results = {}
    for bundle in chain.bundles:
        if bundle["workload_id"] != "MIX1" or not bundle["run_id"].endswith(f"-{pl.FINAL_SEEDS[0]}"):
            continue
        policy = sm.QueuePolicy(mc_replications=max(20, cfg.mc_replications),
                                final_schedule_sha256_by_run={bundle["run_id"]: bundle["schedule_sha256"]})
        sc = ev.build_queue_scenario(bundle, queue_policy=policy)

        def sampler(att, rng: random.Random) -> float:
            w = MIX_WEIGHTS["MIX1"]
            fams = [f for f in w if w[f]]
            fam = rng.choices(fams, weights=[w[f] for f in fams], k=1)[0]
            n = truth.sample_length(fam, att.output_max_tokens, rng)
            return truth.sample_service(att.input_tokens, n, rng)

        pred = simulate_scenario_serial(sc, sampler, policy=policy).to_payload()
        obs = sum(r["wait_s"] for r in bundle["records"]) / len(bundle["records"])
        results[bundle["run_id"]] = {"predicted_mean_wait_s": pred["mean_wait_s"], "observed_mean_wait_s": obs}
    return _check("q1_serial_true_kernel_vs_truth_mean_wait", None, by_run=results,
                  note="one realised run per load against the MC mean: reported, not thresholded")


def structural_checks(records: Sequence[dict[str, Any]], report) -> list[dict[str, Any]]:
    pooled = [f"{r['workload']} {r['rho']:.2f}" for r in records if r.get("pooled")]
    se_keys: set[str] = set()
    ladder_keys: set[str] = set()
    b0_values: list[Any] = []
    oracle_simulated: list[str] = []
    for s in report.strata.values():
        se = s.get("service_evaluation") or {}
        se_keys |= set(se.keys())
        # D-R3: a key whose value is None (b0_status NOT_FROZEN) is not a B0 input.
        b0_values += [v for k, v in se.items()
                      if ("b0" in k.lower() or "baseline" in k.lower()) and "crps" in k.lower()]
        ladder = s.get("queue_ladder") or {}
        ladder_keys |= set(ladder.keys())
        for name, entry in ladder.items():
            if isinstance(entry, dict):
                ladder_keys |= set(entry.keys())
                # an oracle entry counts only if it was actually simulated (review v14 round 1)
                if "oracle" in name.lower() and entry.get("status") == "SIMULATED":
                    oracle_simulated.append(name)
    has_b0 = any(v is not None for v in b0_values)
    has_oracle_queue = bool(oracle_simulated)
    return [
        _check("each_table_r_row_has_its_own_stratum", not pooled, pooled_rows=pooled,
               note="the v3 stratum key must carry the workload (D-R2)"),
        _check("figure_r2_inputs_in_report", has_b0 and has_oracle_queue,
               b0_crps_present=has_b0, oracle_kernel_queue_present=has_oracle_queue,
               crps_keys=sorted(k for k in se_keys if "crps" in k),
               note="non-null B0 CRPS in service_evaluation and a SIMULATED oracle-kernel queue_ladder entry (D-R3)"),
    ]


def run(cfg: pl.Config, out_dir: Path) -> dict[str, Any]:
    from analysis.main.evaluate import generate_reproducible_tables_and_figures

    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} exists; the rehearsal writes into a new directory")
    t0 = time.time()
    chain = pl.run_chain(cfg)
    t_chain = time.time() - t0
    rows = [
        (wl, rho, [b["run_id"] for b in chain.bundles if b["workload_id"] == wl and b["rho_target"] == rho])
        for wl, rho in cfg.rows
    ]
    records = headline.table_r(chain.report.strata, rows, chain.primary_deadline_s)
    checks = recovery_checks(cfg, chain) + structural_checks(records, chain.report)
    out_dir.mkdir(parents=True)
    generate_reproducible_tables_and_figures(chain.report, out_dir / "package")
    (out_dir / "table-r.md").write_text(headline.table_r_markdown(records), encoding="utf-8")
    (out_dir / "table-r.csv").write_text(headline.table_r_csv(records), encoding="utf-8")
    (out_dir / "figure-r1.svg").write_text(headline.figure_r1_svg(records), encoding="utf-8")
    (out_dir / "figure-r2.svg").write_text(headline.figure_r2_svg(records), encoding="utf-8")
    body = {
        "schema_version": "p1a-rehearsal-report-v1",
        "evidence_kind": "OFFLINE_SYNTHETIC",
        "config": {k: v for k, v in dataclasses.asdict(cfg).items() if k != "truth"},
        "truth": dataclasses.asdict(cfg.truth),
        "deadlines_s": list(chain.deadlines_s),
        "primary_deadline_s": chain.primary_deadline_s,
        "winning_family": chain.report.winning_family,
        "checks": checks,
        "table_r": records,
        "runtime_s": {"chain": t_chain, "total": time.time() - t0},
        "runtime_note": ("FINAL service times are quantised to final_s_resolution so that the "
                         "production CRPS cache is hit; real S_ms values are not, and online CRPS "
                         "cost grows roughly with the square of the cap M. Quantisation leaves the "
                         "mean unchanged but moves a few per cent of short S by more than 10 %; "
                         "TRAIN, SELECTION and DEADLINE-CAL are not quantised, and the Q1-serial "
                         "info check samples unquantised S."),
    }
    (out_dir / "rehearsal-report.json").write_text(
        json.dumps(body, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
    return body


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m analysis.rehearsal.run")
    parser.add_argument("--config", choices=sorted(CONFIGS), default="fast")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--misspecified-tail", action="store_true",
                        help="2 %% of service times x6 (a tail no fitted family represents)")
    args = parser.parse_args(argv)
    cfg = CONFIGS[args.config]
    if args.misspecified_tail:
        cfg = dataclasses.replace(cfg, truth=dataclasses.replace(cfg.truth, stall_prob=0.02))
    body = run(cfg, args.out)
    for c in body["checks"]:
        print(f"{c['status']:4}  {c['check']}")
    print(headline.table_r_markdown(body["table_r"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
