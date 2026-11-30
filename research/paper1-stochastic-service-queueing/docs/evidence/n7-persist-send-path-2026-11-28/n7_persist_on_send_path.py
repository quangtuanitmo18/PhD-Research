"""N7 (reviewer ruling 2026-11-28): does persist() delay open-loop sends?

The T9-2j bundle holds only the closed-loop capacity runs, so this runs the production
`collect` path (lead-gate pacing, fake engine; the fixture of
tests/test_nvidia_v4_send_pacing.py::test_open_loop_runs_are_paced_by_the_gate_and_sent_on_time)
with BudgetWatchdog._persist_unmeasured slowed by a fixed delay held INSIDE the watchdog lock,
as a slow campaign disk does (the write and rename take the time while the lock is held).

Delays: 0 (this Mac's disk), 55 ms (median measured on the T9 network volume, N1),
110 ms and 250 ms (stress). Per run it reports hand-over-to-gate, gate slack, dispatch lag
and the share of sends whose hand-over-to-gate interval overlaps a persist() call.
Diagnostic only; nothing in src is changed (the delay is a monkeypatch in this process).

Run from the Paper 1 root:
  PYTHONPATH=src:.:tests .venv/bin/python docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

from paper1 import nvidia_runtime as runtime_mod
from tests.test_nvidia_v4_send_pacing import _collect_three_runs

ATTEMPTS = 110


def q(xs: list[float], f: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(f * (len(xs) - 1) + 0.999999))]  # higher quantile


def build_row(outcome: dict, timings: dict, delay_s: float, rc: int, run_id: str) -> dict[str, object]:
    """One output row from a run's bundle outcome and run-timings.json (schema v1 or v2).

    v1: `persist.calls` are persist() calls (about 2 per request), key `persist_calls_per_request`.
    v2: `persist.calls` are record WRITES (coalesced, off the send path), key `record_writes_per_request`;
    `persist_calls_per_request` is not given, as the count is no longer per request.
    `record_age_max_ms` is the v2 staleness of the budget record (None for v1)."""
    origin = outcome["measurement_origin_ns"]
    obs = outcome["observations"]
    lags = [(o["client_send_ns"] - origin) / 1e6 - 1000.0 * o["scheduled_offset_s"] for o in obs]
    offs = sorted(o["scheduled_offset_s"] for o in obs)
    gate = timings["gate"]["requests"]
    persist = timings["persist"]
    calls = [(s, s + d) for s, d in persist["calls"]]
    durs = [d / 1e6 for _s, d in persist["calls"]]
    h2g = [r["handover_to_gate_ns"] / 1e6 for r in gate if r["handover_to_gate_ns"] is not None]
    overl = 0
    for r in gate:
        h, a = r["handover_ns"], r["gate_arrival_ns"]
        if h is not None and any(s < a and e > h for s, e in calls):
            overl += 1
    pacing = outcome["send_pacing"]
    v2 = timings.get("schema_version") == "paper1-nvidia-run-timings-v2"
    per_request = round(len(durs) / len(obs), 2)
    row: dict[str, object] = {
        "delay_ms": round(delay_s * 1000), "collect_rc": rc, "run_id": run_id,
        "requests": len(obs), "mean_rate_req_s": round((len(offs) - 1) / (offs[-1] - offs[0]), 2),
        "run_timings_schema": timings.get("schema_version"),
        "record_age_max_ms": persist.get("record_age_max_ms") if v2 else None,
    }
    row["record_writes_per_request" if v2 else "persist_calls_per_request"] = per_request
    row.update({
        "persist_ms_median": round(q(durs, 0.5), 2), "persist_ms_p99": round(q(durs, 0.99), 2),
        "handover_to_gate_ms": {"median": round(q(h2g, .5), 2), "p99": round(q(h2g, .99), 2),
                                "max": round(max(h2g), 2)},
        "late_at_gate": pacing["late_at_gate"], "min_gate_slack_ms": round(1000 * pacing["min_gate_slack_s"], 2),
        "dispatch_lag_ms": {"median": round(q(lags, .5), 3), "p99": round(q(lags, .99), 3),
                            "max": round(max(lags), 3)},
        "share_handover_to_gate_overlapping_persist": round(overl / len(gate), 3),
    })
    return row


def run(delay_s: float, root: str | None = None) -> list[dict[str, object]]:
    real = runtime_mod.BudgetWatchdog._persist_unmeasured

    def slow(self):  # the delay is taken under the watchdog lock, as a slow disk write is
        with self._lock:
            time.sleep(delay_s)
            return real(self)

    runtime_mod.BudgetWatchdog._persist_unmeasured = slow
    try:
        with tempfile.TemporaryDirectory(prefix="n7-", dir=root) as tmp:
            campaign_dir, chosen, _engine, collect = _collect_three_runs(Path(tmp).resolve(), attempts=ATTEMPTS)
            rc = collect()
            rows = []
            for run_id in chosen:
                rdir = campaign_dir / "raw" / run_id
                outcome = json.loads((rdir / "bundle.json").read_text("utf-8"))["outcome"]
                timings = json.loads((rdir / "run-timings.json").read_text("utf-8"))
                rows.append(build_row(outcome, timings, delay_s, rc, run_id))
            return rows
    finally:
        runtime_mod.BudgetWatchdog._persist_unmeasured = real


def main() -> int:
    """Usage: [--root DIR] [delay_s ...]. --root puts the campaigns on DIR (L1 d: the campaign disk);
    with no delay given, the defaults below; 0 measures that disk as it is."""
    args = sys.argv[1:]
    root = None
    if args[:1] == ["--root"]:
        root, args = args[1], args[2:]
        Path(root).mkdir(parents=True, exist_ok=True)
        root = str(Path(root).resolve())
    delays = [float(a) for a in args] or [0.0, 0.055, 0.110, 0.250]
    out = []
    for d in delays:
        rows = run(d, root)
        for r in rows:
            print(json.dumps(r), flush=True)
        out.extend(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
