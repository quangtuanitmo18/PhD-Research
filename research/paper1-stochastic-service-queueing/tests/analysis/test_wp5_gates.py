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


def _e(t, kind, rid, running, dec=None, waiting=()):
    """A trace event; ``dec`` is the collector's decision_id (set on FIRST_SCHEDULED/READMITTED only,
    ``src/paper1/vllm_admission.py`` record_schedule_decision; QUEUED, PREEMPTED, COMPLETED carry None).
    ``waiting`` is the event's ``waiting_ids``: on a decision event, the scheduler's post-step waiting queue."""
    return {"monotonic_ns": t, "event_kind": kind, "engine_request_id": rid, "running_ids": list(running),
            "waiting_ids": list(waiting), "decision_id": dec}


def test_k_semantics_by_hand_k2():
    # WP5 §3: scheduler decisions only. Fix round 1, ruling C-1 (controller, approved 2026-12-05): a
    # decision is a non-null decision_id; enqueue (QUEUED) and PREEMPTED/COMPLETED events are not decisions.
    # The brief's version counted every timestamp group (7 decisions, 2 blocked), which is the wrong reading.
    ev = [_e(1, "QUEUED", "a", []), _e(1, "QUEUED", "b", []),
          _e(2, "FIRST_SCHEDULED", "a", ["a"], "dec-1", ["b"]),   # 1 running < 2, b waits -> blocked
          _e(3, "FIRST_SCHEDULED", "b", ["a", "b"], "dec-2"),
          _e(4, "QUEUED", "c", ["a", "b"]),                       # not a decision
          _e(5, "COMPLETED", "a", ["b"]), _e(5, "FIRST_SCHEDULED", "c", ["b", "c"], "dec-3"),
          _e(6, "PREEMPTED", "b", ["c"]),                         # not a decision
          _e(7, "READMITTED", "b", ["c", "b"], "dec-4")]
    assert w.k_semantics(ev, k=2) == {"decisions": 4, "blocked_decisions": 1, "max_running": 2}


def test_k_semantics_light_load_has_no_blocked_decision():
    # WP5 §3: scheduler decisions only. Arrivals that find a free slot are scheduled at the next step;
    # nothing waits for a slot, so 0 blocked (the timestamp-group reading gave 10 of 30, 33 %).
    ev = []
    for i in range(10):
        t = 1000 * i
        ev += [_e(t, "QUEUED", f"r{i}", []), _e(t + 5, "FIRST_SCHEDULED", f"r{i}", [f"r{i}"], f"dec-{i}"),
               _e(t + 50, "COMPLETED", f"r{i}", [])]
    assert w.k_semantics(ev) == {"decisions": 10, "blocked_decisions": 0, "max_running": 1}


def test_k_semantics_a_decision_split_by_an_enqueue_is_one_decision():
    # the collector appends the events of one decision in a loop; another thread's QUEUED may fall between.
    # Fix round 2 (re-review N-1, WP5 §3 "leave a request waiting"): the waiting set is the decision's own
    # waiting_ids. c was enqueued after the scheduler's snapshot, so it does not wait at dec-1: 0 blocked
    # (round 1 replayed QUEUED events and counted 1, the over-count of failure mode 2).
    ev = [_e(1, "QUEUED", "a", []), _e(1, "QUEUED", "b", []),
          _e(2, "FIRST_SCHEDULED", "a", ["a", "b"], "dec-1"), _e(2, "QUEUED", "c", ["a"]),
          _e(2, "FIRST_SCHEDULED", "b", ["a", "b"], "dec-1"),
          _e(3, "FIRST_SCHEDULED", "c", ["a", "b", "c"], "dec-2")]
    assert w.k_semantics(ev, k=4) == {"decisions": 2, "blocked_decisions": 0, "max_running": 3}


def test_k_semantics_counts_a_request_waiting_since_before_the_trace():
    # N-1 failure mode 1: w was waiting when the trace started (no QUEUED in the trace) and is still waiting
    ev = [_e(5, "FIRST_SCHEDULED", "a", ["a"], "dec-1", ["w"]), _e(9, "FIRST_SCHEDULED", "w", ["a", "w"], "dec-2")]
    assert w.k_semantics(ev, k=4) == {"decisions": 2, "blocked_decisions": 1, "max_running": 2}


def test_k_semantics_a_lost_leave_event_does_not_drift():
    # N-1 failure mode 3: z leaves the queue without an event in the trace; later decisions do not see it
    ev = [_e(1, "QUEUED", "z", [])]
    for i in range(5):
        ev += [_e(10 + 10 * i, "QUEUED", f"r{i}", []),
               _e(11 + 10 * i, "FIRST_SCHEDULED", f"r{i}", [f"r{i}"], f"dec-{i}"),
               _e(15 + 10 * i, "COMPLETED", f"r{i}", [])]
    assert w.k_semantics(ev) == {"decisions": 5, "blocked_decisions": 0, "max_running": 1}


def test_k_semantics_refuses_a_decision_without_waiting_ids():
    event = _e(1, "FIRST_SCHEDULED", "a", ["a"], "dec-1")
    del event["waiting_ids"]
    with pytest.raises(ValueError, match="waiting_ids"):
        w.k_semantics([event])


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


def test_g3_support_excludes_rows_without_a_generation_mode():
    # review m-3: a missing mode is excluded, not taken as NATURAL_EOS
    assert w.g3_support([{"c_adm": 1}] * 100)["max_supported_c_adm"] == 0


def test_g3_support_is_capped_at_k_and_labelled_provisional():
    rows = [{"c_adm": c, "generation_mode": "NATURAL_EOS"} for c in range(1, 18) for _ in range(100)]
    assert w.g3_support(rows)["max_supported_c_adm"] == 16      # review m-2: F3 "must be <= K"
    out = w.g3_support(rows, k=12)
    assert out["max_supported_c_adm"] == 12 and out["k_cap"] == 12
    # review I-3: WP5 F3 is computed on the winning kernel's rows; at the pre-FINAL gate it is an upper bound
    assert out["support_basis"] == "ALL_MIX1_TRAIN_ROWS_PROVISIONAL" and out["provisional"] is True
    assert "re-sign" in out["note"]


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


# x and y queue together; the first decision schedules x only, y waits with 1 < 16 running -> blocked
# (WP5 §3: scheduler decisions only; fix round 1, ruling C-1)
TRACE = [_e(1, "QUEUED", "x", []), _e(1, "QUEUED", "y", []),
         _e(2, "FIRST_SCHEDULED", "x", ["x"], "dec-1", ["y"]),
         _e(3, "FIRST_SCHEDULED", "y", ["x", "y"], "dec-2"),
         _e(4, "COMPLETED", "x", ["y"]), _e(5, "COMPLETED", "y", [])]
G2_SEEDS = {11: "TRAIN", 29: "TRAIN", 47: "SELECTION", 61: "SELECTION", 79: "SELECTION"}


def _od(cell: str, seed: int) -> str:
    return f"od-{cell}-s{seed}"


def _dev_tree(tmp_path: Path, *, untraced: frozenset[str] = frozenset(),
              skip: frozenset[str] = frozenset()) -> tuple[Path, Path]:
    """Every expected OPEN-DEV run of WP5 §3 G2 (RHO040/075/092 x seeds 11/29/47/61/79) of main7b."""
    cl = [(f"k-{i}", "F1", 64, 1024, 100 + i, "stop", 100.0) for i in range(100)]
    runs = [RunSpec("cl-k01-s11", "K01", "TRAIN", 11, "NATURAL_EOS", cl, stage="CL-MIX1")]
    for cell in ("RHO040", "RHO075", "RHO092"):
        for seed, split in G2_SEEDS.items():
            if _od(cell, seed) not in skip:
                runs.append(RunSpec(_od(cell, seed), cell, split, seed, "NATURAL_EOS",
                                    _open_attempts(_od(cell, seed)), stage="OPEN-DEV"))
    runs += [
        RunSpec("od-040-3b", "RHO040", "TRAIN", 11, "NATURAL_EOS", _open_attempts("c"), stage="OPEN-DEV",
                model_id="external3b"),
        RunSpec("od-040-s83", "RHO040", "FINAL", 83, "NATURAL_EOS", _open_attempts("f"), stage="OPEN-DEV"),
    ]
    campaign, assets = build_campaign(tmp_path, runs)
    for run in runs:
        if run.stage == "OPEN-DEV" and run.model_id == "main7b" and run.split != "FINAL" and run.run_id not in untraced:
            _add_trace(campaign, run.run_id, TRACE, [0, 1, 0] if run.cell_id == "RHO092" else [0, 0, 0])
    return campaign, assets


def test_dev_inputs_from_a_campaign(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path)
    out = w.dev_wp5_inputs(campaign, assets)
    g2 = out["g2"]
    assert g2["rejected_runs"] == [] and g2["missing_cells_or_seeds"] == []
    assert len(g2["runs"]) == 15  # main7b OPEN-DEV, TRAIN and SELECTION; no 3B, no FINAL
    assert g2["runs"]["od-RHO040-s11"] == {"cell_id": "RHO040", "split": "TRAIN", "seed": 11, "max_running": 2,
                                           "decisions": 2, "blocked_decisions": 1, "attempts": 3,
                                           "preempted_attempts": 0}
    assert g2["outcome"] == "PASS"
    assert g2["k_origin"] == "ESTIMATED" and g2["K"] == 2  # 15 of 30 decisions blocked > 0.05
    assert g2["out_of_scope_cells"] == ["RHO092"]  # 5 of 15 attempts preempted > 0.01
    assert out["g3_support"]["max_supported_c_adm"] == 1
    assert out["g3_support"]["k_cap"] == 2  # capped at the G2 K (review m-2)


def test_a_run_without_a_trace_is_rejected_and_g2_is_not_evaluated(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path, untraced=frozenset({"od-RHO092-s47"}))
    g2 = w.dev_wp5_inputs(campaign, assets)["g2"]
    assert [r["run_id"] for r in g2["rejected_runs"]] == ["od-RHO092-s47"]
    assert g2["outcome"] == "NOT_EVALUATED"


def test_a_run_whose_decisions_lack_waiting_ids_is_rejected(tmp_path: Path) -> None:
    # fix round 2 (N-1): without the scheduler's waiting_ids the run cannot be evaluated; G2 is not PASS
    campaign, assets = _dev_tree(tmp_path, untraced=frozenset({"od-RHO040-s29"}))
    old = [{k: v for k, v in e.items() if k != "waiting_ids"} for e in TRACE]
    _add_trace(campaign, "od-RHO040-s29", old, [0, 0, 0])
    g2 = w.dev_wp5_inputs(campaign, assets)["g2"]
    assert [r["run_id"] for r in g2["rejected_runs"]] == ["od-RHO040-s29"]
    assert "waiting_ids" in g2["rejected_runs"][0]["reason"]
    assert g2["outcome"] == "NOT_EVALUATED"


def test_a_missing_expected_cell_or_seed_is_not_evaluated(tmp_path: Path) -> None:
    # review m-4: WP5 §3 G2 names all DEV open-loop cells RHO040/075/092 and seeds 11/29/47/61/79
    campaign, assets = _dev_tree(tmp_path, skip=frozenset({"od-RHO075-s61"}))
    g2 = w.dev_wp5_inputs(campaign, assets)["g2"]
    assert g2["missing_cells_or_seeds"] == ["RHO075|61"]
    assert g2["outcome"] == "NOT_EVALUATED"


# --- Task 11: G1-G7 evaluation entry point and the §4 decision ---------------------------------

ALL_PASS = {g: "PASS" for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7")}


@pytest.mark.parametrize(("outcomes", "decision"), [
    ({**ALL_PASS, "G4": "NOT_EVALUATED", "G2": "FAIL"}, "INCOMPLETE"),
    ({**ALL_PASS, "G2": "FAIL", "G5": "FAIL"}, "UNSUPPORTED_SUPPORT_OR_TELEMETRY"),
    ({**ALL_PASS, "G5": "FAIL", "G6": "FAIL"}, "UNSUPPORTED_G5_FAIL_OPEN_MODEL_B_GATE_RECORD"),
    # review I-1, WP5 §4 :125 "with G1-G3 passing": a non-PASS G1-G3 never opens the Model B path
    ({**ALL_PASS, "G3": "INCONCLUSIVE", "G5": "FAIL"}, "NOT_FROZEN_GATE_INCONCLUSIVE"),
    ({**ALL_PASS, "G1": "INCONCLUSIVE", "G5": "INCONCLUSIVE"}, "NOT_FROZEN_GATE_INCONCLUSIVE"),
    ({**ALL_PASS, "G5": "INCONCLUSIVE"}, "NOT_FROZEN_G5_INCONCLUSIVE"),
    ({**ALL_PASS, "G6": "FAIL", "G7": "FAIL"}, "NOT_FROZEN_G6"),
    ({**ALL_PASS, "G7": "FAIL"}, "NOT_FROZEN_G4_OR_G7"),
    (ALL_PASS, "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"),
])
def test_decision_table(outcomes, decision):
    out = w.wp5_decision(outcomes)
    assert out["decision"] == decision
    assert out["decision"] != "FROZEN_WP5"


def test_decision_details():
    inc = w.wp5_decision({**ALL_PASS, "G4": "NOT_EVALUATED", "G7": "NOT_EVALUATED"})
    assert inc["missing_gates"] == ["G4", "G7"]
    assert w.wp5_decision({"G1": "PASS"})["missing_gates"] == ["G2", "G3", "G4", "G5", "G6", "G7"]
    action = w.wp5_decision({**ALL_PASS, "G5": "INCONCLUSIVE"})["action"]
    for part in ("6D.2 c", "6D.12 item 4", "same pod", "after FINAL and S6", "174.6 h", "H2"):
        assert part in action
    assert "re-sign" in w.wp5_decision(ALL_PASS)["action"]
    assert "repeated seeds or adjacent regimes" in w.wp5_decision({**ALL_PASS, "G5": "FAIL"})["action"]
    with pytest.raises(ValueError, match="outcome"):
        w.wp5_decision({**ALL_PASS, "G3": "MAYBE"})


def test_another_inconclusive_gate_is_never_eligible():
    out = w.wp5_decision({**ALL_PASS, "G6": "INCONCLUSIVE"})
    assert out["decision"] != "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"


def _report(path: Path, decision: str, abstraction: str = "Q1-state") -> str:
    path.write_text(json.dumps({"schema_version": "paper1-selection-adequacy-v1", "pipeline_abstraction": abstraction,
                                "adequacy_decision": decision}))
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(("decision", "outcome"), [
    ("ADEQUATE_IN_DECLARED_REGION", "PASS"), ("NOT_ADEQUATE", "FAIL"),
    ("INCONCLUSIVE", "INCONCLUSIVE"), ("DIAGNOSTIC_ONLY_NOT_PREDICTIVE", "NOT_EVALUATED"),
])
def test_g5_mapping_and_sha_check(tmp_path: Path, decision, outcome):
    path = tmp_path / "sel.json"
    sha = _report(path, decision)
    g5 = w.g5_from_selection_report(path, sha)
    assert g5["outcome"] == outcome and g5["report_sha256"] == sha
    assert "verify_selection_adequacy_report" in g5["note"]
    with pytest.raises(ValueError, match="SHA-256"):
        w.g5_from_selection_report(path, "0" * 64)
    serial = tmp_path / "serial.json"
    sha2 = _report(serial, decision, abstraction="Q1-serial")
    with pytest.raises(ValueError, match="Q1-state"):
        w.g5_from_selection_report(serial, sha2)


def test_g5_unknown_decision_is_refused(tmp_path: Path):
    path = tmp_path / "sel.json"
    with pytest.raises(ValueError, match="adequacy_decision"):
        w.g5_from_selection_report(path, _report(path, "GOOD"))


def _attest(path: Path, gate: str, outcome: str = "PASS") -> Path:
    path.write_text(json.dumps({"gate": gate, "outcome": outcome, "evidence": ["qualification/x.json"], "note": "n"}))
    return path


def test_attested_gate(tmp_path: Path):
    path = _attest(tmp_path / "g1.json", "G1")
    out = w.attested_gate("G1", path)
    assert out["outcome"] == "PASS" and out["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert out["evidence"] == ["qualification/x.json"]
    with pytest.raises(ValueError, match="gate"):
        w.attested_gate("G4", path)
    with pytest.raises(ValueError, match="outcome"):
        w.attested_gate("G6", _attest(tmp_path / "g6.json", "G6", "OK"))


@pytest.mark.parametrize(("support", "dry_run", "outcome"), [
    (3, "PASS", "PASS"), (0, "PASS", "FAIL"), (2, "FAIL", "FAIL"), (2, "INCONCLUSIVE", "INCONCLUSIVE"),
    (2, None, "NOT_EVALUATED"), (0, None, "FAIL"),
])
def test_g3_outcome(support, dry_run, outcome):
    assert w.g3_outcome({"max_supported_c_adm": support}, dry_run) == outcome


def test_cli_without_inputs_is_incomplete(tmp_path: Path, capsys) -> None:
    campaign, assets = _dev_tree(tmp_path)
    out = tmp_path / "wp5.json"
    argv = ["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out)]
    assert w.main(argv) == 1
    body = json.loads(out.read_text("utf-8"))
    assert body["decision"]["decision"] == "INCOMPLETE"
    assert body["outcomes"]["G2"] == "PASS" and body["outcomes"]["G1"] == "NOT_EVALUATED"
    assert body["outcomes"]["G3"] == "NOT_EVALUATED"
    assert w.main(argv) == 2
    assert "refusing to overwrite" in capsys.readouterr().err


def test_cli_with_every_input_is_eligible(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path)
    sel = tmp_path / "sel.json"
    sha = _report(sel, "ADEQUATE_IN_DECLARED_REGION")
    argv = ["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(tmp_path / "wp5.json"),
            "--selection-adequacy-report", str(sel), "--expected-selection-adequacy-sha256", sha]
    for flag, gate in (("--g1", "G1"), ("--g3-dry-run", "G3"), ("--g4", "G4"), ("--g6", "G6"), ("--g7", "G7")):
        argv += [flag, str(_attest(tmp_path / f"{gate}.json", gate))]
    assert w.main(argv) == 0
    body = json.loads((tmp_path / "wp5.json").read_text("utf-8"))
    assert body["decision"]["decision"] == "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"
    assert body["gates"]["G2"]["k_origin"] == "ESTIMATED"  # the re-sign carries K_est (WP5 §3 G2)


def test_cli_refuses_a_report_without_its_sha(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path)
    sel = tmp_path / "sel.json"
    _report(sel, "ADEQUATE_IN_DECLARED_REGION")
    out = tmp_path / "wp5.json"
    argv = ["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out),
            "--selection-adequacy-report", str(sel)]
    assert w.main(argv) == 2 and not out.exists()
    assert w.main([*argv, "--expected-selection-adequacy-sha256", "0" * 64]) == 2 and not out.exists()


def _corrupt_bundle(campaign: Path, run_id: str) -> None:
    path = campaign / "raw" / run_id / "bundle.json"
    path.write_text(path.read_text() + " ")  # ledger SHA-256 no longer matches


def test_cli_load_error_after_the_guards_exits_2(tmp_path: Path, capsys) -> None:
    # review I-2: a refused or unreadable input is exit 2 (refusal), never 1 (a decision)
    campaign, assets = _dev_tree(tmp_path)
    _corrupt_bundle(campaign, "od-RHO040-s11")
    out = tmp_path / "wp5.json"
    assert w.main(["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out)]) == 2
    assert not out.exists() and "refused" in capsys.readouterr().err


def test_cli_refuses_rehearsal_data_without_the_flag(tmp_path: Path) -> None:
    # review m-5: analysis_guard, as in the coverage CLI
    campaign, assets = _dev_tree(tmp_path)
    (campaign / "REHEARSAL_NOT_EVIDENCE").write_text("rehearsal\n")
    out = tmp_path / "wp5.json"
    assert w.main(["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out)]) == 2
    assert not out.exists()
