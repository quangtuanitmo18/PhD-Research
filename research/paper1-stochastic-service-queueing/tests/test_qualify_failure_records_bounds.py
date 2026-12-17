"""A failed qualify records the overhead gate's numbers (decision of 2026-11-21, Category A).

C/B upper < 1.05 is a signed scientific gate. When it fails on the pod, the operator must see by how
much (1.06 or 1.40), so ``qualification-failure.json`` carries every computed interval (C/B and B/A
per model and regime, latency and makespan, ends and point ratio) and the measured rows. This is
diagnostic only: the verdict and the reasons come from ``run_qualification`` unchanged.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import paper1.nvidia_qualification as qual
from paper1 import nvidia_commands as cmds
from paper1.nvidia_qualification import (
    make_overhead_fixture,
    overhead_bounds_diagnostics,
    run_qualification,
)


def _strict_json(text: str):
    def refuse(token: str):
        raise ValueError(f"non-JSON constant {token}")

    return json.loads(text, parse_constant=refuse)


def test_the_diagnostic_bounds_are_the_numbers_the_gate_compared(monkeypatch) -> None:
    seen: list[tuple[float, float]] = []
    original = qual._paired_log_ratio_bounds

    def spy(num, den):
        bounds = original(num, den)
        seen.append(bounds)
        return bounds

    monkeypatch.setattr(qual, "_paired_log_ratio_bounds", spy)
    fixture = make_overhead_fixture(cb_ratio=1.10, ba_ratio=1.00)
    report = run_qualification(fixture.config, fixture.backend, fixture.evidence_sink)
    assert report.status == "FAILED"
    assert any(r.startswith("CB_OVERHEAD_EXCEEDED_") for r in report.reasons)
    gate_calls = list(seen)  # 4 per model x regime: cb_lat, cb_mk, ba_lat, ba_mk (evaluation order)
    monkeypatch.setattr(qual, "_paired_log_ratio_bounds", original)

    diag = overhead_bounds_diagnostics(report.measurements)
    assert len(diag) == 4 and all(e["complete"] for e in diag)
    by_group = {(e["model_id"], e["regime_id"]): e for e in diag}
    order = [(m, r) for m in ("main7b", "external3b") for r, *_ in qual.OVERHEAD_REGIMES]
    for k, group in enumerate(order):
        entry = by_group[group]
        for j, name in enumerate(("cb_latency", "cb_makespan", "ba_latency", "ba_makespan")):
            lower, upper = gate_calls[4 * k + j]
            assert math.isclose(entry[name]["lower"], lower, rel_tol=0, abs_tol=1e-12), (group, name)
            assert math.isclose(entry[name]["upper"], upper, rel_tol=0, abs_tol=1e-12), (group, name)
            assert entry[name]["lower"] <= entry[name]["point"] <= entry[name]["upper"]
        assert entry["cb_latency"]["upper"] >= 1.05  # the failing number is visible, not just the reason


def test_a_cb_overhead_failure_record_carries_the_numbers(tmp_path: Path, capsys) -> None:
    fixture = make_overhead_fixture(cb_ratio=1.10, ba_ratio=1.00)
    report = run_qualification(fixture.config, fixture.backend, fixture.evidence_sink)
    campaign = tmp_path / "campaign"
    cmds._write_qualification_failure(campaign, report.reasons, status=str(report.status), report=report)

    body = _strict_json((campaign / "qualification" / "qualification-failure.json").read_text())
    assert body["reasons"] == list(report.reasons) and body["status"] == "FAILED"
    assert body["overhead_thresholds"] == {"cb_upper_below": 1.05, "ba_lower_at_least": 0.95, "ba_upper_at_most": 1.05}
    assert body["overhead_bounds"] == overhead_bounds_diagnostics(report.measurements)
    assert len(body["measurements"]) == 144  # 2 models x 2 regimes x 12 blocks x 3
    assert {row["condition"] for row in body["measurements"]} == {"A", "B", "C"}
    err = capsys.readouterr().err
    assert err.startswith("qualify failed: CB_OVERHEAD_EXCEEDED_")
    assert "qualify overhead bounds" in err and "main7b/burst32: C/B upper latency" in err


def test_records_without_an_evaluated_report_are_unchanged(tmp_path: Path) -> None:
    campaign = tmp_path / "campaign"
    cmds._write_qualification_failure(campaign, ("TRACE_MISSING",), detail="x")
    body = json.loads((campaign / "qualification" / "qualification-failure.json").read_text())
    assert set(body) == {"schema_version", "status", "reported_status", "main_allowed", "reasons", "detail",
                         "superseded_reports"}


def test_incomplete_and_nonfinite_groups_stay_valid_json(tmp_path: Path) -> None:
    fixture = make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00)
    rows = list(fixture.backend())
    rows = [r for r in rows if not (r.model_id == "external3b" and r.block_index == 11)]  # incomplete group (last block)
    first = rows[0]
    rows[0] = type(first)(**{**{f: getattr(first, f) for f in first.__slots__}, "mean_client_latency_ms": float("nan")})
    report = run_qualification(fixture.config, lambda: rows, [])
    assert report.status == "FAILED"
    campaign = tmp_path / "campaign"
    cmds._write_qualification_failure(campaign, report.reasons, status=str(report.status), report=report)
    body = _strict_json((campaign / "qualification" / "qualification-failure.json").read_text())
    incomplete = [e for e in body["overhead_bounds"] if not e["complete"]]
    assert {e["model_id"] for e in incomplete} == {"external3b"} and all("cb_latency" not in e for e in incomplete)
    assert body["measurements"][0]["mean_client_latency_ms"] is None


def test_qualify_cli_failure_carries_the_numbers(tmp_path: Path, capsys) -> None:
    from tests.test_nvidia_patch_evidence_gaps import _qualify
    from tests.test_nvidia_v4_freeze_estimate_e2e import DEV, _Seeded

    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(DEV)
    fixture = make_overhead_fixture(cb_ratio=1.40, ba_ratio=1.00)
    assert _qualify(seeded, DEV, toml, {"qualify_backend": fixture.backend}) == 2
    body = _strict_json((campaign_dir / "qualification" / "qualification-failure.json").read_text())
    assert any(r.startswith("CB_OVERHEAD_EXCEEDED_") for r in body["reasons"])
    worst = max(e["cb_latency"]["upper"] for e in body["overhead_bounds"] if e["complete"])
    assert worst > 1.05
    assert len(body["measurements"]) == 144  # 2 models x 2 regimes x 12 blocks x 3
    assert "qualify overhead bounds" in capsys.readouterr().err
