"""Send-to-QUEUED gap and T_client per run (signed uniform-cap amendment C2, 2026-11-25).

T, W and S keep the engine QUEUED origin; the gap between the client send stamp and the engine
QUEUED event is only reported, never a check outcome."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.preregistered import measurement_report_v4 as report_mod
from analysis.preregistered.raw_bundle_fields_v4 import read_run
from tests.conftest import gate_mode

RUN = "demo-run"
T5 = {i: 100.0 + i for i in range(5)}  # attempt index -> T_ms
T1 = dict.fromkeys(range(5), 100.0)
RENTAL1 = Path.home() / "paper1-results" / "nvidia-campaign-v4-pilot-rental1"
LONG_075 = "nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11"


def _write_run(root: Path, gaps_ms: list[float | None], *, with_trace: bool = True,
               suffixless: frozenset[int] = frozenset()) -> str:
    """5 requests; send at 1 s + i s; gap None = the request has no QUEUED event in the trace;
    the request ids at ``suffixless`` indexes have no numeric suffix."""
    run_dir = root / "raw" / RUN
    (run_dir / "evidence").mkdir(parents=True)
    obs, rows, events = [], [], []
    for i, gap in enumerate(gaps_ms):
        rid = f"{RUN}-measurement-x{i}" if i in suffixless else f"{RUN}-measurement-{i:05d}"
        send = 1_000_000_000 * (i + 1)
        obs.append({"request_id": rid, "request_index": i, "completed": True, "client_send_ns": send,
                    "completion_ns": send + 2_000_000_000})
        rows.append({"request_id": rid, "engine_request_id": f"eng-{i}", "T_ms": 100.0 + i})
        if gap is not None:
            events.append({"event_kind": "QUEUED", "engine_request_id": f"eng-{i}",
                           "native_queued_ns": send + round(gap * 1e6)})
    sidecars = {}
    if with_trace:
        data = ("\n".join(json.dumps(e) for e in events) + "\n").encode()
        (run_dir / "evidence" / "admission-trace.jsonl").write_bytes(data)
        sidecars["admission-trace.jsonl"] = {"sha256": hashlib.sha256(data).hexdigest()}
    bundle = {"outcome": {"adapter_kind": "open_loop", "observations": obs, "request_rows": rows,
                          "raw_evidence": {"sidecars": sidecars}}}
    blob = json.dumps(bundle).encode()
    (run_dir / "bundle.json").write_bytes(blob)
    return hashlib.sha256(blob).hexdigest()


def test_gap_join_and_stats(tmp_path: Path) -> None:
    sha = _write_run(tmp_path, [5.0, 10.0, 20.0, 150.0, 30.0])
    raw = read_run(tmp_path, RUN, expected_bundle_sha256=sha)
    assert raw.send_to_queued_ms == pytest.approx((5.0, 10.0, 20.0, 150.0, 30.0))
    assert raw.send_to_queued_unjoined == 0
    section = report_mod._send_to_queued(raw, T5)
    assert section["joined"] == 5 and section["unjoined"] == 0
    assert section["median_ms"] == 20.0 and section["p99_ms"] == 150.0  # 'higher' quantile
    assert section["share_above_100ms"] == pytest.approx(0.2)
    assert section["share_of_mean_t"] == pytest.approx(43.0 / 102.0)  # mean gap / mean T
    assert raw.t_client_ms(T5)[3] == 253.0 and len(raw.t_client_ms(T5)) == 5


def test_gap_missing_trace_counts_unjoined(tmp_path: Path) -> None:
    sha = _write_run(tmp_path, [5.0, None, 20.0, None, 30.0])
    raw = read_run(tmp_path, RUN, expected_bundle_sha256=sha)
    assert raw.send_to_queued_ms == pytest.approx((5.0, 20.0, 30.0))
    assert raw.send_to_queued_unjoined == 2
    section = report_mod._send_to_queued(raw, T1)
    assert (section["joined"], section["unjoined"]) == (3, 2)
    other = tmp_path / "b"
    sha2 = _write_run(other, [5.0] * 5, with_trace=False)
    raw2 = read_run(other, RUN, expected_bundle_sha256=sha2)
    assert raw2.send_to_queued_ms == () and raw2.send_to_queued_unjoined == 5
    empty = report_mod._send_to_queued(raw2, T1)
    assert empty["joined"] == 0 and empty["unjoined"] == 5 and empty["median_ms"] is None


def test_request_id_without_numeric_suffix_is_unjoined(tmp_path: Path) -> None:
    """Final review item 4: a request id without a numeric suffix has no attempt index; it is
    counted unjoined, never placed at its list position (which could attach the wrong T)."""
    sha = _write_run(tmp_path, [5.0, 10.0, 20.0, 150.0, 30.0], suffixless=frozenset({1, 3}))
    raw = read_run(tmp_path, RUN, expected_bundle_sha256=sha)
    assert raw.send_to_queued_by_attempt == ((0, pytest.approx(5.0)), (2, pytest.approx(20.0)),
                                             (4, pytest.approx(30.0)))
    assert raw.send_to_queued_unjoined == 2
    section = report_mod._send_to_queued(raw, T5)
    assert (section["joined"], section["unjoined"]) == (3, 2)


def test_rental1_gap_matches_items_1_4() -> None:
    if not (RENTAL1 / "analysis-extract-001").is_dir():
        if gate_mode():
            pytest.fail(f"rental-1 export missing under --gate: {RENTAL1}")
        pytest.skip(f"rental-1 export not present: {RENTAL1}")
    report = report_mod.build_report(RENTAL1 / "analysis-extract-001", RENTAL1 / "analysis-extract-001" / "workload")
    section = report["runs"][LONG_075]["send_to_queued"]
    # pilot-items-1-4.md section 3.2, run main7b-OPEN-DEV-LONG-RHO075-seed11
    assert section["joined"] == 5500 and section["unjoined"] == 0
    assert section["median_ms"] == pytest.approx(18.85, abs=0.01)
    assert section["p99_ms"] == pytest.approx(268.86, abs=0.01)


def _write_preemption_run(root: Path, counts: list[object]) -> str:
    """A run whose request rows carry ``counts`` as preemption_count (``...`` = field absent)."""
    run_dir = root / "raw" / RUN
    run_dir.mkdir(parents=True)
    rows = []
    for i, count in enumerate(counts):
        row = {"request_id": f"{RUN}-measurement-{i:05d}"}
        if count is not ...:
            row["preemption_count"] = count
        rows.append(row)
    blob = json.dumps({"outcome": {"adapter_kind": "open_loop", "observations": [], "request_rows": rows,
                                   "raw_evidence": {}}}).encode()
    (run_dir / "bundle.json").write_bytes(blob)
    return hashlib.sha256(blob).hexdigest()


def test_preempted_rows_counts_rows_with_a_preemption(tmp_path: Path) -> None:
    # WP5 record §3 G2 (c): attempts with preemption_count > 0 (not the sum of the counts)
    sha = _write_preemption_run(tmp_path / "a", [0, 2, 0, 1, 0])
    raw = read_run(tmp_path / "a", RUN, expected_bundle_sha256=sha)
    assert raw.preempted_rows == 2 and raw.preemption_count == 3
    sha = _write_preemption_run(tmp_path / "b", [0, 2, ...])
    assert read_run(tmp_path / "b", RUN, expected_bundle_sha256=sha).preempted_rows is None
