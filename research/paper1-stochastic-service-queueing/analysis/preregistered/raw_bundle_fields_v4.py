"""Raw run-bundle fields that the row reader does not expose (spec v4 item S8).

``campaign_rows.load_rows`` gives the rows for M1, M5, M8 and M9. Three checks need fields of
the raw bundle itself:

- **M2** needs the preemption count of every request (``request_rows[*].preemption_count``);
- **M4** needs, per request, the send time and the planned send time, both from the run's
  measurement origin: ``observations[*].client_send_ns`` and ``scheduled_offset_s``, and the
  origin on the clock that stamps ``client_send_ns``;
- **M7** needs the number of observations whose output length came from the output-cap
  fallback of ``paper1.nvidia_runtime.build_request_rows_from_observations`` (DR-3 R3.10).

The reader also returns the run's admission-trace segment (for M6, the reconstruction gate of
the service-rate estimator) and the run's duration (for M3).

**Measurement origin.** Since decision D1 (2026-11-16) the runtime reads
``time.perf_counter_ns()`` (the clock that stamps ``client_send_ns``) once at the origin of an
open-loop run of campaign v4 and writes it as ``outcome["measurement_origin_ns"]``; the field is
mandatory for those runs. This reader returns it, or ``None`` when a bundle lacks it; with
``None`` the generator lag cannot be computed by its definition and no substitute (for example
a lag relative to the first request) is computed here.

Only runs that ``load_rows`` selected are opened, always under ``raw/``: the reader inherits
the split gate of ``load_rows`` and never opens ``sealed-final/``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from analysis.preregistered.campaign_rows import LEDGER, RAW_DIR, CampaignRows

ORIGIN_FIELD: Final = "measurement_origin_ns"
TRACE_SIDECAR: Final = "admission-trace.jsonl"
OPEN_LOOP_PREFIX: Final = "open_loop"


@dataclass(frozen=True)
class RunRawFields:
    run_id: str
    adapter_kind: str | None
    rho_nominal: float | None  # from the bundle's warm-up plan (the run plan's load)
    requests: int  # observations in the bundle (attempts that were sent)
    completed: int
    request_rows: int
    # sum of request_rows[*].preemption_count; None when a row has no such field
    preemption_count: int | None
    rows_without_preemption_count: int
    cap_fallback_count: int
    finish_length_count: int  # completed observations that ended at the output cap
    measurement_origin_ns: int | None
    # per sent request, in request order: (request id, planned offset s, client send ns)
    sends: tuple[tuple[str, float | None, int | None], ...]
    run_seconds: float | None  # first send to last completion, client clock
    trace_events: tuple[dict[str, Any], ...] | None  # None when the sidecar is absent
    trace_problem: str | None
    initial_running_ids: tuple[str, ...]
    # signed uniform-cap amendment C2 (2026-11-25): client send stamp to engine QUEUED, per request
    # that joins (request_id -> engine_request_id -> trace QUEUED.native_queued_ns), by attempt index
    send_to_queued_by_attempt: tuple[tuple[int, float], ...] = ()
    send_to_queued_unjoined: int = 0
    # WP5 record §3 G2 (c): rows with preemption_count > 0; None when a row has no such field
    preempted_rows: int | None = None
    # H3 amendment 2026-12-07 §2.3 (Plan D Task 1): attempt index -> engine_request_id of the bundle's
    # request rows, the join key between a measurement request and its admission-trace events
    engine_request_id_by_attempt: tuple[tuple[int, str], ...] = ()

    @property
    def send_to_queued_ms(self) -> tuple[float, ...]:
        return tuple(gap for _attempt, gap in self.send_to_queued_by_attempt)

    def t_client_ms(self, t_ms_by_attempt: Mapping[int, float | None]) -> dict[int, float]:
        """T_client = T + send-to-QUEUED gap, per attempt index with both (amendment C2)."""
        return {
            attempt: float(t_ms_by_attempt[attempt]) + gap
            for attempt, gap in self.send_to_queued_by_attempt
            if t_ms_by_attempt.get(attempt) is not None
        }

    @property
    def is_open_loop(self) -> bool:
        return str(self.adapter_kind or "").startswith(OPEN_LOOP_PREFIX)

    def send_offsets_s(self) -> tuple[list[float], list[float]] | None:
        """(planned offsets, send offsets) from the origin, or None when they cannot be formed."""
        if self.measurement_origin_ns is None or not self.sends:
            return None
        planned: list[float] = []
        sent: list[float] = []
        for _request_id, offset_s, send_ns in self.sends:
            if offset_s is None or send_ns is None:
                return None
            planned.append(float(offset_s))
            sent.append((int(send_ns) - int(self.measurement_origin_ns)) / 1e9)
        return planned, sent


def is_cap_fallback(observation: Mapping[str, Any]) -> bool:
    """True when the runtime would take the output cap as this observation's output length.

    Same condition as ``build_request_rows_from_observations``: no integer count in
    ``output_tokens_actual`` / ``output_tokens`` / ``usage.completion_tokens``, neither of the
    first two keys present, and the observation counted as completed.
    """
    usage = observation.get("usage") if isinstance(observation.get("usage"), Mapping) else {}
    raw = observation.get(
        "output_tokens_actual", observation.get("output_tokens", usage.get("completion_tokens"))
    )
    if type(raw) is int:
        return False
    return (
        "output_tokens_actual" not in observation
        and "output_tokens" not in observation
        and bool(observation.get("completed", True))
    )


def _int_or_none(value: Any) -> int | None:
    return value if type(value) is int else None


def _read_trace(run_dir: Path, raw_evidence: Mapping[str, Any]) -> tuple[tuple[dict[str, Any], ...] | None, str | None]:
    sidecars = raw_evidence.get("sidecars")
    entry = sidecars.get(TRACE_SIDECAR) if isinstance(sidecars, Mapping) else None
    path = run_dir / "evidence" / TRACE_SIDECAR
    if not isinstance(entry, Mapping) or not path.is_file() or path.is_symlink():
        return None, "no admission-trace sidecar"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
        return None, "admission-trace sidecar does not match the SHA-256 in the bundle"
    events: list[dict[str, Any]] = []
    for line in data.split(b"\n"):
        text = line.strip()
        if not text:
            continue
        try:
            event = json.loads(text)
        except ValueError:
            return None, "admission-trace sidecar has a line that is not JSON"
        if not isinstance(event, dict):
            return None, "admission-trace sidecar has a line that is not an object"
        events.append(event)
    return tuple(events), None


def _send_to_queued(
    ordered: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]],
    trace_events: Sequence[Mapping[str, Any]] | None,
) -> tuple[tuple[tuple[int, float], ...], int]:
    """(gap in ms by attempt index for the requests that join, count that do not).

    The attempt index is the numeric suffix of the request id (the index MeasurementRow carries);
    a request id without one does not join (final review item 4: a list position could attach
    the wrong T)."""
    queued: dict[str, int] = {}
    for event in trace_events or ():
        ns = event.get("native_queued_ns")
        if event.get("event_kind") == "QUEUED" and type(ns) is int and event.get("engine_request_id") is not None:
            queued.setdefault(str(event["engine_request_id"]), ns)
    engine_id = {str(r.get("request_id")): r.get("engine_request_id") for r in rows}
    gaps: list[tuple[int, float]] = []
    unjoined = 0
    for obs in ordered:
        send = _int_or_none(obs.get("client_send_ns", obs.get("send_start_ns")))
        engine = engine_id.get(str(obs.get("request_id")))
        ns = queued.get(str(engine)) if engine is not None else None
        # the attempt index MeasurementRow carries: the numeric suffix of the request id
        suffix = str(obs.get("request_id")).rsplit("-", 1)[-1]
        if send is None or ns is None or not suffix.isdigit():
            unjoined += 1
            continue
        gaps.append((int(suffix), (ns - send) / 1e6))
    return tuple(gaps), unjoined


def _engine_ids_by_attempt(rows: Sequence[Mapping[str, Any]]) -> tuple[tuple[int, str], ...]:
    """(attempt index, engine_request_id) of every request row that has both, in row order; the
    attempt index is the numeric suffix of the request id, as in ``_send_to_queued``. Nothing is
    deduplicated here: the consumer (``model_rows_v4``) refuses a repeated attempt index."""
    out: list[tuple[int, str]] = []
    for row in rows:
        engine = row.get("engine_request_id")
        suffix = str(row.get("request_id")).rsplit("-", 1)[-1]
        if engine is None or not suffix.isdigit():
            continue
        out.append((int(suffix), str(engine)))
    return tuple(out)


def read_run(campaign_dir: Path, run_id: str, *, expected_bundle_sha256: str) -> RunRawFields:
    """Raw fields of one run under ``raw/`` whose bundle hash is the ledger's."""
    run_dir = Path(campaign_dir) / RAW_DIR / run_id
    bundle_bytes = (run_dir / "bundle.json").read_bytes()
    if hashlib.sha256(bundle_bytes).hexdigest() != expected_bundle_sha256:
        raise ValueError(f"{run_id}: bundle.json SHA-256 does not match the ledger")
    bundle = json.loads(bundle_bytes)
    from analysis.preregistered.campaign_rows import refuse_rehearsal_bundle

    refuse_rehearsal_bundle(bundle, run_id)
    outcome = bundle.get("outcome")
    if not isinstance(outcome, Mapping):
        raise ValueError(f"{run_id}: bundle has no outcome")  # noqa: TRY004 (malformed file)
    observations = [o for o in (outcome.get("observations") or []) if isinstance(o, Mapping)]
    rows = [r for r in (outcome.get("request_rows") or []) if isinstance(r, Mapping)]
    counts = [_int_or_none(r.get("preemption_count")) for r in rows]
    missing = sum(1 for c in counts if c is None)
    completed = [o for o in observations if bool(o.get("completed"))]
    ordered = sorted(observations, key=lambda o: int(o.get("request_index", 0)))
    sends = tuple(
        (
            str(o.get("request_id")),
            None if o.get("scheduled_offset_s") is None else float(o["scheduled_offset_s"]),
            _int_or_none(o.get("client_send_ns", o.get("send_start_ns"))),
        )
        for o in ordered
    )
    send_ns = [s for _rid, _off, s in sends if s is not None]
    done_ns = [v for v in (_int_or_none(o.get("completion_ns")) for o in observations) if v is not None]
    run_seconds = (max(done_ns) - min(send_ns)) / 1e9 if send_ns and done_ns else None
    raw_evidence = outcome.get("raw_evidence") if isinstance(outcome.get("raw_evidence"), Mapping) else {}
    trace_events, trace_problem = _read_trace(run_dir, raw_evidence)
    admission_config = raw_evidence.get("admission_config")
    initial = admission_config.get("initial_running_ids") if isinstance(admission_config, Mapping) else None
    gaps, unjoined = _send_to_queued(ordered, rows, trace_events)
    plan = bundle.get("warmup_plan") if isinstance(bundle.get("warmup_plan"), Mapping) else {}
    rho = plan.get("rho_nominal")
    return RunRawFields(
        run_id=run_id,
        adapter_kind=None if outcome.get("adapter_kind") is None else str(outcome["adapter_kind"]),
        rho_nominal=float(rho) if isinstance(rho, (int, float)) and not isinstance(rho, bool) else None,
        requests=len(observations),
        completed=len(completed),
        request_rows=len(rows),
        preemption_count=None if missing or not rows else sum(c for c in counts if c is not None),
        rows_without_preemption_count=missing,
        cap_fallback_count=sum(1 for o in observations if is_cap_fallback(o)),
        finish_length_count=sum(1 for o in completed if o.get("finish_reason") == "length"),
        measurement_origin_ns=_int_or_none(outcome.get(ORIGIN_FIELD)),
        sends=sends,
        run_seconds=run_seconds,
        trace_events=trace_events,
        trace_problem=trace_problem,
        initial_running_ids=tuple(str(x) for x in initial) if isinstance(initial, Sequence) and not isinstance(initial, str) else (),
        send_to_queued_by_attempt=gaps,
        send_to_queued_unjoined=unjoined,
        preempted_rows=None if missing or not rows else sum(1 for c in counts if c is not None and c > 0),
        engine_request_id_by_attempt=_engine_ids_by_attempt(rows),
    )


def read_raw_fields(campaign_dir: Path, loaded: CampaignRows) -> dict[str, RunRawFields]:
    """Raw fields of every run that ``load_rows`` used (same ledger, same split gate)."""
    campaign_dir = Path(campaign_dir)
    ledger_path = campaign_dir / LEDGER
    if hashlib.sha256(ledger_path.read_bytes()).hexdigest() != loaded.ledger_sha256:
        raise ValueError("the campaign ledger changed since the rows were loaded")
    runs = json.loads(ledger_path.read_text(encoding="utf-8"))["runs"]
    return {
        run_id: read_run(campaign_dir, run_id, expected_bundle_sha256=str(runs[run_id]["bundle_sha256"]))
        for run_id in loaded.used_runs
    }
