"""Plan D Task 1: v4 DEV rows with engine admission times and the DEV row sets.

Engine times and decision ids come from the run's admission trace (H3 amendment 2026-12-07 §2.3,
§8 point 2: not the client clock); row sets follow DR-2 R4.4, reviewer ruling 2026-12-07 C.2 A1,
record 2 of 2026-12-07 §2.2 (six kernels) and the signed note of 2026-12-08 line 1 (a replacement run
enters only labelled with the run it replaces). Synthetic trees and rows only.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path

import pytest

from analysis.adapter import model_rows as mr
from analysis.adapter.common import run_plans
from analysis.main import pipeline_v4 as pv4
from analysis.main.length_model import FinalSplitLeakageError
from tests.analysis.campaign_fixture import RunSpec, build_campaign, rehash_bundle

REPO = Path(__file__).resolve().parents[2]
V4_DEV_CFG = REPO / "configs" / "nvidia-campaign-v4-dev.toml"
P7 = "nvidia-campaign-v4-dev-main7b"
T0_NS = 5_000_000_000_000  # engine monotonic clock origin (arbitrary)


def _attempts(seed: int, n: int) -> list[tuple]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        n_out = min(32, 1 + int(rng.expovariate(1 / 12)))
        s_ms = 1000.0 * math.exp(-4.6 + 0.85 * math.log1p(n_out) + rng.gauss(0, 0.12))
        out.append((f"p{seed}-{i}", "F1", 64, 32, n_out, "stop", s_ms))
    return out


def _add_trace(campaign: Path, run_id: str, *, readmit: bool = False, warmup: bool = False,
               client_offset_ms: float = 0.0) -> list[dict]:
    """Give every request row an engine id and write the run's admission-trace sidecar.

    Admission times are 3 ms apart; the service time S of each row is the engine time from
    FIRST_SCHEDULED to COMPLETED (as R4.4 computes it). ``client_offset_ms`` moves W_ms (the client
    side) without moving the engine times.
    """
    path = campaign / "raw" / run_id / "bundle.json"
    bundle = json.loads(path.read_text())
    events: list[dict] = []
    for i, row in enumerate(bundle["outcome"]["request_rows"]):
        engine = f"eng-{run_id[-12:]}-{i:05d}"
        row["engine_request_id"] = engine
        row["W_ms"] = client_offset_ms
        sch = T0_NS + i * 3_000_000
        # S in whole ns so that (fin - sch) / 1e6 reproduces S_ms exactly
        s_ns = round(row["S_ms"] * 1e6)
        row["S_ms"] = s_ns / 1e6
        dec = f"dec-{i // 2:06d}"  # two requests per scheduler decision (a joint admission)
        events.append({"event_kind": "FIRST_SCHEDULED", "engine_request_id": engine, "decision_id": dec,
                       "monotonic_ns": sch + 10, "native_scheduled_ns": sch})
        if readmit:
            events.append({"event_kind": "READMITTED", "engine_request_id": engine, "decision_id": "dec-r",
                           "monotonic_ns": sch + 20, "native_scheduled_ns": sch + 999})
        events.append({"event_kind": "COMPLETED", "engine_request_id": engine, "decision_id": None,
                       "monotonic_ns": sch + s_ns + 5, "native_output_envelope_ns": sch + s_ns})
    if warmup:
        events.insert(0, {"event_kind": "FIRST_SCHEDULED", "engine_request_id": "eng-warmup-0",
                          "decision_id": "dec-w", "monotonic_ns": T0_NS - 5, "native_scheduled_ns": T0_NS - 6})
    data = "".join(json.dumps(e, sort_keys=True) + "\n" for e in events).encode()
    (path.parent / "evidence").mkdir(exist_ok=True)
    (path.parent / "evidence" / "admission-trace.jsonl").write_bytes(data)
    bundle["outcome"]["raw_evidence"]["sidecars"] = {
        "admission-trace.jsonl": {"sha256": hashlib.sha256(data).hexdigest()}}
    path.write_text(json.dumps(bundle))
    rehash_bundle(campaign, run_id)
    return events


def _tree(tmp_path, **trace_kw):
    runs = [
        RunSpec(f"{P7}-CL-MIX1-K01-NATURAL_EOS-seed11", "K01", "TRAIN", 11, "NATURAL_EOS", _attempts(1, 6),
                stage="CL-MIX1"),
        RunSpec(f"{P7}-OPEN-DEV-RHO040-NATURAL_EOS-seed11", "RHO040", "TRAIN", 11, "NATURAL_EOS",
                _attempts(2, 6), stage="OPEN-DEV"),
        RunSpec(f"{P7}-OPEN-DEV-RHO092-NATURAL_EOS-seed47", "RHO092", "SELECTION", 47, "NATURAL_EOS",
                _attempts(3, 6), stage="OPEN-DEV"),
    ]
    campaign, assets = build_campaign(tmp_path, runs)
    events = {r.run_id: _add_trace(campaign, r.run_id, **trace_kw) for r in runs if r.stage == "OPEN-DEV"}
    return campaign, assets, events


def test_model_rows_v4_engine_times_not_client_times(tmp_path):
    campaign, assets, _events = _tree(tmp_path, client_offset_ms=777.0, readmit=True, warmup=True)
    plans = run_plans(V4_DEV_CFG)
    rows, rep = mr.model_rows_v4(campaign, assets, splits=["TRAIN", "SELECTION"], plans=plans)
    base, _ = mr.model_rows(campaign, assets, splits=["TRAIN", "SELECTION"], plans=plans)
    # the rows of model_rows, unchanged, plus the v4 keys only
    extra = {"attempt_index", "native_scheduled_ns", "native_output_envelope_ns", "decision_id"}
    assert [{k: v for k, v in r.items() if k not in extra} for r in rows] == base
    assert not any("admit_s" in r or "finish_s" in r for r in rows)
    sel = f"{P7}-OPEN-DEV-RHO092-NATURAL_EOS-seed47"
    for r in rows:
        if r["stage"] == "CL-MIX1":  # no trace sidecar: no engine times, never invented
            assert r["native_scheduled_ns"] is None and r["decision_id"] is None
            continue
        i = r["attempt_index"]
        assert r["native_scheduled_ns"] == T0_NS + i * 3_000_000  # engine, not arrival + W (777 ms)
        assert r["decision_id"] == f"dec-{i // 2:06d}"
        assert (r["native_output_envelope_ns"] - r["native_scheduled_ns"]) / 1e9 == pytest.approx(r["service_s"])
    # READMITTED never sets an admission; the warm-up admission is not one of the run's requests
    adm = rep["admissions_by_run"][sel]
    assert [a["native_scheduled_ns"] for a in adm] == [T0_NS + i * 3_000_000 for i in range(6)]
    assert "eng-warmup-0" not in {a["engine_request_id"] for a in adm}
    assert rep["admission_trace"][sel]["events_not_of_this_run_measurement"] == 1
    assert rep["admission_trace"][f"{P7}-CL-MIX1-K01-NATURAL_EOS-seed11"]["trace_problem"] == "no admission-trace sidecar"


def test_model_rows_v4_refuses_a_join_that_breaks_s(tmp_path):
    campaign, assets, _ = _tree(tmp_path)
    run_id = f"{P7}-OPEN-DEV-RHO040-NATURAL_EOS-seed11"
    path = campaign / "raw" / run_id / "bundle.json"
    bundle = json.loads(path.read_text())
    rows = bundle["outcome"]["request_rows"]
    rows[0]["engine_request_id"], rows[1]["engine_request_id"] = rows[1]["engine_request_id"], rows[0]["engine_request_id"]
    path.write_text(json.dumps(bundle))
    rehash_bundle(campaign, run_id)
    with pytest.raises(ValueError, match="trace join defect"):
        mr.model_rows_v4(campaign, assets, splits=["TRAIN"], plans=run_plans(V4_DEV_CFG))


def test_model_rows_v4_refuses_final(tmp_path):
    campaign, assets, _ = _tree(tmp_path)
    with pytest.raises(ValueError, match="TRAIN or SELECTION only"):
        mr.model_rows_v4(campaign, assets, splits=["FINAL"], plans=run_plans(V4_DEV_CFG))


# ---------------------------------------------------------------- dev_row_sets (synthetic rows)

def _row(stage, cell, split, seed, *, model="main7b", mode="NATURAL_EOS", rho=None, i=0):
    run = f"{model}-{stage}-{cell}-seed{seed}"
    return {"run_id": run, "request_id": f"{run}-measurement-{i:05d}", "stage": stage, "cell_id": cell,
            "split": split, "seed": seed, "model_id": model, "generation_mode": mode, "rho_target": rho}


def synthetic_rows(model="main7b", *, selection=True):
    closed, open_dev = ("CL-MIX1", "OPEN-DEV") if model == "main7b" else ("CL-MIX1-3B", "OPEN-DEV-3B")
    rows = [_row("E1", "P02", "TRAIN", 11, model=model, mode="FIXED_LENGTH")]
    for seed in (11, 29):
        rows += [_row(closed, "K01", "TRAIN", seed, model=model), _row(closed, "K08", "TRAIN", seed, model=model)]
        rows += [_row(open_dev, f"RHO{int(r * 100):03d}", "TRAIN", seed, model=model, rho=r) for r in (0.20, 0.40, 0.92)]
    if selection:
        rows += [_row(closed, "K02", "SELECTION", 47, model=model)]
        for seed in (47, 61, 79):
            for r in (0.40, 0.75, 0.92):
                rows += [_row(open_dev, f"RHO{int(r * 100):03d}", "SELECTION", seed, model=model, rho=r, i=k)
                         for k in range(2)]
    return rows


def test_families_v4_is_the_six_kernel_set_of_record_2():
    # record 2 of 2026-12-07 §2.2: {lognormal, gamma, Weibull} x {base, _rho}; no *_q kernel
    assert set(pv4.FAMILIES_V4) == {"lognormal", "lognormal_rho", "gamma", "gamma_rho", "weibull", "weibull_rho"}
    assert len(pv4.FAMILIES_V4) == 6


def test_dev_row_sets_partition():
    dr = pv4.dev_row_sets(synthetic_rows(), model_id="main7b")
    assert {r["stage"] for r in dr.train_rho} == {"OPEN-DEV"}
    assert {r["seed"] for r in dr.selection_family} == {47, 61, 79}
    assert len({r["run_id"] for r in dr.selection_family}) == 9
    assert not any(r["stage"] == "E1" for r in dr.train_kernel)
    assert dr.train_length == dr.train_kernel
    assert {(r["stage"], r["cell_id"]) for r in dr.s0_rows} == {("E1", "P02"), ("CL-MIX1", "K01")}
    assert {r["stage"] for r in dr.selection_other} == {"CL-MIX1"}


def test_dev_row_sets_refuses_final_and_wrong_selection_count():
    with pytest.raises(FinalSplitLeakageError):
        pv4.dev_row_sets([*synthetic_rows(), {**_row("OPEN-DEV", "RHO092", "FINAL", 11), "rho_target": 0.92}],
                         model_id="main7b")
    missing = [r for r in synthetic_rows() if not (r["split"] == "SELECTION" and r["seed"] == 79
                                                   and r["rho_target"] == 0.75)]
    with pytest.raises(ValueError, match="9 OPEN-DEV SELECTION runs"):
        pv4.dev_row_sets(missing, model_id="main7b")


def test_dev_row_sets_refuses_an_unlabelled_replacement_run():
    """Signed note of 2026-12-08 line 1 (reviewer ruling 2026-12-08 Q3): a replacement run takes the lost run's
    place, so it enters only with the run it replaces (replacement_of); unlabelled it is refused. The labelled
    case is in test_v4_replacement_runs.py (batch plan I3)."""
    rows = [r for r in synthetic_rows() if not (r["split"] == "SELECTION" and r["seed"] == 79
                                                and r["rho_target"] == 0.75)]
    rows.append(_row("OPEN-DEV", "RHO075", "SELECTION", 127, rho=0.75))
    with pytest.raises(ValueError, match="REPLACEMENT_RUN_UNLABELLED"):
        pv4.dev_row_sets(rows, model_id="main7b")


def test_dev_row_sets_3b_stage_names():
    dr = pv4.dev_row_sets(synthetic_rows("external3b", selection=False), model_id="external3b",
                          require_selection=False)
    assert {r["stage"] for r in dr.train_kernel} == {"CL-MIX1-3B", "OPEN-DEV-3B"}
    assert {r["stage"] for r in dr.train_rho} == {"OPEN-DEV-3B"}
    assert dr.selection_family == ()


def test_dev_row_sets_refuses_empty_subset():
    rows = [r for r in synthetic_rows() if r["stage"] != "OPEN-DEV" or r["split"] != "TRAIN"]
    with pytest.raises(ValueError, match="train_rho"):
        pv4.dev_row_sets(rows, model_id="main7b")
