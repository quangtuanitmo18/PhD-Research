"""D4 Task 6: readers accept run-timings v1 and v2 (note section 7)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from analysis.preregistered import measurement_report_v4 as report_mod
from tests.v4_pilot_collect_fixtures import run_pilot_rehearsal

ROOT = Path(__file__).resolve().parents[1]
N7 = ROOT / "docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py"


def test_report_shows_record_age_v2_and_none_for_v1(tmp_path):
    rehearsal = run_pilot_rehearsal(tmp_path)
    report = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    usable = [rid for rid, body in report["runs"].items() if "budget_record" in body]
    assert usable
    for rid in usable:
        rec = report["runs"][rid]["budget_record"]
        assert rec["run_timings_schema"] == "paper1-nvidia-run-timings-v2"
        assert isinstance(rec["record_age_max_ms"], (int, float))
    target = usable[0]
    path = rehearsal.campaign_dir / "raw" / target / "run-timings.json"
    timings = json.loads(path.read_text("utf-8"))
    timings["schema_version"] = "paper1-nvidia-run-timings-v1"
    for key in ("by_kind", "record_age_max_ms", "writes_coalesced", "writer_errors",
                "writer_error_first", "writer_error_last", "writer_dead"):
        timings["persist"].pop(key, None)
    path.write_text(json.dumps(timings), "utf-8")
    again = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    assert again["runs"][target]["budget_record"]["record_age_max_ms"] is None
    assert again["runs"][target]["budget_record"]["run_timings_schema"] == "paper1-nvidia-run-timings-v1"
    assert [c["check"] for c in again["runs"][target]["checks"]] == list(report_mod.RUN_CHECKS)


def _n7():
    spec = importlib.util.spec_from_file_location("n7_tool", N7)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fixture(schema: str):
    outcome = {
        "measurement_origin_ns": 0,
        "observations": [{"client_send_ns": int(i * 1e8), "scheduled_offset_s": 0.1 * i} for i in range(4)],
        "send_pacing": {"late_at_gate": 0, "min_gate_slack_s": 0.2},
    }
    gate = [{"handover_ns": i * 10, "gate_arrival_ns": i * 10 + 5, "handover_to_gate_ns": 5} for i in range(4)]
    persist = {"calls": [[0, 1_000_000], [10, 2_000_000]]}
    if schema.endswith("v2"):
        persist.update({"record_age_max_ms": 1234.5})
    return outcome, {"schema_version": schema, "gate": {"requests": gate}, "persist": persist}


def test_n7_tool_reads_v1_and_v2():
    mod = _n7()
    row1 = mod.build_row(*_fixture("paper1-nvidia-run-timings-v1"), 0.0, 0, "r1")
    assert row1["persist_calls_per_request"] == 0.5
    assert "record_writes_per_request" not in row1
    assert row1["record_age_max_ms"] is None
    row2 = mod.build_row(*_fixture("paper1-nvidia-run-timings-v2"), 0.0, 0, "r2")
    assert row2["record_writes_per_request"] == 0.5
    assert "persist_calls_per_request" not in row2
    assert row2["record_age_max_ms"] == 1234.5


def test_n7_tool_patch_target_exists_and_is_off_the_lock():
    """The N7 tool slows BudgetWatchdog._write_record_file (note section 3.2 step 4); it must exist."""
    from paper1 import nvidia_runtime as runtime_mod

    mod = _n7()
    assert mod.PATCH_TARGET == "_write_record_file"
    assert callable(getattr(runtime_mod.BudgetWatchdog, mod.PATCH_TARGET))


def test_n7_tool_smoke_run_at_delay_zero(tmp_path, monkeypatch):
    """A tiny run(0.0) through the production collect path, so the tool cannot silently break again."""
    from paper1 import nvidia_runtime as runtime_mod

    mod = _n7()
    monkeypatch.setattr(mod, "ATTEMPTS", 4)
    real = runtime_mod.BudgetWatchdog._write_record_file
    rows = mod.run(0.0, str(tmp_path))
    assert runtime_mod.BudgetWatchdog._write_record_file is real  # restored
    assert len(rows) == 3
    for row in rows:
        assert row["run_timings_schema"] == "paper1-nvidia-run-timings-v2"
        assert row["collect_rc"] == 0
        assert row["requests"] == 4


def test_budget_record_ignores_a_symlinked_or_non_regular_run_timings(tmp_path):
    """Final review item 8: like _gaps, the report never follows a symlink or reads a non-regular file."""
    run_dir = tmp_path / "raw" / "r1"
    run_dir.mkdir(parents=True)
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps({"schema_version": "paper1-nvidia-run-timings-v2",
                                  "persist": {"record_age_max_ms": 99.0}}), "utf-8")
    none = {"run_timings_schema": None, "record_age_max_ms": None}
    (run_dir / "run-timings.json").symlink_to(target)
    assert report_mod._budget_record(tmp_path, "r1") == none
    (run_dir / "run-timings.json").unlink()
    (run_dir / "run-timings.json").mkdir()  # a directory, not a regular file
    assert report_mod._budget_record(tmp_path, "r1") == none
    (run_dir / "run-timings.json").rmdir()
    (run_dir / "run-timings.json").write_text(target.read_text("utf-8"), "utf-8")
    assert report_mod._budget_record(tmp_path, "r1") == {
        "run_timings_schema": "paper1-nvidia-run-timings-v2", "record_age_max_ms": 99.0}
