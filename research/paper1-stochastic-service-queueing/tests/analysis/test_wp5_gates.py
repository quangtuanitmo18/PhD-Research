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
# Expected decisions follow record 2 of 2026-12-07 §1 (signed; batch plan A4): technical & support
# validity (G1-G4, G6, G7 + an eligible kernel of select_service_family_v4) decides the freeze; G5 is
# a reported diagnostic that never blocks; UNSUPPORTED_G5_FAIL and NOT_FROZEN_G5_INCONCLUSIVE lapse as
# decisions (§1 table rows WP5 §4 :125, :126); the Model B record stays on G5 = FAIL (§1.2); the
# extra-seed collection and the 2 h wait lapse (§1.6). Order per reviewer ruling 2026-12-08 Q7: TSV
# gates -> freeze FROZEN_WP5 -> G5 on the frozen contract -> G5 status in the receipt.

TSV_PASS = {g: "PASS" for g in ("G1", "G2", "G3", "G4", "G6", "G7")}
ALL_PASS = {**TSV_PASS, "G5": "PASS"}


@pytest.mark.parametrize(("outcomes", "kernel", "decision"), [
    ({**TSV_PASS, "G4": "NOT_EVALUATED", "G2": "FAIL"}, True, "INCOMPLETE"),
    (TSV_PASS, None, "INCOMPLETE"),  # the eligible-kernel step was not evaluated
    ({**TSV_PASS, "G2": "FAIL", "G5": "FAIL"}, True, "UNSUPPORTED_SUPPORT_OR_TELEMETRY"),
    ({**TSV_PASS, "G2": "FAIL"}, False, "UNSUPPORTED_SUPPORT_OR_TELEMETRY"),
    (TSV_PASS, False, "UNSUPPORTED_NO_ELIGIBLE_KERNEL"),  # record 2 §1.1: step 3 = no M3
    # record 2 §1.1-§1.2: a G5 FAIL or INCONCLUSIVE no longer decides anything
    ({**TSV_PASS, "G5": "FAIL"}, True, "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"),
    ({**TSV_PASS, "G5": "INCONCLUSIVE"}, True, "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"),
    ({**TSV_PASS, "G5": "FAIL", "G6": "FAIL"}, True, "NOT_FROZEN_G6"),
    ({**TSV_PASS, "G3": "INCONCLUSIVE", "G5": "FAIL"}, True, "NOT_FROZEN_GATE_INCONCLUSIVE"),
    ({**TSV_PASS, "G1": "INCONCLUSIVE", "G5": "INCONCLUSIVE"}, True, "NOT_FROZEN_GATE_INCONCLUSIVE"),
    ({**TSV_PASS, "G6": "FAIL", "G7": "FAIL"}, True, "NOT_FROZEN_G6"),
    ({**TSV_PASS, "G7": "FAIL"}, True, "NOT_FROZEN_G4_OR_G7"),
    # Q7: G5 is computed only after the freeze, so the decision never waits for it
    (TSV_PASS, True, "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"),
    (ALL_PASS, True, "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"),
])
def test_decision_table(outcomes, kernel, decision):
    out = w.wp5_decision(outcomes, eligible_kernel=kernel)
    assert out["decision"] == decision
    assert out["decision"] != "FROZEN_WP5" and out["status_set"] is None
    assert "G5" not in out["missing_gates"] and "G5" not in out["not_passing_gates"]


def test_lapsed_g5_decisions_and_actions_are_gone():
    assert not hasattr(w, "UNSUPPORTED_G5_FAIL") and not hasattr(w, "NOT_FROZEN_G5_INCONCLUSIVE")
    assert w.TSV_GATES == ("G1", "G2", "G3", "G4", "G6", "G7")
    texts = " ".join(w._ACTIONS.values())
    for lapsed in ("6D.2 c", "6D.12 item 4", "same pod", "174.6 h", "waits at most 2 h", "additional OPEN-DEV"):
        assert lapsed not in texts  # record 2 §1.6


def test_g5_is_a_diagnostic_field():
    fail = w.wp5_decision({**TSV_PASS, "G5": "FAIL"}, eligible_kernel=True)
    g5 = fail["g5_diagnostic"]
    assert g5["outcome"] == "FAIL" and g5["role"] == "DIAGNOSTIC" and g5["blocks"] is False
    # record 2 §1.2: the Model B gate record of WP5 §4 :125 still opens on a G5 FAIL with G1-G3 passing
    assert g5["model_b_gate_record"] is True
    assert "repeated seeds or adjacent regimes" in g5["action"] and "Model B" in g5["action"]
    assert w.wp5_decision({**TSV_PASS, "G3": "INCONCLUSIVE", "G5": "FAIL"},
                          eligible_kernel=True)["g5_diagnostic"]["model_b_gate_record"] is False
    inc = w.wp5_decision({**TSV_PASS, "G5": "INCONCLUSIVE"}, eligible_kernel=True)["g5_diagnostic"]
    assert inc["model_b_gate_record"] is False and inc["action"] is None
    absent = w.wp5_decision(TSV_PASS, eligible_kernel=True)["g5_diagnostic"]
    assert absent["outcome"] == "NOT_EVALUATED" and "frozen" in absent["note"]
    assert fail["eligible_kernel"] is True


def test_decision_details():
    inc = w.wp5_decision({**TSV_PASS, "G4": "NOT_EVALUATED", "G7": "NOT_EVALUATED"}, eligible_kernel=True)
    assert inc["missing_gates"] == ["G4", "G7"]
    assert w.wp5_decision({"G1": "PASS"})["missing_gates"] == ["G2", "G3", "G4", "G6", "G7", "ELIGIBLE_KERNEL"]
    eligible = w.wp5_decision(TSV_PASS, eligible_kernel=True)["action"]
    assert "re-sign" in eligible and "G5" in eligible and "receipt" in eligible
    assert "Model B" not in w.wp5_decision(TSV_PASS, eligible_kernel=False)["action"]
    with pytest.raises(ValueError, match="outcome"):
        w.wp5_decision({**TSV_PASS, "G3": "MAYBE"}, eligible_kernel=True)
    with pytest.raises(ValueError, match="outcome"):
        w.wp5_decision({**TSV_PASS, "G5": "MAYBE"}, eligible_kernel=True)
    with pytest.raises(ValueError, match="eligible_kernel"):
        w.wp5_decision(TSV_PASS, eligible_kernel="yes")


def test_another_inconclusive_gate_is_never_eligible():
    out = w.wp5_decision({**TSV_PASS, "G6": "INCONCLUSIVE"}, eligible_kernel=True)
    assert out["decision"] == "NOT_FROZEN_GATE_INCONCLUSIVE" and out["inconclusive_gates"] == ["G6"]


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


def _dev_fit_file(path: Path, winning_family: str | None) -> str:
    sel = None if winning_family is None else {"winning_family": winning_family}
    path.write_text(json.dumps({"schema_version": "paper1-dev-fit-v4", "selection_report": sel}))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_cli_with_every_input_is_eligible(tmp_path: Path) -> None:
    # record 2 §1.1: TSV gates + an eligible kernel (read from the DevFit, bound by its SHA-256)
    campaign, assets = _dev_tree(tmp_path)
    fit = tmp_path / "dev-fit.json"
    argv = ["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(tmp_path / "wp5.json"),
            "--dev-fit", str(fit), "--expected-dev-fit-sha256", _dev_fit_file(fit, "lognormal")]
    for flag, gate in (("--g1", "G1"), ("--g3-dry-run", "G3"), ("--g4", "G4"), ("--g6", "G6"), ("--g7", "G7")):
        argv += [flag, str(_attest(tmp_path / f"{gate}.json", gate))]
    assert w.main(argv) == 0
    body = json.loads((tmp_path / "wp5.json").read_text("utf-8"))
    assert body["decision"]["decision"] == "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"
    assert body["gates"]["G2"]["k_origin"] == "ESTIMATED"  # the re-sign carries K_est (WP5 §3 G2)
    assert body["eligible_kernel"] == {"eligible": True, "winning_family": "lognormal",
                                       "dev_fit_path": str(fit), "dev_fit_sha256": body["eligible_kernel"]["dev_fit_sha256"]}
    assert body["outcomes"]["G5"] == "NOT_EVALUATED"  # Q7: G5 comes after the freeze
    assert body["decision"]["g5_diagnostic"]["outcome"] == "NOT_EVALUATED"


def test_cli_g5_fail_is_carried_not_deciding(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path)
    fit = tmp_path / "dev-fit.json"
    sel = tmp_path / "sel.json"
    argv = ["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(tmp_path / "wp5.json"),
            "--dev-fit", str(fit), "--expected-dev-fit-sha256", _dev_fit_file(fit, "gamma"),
            "--selection-adequacy-report", str(sel),
            "--expected-selection-adequacy-sha256", _report(sel, "NOT_ADEQUATE")]
    for flag, gate in (("--g1", "G1"), ("--g3-dry-run", "G3"), ("--g4", "G4"), ("--g6", "G6"), ("--g7", "G7")):
        argv += [flag, str(_attest(tmp_path / f"{gate}.json", gate))]
    assert w.main(argv) == 0
    body = json.loads((tmp_path / "wp5.json").read_text("utf-8"))
    assert body["decision"]["decision"] == "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"
    assert body["decision"]["g5_diagnostic"]["model_b_gate_record"] is True


def test_cli_no_eligible_kernel_and_bad_dev_fit(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path)
    fit = tmp_path / "dev-fit.json"
    sha = _dev_fit_file(fit, None)
    base = ["--campaign-dir", str(campaign), "--asset-root", str(assets)]
    attested = []
    for flag, gate in (("--g1", "G1"), ("--g3-dry-run", "G3"), ("--g4", "G4"), ("--g6", "G6"), ("--g7", "G7")):
        attested += [flag, str(_attest(tmp_path / f"{gate}.json", gate))]
    assert w.main([*base, "--out", str(tmp_path / "a.json"), "--dev-fit", str(fit),
                   "--expected-dev-fit-sha256", sha, *attested]) == 1
    assert json.loads((tmp_path / "a.json").read_text())["decision"]["decision"] == "UNSUPPORTED_NO_ELIGIBLE_KERNEL"
    out = tmp_path / "b.json"
    assert w.main([*base, "--out", str(out), "--dev-fit", str(fit), "--expected-dev-fit-sha256", "0" * 64]) == 2
    assert not out.exists()
    assert w.main([*base, "--out", str(out), "--dev-fit", str(fit)]) == 2 and not out.exists()
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"schema_version": "x", "selection_report": None}))
    assert w.main([*base, "--out", str(out), "--dev-fit", str(other), "--expected-dev-fit-sha256",
                   hashlib.sha256(other.read_bytes()).hexdigest()]) == 2 and not out.exists()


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


# --- G2 descriptive: time share of the blocked state from all events (reviewer 2026-12-05; not a gate) ---
# Decision note 2026-12-05 (commit 097c257): G2 (b) stays over admitting steps; a step that admits nobody
# writes no event. The descriptive statistic holds each event's post-event state until the next event.

def test_blocked_state_time_sees_a_blocked_interval_without_an_admitting_decision():
    ev = [_e(0, "QUEUED", "x", [], waiting=["x"]),                      # blocked [0, 10)
          _e(10, "FIRST_SCHEDULED", "x", ["x"], "dec-1"),
          _e(20, "QUEUED", "y", ["x"], waiting=["y"]),                  # blocked [20, 50): 1 < 2 runs
          _e(50, "FIRST_SCHEDULED", "y", ["x", "y"], "dec-2"),
          _e(60, "QUEUED", "z", ["x", "y"], waiting=["z"]),             # z waits, but 2 run = K: not blocked
          _e(70, "COMPLETED", "x", ["y"], waiting=["z"]),               # blocked [70, 110), no decision in it
          _e(110, "FIRST_SCHEDULED", "z", ["y", "z"], "dec-3"),
          _e(120, "COMPLETED", "y", ["z"]), _e(130, "COMPLETED", "z", [])]
    # G2 (b) sees none of it: every admitting decision leaves nobody waiting
    assert w.k_semantics(ev, k=2)["blocked_decisions"] == 0
    out = w.blocked_state_time(ev, k=2)
    assert (out["window_start_ns"], out["window_end_ns"], out["window_ns"]) == (0, 130, 130)
    assert out["blocked_ns"] == 80 and out["blocked_time_share"] == pytest.approx(80 / 130)
    assert out["episodes"] == 3 and out["episode_durations_ns"] == [10, 30, 40]
    assert out["episode_median_ns"] == 30 and out["episode_max_ns"] == 40
    assert out["episode_p99_ns"] == pytest.approx(39.8)  # linear interpolation: 30 + 0.98 * (40 - 30)
    assert out["first_episode_left_censored"] is True and out["last_episode_right_censored"] is False
    assert out["zero_length_blocked_states"] == 0 and out["events"] == 9 and out["k"] == 2
    assert out["gate"] is False


def test_blocked_state_time_is_zero_without_a_blocked_state():
    ev = []
    for i in range(5):
        t = 1000 * i
        # the enqueue snapshot holds r_i waiting for zero time (scheduled at the same timestamp)
        ev += [_e(t, "QUEUED", f"r{i}", [], waiting=[f"r{i}"]), _e(t, "FIRST_SCHEDULED", f"r{i}", [f"r{i}"], f"dec-{i}"),
               _e(t + 50, "COMPLETED", f"r{i}", [])]
    out = w.blocked_state_time(ev)
    assert out["blocked_ns"] == 0 and out["blocked_time_share"] == 0.0 and out["episodes"] == 0
    assert (out["episode_median_ns"], out["episode_p99_ns"], out["episode_max_ns"]) == (None, None, None)
    assert out["zero_length_blocked_states"] == 5
    assert out["first_episode_left_censored"] is False and out["last_episode_right_censored"] is False


def test_blocked_state_time_ties_neither_start_nor_split_an_episode():
    ev = [_e(0, "FIRST_SCHEDULED", "a", ["a"], "dec-1", ["b"]),        # blocked [0, 10)
          _e(10, "COMPLETED", "a", [], waiting=[]),                    # unblocked for zero time
          _e(10, "QUEUED", "c", [], waiting=["b", "c"]),               # blocked [10, 20)
          _e(20, "FIRST_SCHEDULED", "b", ["b"], "dec-2", ["c"]),       # still blocked [20, 30)
          _e(30, "FIRST_SCHEDULED", "c", ["b", "c"], "dec-3"),         # unblocked to the end
          _e(40, "COMPLETED", "b", ["c"]), _e(40, "COMPLETED", "c", [])]
    out = w.blocked_state_time(ev, k=2)
    assert out["episodes"] == 1 and out["episode_durations_ns"] == [30] and out["blocked_ns"] == 30
    assert out["blocked_time_share"] == pytest.approx(0.75)


def test_blocked_state_time_open_at_the_window_end_and_an_empty_window():
    ev = [_e(5, "FIRST_SCHEDULED", "a", ["a"], "dec-1"), _e(8, "QUEUED", "b", ["a"], waiting=["b"]),
          _e(12, "QUEUED", "c", ["a"], waiting=["b", "c"])]
    out = w.blocked_state_time(ev, k=2)
    assert out["episode_durations_ns"] == [4] and out["last_episode_right_censored"] is True
    assert out["first_episode_left_censored"] is False
    same = w.blocked_state_time([_e(7, "QUEUED", "a", [], waiting=["a"]), _e(7, "QUEUED", "b", [], waiting=["a", "b"])])
    assert same["window_ns"] == 0 and same["blocked_time_share"] is None and same["zero_length_blocked_states"] == 2
    assert w.blocked_state_time([])["blocked_time_share"] is None


# reviewer ruling 2026-12-05: descriptive statistic never rejects a run
def _seq(events):
    return [{**e, "event_seq": i} for i, e in enumerate(events)]


@pytest.mark.parametrize("key", ["running_ids", "waiting_ids"])
def test_blocked_state_time_skips_an_event_without_its_state(key):
    # reviewer ruling 2026-12-05: descriptive statistic never rejects a run; the event's interval is skipped, counted
    event = _e(3, "COMPLETED", "a", [])
    del event[key]
    out = w.blocked_state_time([_e(1, "QUEUED", "a", [], waiting=["a"]), event, _e(5, "COMPLETED", "a", [])], k=2)
    assert out["events_without_state"] == 1 and out["blocked_ns"] == 2 and out["window_ns"] == 4
    assert out["blocked_time_share"] == pytest.approx(0.5)


def test_blocked_state_time_skips_an_event_without_an_int_clock():
    out = w.blocked_state_time([_e(0, "QUEUED", "a", [], waiting=["a"]), _e(None, "QUEUED", "b", [], waiting=["a"]),
                                _e(10, "COMPLETED", "a", [])], k=2)
    assert out["events_without_clock"] == 1 and out["events"] == 2 and out["blocked_ns"] == 10


def test_blocked_state_time_backward_clock_is_clipped_not_rejected():
    # reviewer ruling 2026-12-05: descriptive statistic never rejects a run
    out = w.blocked_state_time([_e(5, "QUEUED", "a", [], waiting=["a"]), _e(4, "QUEUED", "b", [], waiting=["a", "b"]),
                                _e(14, "COMPLETED", "a", [])], k=2)
    assert out["negative_intervals_clipped"] == 1 and out["ordering"] == "FILE_ORDER"
    assert out["blocked_ns"] == 10 and out["window_ns"] == 10 and out["blocked_time_share"] == 1.0


def test_blocked_state_time_orders_by_event_seq_and_clips_a_preempted_step_back():
    # PREEMPTED uses vLLM's float clock, so its monotonic_ns can step backwards; event_seq is the true order
    ev = _seq([_e(0, "QUEUED", "a", [], waiting=["a"]),            # blocked [0, 10)
               _e(10, "FIRST_SCHEDULED", "a", ["a"], "d1"),        # unblocked [10, 20)
               _e(20, "PREEMPTED", "a", [], waiting=["a"]),        # blocked, then clock steps back
               _e(15, "QUEUED", "b", [], waiting=["a", "b"]),      # [20, 15) clipped to 0
               _e(40, "COMPLETED", "a", [])])                      # blocked [15, 40): 25
    out = w.blocked_state_time(ev, k=2)  # no exception
    assert out["ordering"] == "EVENT_SEQ" and out["negative_intervals_clipped"] == 1
    assert out["blocked_ns"] == 10 + 0 + 25
    assert out["window_ns"] == 10 + 10 + 0 + 25 and out["blocked_time_share"] == pytest.approx(35 / 45)
    # event_seq decides the order, not the file order
    shuffled = [ev[1], ev[0], ev[2], ev[3], ev[4]]
    assert w.blocked_state_time(shuffled, k=2) == out


def test_pool_blocked_state_time():
    a = w.blocked_state_time([_e(0, "QUEUED", "x", [], waiting=["x"]), _e(10, "FIRST_SCHEDULED", "x", ["x"], "d"),
                              _e(40, "COMPLETED", "x", [])], k=2)
    b = w.blocked_state_time([_e(0, "QUEUED", "y", [], waiting=["y"]), _e(30, "FIRST_SCHEDULED", "y", ["y"], "d"),
                              _e(60, "COMPLETED", "y", [])], k=2)
    pooled = w.pool_blocked_state_time([a, b])
    assert (pooled["runs"], pooled["window_ns"], pooled["blocked_ns"]) == (2, 100, 40)
    assert pooled["blocked_time_share"] == pytest.approx(0.4)
    assert (pooled["episodes"], pooled["episode_median_ns"], pooled["episode_max_ns"]) == (2, 20, 30)
    assert pooled["episode_p99_ns"] == pytest.approx(29.8) and pooled["left_censored_episodes"] == 2
    assert w.pool_blocked_state_time([])["blocked_time_share"] is None


def test_dev_inputs_carry_the_basis_label_and_the_descriptive_block(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path)
    g2 = w.dev_wp5_inputs(campaign, assets)["g2"]
    assert g2["decision_basis"] == "ADMITTING_STEPS_ONLY"
    desc = g2["blocked_state_time_descriptive"]
    assert desc["gate"] is False and "changes no verdict" in desc["note"]
    assert desc["k"] == 16 and desc["rejected_runs"] == [] and len(desc["runs"]) == 15
    # TRACE: window [1, 5], y waits with 1 < 16 running during [2, 3)
    run = desc["runs"]["od-RHO040-s11"]
    assert (run["window_ns"], run["blocked_ns"], run["episodes"]) == (4, 1, 1)
    assert "episode_durations_ns" not in run
    cell = desc["by_cell"]["RHO075"]
    assert (cell["runs"], cell["window_ns"], cell["blocked_ns"], cell["episodes"]) == (5, 20, 5, 5)
    assert desc["all_cells"]["blocked_time_share"] == pytest.approx(0.25)
    assert g2["outcome"] == "PASS"  # unchanged by the descriptive block
    assert w.g2_k_semantics({})["decision_basis"] == "ADMITTING_STEPS_ONLY"


def test_a_run_with_an_event_missing_its_state_is_not_rejected_by_the_descriptive_statistic(tmp_path: Path) -> None:
    # reviewer ruling 2026-12-05: descriptive statistic never rejects a run; G2 (b) is unchanged
    campaign, assets = _dev_tree(tmp_path, untraced=frozenset({"od-RHO040-s29"}))
    trace = [dict(e) for e in TRACE]
    del trace[4]["waiting_ids"]  # a COMPLETED event: not a decision, so k_semantics accepts the run
    _add_trace(campaign, "od-RHO040-s29", trace, [0, 0, 0])
    g2 = w.dev_wp5_inputs(campaign, assets)["g2"]
    assert g2["rejected_runs"] == [] and g2["outcome"] == "PASS"
    desc = g2["blocked_state_time_descriptive"]
    assert desc["rejected_runs"] == []
    assert desc["runs"]["od-RHO040-s29"]["events_without_state"] == 1 and desc["by_cell"]["RHO040"]["runs"] == 5


# --- G3 support on the winning kernel's fit rows (WP5 F3; DR-2 R4.4 point 1; record 1 §12 item 6) ---

def _staged(stage: str, c: int, n: int, mode: str = "NATURAL_EOS") -> list[dict]:
    return [{"c_adm": c, "generation_mode": mode, "stage": stage}] * n


def test_g3_support_counts_on_the_winning_kernels_fit_rows():
    rows = _staged("CL-MIX1", 1, 100) + _staged("OPEN-DEV", 1, 40) + _staged("OPEN-DEV", 2, 100)
    rows += _staged("CL-MIX1-3B", 1, 100) + _staged("OPEN-DEV-3B", 1, 100) + _staged("E1", 1, 500)
    # a *_rho kernel is fitted on OPEN-DEV TRAIN only: 40 rows at c = 1 < 100 -> no support
    rho = w.g3_support(rows, winning_family="lognormal_rho", model_id="main7b")
    assert rho["max_supported_c_adm"] == 0 and rho["counts"][1] == 40 and rho["counts"][2] == 100
    assert rho["fit_stages"] == ["OPEN-DEV"] and rho["provisional"] is False
    assert rho["support_basis"] == "WINNING_KERNEL_FIT_ROWS" and rho["winning_family"] == "lognormal_rho"
    # a non-rho kernel is fitted on CL-MIX1 + OPEN-DEV TRAIN: 140 at c = 1, 100 at c = 2
    flat = w.g3_support(rows, winning_family="gamma_q", model_id="main7b")
    assert flat["max_supported_c_adm"] == 2 and flat["fit_stages"] == ["CL-MIX1", "OPEN-DEV"]
    # 3B: the 3B stage names
    b3 = w.g3_support(rows, winning_family="weibull", model_id="external3b")
    assert b3["counts"][1] == 200 and b3["fit_stages"] == ["CL-MIX1-3B", "OPEN-DEV-3B"]
    assert w.g3_support(rows, winning_family="weibull_rho", model_id="external3b")["counts"][1] == 100


def test_g3_support_without_a_winner_is_unchanged_and_refuses_bad_inputs():
    rows = _staged("CL-MIX1", 1, 100)
    legacy = w.g3_support(rows)
    assert legacy["support_basis"] == "ALL_MIX1_TRAIN_ROWS_PROVISIONAL" and "fit_stages" not in legacy
    with pytest.raises(ValueError, match="model_id"):
        w.g3_support(rows, winning_family="gamma")
    with pytest.raises(ValueError, match="model_id"):
        w.g3_support(rows, winning_family="gamma", model_id="other")
    with pytest.raises(ValueError, match="stage"):
        w.g3_support([{"c_adm": 1, "generation_mode": "NATURAL_EOS"}], winning_family="gamma", model_id="main7b")


def test_dev_inputs_with_a_winner_count_both_models(tmp_path: Path) -> None:
    campaign, assets = _dev_tree(tmp_path)
    plain = w.dev_wp5_inputs(campaign, assets)
    assert set(plain) == {"g2", "g3_support", "ledger_sha256", "asset_manifest_sha256"}  # unchanged
    out = w.dev_wp5_inputs(campaign, assets, winning_family="lognormal_rho")
    assert out["g2"] == plain["g2"]
    # the fixture's OPEN-DEV rows have L bin 512 (no MIX1 bin, excluded by coverage_rows): a *_rho
    # kernel's fit rows give no support, while the CL-MIX1 K01 TRAIN rows (L bin 64) count for the
    # non-rho kernel
    assert out["g3_support"]["counts"][1] == 0 and out["g3_support"]["fit_stages"] == ["OPEN-DEV"]
    assert out["g3_support"]["max_supported_c_adm"] == 0
    assert out["g3_support_external3b"]["model_id"] == "external3b"
    assert out["g3_support_external3b"]["fit_stages"] == ["OPEN-DEV-3B"]
    non_rho = w.dev_wp5_inputs(campaign, assets, winning_family="gamma")
    assert non_rho["g3_support"]["counts"][1] == 100
    assert non_rho["g3_support"]["counts"] == plain["g3_support"]["counts"]  # same rows here
