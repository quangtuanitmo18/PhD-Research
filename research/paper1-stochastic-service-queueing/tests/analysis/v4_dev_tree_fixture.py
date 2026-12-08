"""A small synthetic campaign v4 DEV tree for ``pipeline_v4.fit_dev_v4`` (Plan D Task 4).

Only what the DEV fit reads, built on ``campaign_fixture.build_campaign``: real run ids of
``configs/nvidia-campaign-v4-dev.toml`` (or ``-dev-3b.toml``), request rows with C_adm from a
simulated K-slot engine, an admission-trace sidecar per run (FIRST_SCHEDULED / COMPLETED with the
running set, one clock domain), ``qualification/scenario-freeze.json`` with the model's deadline
grid and its labelled DEADLINE-CAL quantiles (DR-5 R5.6), and ``qualification/capacity-<model>.json``.
This is a test fixture, not the Plan D Task 14 tree writer. No FINAL run is written unless asked
(``sealed_final=True`` writes one FINAL bundle under ``sealed-final/`` for the spy test).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import random
from dataclasses import dataclass
from pathlib import Path

from tests.analysis.campaign_fixture import RunSpec, build_campaign, rehash_bundle

REPO = Path(__file__).resolve().parents[2]
CONFIGS = {"main7b": REPO / "configs" / "nvidia-campaign-v4-dev.toml",
           "external3b": REPO / "configs" / "nvidia-campaign-v4-dev-3b.toml"}
CAMPAIGNS = {"main7b": "nvidia-campaign-v4-dev", "external3b": "nvidia-campaign-v4-dev-3b"}
GRID_MS = (900.0, 1500.0, 2200.0, 4400.0)
QUANTILES_MS = {"q0.50": 900.0, "q0.90": 1500.0, "q0.95": 2200.0, "2xq0.95": 4400.0}
LAMBDA_CAP = 6.0
K = 16
CAP_M = 48
S = 1_000_000_000
T0 = 4_000 * S
GAMMA_RHO = 0.25  # true effect of ln rho_nom in the synthetic service law


@dataclass
class DevTree:
    campaign: Path
    assets: Path
    config: Path
    model_id: str
    run_ids: list[str]


def _service_s(lin: int, n: int, c: int, rho: float | None, rng: random.Random, sigma: float) -> float:
    eta = -4.0 + 0.08 * math.log1p(lin) + 0.85 * math.log1p(n) + 0.15 * math.log(c)
    eta += GAMMA_RHO * math.log(rho if rho is not None else 0.5)
    return math.exp(eta + sigma * rng.gauss(0.0, 1.0))


def _simulate(run_id: str, n_req: int, rho: float | None, mode: str, rng: random.Random, sigma: float,
              sequential: bool, burst: bool = False):
    """Admissions with no queue (K slots, never full at these loads): c_adm = running count after
    admission. Returns attempts for RunSpec, the per-row C_adm and the engine timing. ``burst``: K
    arrivals 1 us apart after the engine drains, so every level c = 1..K is visited once per burst
    (enough C_adm support for WP5 F3 up to K; reviewer ruling 2026-12-08 Q31 (a) test fixture)."""
    attempts, c_adm, timing = [], [], []
    running: dict[str, int] = {}  # engine id -> finish ns
    t = T0
    rate = LAMBDA_CAP * (rho if rho is not None else 0.3)
    for i in range(n_req):
        lin = rng.choice((64, 256, 1024))
        n = CAP_M if mode == "FIXED_LENGTH" else rng.randint(4, CAP_M - 1)
        if sequential and running:
            t = max(running.values()) + 1_000
        elif burst:
            t = (max(running.values()) + 1_000) if (i % K == 0 and running) else t + 1_000
        else:
            t += round(rng.expovariate(rate) * S) + 1_000
        for eng, fin in list(running.items()):
            if fin <= t:
                del running[eng]
        c = min(K, len(running) + 1)
        s_val = _service_s(lin, n, c, rho, rng, sigma)
        s_ns = round(s_val * S)
        eng = f"eng-{run_id[-24:]}-{i:05d}"
        running[eng] = t + s_ns
        attempts.append((f"p-{run_id[-10:]}-{i}", "F1", lin, CAP_M, n, "length" if n == CAP_M else "stop",
                         s_ns / 1e6))
        c_adm.append(c)
        timing.append((eng, t, s_ns))
    return attempts, c_adm, timing


def _trace(timing, dec_prefix: str) -> list[dict]:
    raw = []
    for idx, (eng, sch, s_ns) in enumerate(timing):
        raw.append((sch, 0, "FIRST_SCHEDULED", eng, idx))
        raw.append((sch + s_ns, 1, "COMPLETED", eng, idx))
    raw.sort(key=lambda e: (e[0], e[1], e[3]))
    running: set[str] = set()
    events, last = [], None
    for ns, _o, kind, eng, idx in raw:
        ns = ns if last is None or ns > last else last + 1  # one event per timestamp
        last = ns
        if kind == "FIRST_SCHEDULED":
            running.add(eng)
            events.append({"event_kind": kind, "engine_request_id": eng, "monotonic_ns": ns,
                           "native_scheduled_ns": timing[idx][1], "decision_id": f"{dec_prefix}-{idx}",
                           "clock_domain_id": "engine-0", "running_ids": sorted(running)})
        else:
            running.discard(eng)
            events.append({"event_kind": kind, "engine_request_id": eng, "monotonic_ns": ns,
                           "native_output_envelope_ns": timing[idx][1] + timing[idx][2], "decision_id": None,
                           "clock_domain_id": "engine-0", "running_ids": sorted(running)})
    return events


def _patch_bundle(campaign: Path, run_id: str, c_adm, timing, *, rho: float | None, split: str) -> None:
    sub = "sealed-final" if split == "FINAL" else "raw"
    path = campaign / sub / run_id / "bundle.json"
    bundle = json.loads(path.read_text())
    for row, c, (eng, _sch, _s) in zip(bundle["outcome"]["request_rows"], c_adm, timing, strict=True):
        row["C_adm"], row["Q_adm"], row["engine_request_id"] = c, 0, eng
    bundle["warmup_plan"] = {"rho_nominal": rho}
    data = "".join(json.dumps(e, sort_keys=True) + "\n" for e in _trace(timing, run_id[-20:])).encode()
    (path.parent / "evidence").mkdir(exist_ok=True)
    (path.parent / "evidence" / "admission-trace.jsonl").write_bytes(data)
    bundle["outcome"]["raw_evidence"]["sidecars"] = {
        "admission-trace.jsonl": {"sha256": hashlib.sha256(data).hexdigest()}}
    path.write_text(json.dumps(bundle))
    rehash_bundle(campaign, run_id)


def _write_qualification(campaign: Path, model_id: str) -> None:
    from paper1.nvidia_calibration import ScenarioFreeze, scenario_freeze_to_dict
    from paper1.nvidia_evidence import canonical_sha256, scenario_freeze_payload

    freeze = ScenarioFreeze(capacities={model_id: LAMBDA_CAP}, deadline_grids={model_id: GRID_MS},
                            concrete_schedules={}, freeze_sha256="0" * 64, capacity_evidence_sha256={},
                            deadline_source_sha256={}, deadline_quantiles_ms={model_id: dict(QUANTILES_MS)})
    freeze = dataclasses.replace(freeze, freeze_sha256=canonical_sha256(scenario_freeze_payload(freeze)))
    qual = campaign / "qualification"
    qual.mkdir(parents=True, exist_ok=True)
    (qual / "scenario-freeze.json").write_text(json.dumps(scenario_freeze_to_dict(freeze)))
    (qual / f"capacity-{model_id}.json").write_text(json.dumps(
        {"status": "RESOLVED", "lambda_cap_hat_rps": LAMBDA_CAP, "bracket_rps": [LAMBDA_CAP, LAMBDA_CAP + 0.5]}))


def build_dev_tree(root: Path, model_id: str = "main7b", *, n_req: int = 30, s0_req: int = 210,
                   sigma: float = 0.05, train_loads: tuple[float, ...] | None = None,
                   sealed_final: bool = False, seed: int = 7, burst_open_dev: bool = False) -> DevTree:
    """The DEV runs the fit reads, with the real run ids of the model's v4 DEV config.
    ``burst_open_dev``: the OPEN-DEV TRAIN runs admit in bursts of K (``_simulate``)."""
    from analysis.adapter.common import run_plans

    plans = run_plans(CONFIGS[model_id])
    closed, open_dev = ("CL-MIX1", "OPEN-DEV") if model_id == "main7b" else ("CL-MIX1-3B", "OPEN-DEV-3B")
    loads = train_loads if train_loads is not None else ((0.20, 0.40, 0.75, 0.92) if model_id == "main7b"
                                                         else (0.20, 0.40, 0.75, 0.85))
    wanted: list[str] = []
    for rid, plan in sorted(plans.items()):
        stage, cell = plan.stage, plan.cell_id
        split = getattr(plan.split, "value", plan.split)
        rho = plan.rho_nominal
        keep = (
            (stage == "E1" and cell == "P02")
            or (stage == closed and cell in ("K01", "K04") and split == "TRAIN")
            or (stage == open_dev and split == "TRAIN" and rho is not None and round(float(rho), 2) in loads)
            or (stage == open_dev and split == "SELECTION")
        )
        if keep:
            wanted.append(rid)
    rng = random.Random(seed)
    specs, sims = [], {}
    for rid in wanted:
        plan = plans[rid]
        split = getattr(plan.split, "value", plan.split)
        mode = getattr(plan.generation_mode, "value", plan.generation_mode)
        sequential = plan.stage == "E1" or plan.cell_id == "K01"
        count = s0_req if sequential else n_req
        rho = None if plan.rho_nominal is None else float(plan.rho_nominal)
        burst = burst_open_dev and plan.stage == open_dev and split == "TRAIN"
        attempts, c_adm, timing = _simulate(rid, count, rho, mode, rng, sigma, sequential, burst)
        sims[rid] = (c_adm, timing, rho, split)
        specs.append(RunSpec(rid, plan.cell_id, split, plan.replicate_seed, mode, attempts, stage=plan.stage,
                             model_id=model_id))
    if sealed_final:
        rid = "nvidia-campaign-v4-dev-sealed-probe"
        attempts, c_adm, timing = _simulate(rid, 5, 0.92, "NATURAL_EOS", rng, sigma, False)
        specs.append(RunSpec(rid, "RHO092", "FINAL", 83, "NATURAL_EOS", attempts, stage=open_dev,
                             model_id=model_id))
        sims[rid] = (c_adm, timing, 0.92, "FINAL")
    campaign, assets = build_campaign(Path(root), specs, campaign_id=CAMPAIGNS[model_id])
    for rid, (c_adm, timing, rho, split) in sims.items():
        _patch_bundle(campaign, rid, c_adm, timing, rho=rho, split=split)
    _write_qualification(campaign, model_id)
    return DevTree(campaign, assets, CONFIGS[model_id], model_id, wanted)
