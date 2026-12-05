# ruff: noqa: C408  (the G2 cases are written as in the plan brief)
"""WP5 Q1-state gates from DEV data (signed WP5 record 2026-11-11 §3; sample-size record 2026-12-04 §6A.4)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.preregistered import wp5_gates as w
from tests.analysis.campaign_fixture import RunSpec, build_campaign, rehash_bundle


def test_constants() -> None:
    assert w.WP5_RECORD == "docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md"
    assert (w.N_MIN, w.DELTA_BLK, w.DELTA_PRE, w.K_CONFIGURED) == (100, 0.05, 0.01, 16)
    assert (w.PASS, w.FAIL, w.INCONCLUSIVE, w.NOT_EVALUATED) == ("PASS", "FAIL", "INCONCLUSIVE", "NOT_EVALUATED")


def _e(t, kind, rid, running):
    return {"monotonic_ns": t, "event_kind": kind, "engine_request_id": rid, "running_ids": list(running)}


def test_k_semantics_by_hand_k2():
    ev = [_e(1, "QUEUED", "a", []), _e(1, "FIRST_SCHEDULED", "a", ["a"]),
          _e(2, "QUEUED", "b", ["a"]),                       # 1 running < 2, b waits -> blocked
          _e(3, "FIRST_SCHEDULED", "b", ["a", "b"]),
          _e(4, "QUEUED", "c", ["a", "b"]),                  # full -> not blocked
          _e(5, "COMPLETED", "a", ["b"]), _e(5, "FIRST_SCHEDULED", "c", ["b", "c"]),
          _e(6, "PREEMPTED", "b", ["c"]),                    # 1 running, b waits -> blocked
          _e(7, "READMITTED", "b", ["c", "b"])]
    assert w.k_semantics(ev, k=2) == {"decisions": 7, "blocked_decisions": 2, "max_running": 2}


def test_k_semantics_refuses_a_queued_event_without_an_id():
    with pytest.raises(ValueError, match="engine_request_id"):
        w.k_semantics([_e(1, "QUEUED", None, [])])


def test_g2_rules():
    ok = {"RHO040": [dict(max_running=16, decisions=100, blocked_decisions=3, attempts=100, preempted_attempts=0)]}
    g = w.g2_k_semantics(ok)
    assert (g["outcome"], g["k_origin"], g["K"], g["resign_required"]) == ("PASS", "CONFIGURED", 16, False)
    est = {"RHO040": [dict(max_running=14, decisions=100, blocked_decisions=6, attempts=100, preempted_attempts=0)]}
    g = w.g2_k_semantics(est)
    assert (g["k_origin"], g["K"], g["resign_required"]) == ("ESTIMATED", 14, True)
    pre = {**ok, "RHO092": [dict(max_running=16, decisions=100, blocked_decisions=0, attempts=100, preempted_attempts=2)]}
    assert w.g2_k_semantics(pre)["out_of_scope_cells"] == ["RHO092"]
    over = {"RHO040": [dict(max_running=17, decisions=10, blocked_decisions=0, attempts=10, preempted_attempts=0)]}
    assert w.g2_k_semantics(over)["outcome"] == "FAIL"


def test_g2_pools_blocked_decisions_and_bounds_are_inclusive():
    # (b) pooled over every run: 5/100 = 0.05 is at the bound (CONFIGURED); (c) 1/100 = 0.01 is in scope
    cells = {"RHO040": [dict(max_running=16, decisions=50, blocked_decisions=0, attempts=50, preempted_attempts=0)],
             "RHO092": [dict(max_running=16, decisions=50, blocked_decisions=5, attempts=100, preempted_attempts=1)]}
    g = w.g2_k_semantics(cells)
    assert (g["outcome"], g["k_origin"], g["out_of_scope_cells"]) == ("PASS", "CONFIGURED", [])
    assert w.g2_k_semantics({})["outcome"] == "NOT_EVALUATED"


def test_g3_support_contiguous():
    rows = [{"c_adm": c, "generation_mode": "NATURAL_EOS"} for c in (1, 2, 3, 5) for _ in range(100)]
    rows += [{"c_adm": 4, "generation_mode": "NATURAL_EOS"}] * 99
    assert w.g3_support(rows)["max_supported_c_adm"] == 3


def test_g3_support_counts_natural_eos_only_and_zero_without_level_one():
    rows = [{"c_adm": 1, "generation_mode": "FIXED_LENGTH"}] * 100 + [{"c_adm": 2, "generation_mode": "NATURAL_EOS"}] * 100
    out = w.g3_support(rows)
    assert out["max_supported_c_adm"] == 0 and out["counts"][1] == 0 and out["counts"][2] == 100


# --- dev_wp5_inputs on a synthetic campaign ---------------------------------------------------

def _open_attempts(prefix: str) -> list[tuple]:
    return [(f"{prefix}-{i}", "F1", 512, 1024, 100, "stop", 500.0) for i in range(3)]


def _add_trace(campaign: Path, run_id: str, events: list[dict], preemptions: list[int]) -> None:
    run_dir = campaign / "raw" / run_id
    data = ("\n".join(json.dumps(e) for e in events) + "\n").encode()
    (run_dir / "evidence").mkdir()
    (run_dir / "evidence" / "admission-trace.jsonl").write_bytes(data)
    bundle = json.loads((run_dir / "bundle.json").read_text())
    bundle["outcome"]["adapter_kind"] = "open_loop"
    bundle["outcome"]["raw_evidence"]["sidecars"] = {"admission-trace.jsonl": {"sha256": hashlib.sha256(data).hexdigest()}}
    for row, count in zip(bundle["outcome"]["request_rows"], preemptions, strict=True):
        row["preemption_count"] = count
    (run_dir / "bundle.json").write_text(json.dumps(bundle))
    rehash_bundle(campaign, run_id)


TRACE = [_e(1, "QUEUED", "x", []), _e(1, "FIRST_SCHEDULED", "x", ["x"]),
         _e(2, "QUEUED", "y", ["x"]),                    # blocked (1 < 16 running, y waits)
         _e(3, "FIRST_SCHEDULED", "y", ["x", "y"]),
         _e(4, "COMPLETED", "x", ["y"]), _e(5, "COMPLETED", "y", [])]


def _dev_tree(tmp_path: Path, *, traced_selection: bool = True) -> tuple[Path, Path]:
    cl = [(f"k-{i}", "F1", 64, 1024, 100 + i, "stop", 100.0) for i in range(100)]
    runs = [
        RunSpec("cl-k01-s11", "K01", "TRAIN", 11, "NATURAL_EOS", cl, stage="CL-MIX1"),
        RunSpec("od-040-s11", "RHO040", "TRAIN", 11, "NATURAL_EOS", _open_attempts("a"), stage="OPEN-DEV"),
        RunSpec("od-092-s47", "RHO092", "SELECTION", 47, "NATURAL_EOS", _open_attempts("b"), stage="OPEN-DEV"),
        RunSpec("od-040-3b", "RHO040", "TRAIN", 11, "NATURAL_EOS", _open_attempts("c"), stage="OPEN-DEV",
                model_id="external3b"),
        RunSpec("od-040-s83", "RHO040", "FINAL", 83, "NATURAL_EOS", _open_attempts("f"), stage="OPEN-DEV"),
    ]
    campaign, assets = build_campaign(tmp_path, runs)
    _add_trace(campaign, "od-040-s11", TRACE, [0, 0, 0])
    if traced_selection:
        _add_trace(campaign, "od-092-s47", TRACE, [0, 1, 0])
    return campaign, assets


def test_dev_inputs_from_a_campaign(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path)
    out = w.dev_wp5_inputs(campaign, assets)
    g2 = out["g2"]
    assert g2["rejected_runs"] == []
    assert sorted(g2["runs"]) == ["od-040-s11", "od-092-s47"]  # main7b OPEN-DEV, TRAIN and SELECTION
    assert g2["runs"]["od-040-s11"] == {"cell_id": "RHO040", "split": "TRAIN", "max_running": 2, "decisions": 5,
                                        "blocked_decisions": 1, "attempts": 3, "preempted_attempts": 0}
    assert g2["outcome"] == "PASS"
    assert g2["k_origin"] == "ESTIMATED" and g2["K"] == 2  # 2 of 10 decisions blocked > 0.05
    assert g2["out_of_scope_cells"] == ["RHO092"]  # 1 of 3 attempts preempted > 0.01
    assert out["g3_support"]["max_supported_c_adm"] == 1


def test_a_run_without_a_trace_is_rejected_and_g2_is_not_evaluated(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path, traced_selection=False)
    g2 = w.dev_wp5_inputs(campaign, assets)["g2"]
    assert [r["run_id"] for r in g2["rejected_runs"]] == ["od-092-s47"]
    assert g2["outcome"] == "NOT_EVALUATED"
