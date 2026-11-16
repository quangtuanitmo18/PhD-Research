"""Production analysis chain driven by simulated data (spec 2026-11-13 §3).

Every modelling step calls the production code read-only:
``analysis.main.length_model.fit_length`` (TRAIN), ``service_model.select_service_family``
(fit on TRAIN, select on SELECTION by CRPS), ``service_model.fit_s0``, ``freeze_models``,
``evaluate.evaluate_final`` (Q0, Q1-serial, verdicts) and
``evaluate.generate_reproducible_tables_and_figures``. The deadline grid comes from
``paper1.nvidia_calibration._compute_deadline_grid`` on a simulated DEADLINE-CAL run and is
converted from ms to s, as the signed deadline-grid binding record (option O2) requires.

All data are synthetic: campaign ids, run ids and the evidence kind say so
(``OFFLINE_SYNTHETIC``). No file outside ``out_dir`` is read except the analysis sources whose
digests the freeze context records.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from typing import Any, Final

from analysis.rehearsal.truth import Truth, fifo
from analysis.workload.slice_p1a import MIX_MARKS, SLICE_FAMILIES

TASK_CLASS: Final = "SYNTHETIC_RETRIEVAL"
TRAIN_SEEDS: Final = (11, 29)
SELECTION_SEEDS: Final = (47, 61, 79)
FINAL_SEEDS: Final = (11, 29, 47)
MIX1_LOADS: Final = (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)
MIX2_LOADS: Final = (0.75, 0.92)
TABLE_R_ROWS: Final = tuple(("MIX1", r) for r in MIX1_LOADS) + tuple(("MIX2", r) for r in MIX2_LOADS)


@dataclass(frozen=True)
class Config:
    name: str = "full"
    rows_per_e1_cell: int = 120  # TRAIN rows per (mark, mode, seed)
    selection_rows_per_e1_cell: int = 40  # SELECTION rows per (mark, mode, seed)
    selection_marks: tuple[tuple[int, int], ...] = MIX_MARKS
    families: tuple[str, ...] = ("token_linear", "lognormal", "gamma", "weibull")
    final_records: int = 2000
    mc_replications: int = 200
    seed: int = 20261113
    # FINAL service times are recorded at this resolution (s). Production caches CRPS by the
    # exact observed value, so a coarse grid makes repeated values hit the cache; real S_ms data
    # do not get this speed-up (see the rehearsal report's runtime note).
    final_s_resolution: float = 0.01
    rows: tuple[tuple[str, float], ...] = TABLE_R_ROWS
    # marks drawn in FINAL runs; a single small mark keeps online CRPS cheap (reproducer tests)
    final_marks: tuple[tuple[int, int], ...] = MIX_MARKS
    truth: Truth = field(default_factory=Truth)


FAST: Final = Config(name="fast", rows_per_e1_cell=40, selection_rows_per_e1_cell=6,
                     final_records=300, mc_replications=20)
TINY: Final = Config(name="tiny", rows_per_e1_cell=30, selection_rows_per_e1_cell=3,
                     selection_marks=MIX_MARKS[:2], families=("lognormal", "gamma"),
                     final_records=60, mc_replications=5)


def _rng(cfg: Config, *parts: object) -> random.Random:
    return random.Random("|".join(str(p) for p in ("rehearsal", cfg.seed, *parts)))


# ------------------------------------------------------------------------------- E1 rows


def e1_rows(cfg: Config, split: str, seeds: tuple[int, ...]) -> list[dict[str, Any]]:
    """Isolated sequential rows (c_adm = 1) at the marks, both generation modes."""
    rows: list[dict[str, Any]] = []
    truth = cfg.truth
    marks = MIX_MARKS if split == "TRAIN" else cfg.selection_marks
    per_cell = cfg.rows_per_e1_cell if split == "TRAIN" else cfg.selection_rows_per_e1_cell
    for seed in seeds:
        for L, cap in marks:
            for mode in ("FIXED_LENGTH", "NATURAL_EOS"):
                run_id = f"rehearsal-{split.lower()}-E1-{L}-{mode[0]}-{seed}"
                rng = _rng(cfg, run_id)
                for i in range(per_cell):
                    fam = SLICE_FAMILIES[i % len(SLICE_FAMILIES)]
                    n = cap if mode == "FIXED_LENGTH" else truth.sample_length(fam, cap, rng)
                    rows.append(
                        {
                            "request_id": f"{run_id}-{i:05d}",
                            "run_id": run_id,
                            "model_id": "main7b",
                            "stage": "E1",
                            "arrival_mode": "SEQUENTIAL",
                            "split": split,
                            "generation_mode": mode,
                            "task_class": TASK_CLASS,
                            "completed": True,
                            "state_qualified": True,
                            "input_tokens": L,
                            "output_max_tokens": cap,
                            "output_tokens": n,
                            "c_adm": 1,
                            "q_adm": 0,
                            "service_s": round(truth.sample_service(L, n, rng), 9),
                            "family": fam,
                        }
                    )
    return rows


# ------------------------------------------------------------------------------- FINAL bundles


def final_bundle(cfg: Config, workload: str, rho: float, seed: int, deadlines_s) -> dict[str, Any]:
    from analysis.main.evaluate import canonical_schedule_rows_sha256

    truth = cfg.truth
    run_id = f"rehearsal-final-{workload}-rho{round(rho * 100):03d}-{seed}"
    rng = _rng(cfg, run_id)
    lam = rho / truth.mix_mean_service(workload, cfg.final_marks)
    t = 0.0
    sched, draws, arrivals = [], [], []
    for i in range(cfg.final_records):
        off = 0.0 if i == 0 else round(t + rng.expovariate(lam), 6)
        t = off
        L, cap, fam, n, s = truth.draw_request(workload, rng, cfg.final_marks)
        s = max(cfg.final_s_resolution, round(s / cfg.final_s_resolution) * cfg.final_s_resolution)
        req_id = f"{run_id}-measurement-{i:05d}"
        sched.append(
            {
                "attempt_index": i,
                "request_id": req_id,
                "phase": "MEASUREMENT",
                "planned_offset_s": off,
                "input_tokens": L,
                "output_max_tokens": cap,
                "task_class": TASK_CLASS,
                "generation_mode": "NATURAL_EOS",
            }
        )
        arrivals.append(off)
        draws.append((req_id, L, cap, fam, n, s))
    waits, totals = fifo(arrivals, [d[5] for d in draws])
    records = [
        {
            "attempt_index": i,
            "request_id": req_id,
            "arrival_s": arrivals[i],
            "wait_s": waits[i],
            "service_s": s,
            "total_s": totals[i],
            "input_tokens": L,
            "output_max_tokens": cap,
            "output_tokens": n,
            "c_adm": 1,
            "q_adm": 0,
            "generation_mode": "NATURAL_EOS",
            "task_class": TASK_CLASS,
            "completed": True,
        }
        for i, (req_id, L, cap, _fam, n, s) in enumerate(draws)
    ]
    return {
        "run_id": run_id,
        "model_id": "main7b",
        "stage": "E3",
        "arrival_mode": "POISSON_RHO",
        "generation_mode": "NATURAL_EOS",
        "workload_id": workload,
        "rho_target": rho,
        "planned_rate_rps": lam,
        "split": "FINAL",
        "Deadlines": list(deadlines_s),
        "schedule_sha256": canonical_schedule_rows_sha256(sched),
        "planned_schedule": sched,
        "records": records,
        "drain_evidence": {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0},
    }


# ------------------------------------------------------------------------------- deadlines


def _deadline_cal(cfg: Config) -> tuple[tuple[float, ...], float]:
    """(production grid in ms, 0.90-quantile in ms) of a simulated DEADLINE-CAL run (MIX1, rho 0.60)."""
    from paper1.nvidia_calibration import DeadlineCalibrationRun, _compute_deadline_grid, _quantile

    truth = cfg.truth
    rng = _rng(cfg, "DEADLINE-CAL")
    lam = 0.60 / truth.mix_mean_service("MIX1")
    t, arrivals, services = 0.0, [], []
    for _ in range(1100):
        t += rng.expovariate(lam)
        arrivals.append(t)
        services.append(truth.draw_request("MIX1", rng)[4])
    _w, totals = fifo(arrivals, services)
    ms = tuple(round(x * 1000.0, 6) for x in totals)
    run = DeadlineCalibrationRun(
        model_id="main7b", stage="DEADLINE-CAL", seed=101, attempted_requests=1100,
        completed_requests=1100, engine_total_ms=ms,
        source_sha256=hashlib.sha256(repr(ms).encode()).hexdigest(),
    )
    return _compute_deadline_grid(run), round(_quantile(sorted(ms), 0.90), 6)


def deadline_grid_ms(cfg: Config) -> tuple[float, ...]:
    return _deadline_cal(cfg)[0]


def deadline_grid_s(cfg: Config) -> tuple[tuple[float, ...], float]:
    """Deadline grid in seconds (O2: ms / 1000.0 exactly) and its 0.90-quantile entry (Table R)."""
    from analysis.main.service_model import deadlines_s_from_calibration_grid_ms

    grid_ms, q90_ms = _deadline_cal(cfg)
    if q90_ms not in grid_ms:
        raise ValueError("the 0.90-quantile entry is not in the deadline grid")
    grid_s = deadlines_s_from_calibration_grid_ms(grid_ms)
    return grid_s, grid_s[grid_ms.index(q90_ms)]


# ------------------------------------------------------------------------------- chain


def frozen_models(train, contract, length_model, sel) -> dict[str, Any]:
    """Models to freeze: length, winning service model and the B0 baseline (D-R3, token_linear on TRAIN)."""
    import analysis.main.service_model as sm

    return {
        "length": length_model,
        "service": sel.winning_model,
        "baseline": sm.fit_service(train, "token_linear", contract),
    }


@dataclass
class ChainResult:
    train: list[dict[str, Any]]
    selection: list[dict[str, Any]]
    length_model: Any
    selection_report: Any
    s0_fit: Any
    manifest: Any
    bundles: list[dict[str, Any]]
    report: Any
    deadlines_s: tuple[float, ...]
    primary_deadline_s: float


def run_chain(cfg: Config) -> ChainResult:
    import analysis.main.service_model as sm
    from analysis.main.evaluate import evaluate_final
    from analysis.main.length_model import AnalysisContract, fit_length
    from analysis.main.uncertainty import UncertaintyPolicy

    contract = AnalysisContract()
    train = e1_rows(cfg, "TRAIN", TRAIN_SEEDS)
    selection = e1_rows(cfg, "SELECTION", SELECTION_SEEDS)
    length_model = fit_length(train, contract)
    sel = sm.select_service_family(
        train, selection, families=cfg.families, contract=contract, length_model=length_model
    )
    s0_fit = sm.fit_s0(
        train, winning_family=sel.winning_family, contract=contract, length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )
    deadlines_s, primary = deadline_grid_s(cfg)
    bundles = [
        final_bundle(cfg, wl, rho, seed, deadlines_s)
        for wl, rho in cfg.rows
        for seed in FINAL_SEEDS
    ]
    q_policy = sm.QueuePolicy(
        mc_replications=cfg.mc_replications,
        final_schedule_sha256_by_run={b["run_id"]: b["schedule_sha256"] for b in bundles},
    )
    u_policy = UncertaintyPolicy()  # bootstrap repetitions are locked at >= 2000
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": hashlib.sha256(repr(sorted(r["request_id"] for r in train)).encode()).hexdigest(),
            "selection_split_sha256": hashlib.sha256(repr(sorted(r["request_id"] for r in selection)).encode()).hexdigest(),
            "train_run_ids": sorted({r["run_id"] for r in train}),
            "selection_run_ids": sorted({r["run_id"] for r in selection}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=deadlines_s, queue_policy=q_policy, uncertainty_policy=u_policy
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel.crps_policy,
    )
    manifest = sm.freeze_models(frozen_models(train, contract, length_model, sel), sel, freeze_context=ctx)
    report = evaluate_final(manifest, bundles, expected_manifest_sha256=str(manifest.manifest_sha256))
    return ChainResult(train, selection, length_model, sel, s0_fit, manifest, bundles, report,
                       deadlines_s, primary)
