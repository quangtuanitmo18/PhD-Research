"""WP5 Q1-state qualification gates from DEV data (signed WP5 record ``WP5_RECORD`` §3; sample-size record
2026-12-04 §6A.4, item 14).

- **G2 (K semantics)** from the admission traces of the OPEN-DEV runs of the main model (TRAIN and
  SELECTION): (a) the running set never exceeds the configured ceiling ``K_CONFIGURED``; (b) the pooled
  fraction of scheduler decisions that leave a request waiting while fewer than K requests run is at most
  ``DELTA_BLK``, else K is estimated as the largest running set seen and the record is re-signed; (c) per
  cell, the fraction of attempts with a preemption is at most ``DELTA_PRE``, else the cell is out of scope.
  (b) is labelled ``decision_basis: ADMITTING_STEPS_ONLY`` (decision note 2026-12-05, commit 097c257). Beside
  it, ``blocked_state_time_descriptive`` (``blocked_state_time``) gives the time share of the blocked state
  from all events: descriptive only, never a gate, it changes no verdict (reviewer 2026-12-05).
- **G3 support** (rule F3): the largest c such that every level 1..c has at least ``N_MIN`` completed
  NATURAL_EOS TRAIN rows (the rows of ``coverage_gates_v4.coverage_rows``).

- **G1-G7 entry point** (``main``): G2 and G3 support from DEV data as above; G5 from the SELECTION
  adequacy report (``g5_from_selection_report``); G1, the G3 dry run, G4, G6 and G7 from attested gate
  files (``attested_gate``); the eligible-kernel step from the DEV fit (``eligible_kernel_from_dev_fit``).
  ``wp5_decision`` applies WP5 §4 as amended by record 2 of 2026-12-07 §1 (technical & support validity
  decides; G5 is a reported diagnostic that never blocks) and never sets ``FROZEN_WP5``: an eligible
  contract is frozen only after the record is re-signed with values. G5 is then computed on the frozen
  contract and its status written into the model-freeze receipt (reviewer ruling 2026-12-08 Q7).

Thresholds are the signed values (WP5 record §3, chosen 2026-11-11); nothing here changes them. Rows are
read through ``campaign_rows.load_rows`` with TRAIN and SELECTION only; ``sealed-final/`` is never opened
and nothing is fitted. Gate outcomes are one of ``PASS``, ``FAIL``, ``INCONCLUSIVE``, ``NOT_EVALUATED``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

WP5_RECORD: Final = "docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md"
N_MIN: Final = 100
DELTA_BLK: Final = 0.05
DELTA_PRE: Final = 0.01
K_CONFIGURED: Final = 16
PASS, FAIL, INCONCLUSIVE, NOT_EVALUATED = "PASS", "FAIL", "INCONCLUSIVE", "NOT_EVALUATED"
OUTCOMES: Final = (PASS, FAIL, INCONCLUSIVE, NOT_EVALUATED)
OPEN_DEV_STAGE: Final = "OPEN-DEV"
MAIN_MODEL: Final = "main7b"
# WP5 §3 G2: "all DEV open-loop cells (RHO040/075/092, seeds 11/29/47/61/79)"; a missing one leaves G2
# NOT_EVALUATED (review m-4). Extra seeds (top-ups) are included.
G2_EXPECTED_CELLS: Final = ("RHO040", "RHO075", "RHO092")
G2_EXPECTED_SEEDS: Final = (11, 29, 47, 61, 79)


def k_semantics(
    events: Sequence[Mapping[str, Any]], *, initial_running_ids: Collection[str] = (), k: int = K_CONFIGURED,
) -> dict[str, int]:
    """Scheduler decisions, blocked decisions and the largest running set of one admission trace.

    WP5 §3 G2 (b) counts **scheduler decisions** (fix round 1, ruling C-1): a decision is one non-null
    ``decision_id``. The collector sets it on the FIRST_SCHEDULED / READMITTED events of one scheduling
    step (``src/paper1/vllm_admission.py`` ``record_schedule_decision``); QUEUED (enqueue), PREEMPTED and
    terminal events carry ``None`` and are not decisions. The events of one decision need not be
    consecutive (another thread's QUEUED may fall between them); the decision is evaluated at its last
    event. The running and waiting sets after a decision are that event's own ``running_ids`` and
    ``waiting_ids`` (fix round 2, re-review N-1): the scheduler's post-step snapshot, which the trace
    validator checks (unique, disjoint). Nothing is replayed, so a request waiting since before the trace,
    a request enqueued after the snapshot, or a lost leave event cannot shift the count. A decision event
    without a ``waiting_ids`` list raises ``ValueError`` (the run cannot be evaluated). A decision is
    blocked when, after it, a request waits while fewer than ``k`` run. The initial running set counts
    toward ``max_running``.

    Limitation (from the collector): a scheduling step that admits nothing writes no event, so it cannot be
    counted; the blocked fraction is over the steps that admitted at least one request.
    """
    last_index: dict[str, int] = {}
    previous: int | None = None
    for i, event in enumerate(events):
        t_ns = event.get("monotonic_ns")
        if isinstance(t_ns, bool) or not isinstance(t_ns, int):
            raise ValueError(f"event {i}: monotonic_ns must be an int, got {t_ns!r}")  # noqa: TRY004 (malformed trace)
        if previous is not None and t_ns < previous:
            raise ValueError(f"event {i}: monotonic_ns goes backwards")
        previous = t_ns
        if event.get("event_kind") == "QUEUED" and event.get("engine_request_id") is None:
            raise ValueError(f"event {i}: QUEUED event without engine_request_id")
        decision_id = event.get("decision_id")
        if decision_id is None:
            continue
        for key in ("running_ids", "waiting_ids"):
            value = event.get(key)
            if not isinstance(value, Sequence) or isinstance(value, str):
                raise ValueError(f"event {i}: decision event without a {key} list")  # noqa: TRY004 (malformed trace)
        last_index[str(decision_id)] = i
    max_running = len(set(initial_running_ids))
    blocked = 0
    for i in sorted(last_index.values()):
        event = events[i]
        running_count = len(set(event["running_ids"]))
        max_running = max(max_running, running_count)
        if set(event["waiting_ids"]) and running_count < k:
            blocked += 1
    return {"decisions": len(last_index), "blocked_decisions": blocked, "max_running": max_running}


# G2 (b) basis label (decision note docs/decisions/2026-12-05-paper1-g2b-admitting-steps-note.md, commit
# 097c257, §2 item 4): the blocked fraction is over scheduler steps that admitted at least one request.
G2_DECISION_BASIS: Final = "ADMITTING_STEPS_ONLY"

# --- G2 descriptive statistic (reviewer 2026-12-05; plan C, Category A). NOT a gate: it changes no verdict. ---
BLOCKED_STATE_WINDOW: Final = "FIRST_TO_LAST_EVENT"
BLOCKED_STATE_NOTE: Final = (
    "descriptive only, not a gate; changes no verdict. Time share of the blocked state (waiting > 0 and running "
    "< K) from every admission-trace event, each event's post-event running_ids/waiting_ids held until the next "
    "event, over the run's first-to-last event. It covers scheduler steps that admitted nobody, which write no "
    "event and so are outside G2 (b) (decision basis ADMITTING_STEPS_ONLY, note 097c257). Snapshot times are "
    "collector monotonic_ns (time.monotonic_ns(); PREEMPTED uses vLLM's schedule-step time.monotonic() timestamp)."
)


def _type7_quantile(ordered: Sequence[int], q: float) -> float | None:
    """Linear-interpolation quantile (Hyndman-Fan type 7, numpy's default) of an ascending sequence."""
    if not ordered:
        return None
    pos = q * (len(ordered) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (pos - lo) * (ordered[hi] - ordered[lo])


def _episode_summary(durations: Sequence[int]) -> dict[str, Any]:
    ordered = sorted(durations)
    return {"episodes": len(ordered), "episode_median_ns": _type7_quantile(ordered, 0.5),
            "episode_p99_ns": _type7_quantile(ordered, 0.99), "episode_max_ns": ordered[-1] if ordered else None}


def blocked_state_time(events: Sequence[Mapping[str, Any]], *, k: int = K_CONFIGURED) -> dict[str, Any]:
    """Time-weighted share of the blocked state in one admission trace (descriptive, never a gate).

    Every event carries the scheduler's state AFTER that event (``running_ids``, ``waiting_ids``; collector
    ``src/paper1/vllm_admission.py`` and the vLLM patch call it after the queue change). That state holds from
    the event's ``monotonic_ns`` until the next event's, in file order. The state is blocked when a request
    waits while fewer than ``k`` run. The window runs from the first to the last event; the last event's
    state holds for no time inside it. An episode is a maximal interval of time in the blocked state: a state
    held for zero time (equal timestamps) neither starts nor splits an episode and is counted in
    ``zero_length_blocked_states``. The first episode is left-censored when it starts at the window start
    (the state before the trace is unknown); the last is right-censored when the last event leaves the
    blocked state in force. Quantiles are linear interpolation (type 7).

    Reviewer ruling 2026-12-05: the descriptive statistic never rejects a run. Events are ordered by the
    collector's ``event_seq`` (``src/paper1/vllm_admission.py`` serializer) when every event carries an int
    one (``ordering`` EVENT_SEQ), else by file order (FILE_ORDER); the sort is stable. PREEMPTED uses vLLM's
    clock, so ``monotonic_ns`` can step backwards: such an interval is clipped to zero and counted in
    ``negative_intervals_clipped``. An event without an int ``monotonic_ns`` is dropped (``events_without_clock``).
    An event without ``running_ids``/``waiting_ids`` lists keeps its time point but its own interval is neither
    blocked nor unblocked, it is skipped and counted (``events_without_state``); it ends any open episode.
    ``window_ns`` is the sum of the clipped intervals (equal to last minus first when the clock is monotonic),
    so the share never exceeds 1. ``episode_durations_ns`` lists the episodes in time order (for pooling).
    """
    rows = list(events)
    seqs = [e.get("event_seq") for e in rows]
    by_seq = bool(rows) and all(isinstance(q, int) and not isinstance(q, bool) for q in seqs)
    if by_seq:
        rows.sort(key=lambda e: e["event_seq"])
    times: list[int] = []
    blocked_flags: list[bool | None] = []  # None: the event carries no usable state
    without_clock = 0
    for event in rows:
        t_ns = event.get("monotonic_ns")
        if isinstance(t_ns, bool) or not isinstance(t_ns, int):
            without_clock += 1
            continue
        running, waiting = event.get("running_ids"), event.get("waiting_ids")
        usable = all(isinstance(v, Sequence) and not isinstance(v, str) for v in (running, waiting))
        times.append(t_ns)
        blocked_flags.append((bool(set(waiting)) and len(set(running)) < k) if usable else None)
    durations: list[int] = []
    zero_length = negative = 0
    open_ns = 0  # length of the episode in progress
    offset = 0  # clipped time since the first event
    first_start: int | None = None
    last_end: int | None = None
    for i in range(len(times) - 1):
        raw = times[i + 1] - times[i]
        dur = max(raw, 0)
        negative += raw < 0
        flag = blocked_flags[i]
        if dur == 0:
            if flag:
                zero_length += 1
            continue
        if flag:
            if open_ns == 0 and first_start is None:
                first_start = offset
            open_ns += dur
            last_end = offset + dur
        elif open_ns:
            durations.append(open_ns)
            open_ns = 0
        offset += dur
    if open_ns:
        durations.append(open_ns)
    if blocked_flags and blocked_flags[-1]:
        zero_length += 1
    window_ns = offset
    blocked_ns = sum(durations)
    return {
        "gate": False, "k": k, "window": BLOCKED_STATE_WINDOW, "events": len(times),
        "ordering": "EVENT_SEQ" if by_seq else "FILE_ORDER",
        "negative_intervals_clipped": negative, "events_without_clock": without_clock,
        "events_without_state": sum(f is None for f in blocked_flags),
        "window_start_ns": times[0] if times else None, "window_end_ns": times[-1] if times else None,
        "window_ns": window_ns, "blocked_ns": blocked_ns,
        "blocked_time_share": blocked_ns / window_ns if window_ns > 0 else None,
        **_episode_summary(durations),
        "zero_length_blocked_states": zero_length,
        "first_episode_left_censored": first_start == 0,
        "last_episode_right_censored": bool(durations) and open_ns > 0 and last_end == window_ns
        and bool(blocked_flags[-1]),
        "episode_durations_ns": durations,
    }


def pool_blocked_state_time(summaries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Pool ``blocked_state_time`` results: summed time, all episodes together (descriptive, never a gate)."""
    window_ns = sum(int(s["window_ns"]) for s in summaries)
    blocked_ns = sum(int(s["blocked_ns"]) for s in summaries)
    durations = [int(d) for s in summaries for d in s["episode_durations_ns"]]
    return {
        "runs": len(summaries), "window_ns": window_ns, "blocked_ns": blocked_ns,
        "blocked_time_share": blocked_ns / window_ns if window_ns > 0 else None,
        **_episode_summary(durations),
        "left_censored_episodes": sum(bool(s["first_episode_left_censored"]) for s in summaries),
        "right_censored_episodes": sum(bool(s["last_episode_right_censored"]) for s in summaries),
    }


def g2_k_semantics(cells: Mapping[str, Sequence[Mapping[str, int]]]) -> dict[str, Any]:
    """WP5 G2 (a)-(c) on per-run summaries grouped by cell."""
    runs = [r for cell_runs in cells.values() for r in cell_runs]
    decisions = sum(int(r["decisions"]) for r in runs)
    blocked = sum(int(r["blocked_decisions"]) for r in runs)
    max_running = max((int(r["max_running"]) for r in runs), default=None)
    preempted_fraction: dict[str, float | None] = {}
    for cell, cell_runs in sorted(cells.items()):
        attempts = sum(int(r["attempts"]) for r in cell_runs)
        pre = sum(int(r["preempted_attempts"]) for r in cell_runs)
        preempted_fraction[cell] = pre / attempts if attempts else None
    base = {"thresholds": {"k_configured": K_CONFIGURED, "delta_blk": DELTA_BLK, "delta_pre": DELTA_PRE},
            "decisions": decisions, "blocked_decisions": blocked, "max_running": max_running,
            "preempted_fraction_by_cell": preempted_fraction, "record": WP5_RECORD,
            "decision_basis": G2_DECISION_BASIS}
    if max_running is None or decisions == 0 or any(v is None for v in preempted_fraction.values()):
        return {**base, "outcome": NOT_EVALUATED, "k_origin": None, "K": None, "resign_required": None,
                "blocked_fraction": None, "out_of_scope_cells": [],
                "reason": "no OPEN-DEV decisions or attempts to evaluate"}
    a_holds = max_running <= K_CONFIGURED
    blocked_fraction = blocked / decisions
    configured = blocked_fraction <= DELTA_BLK
    out_of_scope = [c for c, f in preempted_fraction.items() if f is not None and f > DELTA_PRE]
    return {
        **base,
        "outcome": PASS if a_holds else FAIL,
        "a_running_within_ceiling": a_holds,
        "blocked_fraction": blocked_fraction,
        "k_origin": "CONFIGURED" if configured else "ESTIMATED",
        "K": K_CONFIGURED if configured else max_running,
        "resign_required": not configured,
        "out_of_scope_cells": out_of_scope,
    }


G3_SUPPORT_BASIS: Final = "ALL_MIX1_TRAIN_ROWS_PROVISIONAL"
G3_SUPPORT_ROWS: Final = (
    "all completed NATURAL_EOS TRAIN rows of main7b with an L bin in {64, 256, 1024, 4096} and a recorded C_adm"
)
G3_SUPPORT_NOTE: Final = (
    "provisional upper bound: WP5 F3 is computed on the rows actually used to fit the SELECTION-winning "
    "admission-online kernel, which does not exist at the pre-FINAL gate; F3 is recomputed on those rows at "
    "the re-sign (review I-3)"
)


# WP5 F3 (reviewer ruling 2026-12-07, record 1 §12 item 6): support is counted on the rows that fit
# the SELECTION-winning kernel. DR-2 R4.4 point 1: a *_rho kernel is fitted on the model's OPEN-DEV
# TRAIN rows only; any other kernel on its CL-MIX1 and OPEN-DEV TRAIN rows. Stage names per model.
G3_WINNER_BASIS: Final = "WINNING_KERNEL_FIT_ROWS"
G3_FIT_STAGES: Final = {
    "main7b": {"closed": "CL-MIX1", "open": "OPEN-DEV"},
    "external3b": {"closed": "CL-MIX1-3B", "open": "OPEN-DEV-3B"},
}


def g3_fit_stages(winning_family: str, model_id: str) -> tuple[str, ...]:
    """Stages whose NATURAL_EOS TRAIN rows fit the winning kernel (DR-2 R4.4 point 1)."""
    from analysis.main.service_model import family_parts

    if model_id not in G3_FIT_STAGES:
        raise ValueError(f"G3 support: model_id must be one of {sorted(G3_FIT_STAGES)}, got {model_id!r}")
    uses_rho = family_parts(str(winning_family))[1]
    names = G3_FIT_STAGES[model_id]
    return (names["open"],) if uses_rho else (names["closed"], names["open"])


def g3_support(
    train_rows: Sequence[Mapping[str, Any]],
    *,
    k: int = K_CONFIGURED,
    winning_family: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Rule F3: the largest c <= ``k`` with at least ``N_MIN`` completed NATURAL_EOS TRAIN rows at every level 1..c.

    A row without ``generation_mode`` is excluded. Without ``winning_family`` the value is the
    provisional upper bound on every row given (``G3_SUPPORT_NOTE``; output unchanged). With it (and
    ``model_id``), only the rows of the stages that fit that kernel count (WP5 F3, DR-2 R4.4 point 1);
    each row must then carry its ``stage``.
    """
    fit_stages: tuple[str, ...] | None = None
    if winning_family is not None:
        if model_id is None:
            raise ValueError("G3 support on the winning kernel's rows needs model_id")
        fit_stages = g3_fit_stages(winning_family, model_id)
    counts: dict[int, int] = dict.fromkeys(range(1, K_CONFIGURED + 1), 0)
    for row in train_rows:
        if fit_stages is not None:
            if row.get("stage") is None:
                raise ValueError("G3 support on the winning kernel's rows: a row has no stage")
            if row["stage"] not in fit_stages:
                continue
        if row.get("generation_mode") != "NATURAL_EOS" or row.get("c_adm") is None:
            continue
        level = int(row["c_adm"])
        counts[level] = counts.get(level, 0) + 1
    supported = 0
    while supported < k and counts.get(supported + 1, 0) >= N_MIN:
        supported += 1
    if fit_stages is not None:
        return {"max_supported_c_adm": supported, "counts": dict(sorted(counts.items())), "n_min": N_MIN,
                "k_cap": k, "rule": "WP5 record F3 (contiguous coverage, at most K)",
                "support_basis": G3_WINNER_BASIS, "provisional": False, "winning_family": str(winning_family),
                "model_id": model_id, "fit_stages": list(fit_stages),
                "rows": "completed NATURAL_EOS TRAIN rows of the fit stages with a MIX1 L bin and a recorded C_adm",
                "note": "WP5 F3 on the rows that fit the winning kernel (DR-2 R4.4 point 1); c_adm only"}
    return {"max_supported_c_adm": supported, "counts": dict(sorted(counts.items())), "n_min": N_MIN,
            "k_cap": k, "rule": "WP5 record F3 (contiguous coverage, at most K)",
            "support_basis": G3_SUPPORT_BASIS, "provisional": True, "rows": G3_SUPPORT_ROWS,
            "note": G3_SUPPORT_NOTE}


# Signed G2 addendum of 2026-12-09 to the FEWER_SELECTION_RUNS record (Category B; reviewer ruling 2026-12-09 Q39):
# with the replacement and top-up campaigns G2 reads a COMPLETE replacement run (§1) or a COMPLETE seed-113 top-up run
# (§4.2) in the place of the lost OPEN-DEV run of its cell; a run still lost is flagged FEWER_SELECTION_RUNS with its
# split and reason and G2 runs on the runs present while every load keeps a run (§2); the lost run's partial trace is
# reported apart, never gated (§3); a top-up run that replaces nothing is an extra run (§4.4). Thresholds and K
# unchanged. Without those campaigns the output is today's.
G2_ADDENDUM: Final = "docs/decisions/2026-12-09-paper1-fewer-selection-runs-g2-addendum.md (signed 2026-12-09)"
G2_LOST_TRAIN_NO_TOPUP: Final = "NO_COMPLETE_TOPUP_RUN"
G2_LOST_STATUSES: Final = ("PARTIAL", "FAILED")  # a lost TRAIN run: ended without being COMPLETE
G2_LOST_TRACE_NOTE: Final = (
    "descriptive only, never a gate (G2 addendum §3): the admission trace a lost OPEN-DEV run recorded before it "
    "stopped; it never enters G2 (a)-(c) and never changes the outcome"
)
REPLACEMENT_ROLE: Final = "REPLACEMENT"
TOPUP_ROLE: Final = "TOPUP"


def _train_run_lost(entry: object) -> bool:
    """A DEV TRAIN run is lost when it ended PARTIAL or FAILED (``G2_LOST_STATUSES``) and no run-limits L5 rerun is
    still due (reviewer ruling 2026-12-10 Q45 (d): I3's "DEV complete" definition, reused by symbol)."""
    from paper1.nvidia_replacement import l5_rerun_still_due

    return isinstance(entry, Mapping) and entry.get("status") in G2_LOST_STATUSES and not l5_rerun_still_due(entry)


def _g2_entry(raw: Any) -> tuple[dict[str, int] | None, str | None]:
    """(G2 per-run summary, None) or (None, the reason the run cannot be evaluated)."""
    if raw.trace_events is None:
        return None, raw.trace_problem or "no admission trace"
    if raw.preempted_rows is None:
        return None, "a request row has no preemption_count"
    try:
        summary = k_semantics(raw.trace_events, initial_running_ids=raw.initial_running_ids)
    except ValueError as exc:
        return None, f"admission trace: {exc}"
    return {**summary, "attempts": raw.request_rows, "preempted_attempts": raw.preempted_rows}, None


def _g2_dev_slots() -> dict[str, tuple[str, int, str]]:
    """DEV run id -> (cell, seed, split) of every expected G2 run (WP5 §3 G2), from the signed cell table."""
    from paper1.nvidia_contract import V4_REPLACEMENT_STAGE, v4_cell_table
    from paper1.nvidia_replacement import V4_DEV_CAMPAIGN_ID

    table = v4_cell_table()
    out: dict[str, tuple[str, int, str]] = {}
    for cell_id in G2_EXPECTED_CELLS:
        for ss in table[(V4_REPLACEMENT_STAGE, cell_id)].seed_splits:
            split = str(getattr(ss.split, "value", ss.split))
            if split in ("TRAIN", "SELECTION"):
                rid = f"{V4_DEV_CAMPAIGN_ID}-{MAIN_MODEL}-{V4_REPLACEMENT_STAGE}-{cell_id}-NATURAL_EOS-seed{ss.seed}"
                out[rid] = (cell_id, int(ss.seed), split)
    if sorted({s for _c, s, _p in out.values()}) != sorted(G2_EXPECTED_SEEDS):
        raise RuntimeError("G2: the DEV cell table's OPEN-DEV seeds differ from G2_EXPECTED_SEEDS")
    return out


# Item 63 (F2; reviewer round-17 ruling, Category A under G2 addendum §3): a run lost at an unconfirmed stop has no
# per-run segment (none is cut when the session ends at the stop); its lines are in the sealed session log of the
# export. They are read only when the seal matches the log and the lines tie uniquely to the run; otherwise
# NOT_AVAILABLE with the reason. Descriptive only, never in G2 (a)-(c).
LOST_TRACE_SOURCE_SEGMENT: Final = "per-run segment (evidence/admission-trace.jsonl)"
LOST_TRACE_SOURCE_SESSION_LOG: Final = "sealed session log (logs/admission/, seal checked)"
LOST_TRACE_NOT_AVAILABLE: Final = "NOT_AVAILABLE"
ADMISSION_SEAL_SCHEMA_V1: Final = "paper1-admission-seal-v1"
EXPORT_INVENTORY: Final = "manifest/export-inventory.json"
# Reviewer round-19 ruling item 67 (G2 addendum §3 lists "the number of preempted attempts"): from the sealed session
# log, the number of distinct request ids with a PREEMPTED event in the lost run's segment, labelled; null with a
# reason only when the trace does not carry that event type (its event schema has no PREEMPTED kind).
LOST_TRACE_PREEMPTED_LABEL: Final = "trace-derived; not the definition of G2 (c)"
PREEMPTED_EVENT_KIND: Final = "PREEMPTED"


def preempted_requests_in_segment(segment: Sequence[Mapping[str, Any]]) -> tuple[int | None, str | None]:
    """(count, None) or (None, reason): distinct request ids (``_request_key``) with a PREEMPTED event in ``segment``.
    The count is defined when every line's event schema is the collector's (``vllm_admission.EVENT_SCHEMA_VERSION``)
    and that schema carries the PREEMPTED kind; zero then means no preemption was traced."""
    from paper1 import vllm_admission as va

    versions = sorted({str(e.get("schema_version")) for e in segment})
    if versions != [va.EVENT_SCHEMA_VERSION] or PREEMPTED_EVENT_KIND not in va._VALID_EVENT_KINDS:
        return None, (f"the trace does not carry the {PREEMPTED_EVENT_KIND} event type: segment event schema(s) "
                      f"{versions}, collector schema {va.EVENT_SCHEMA_VERSION}")
    ids = {_request_key(e) for e in segment if e.get("event_kind") == PREEMPTED_EVENT_KIND}
    return len(ids - {None}), None


def _not_available(reason: str) -> dict[str, Any]:
    return {"read": False, "status": LOST_TRACE_NOT_AVAILABLE, "reason": reason}


def _request_key(event: Mapping[str, Any]) -> str | None:
    key = event.get("external_request_id") or event.get("engine_request_id")
    return key if isinstance(key, str) and key else None


def lost_run_session_trace(campaign_dir: Path, run_id: str, model_id: str) -> dict[str, Any]:
    """G2 addendum §3 counts of a lost run read from the sealed session log of its model (item 63).

    The segment is cut as the pod cuts a per-run segment (``paper1.nvidia_commands._trace_segment_start``: the mark
    after the run's warmup, at measurement start; the segment runs to the end of the run, here the end of the sealed
    log, since the session ended at the stop): from the line after the run's last warmup event to the end of the log.
    Required: exactly one session log of the model names the run; its seal (``paper1-admission-seal-v1``, status
    SEALED) names this log and its SHA-256, size and line count; the export inventory, when present, lists the log
    with the same SHA-256; every line of the segment names one of the run's measurement requests. Counts:
    ``k_semantics`` (G2's own), with the post-event ``running_ids`` of the line before the segment as the initial
    running set (the state the mark would have seen). Preempted attempts: G2 (c) counts them from request rows, which the
    lost run's bundle does not have; the trace-derived count of item 67 (``preempted_requests_in_segment``) is printed,
    labelled, instead."""
    campaign_dir = Path(campaign_dir)
    adm = campaign_dir / "logs" / "admission"
    measure = f"chatcmpl-{run_id}-measurement-"
    warm = (f"chatcmpl-{run_id}-warmup-", f"chatcmpl-warmup-{run_id}-")
    logs = sorted(p for p in adm.glob(f"admission-{model_id}-*.jsonl") if p.is_file() and not p.is_symlink()) \
        if adm.is_dir() else []
    named: list[tuple[Path, bytes, list[Any]]] = []
    for path in logs:
        data = path.read_bytes()
        if run_id.encode() not in data:
            continue
        try:
            lines = [json.loads(x) for x in data.split(b"\n") if x.strip()]
        except ValueError:
            return _not_available(f"session log {path.name} names the run but has a line that is not JSON")
        named.append((path, data, lines))
    if not named:
        return _not_available(f"no sealed session log of {model_id} names the run")
    if len(named) > 1:
        return _not_available(f"the run is named in more than one session log: {[p.name for p, _d, _l in named]}")
    path, data, lines = named[0]
    rel = f"logs/admission/{path.name}"
    digest = hashlib.sha256(data).hexdigest()
    seal_path = path.with_name(f"{path.name}.seal.json")
    if not seal_path.is_file() or seal_path.is_symlink():
        return _not_available(f"{rel} has no seal ({seal_path.name})")
    try:
        seal = json.loads(seal_path.read_bytes())
    except ValueError:
        return _not_available(f"the seal of {rel} is not JSON")
    want = {"schema_version": ADMISSION_SEAL_SCHEMA_V1, "status": "SEALED", "trace_name": path.name,
            "trace_sha256": digest, "size_bytes": len(data), "line_count": len(lines)}
    if not isinstance(seal, Mapping) or any(seal.get(k) != v for k, v in want.items()):
        bad = sorted(k for k, v in want.items() if not isinstance(seal, Mapping) or seal.get(k) != v)
        return _not_available(f"the seal of {rel} does not match the log ({bad})")
    inventory = campaign_dir / EXPORT_INVENTORY
    if inventory.is_file():
        files = json.loads(inventory.read_bytes()).get("files")
        listed = files.get(rel) if isinstance(files, Mapping) else None
        if not isinstance(listed, Mapping) or listed.get("sha256") != digest:
            return _not_available(f"{rel} is not in the export inventory with SHA-256 {digest}")
    if not all(isinstance(e, Mapping) for e in lines):
        return _not_available(f"{rel} has a line that is not an object")
    first_m = next((i for i, e in enumerate(lines) if (_request_key(e) or "").startswith(measure)), None)
    if first_m is None:
        return _not_available(f"{rel} names the run but none of its measurement requests")
    warm_idx = [i for i, e in enumerate(lines) if (_request_key(e) or "").startswith(warm)]
    start = max(warm_idx) + 1 if warm_idx else first_m
    if start > first_m:
        return _not_available(f"{rel}: a warmup event of the run follows its first measurement event")
    segment = lines[start:]
    for e in segment:
        key = _request_key(e)
        if key is None or not key.startswith(measure):
            return _not_available(f"{rel}: the segment from event_seq {segment[0].get('event_seq')} holds a line of "
                                  f"another request ({key!r}): the trace does not tie uniquely to the run")
    before = lines[start - 1].get("running_ids") if start > 0 else []
    initial = [str(x) for x in before] if isinstance(before, list) else []
    try:
        summary = k_semantics(segment, initial_running_ids=initial)
    except ValueError as exc:
        return _not_available(f"{rel}: admission trace: {exc}")
    return {"read": True, "source": LOST_TRACE_SOURCE_SESSION_LOG, "session_log": rel, "trace_sha256": digest,
            "seal": seal_path.name,
            "segment": {"first_event_seq": segment[0].get("event_seq"), "last_event_seq": segment[-1].get("event_seq"),
                        "lines": len(segment)},
            "initial_running_ids": len(initial), **summary,
            **_trace_preempted(segment)}


def _trace_preempted(segment: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Item 67: the lost run's preempted count from its session-log segment, labelled; or null with the reason."""
    count, reason = preempted_requests_in_segment(segment)
    if count is None:
        return {"preempted_attempts": None, "preempted_attempts_note": reason}
    return {"preempted_attempts": count, "preempted_attempts_source": LOST_TRACE_PREEMPTED_LABEL,
            "preempted_attempts_note": (f"{LOST_TRACE_PREEMPTED_LABEL}: distinct request ids with a "
                                        f"{PREEMPTED_EVENT_KIND} event in the segment")}


def _lost_run_trace(campaign_dir: Path, run_id: str, entry: Mapping[str, Any]) -> dict[str, Any]:
    """G2 addendum §3: decisions, blocked decisions, max_running and preempted attempts of the lost run's partial
    trace, or the reason it cannot be read. Never a gate. The per-run segment first; without one, the sealed
    session log (item 63, ``lost_run_session_trace``)."""
    from analysis.preregistered.raw_bundle_fields_v4 import read_run

    sha = entry.get("bundle_sha256")
    if not (isinstance(sha, str) and len(sha) == 64):
        return {"read": False, "reason": "the DEV ledger records no bundle_sha256 for the lost run"}
    try:
        raw = read_run(campaign_dir, run_id, expected_bundle_sha256=sha)
    except (OSError, ValueError) as exc:
        return {"read": False, "reason": f"bundle: {exc}"}
    if raw.trace_events is None:
        problem = raw.trace_problem or "no admission trace"
        model = entry.get("model_id") if isinstance(entry.get("model_id"), str) else MAIN_MODEL
        session = lost_run_session_trace(campaign_dir, run_id, model)
        if session["read"]:
            return {**session, "per_run_segment": problem}
        return {**session, "reason": f"{problem}; sealed session log: {session['reason']}"}
    try:
        summary = k_semantics(raw.trace_events, initial_running_ids=raw.initial_running_ids)
    except ValueError as exc:
        return {"read": False, "reason": f"admission trace: {exc}"}
    return {"read": True, "source": LOST_TRACE_SOURCE_SEGMENT, **summary, "attempts": raw.request_rows,
            "preempted_attempts": raw.preempted_rows,
            "preempted_attempts_note": None if raw.preempted_rows is not None
            else "a request row has no preemption_count"}


def _extra_campaign_runs(
    campaign_dir: Path, asset_root: Path, *, split: str,
) -> tuple[Any, dict[str, Any]]:
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

    loaded = load_rows(campaign_dir, asset_root, splits=[split])
    return loaded, read_raw_fields(campaign_dir, loaded)


def dev_wp5_inputs(
    campaign_dir: Path, asset_root: Path, *, winning_family: str | None = None,
    replacement_campaign_dir: Path | None = None, replacement_campaign_config: Path | None = None,
    topup_campaign_dir: Path | None = None,
) -> dict[str, Any]:
    """G2 from the main model's OPEN-DEV traces (TRAIN and SELECTION) and G3 support from TRAIN rows.

    With ``winning_family`` G3 support is counted on that kernel's fit rows (WP5 F3) for main7b, and
    a 3B count (``g3_support_external3b``) is added; without it the output is unchanged.

    With ``replacement_campaign_dir`` (and its config, as ``pipeline_v4.fit_dev_v4`` takes them) and/or
    ``topup_campaign_dir``, G2 follows the signed G2 addendum of 2026-12-09 (``G2_ADDENDUM``): the COMPLETE
    replacement runs (``pipeline_v4.replacement_rows_v4``, the checks of the DEV fit) and the COMPLETE seed-113
    OPEN-DEV TRAIN top-up runs of main7b enter G2; still-lost runs carry ``fewer_selection_runs``; the lost runs'
    partial traces are in ``lost_run_traces_descriptive``. With ``topup_campaign_dir`` G3 support (7B and, with
    ``winning_family``, 3B) also counts the COMPLETE top-up TRAIN rows (``g3_support_pooled``; reviewer ruling
    2026-12-09 Q41); every top-up read goes through the shared eligibility check. Without them the output is
    unchanged.
    """
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

    if (replacement_campaign_dir is None) != (replacement_campaign_config is None):
        raise ValueError("dev_wp5_inputs: replacement_campaign_dir and replacement_campaign_config go together")
    campaign_dir, asset_root = Path(campaign_dir), Path(asset_root)
    addendum = (replacement_campaign_dir is not None or topup_campaign_dir is not None
                or _fourth_cause_loss(campaign_dir))
    loaded = load_rows(campaign_dir, asset_root, splits=["TRAIN", "SELECTION"])
    raws = read_raw_fields(campaign_dir, loaded)
    split_of = {row.run_id: row.split for row in loaded.rows}
    seed_of = {row.run_id: row.seed for row in loaded.rows}
    cells: dict[str, list[dict[str, int]]] = {}
    runs: dict[str, dict[str, Any]] = {}
    rejected: list[dict[str, str]] = []
    # descriptive, never a gate: its rejections are listed apart and never change the G2 outcome
    blocked_time: dict[str, dict[str, Any]] = {}
    blocked_time_cells: dict[str, list[dict[str, Any]]] = {}
    blocked_time_rejected: list[dict[str, str]] = []

    def take(run_id: str, raw: Any, cell: str, extra: Mapping[str, Any]) -> None:
        entry, problem = _g2_entry(raw)
        if entry is None:
            rejected.append({"run_id": run_id, "reason": str(problem)})
            return
        cells.setdefault(cell, []).append(entry)
        runs[run_id] = {"cell_id": cell, **extra, **entry}
        occupancy = blocked_state_time(raw.trace_events)  # never rejects (reviewer ruling 2026-12-05)
        blocked_time_cells.setdefault(cell, []).append(occupancy)
        blocked_time[run_id] = {"cell_id": cell, **{k: v for k, v in occupancy.items() if k != "episode_durations_ns"}}

    for run_id in loaded.used_runs:
        meta = loaded.run_meta[run_id]
        if meta.get("stage") != OPEN_DEV_STAGE or meta.get("model_id") != MAIN_MODEL:
            continue
        take(run_id, raws[run_id], str(meta.get("cell_id")),
             {"split": split_of.get(run_id), "seed": seed_of.get(run_id)})
    present = {(r["cell_id"], r["seed"]) for r in runs.values()}
    extra_keys: dict[str, Any] = {}
    reason_override: str | None = None
    if addendum:
        present, extra_keys, reason_override = _g2_addendum_runs(
            campaign_dir, asset_root, present, take,
            replacement_campaign_dir=None if replacement_campaign_dir is None else Path(replacement_campaign_dir),
            replacement_campaign_config=(None if replacement_campaign_config is None
                                         else Path(replacement_campaign_config)),
            topup_campaign_dir=None if topup_campaign_dir is None else Path(topup_campaign_dir),
            runs=runs)
    g2 = g2_k_semantics(cells)
    missing = [f"{c}|{s}" for c in G2_EXPECTED_CELLS for s in G2_EXPECTED_SEEDS if (c, s) not in present]
    accepted = set(extra_keys.pop("_accepted_missing", ()))
    if rejected:
        g2 = {**g2, "outcome": NOT_EVALUATED, "reason": "an OPEN-DEV run could not be evaluated"}
    elif reason_override is not None:
        g2 = {**g2, "outcome": NOT_EVALUATED, "reason": reason_override}
    elif [m for m in missing if m not in accepted]:
        g2 = {**g2, "outcome": NOT_EVALUATED, "reason": "an expected OPEN-DEV cell/seed is not evaluated (WP5 §3 G2)"}
    g2["runs"] = runs
    g2["rejected_runs"] = rejected
    g2["missing_cells_or_seeds"] = missing
    g2["excluded_runs"] = list(loaded.excluded)
    g2["blocked_state_time_descriptive"] = {
        "gate": False, "note": BLOCKED_STATE_NOTE, "k": K_CONFIGURED, "window": BLOCKED_STATE_WINDOW,
        "input": "per-run admission-trace segment (evidence/admission-trace.jsonl), the input of G2 (b)",
        "runs": blocked_time,
        "by_cell": {c: pool_blocked_state_time(v) for c, v in sorted(blocked_time_cells.items())},
        "all_cells": pool_blocked_state_time([s for v in blocked_time_cells.values() for s in v]),
        "rejected_runs": blocked_time_rejected,  # always empty: the statistic never rejects a run
    }
    g2.update(extra_keys)
    k_cap = g2["K"] if isinstance(g2.get("K"), int) and not isinstance(g2.get("K"), bool) else K_CONFIGURED
    if winning_family is None:
        support = g3_support_pooled(loaded, asset_root, k=k_cap, model_id=MAIN_MODEL,
                                    topup_campaign_dir=topup_campaign_dir, with_stage=False)
    else:
        support = g3_support_pooled(loaded, asset_root, k=k_cap, winning_family=winning_family, model_id=MAIN_MODEL,
                                    topup_campaign_dir=topup_campaign_dir)
    out = {
        "g2": g2,
        "g3_support": support,
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
    }
    if winning_family is not None:
        out["g3_support_external3b"] = g3_support_pooled(
            loaded, asset_root, k=K_CONFIGURED, winning_family=winning_family, model_id="external3b",
            topup_campaign_dir=topup_campaign_dir)
    return out


def _fourth_cause_loss(campaign_dir: Path) -> bool:
    """True when the DEV ledger holds a lost OPEN-DEV SELECTION run that the signed second addendum of 2026-12-14 to
    the FEWER_SELECTION_RUNS record accepts with no companion campaign (§1.1 fourth cause); its §2.2 applies the G2
    addendum's §2 and §3 to it. Any other case (no loss, or a loss outside the record) keeps today's path."""
    from analysis.main.pipeline_v4 import LOST_NOT_REPLACEABLE, fewer_selection_runs_v4

    try:
        block = fewer_selection_runs_v4(campaign_dir, None)
    except ValueError:
        return False
    return block is not None and any(e.get("reason") == LOST_NOT_REPLACEABLE for e in block["lost_runs"])


def g3_support_pooled(
    loaded: Any, asset_root: Path, *, k: int, model_id: str, winning_family: str | None = None,
    topup_campaign_dir: Path | None = None, with_stage: bool = True,
) -> dict[str, Any]:
    """G3 support (``g3_support``) on the model's DEV TRAIN rows (``loaded``) and, with ``topup_campaign_dir``, the
    COMPLETE seed-113 TRAIN rows of the self-qualified top-up campaign (reviewer ruling 2026-12-09 Q41; the shared
    eligibility check ``pipeline_v4.topup_loaded_v4``). The rows counted are the rows the kernel is fitted on
    (Q41 point 2: ``fit_dev_v4`` / ``fit_3b_v4`` pool the same top-up runs). With a top-up the support carries
    ``topup``: the campaign, its runs with gate and cell, and ``before_topup`` (the DEV-only support). Without it the
    output is unchanged."""
    from analysis.preregistered.coverage_gates_v4 import coverage_rows

    rows = coverage_rows(loaded, model_id=model_id, with_stage=with_stage)
    kwargs: dict[str, Any] = {} if winning_family is None else {"winning_family": winning_family,
                                                                 "model_id": model_id}
    if topup_campaign_dir is None:
        return g3_support(rows, k=k, **kwargs)
    from analysis.main.pipeline_v4 import TOPUP_KEY, topup_loaded_v4

    top_loaded, block = topup_loaded_v4(Path(topup_campaign_dir), model_id)
    before = g3_support(rows, k=k, **kwargs)
    support = g3_support([*rows, *coverage_rows(top_loaded, model_id=model_id, with_stage=with_stage)], k=k, **kwargs)
    support[TOPUP_KEY] = {**block, "before_topup": {"max_supported_c_adm": before["max_supported_c_adm"],
                                                    "counts": before["counts"]}}
    return support


def _g2_addendum_runs(
    campaign_dir: Path, asset_root: Path, present: set[tuple[str, Any]], take: Any, *,
    replacement_campaign_dir: Path | None, replacement_campaign_config: Path | None,
    topup_campaign_dir: Path | None, runs: Mapping[str, Mapping[str, Any]],
) -> tuple[set[tuple[str, Any]], dict[str, Any], str | None]:
    """The G2 addendum's runs (§1, §4), the still-lost runs (§2) and the lost runs' traces (§3).

    Returns (present (cell, seed) slots, keys added to the G2 report, a NOT_EVALUATED reason or None). The key
    ``_accepted_missing`` (popped by the caller) lists the slots G2 may miss under §2."""
    from analysis.main.pipeline_v4 import (
        FEWER_SELECTION_RUNS,
        FEWER_SELECTION_RUNS_RECORD,
        fewer_selection_runs_v4,
        replacement_rows_v4,
    )
    from analysis.preregistered.campaign_rows import companion_asset_root
    from paper1.nvidia_contract import V4_TOPUP_SEED

    slots = _g2_dev_slots()
    ledger = json.loads((campaign_dir / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
    dev_runs = ledger.get("runs") if isinstance(ledger, dict) else None
    if not isinstance(dev_runs, dict):
        raise ValueError("G2: the DEV ledger has no runs")  # noqa: TRY004 (malformed file)
    lost = {rid: slot for rid, slot in slots.items()
            if not (isinstance(dev_runs.get(rid), Mapping) and dev_runs[rid].get("status") == "COMPLETE")}
    present = set(present)
    keys: dict[str, Any] = {"g2_addendum": G2_ADDENDUM}
    stand_ins: list[dict[str, Any]] = []
    extra_runs: list[str] = []
    fewer: dict[str, Any] | None = None
    sources: dict[str, Any] = {}
    # §1: a COMPLETE replacement run stands in its lost run's slot (the replacement checks of the DEV fit)
    if replacement_campaign_dir is not None and replacement_campaign_config is not None:
        _rows, _adm, replacement_of, block = replacement_rows_v4(
            campaign_dir, replacement_campaign_dir, replacement_campaign_config)
        sources["replacement"] = block
        if (replacement_campaign_dir / "manifest" / "campaign-ledger.json").is_file():
            # D9 (reviewer round-16 ruling item 56): the replacement export's own asset root
            rep_loaded, rep_raws = _extra_campaign_runs(replacement_campaign_dir,
                                                        companion_asset_root(replacement_campaign_dir),
                                                        split="SELECTION")
            keys["replacement_excluded_runs"] = list(rep_loaded.excluded)
        else:
            rep_loaded, rep_raws = None, {}
            keys["replacement_excluded_runs"] = []
        for rep_id, lost_id in sorted(replacement_of.items()):
            meta = rep_loaded.run_meta[rep_id] if rep_loaded is not None else {}
            if lost_id not in lost or meta.get("stage") != OPEN_DEV_STAGE or meta.get("model_id") != MAIN_MODEL:
                raise ValueError(f"G2: the replacement {rep_id} does not stand in a lost OPEN-DEV run of {MAIN_MODEL}")
            cell, slot_seed, split = lost[lost_id]
            seed = next(r.seed for r in rep_loaded.rows if r.run_id == rep_id)
            take(rep_id, rep_raws[rep_id], cell, {"split": split, "seed": seed, "campaign": REPLACEMENT_ROLE,
                                                  "stands_in_for": lost_id, "slot_seed": slot_seed})
            if rep_id in runs:
                present.add((cell, slot_seed))
                stand_ins.append({"run_id": rep_id, "campaign": REPLACEMENT_ROLE, "stands_in_for": lost_id,
                                  "cell_id": cell, "slot_seed": slot_seed, "seed": seed, "split": split})
        try:
            fewer = fewer_selection_runs_v4(campaign_dir, replacement_campaign_dir)
        except ValueError as exc:
            if not str(exc).startswith("FEWER_SELECTION_RUNS_OUT_OF_SCOPE"):
                raise
            keys["fewer_selection_runs_refusal"] = str(exc)  # outside record §1: today's NOT_EVALUATED path
    elif _fourth_cause_loss(campaign_dir):
        # signed second addendum of 2026-12-14 §1.1, §2.2: a lost run no replacement covers (no replacement
        # campaign); any other case without a replacement campaign keeps today's path unchanged
        fewer = fewer_selection_runs_v4(campaign_dir, None)
    # §4.2 / §4.4: a COMPLETE seed-113 TRAIN top-up run stands in a lost TRAIN run of its cell, else it is extra
    if topup_campaign_dir is not None:
        # reviewer ruling 2026-12-09 Q41 (carry-over): the shared eligibility check (self-qualified top-up campaign,
        # COMPLETE seed-113 TRAIN runs of selected cells only), the same one every pooling step uses
        from analysis.main.pipeline_v4 import topup_identity, topup_loaded_v4
        from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

        top_loaded, top_block = topup_loaded_v4(topup_campaign_dir, MAIN_MODEL)
        top_raws = read_raw_fields(topup_campaign_dir, top_loaded)
        keys["topup_excluded_runs"] = list(top_loaded.excluded)
        sources["topup"] = {"ledger_sha256": top_loaded.ledger_sha256,
                            "asset_manifest_sha256": top_loaded.asset_manifest_sha256,
                            "eligibility": topup_identity(top_block)}
        seed_of = {r.run_id: r.seed for r in top_loaded.rows}
        # reviewer ruling 2026-12-10 Q45 (d): only a lost TRAIN run (no L5 rerun still due) takes a top-up; with two
        # lost runs in a cell the lower seed (11) is filled first, the other stays lost (§2)
        lost_train = sorted((slot[0], slot[1], rid) for rid, slot in lost.items()
                            if slot[2] == "TRAIN" and _train_run_lost(dev_runs.get(rid)))
        for top_id in top_loaded.used_runs:
            meta = top_loaded.run_meta[top_id]
            if meta.get("stage") != OPEN_DEV_STAGE or meta.get("model_id") != MAIN_MODEL:
                continue
            cell = str(meta.get("cell_id"))
            seed = seed_of.get(top_id)
            # A top-up of an OPEN-DEV cell outside the WP5 §3 G2 cells (RHO020, collected for C_ADM) is read like the
            # DEV runs of that cell: an extra run that G2 (a)-(c) never count (signed G2 addendum §4.4).
            if seed != V4_TOPUP_SEED:
                raise ValueError(f"G2: the top-up run {top_id} is not a seed {V4_TOPUP_SEED} TRAIN run "
                                 f"(G2 addendum §4)")
            target = next(((c, s, rid) for c, s, rid in lost_train
                           if c == cell and (c, s) not in present), None)
            take(top_id, top_raws[top_id], cell, {"split": "TRAIN", "seed": seed, "campaign": TOPUP_ROLE,
                                                  "stands_in_for": None if target is None else target[2],
                                                  "slot_seed": None if target is None else target[1]})
            if top_id not in runs:
                continue
            if target is None:
                extra_runs.append(top_id)
            else:
                present.add((cell, target[1]))
                stand_ins.append({"run_id": top_id, "campaign": TOPUP_ROLE, "stands_in_for": target[2],
                                  "cell_id": cell, "slot_seed": target[1], "seed": seed, "split": "TRAIN"})
    # §2: the runs still lost, each with its split and reason
    still: list[dict[str, Any]] = []
    unaccepted = False
    fewer_lost = {str(e["lost_run_id"]): e for e in (fewer or {}).get("lost_runs", [])}
    for rid, (cell, seed, split) in sorted(lost.items()):
        if (cell, seed) in present:
            continue
        dev_entry = dev_runs.get(rid) if isinstance(dev_runs.get(rid), Mapping) else {}
        base = {"lost_run_id": rid, "split": split, "cell_id": cell, "seed": seed,
                "dev_status": dev_entry.get("status"), "dev_reason": dev_entry.get("reason")}
        if split == "SELECTION" and rid in fewer_lost:
            still.append({**fewer_lost[rid], **base})
        elif split == "TRAIN" and _train_run_lost(dev_entry):
            still.append({**base, "reason": G2_LOST_TRAIN_NO_TOPUP, "topup_campaign_read": topup_campaign_dir is not None})
        else:
            unaccepted = True
    by_cell = {c: sum(1 for r in runs.values() if r["cell_id"] == c) for c in G2_EXPECTED_CELLS}
    empty = [c for c, n in by_cell.items() if n == 0]
    reason = None
    if empty:
        reason = f"a load keeps no OPEN-DEV run: {empty} (G2 addendum §2.2)"
    if still and not unaccepted:
        keys[FEWER_SELECTION_RUNS_KEY] = {
            "flag": FEWER_SELECTION_RUNS, "record": FEWER_SELECTION_RUNS_RECORD, "addendum": G2_ADDENDUM,
            "lost_runs": still}
        keys["_accepted_missing"] = [f"{e['cell_id']}|{e['seed']}" for e in still]
    keys["stand_ins"] = stand_ins
    keys["extra_runs"] = sorted(extra_runs)
    keys["sources"] = sources
    keys["lost_run_traces_descriptive"] = {
        "gate": False, "note": G2_LOST_TRACE_NOTE,
        "runs": {rid: {"cell_id": cell, "seed": seed, "split": split,
                       "dev_status": (dev_runs.get(rid) or {}).get("status"),
                       "dev_reason": (dev_runs.get(rid) or {}).get("reason"),
                       **_lost_run_trace(campaign_dir, rid, dev_runs.get(rid) or {})}
                 for rid, (cell, seed, split) in sorted(lost.items()) if isinstance(dev_runs.get(rid), Mapping)},
    }
    return present, keys, reason


# --- G1-G7 evaluation entry point and the §4 decision (WP5 record §3-§4; item 14) -------------

GATES: Final = ("G1", "G2", "G3", "G4", "G5", "G6", "G7")
REPORT_SCHEMA: Final = "paper1-wp5-gates-v1"  # = analysis.main.pipeline_v4.WP5_DECISION_SCHEMA (wp5-contract reads it)
# attested files name their gate; the G3 dry-run file names "G3" (its support part comes from DEV rows)
ATTESTED_GATES: Final = ("G1", "G3", "G4", "G6", "G7")
G5_ABSTRACTION: Final = "Q1-state"
G5_OUTCOME_OF_DECISION: Final = {
    "ADEQUATE_IN_DECLARED_REGION": PASS,
    "NOT_ADEQUATE": FAIL,
    "INCONCLUSIVE": INCONCLUSIVE,
    "DIAGNOSTIC_ONLY_NOT_PREDICTIVE": NOT_EVALUATED,
}
G5_NOTE: Final = (
    "outcome read from the report whose SHA-256 was given; the full statistical re-verification recomputes the "
    "report from the DEV fit (analysis.main.pipeline_v4.verify_g5_selection_report_v4, any decision); "
    "analysis.main.evaluate.verify_selection_adequacy_report accepts only an ADEQUATE report and is not the "
    "G5 diagnostic's verifier (record 2 of 2026-12-07 §1.2)"
)
INCOMPLETE: Final = "INCOMPLETE"
UNSUPPORTED_SUPPORT_OR_TELEMETRY: Final = "UNSUPPORTED_SUPPORT_OR_TELEMETRY"
UNSUPPORTED_NO_ELIGIBLE_KERNEL: Final = "UNSUPPORTED_NO_ELIGIBLE_KERNEL"
NOT_FROZEN_G6: Final = "NOT_FROZEN_G6"
NOT_FROZEN_G4_OR_G7: Final = "NOT_FROZEN_G4_OR_G7"
NOT_FROZEN_GATE_INCONCLUSIVE: Final = "NOT_FROZEN_GATE_INCONCLUSIVE"
ELIGIBLE: Final = "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"
# Record 2 of 2026-12-07 §1 (signed; batch plan A4): technical & support validity (TSV) decides the
# freeze: G1-G4, G6, G7 of WP5 §3 plus an eligible kernel of select_service_family_v4 (step 1 or the
# Duan step 2; step 3 = no eligible kernel = no M3). G5 is computed as signed and reported as a
# diagnostic; UNSUPPORTED_G5_FAIL and NOT_FROZEN_G5_INCONCLUSIVE lapse as decisions (§1 table, WP5 §4
# :125, :126), as do the extra-seed collection and the 2 h wait (§1.6). Order (reviewer ruling
# 2026-12-08 Q7): TSV gates -> freeze FROZEN_WP5 -> G5 on the frozen contract -> G5 status in the receipt.
TSV_GATES: Final = ("G1", "G2", "G3", "G4", "G6", "G7")
ELIGIBLE_KERNEL_STEP: Final = "ELIGIBLE_KERNEL"
RECORD_2: Final = "docs/decisions/2026-12-07-paper1-pre-dev-analysis-amendment.md"
G5_ROLE: Final = "DIAGNOSTIC"
G5_DIAGNOSTIC_NOTE: Final = (
    "G5 is computed as signed (pre-DEV note §1 reading) and reported as a diagnostic (record 2 of 2026-12-07 "
    "§1.2); it never decides the freeze. It is computed only on the frozen FROZEN_WP5 contract, after the "
    "freeze, and its status is written into the model-freeze receipt (reviewer ruling 2026-12-08 Q7)"
)
G5_MODEL_B_ACTION: Final = (
    "G5 = FAIL with G1-G3 passing: open a separate Model B gate record (design §16) with the pre-declared "
    "primary improvement metric, on a G5 FAIL on repeated seeds or adjacent regimes (WP5 record §4 :125, kept "
    "by record 2 of 2026-12-07 §1.2); the FINAL M3 numbers carry the G5 label (§1.3, §1.4)"
)
_ACTIONS: Final = {
    INCOMPLETE: "evaluate the missing TSV gates and the eligible-kernel step; no decision before each has an outcome",
    UNSUPPORTED_SUPPORT_OR_TELEMETRY: (
        "status stays UNSUPPORTED; Q1-serial remains the baseline; the failing gate is reported as a limitation of "
        "measurement or support, not as evidence against request-level modelling; the Model B gate is not "
        "evaluated on this basis (WP5 record §4)"
    ),
    UNSUPPORTED_NO_ELIGIBLE_KERNEL: (
        "status stays UNSUPPORTED: select_service_family_v4 found no eligible kernel (step 3), so there is no M3; "
        "M3 is not scored on FINAL and H2 is reported as not tested (record 2 of 2026-12-07 §1.1)"
    ),
    NOT_FROZEN_G6: "not frozen; investigate finite-window and drift semantics; report (WP5 record §4)",
    NOT_FROZEN_G4_OR_G7: "not frozen; G4 (reduction) or G7 (blocking records) must pass before the freeze",
    NOT_FROZEN_GATE_INCONCLUSIVE: "not frozen; a TSV gate is INCONCLUSIVE (record 2 of 2026-12-07 §1.1); report it",
    ELIGIBLE: (
        "eligible only: fill F2-F5, F11, F15, F16, compute F17, and re-sign the WP5 record with the values and the "
        "code commit; status becomes FROZEN_WP5 only through that re-sign, never here. Then compute G5 on the "
        "frozen contract (pipeline_v4.g5_selection_report_v4) and write its status into the model-freeze receipt "
        "(record 2 of 2026-12-07 §1.2; reviewer ruling 2026-12-08 Q7)"
    ),
}


# Signed FEWER_SELECTION_RUNS record of 2026-12-09 §3 (F13): the WP5 inputs read from the DEV fit (eligible
# kernel) and from the G5 report carry the flag when a SELECTION run stays lost; absent otherwise.
FEWER_SELECTION_RUNS_KEY: Final = "fewer_selection_runs"


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def g5_from_selection_report(report_path: Path, expected_sha256: str) -> dict[str, Any]:
    """G5 from a SELECTION adequacy report of the Q1-state pipeline, bound by its SHA-256."""
    path = Path(report_path)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != expected_sha256:
        raise ValueError(f"{path}: SHA-256 {sha} does not match the expected {expected_sha256}")
    report = json.loads(data)
    if not isinstance(report, Mapping):
        raise ValueError(f"{path}: not a JSON object")  # noqa: TRY004 (malformed file)
    if report.get("pipeline_abstraction") != G5_ABSTRACTION:
        raise ValueError(f"{path}: pipeline_abstraction {report.get('pipeline_abstraction')!r}, expected 'Q1-state'")
    decision = report.get("adequacy_decision")
    if decision not in G5_OUTCOME_OF_DECISION:
        raise ValueError(f"{path}: unknown adequacy_decision {decision!r}")
    out = {"gate": "G5", "outcome": G5_OUTCOME_OF_DECISION[decision], "adequacy_decision": decision,
           "report_path": str(path), "report_sha256": sha, "note": G5_NOTE}
    if FEWER_SELECTION_RUNS_KEY in report:
        out[FEWER_SELECTION_RUNS_KEY] = report[FEWER_SELECTION_RUNS_KEY]  # signed record of 2026-12-09 §3
    return out


def attested_gate(gate: str, path: Path) -> dict[str, Any]:
    """An attested gate file ``{"gate", "outcome", "evidence": [...], "note"}`` with its SHA-256."""
    path = Path(path)
    sha = _file_sha256(path)
    body = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(body, Mapping):
        raise ValueError(f"{path}: not a JSON object")  # noqa: TRY004 (malformed file)
    if body.get("gate") != gate:
        raise ValueError(f"{path}: gate {body.get('gate')!r}, expected {gate!r}")
    if body.get("outcome") not in OUTCOMES:
        raise ValueError(f"{path}: outcome {body.get('outcome')!r} is not one of {list(OUTCOMES)}")
    evidence = body.get("evidence")
    if not isinstance(evidence, list):
        raise ValueError(f"{path}: evidence must be a list")  # noqa: TRY004 (malformed file)
    out = {"gate": gate, "outcome": body["outcome"], "evidence": list(evidence), "note": body.get("note"),
           "path": str(path), "sha256": sha}
    if body["outcome"] == NOT_EVALUATED:  # reviewer ruling 2026-12-14 item 52: the reason and the DEV fit it binds
        out["reason"] = body.get("reason")
        out["dev_fit_sha256"] = body.get("dev_fit_sha256")
    return out


# reviewer ruling 2026-12-14 item 52 (record 2 of 2026-12-07 §1.1): wp5-attest writes G3-dry-run and G6 as
# NOT_EVALUATED with this reason when the DEV fit evaluated kernel selection and no kernel is eligible
NO_ELIGIBLE_KERNEL_REASON: Final = "NO_ELIGIBLE_KERNEL"
NO_KERNEL_GATES: Final = ("G3", "G6")


def no_kernel_gates_of(attested: Mapping[str, Mapping[str, Any]], kernel: Mapping[str, Any] | None) -> list[str]:
    """The gates (G3, G6) whose attested file is NOT_EVALUATED for NO_ELIGIBLE_KERNEL, checked against the DEV fit
    given (``eligible_kernel_from_dev_fit``). Without a DEV fit (kernel selection not evaluated) none is returned:
    the gates stay NOT_EVALUATED and the decision INCOMPLETE. A NOT_EVALUATED file without that reason, or one bound
    to another DEV fit or to a fit with an eligible kernel, is refused (ValueError)."""
    out: list[str] = []
    for gate in NO_KERNEL_GATES:
        g = attested.get(gate)
        if g is None or g.get("outcome") != NOT_EVALUATED:
            continue
        if g.get("reason") != NO_ELIGIBLE_KERNEL_REASON:
            raise ValueError(f"{g.get('path')}: {gate} is NOT_EVALUATED without reason {NO_ELIGIBLE_KERNEL_REASON}")
        if kernel is None:
            continue
        if g.get("dev_fit_sha256") != kernel["dev_fit_sha256"]:
            raise ValueError(f"{g.get('path')}: {gate} {NO_ELIGIBLE_KERNEL_REASON} is bound to DEV fit "
                             f"{g.get('dev_fit_sha256')}, not to the --dev-fit given ({kernel['dev_fit_sha256']})")
        if kernel["eligible"] is not False:
            raise ValueError(f"{g.get('path')}: {gate} {NO_ELIGIBLE_KERNEL_REASON} but the DEV fit has an eligible "
                             "kernel")
        out.append(gate)
    return out


def g3_outcome(support: Mapping[str, Any], dry_run_outcome: str | None) -> str:
    """G3: FAIL without support at level 1; otherwise the attested dry run's outcome (PASS only if it passed)."""
    if int(support["max_supported_c_adm"]) < 1:
        return FAIL
    if dry_run_outcome is None:
        return NOT_EVALUATED
    if dry_run_outcome not in OUTCOMES:
        raise ValueError(f"G3 dry-run outcome {dry_run_outcome!r} is not one of {list(OUTCOMES)}")
    return dry_run_outcome


def _g5_diagnostic(full: Mapping[str, str]) -> dict[str, Any]:
    g5 = full["G5"]
    model_b = g5 == FAIL and all(full[g] == PASS for g in ("G1", "G2", "G3"))
    return {"gate": "G5", "outcome": g5, "role": G5_ROLE, "blocks": False, "model_b_gate_record": model_b,
            "action": G5_MODEL_B_ACTION if model_b else None, "note": G5_DIAGNOSTIC_NOTE, "record": RECORD_2}


def wp5_decision(outcomes: Mapping[str, str], *, eligible_kernel: bool | None = None,
                 no_kernel_gates: Sequence[str] = ()) -> dict[str, Any]:
    """WP5 record §4 as amended by record 2 of 2026-12-07 §1: TSV gates G1-G4, G6, G7 and the
    eligible-kernel step (``eligible_kernel``: ``True`` when ``select_service_family_v4`` returned a
    kernel, ``False`` when it did not, ``None`` when not evaluated). G5 is carried in ``g5_diagnostic``
    and never decides. A gate without an outcome is NOT_EVALUATED. Never ``FROZEN_WP5``.

    ``no_kernel_gates`` (reviewer ruling 2026-12-14 item 52): G3 / G6 attested NOT_EVALUATED for
    NO_ELIGIBLE_KERNEL (``no_kernel_gates_of``). With ``eligible_kernel`` False they are not missing (kernel
    selection was evaluated and found none: UNSUPPORTED unless an earlier rule applies); with ``None`` they
    stay missing (INCOMPLETE); with ``True`` the input is contradictory and refused."""
    full = {g: outcomes.get(g, NOT_EVALUATED) for g in GATES}
    bad = {g: o for g, o in full.items() if o not in OUTCOMES}
    if bad:
        raise ValueError(f"unknown gate outcome {bad}; allowed {list(OUTCOMES)}")
    if eligible_kernel is not None and not isinstance(eligible_kernel, bool):
        raise ValueError(f"eligible_kernel must be True, False or None, got {eligible_kernel!r}")
    nk = sorted(set(no_kernel_gates))
    if not set(nk) <= set(NO_KERNEL_GATES):
        raise ValueError(f"no_kernel_gates must be among G3, G6, got {nk}")
    if nk and eligible_kernel is True:
        raise ValueError(f"{nk} attested {NO_ELIGIBLE_KERNEL_REASON} but the DEV fit has an eligible kernel")
    excused = [g for g in nk if eligible_kernel is False and full[g] == NOT_EVALUATED]
    missing = [g for g in TSV_GATES if full[g] == NOT_EVALUATED and g not in excused]
    if eligible_kernel is None:
        missing.append(ELIGIBLE_KERNEL_STEP)
    inconclusive = [g for g in TSV_GATES if full[g] == INCONCLUSIVE]
    if missing:
        decision = INCOMPLETE
    elif FAIL in (full["G1"], full["G2"], full["G3"]):
        decision = UNSUPPORTED_SUPPORT_OR_TELEMETRY
    elif not eligible_kernel:
        decision = UNSUPPORTED_NO_ELIGIBLE_KERNEL
    elif full["G6"] == FAIL:
        decision = NOT_FROZEN_G6
    elif FAIL in (full["G4"], full["G7"]):
        decision = NOT_FROZEN_G4_OR_G7
    elif all(full[g] == PASS for g in TSV_GATES):
        decision = ELIGIBLE
    else:
        decision = NOT_FROZEN_GATE_INCONCLUSIVE
    out = {"decision": decision, "outcomes": full, "eligible_kernel": eligible_kernel, "missing_gates": missing,
           "inconclusive_gates": inconclusive if decision == NOT_FROZEN_GATE_INCONCLUSIVE else [],
           "not_passing_gates": [g for g in TSV_GATES if full[g] != PASS],
           "g5_diagnostic": _g5_diagnostic(full),
           "action": _ACTIONS[decision], "record": WP5_RECORD, "amended_by": RECORD_2, "status_set": None}
    if excused:  # item 52; absent otherwise (decision reports of the kernel path unchanged)
        out["not_evaluated_no_eligible_kernel"] = excused
    return out


DEV_FIT_SCHEMA: Final = "paper1-dev-fit-v4"  # = analysis.main.pipeline_v4.DEV_FIT_SCHEMA


def eligible_kernel_from_dev_fit(path: Path, expected_sha256: str) -> dict[str, Any]:
    """The eligible-kernel step from a ``dev-fit.json`` bound by its SHA-256: eligible iff the DEV fit
    holds a selection report (``select_service_family_v4`` returned a kernel; record 2 §1.1). Only the
    two fields are read here; the full verification is ``pipeline_v4.load_dev_fit``."""
    path = Path(path)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != expected_sha256:
        raise ValueError(f"{path}: SHA-256 {sha} does not match the expected {expected_sha256}")
    body = json.loads(data)
    if not isinstance(body, Mapping) or body.get("schema_version") != DEV_FIT_SCHEMA:
        raise ValueError(f"{path}: not a {DEV_FIT_SCHEMA} file")
    if "selection_report" not in body:
        raise ValueError(f"{path}: no selection_report key")
    sel = body["selection_report"]
    if sel is not None and not (isinstance(sel, Mapping) and isinstance(sel.get("winning_family"), str)):
        raise ValueError(f"{path}: selection_report is neither null nor a report with a winning_family")
    out = {"eligible": sel is not None, "winning_family": None if sel is None else sel["winning_family"],
           "dev_fit_path": str(path), "dev_fit_sha256": sha}
    provenance = body.get("provenance")
    if isinstance(provenance, Mapping) and FEWER_SELECTION_RUNS_KEY in provenance:
        out[FEWER_SELECTION_RUNS_KEY] = provenance[FEWER_SELECTION_RUNS_KEY]  # signed record of 2026-12-09 §3
    return out


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="WP5 G1-G7 evaluation and the section 4 decision (pre-FINAL gate).")
    parser.add_argument("--campaign-dir", type=Path, required=True)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--selection-adequacy-report", type=Path, default=None)
    # WP5 F3: count G3 support on the rows that fit this SELECTION-winning kernel (default: provisional)
    parser.add_argument("--winning-family", default=None)
    parser.add_argument("--expected-selection-adequacy-sha256", default=None)
    # record 2 of 2026-12-07 §1.1: the eligible-kernel step, read from the DEV fit
    parser.add_argument("--dev-fit", type=Path, default=None)
    parser.add_argument("--expected-dev-fit-sha256", default=None)
    for flag in ("--g1", "--g3-dry-run", "--g4", "--g6", "--g7"):
        parser.add_argument(flag, type=Path, default=None)
    # signed G2 addendum of 2026-12-09 (§1, §4): the replacement campaign (with its config, as fit_dev_v4 takes it)
    # and the top-up campaign whose COMPLETE runs G2 reads; without them G2 reads the DEV campaign only, as before
    parser.add_argument("--replacement-campaign-dir", type=Path, default=None)
    parser.add_argument("--replacement-campaign-config", type=Path, default=None)
    parser.add_argument("--topup-campaign-dir", type=Path, default=None)
    parser.add_argument(
        "--rehearsal", action="store_true",
        help="read a rehearsal campaign (output must be under ~/paper1-results/rehearsal/)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.out.exists() or args.out.is_symlink():
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    from analysis.preregistered.campaign_rows import (
        AssetRootMismatchError,
        allow_rehearsal_data,
        check_asset_root,
    )
    from paper1.nvidia_rehearsal import RehearsalError, analysis_guard

    gates: dict[str, Any] = {}
    try:
        analysis_guard(args.campaign_dir, rehearsal_flag=args.rehearsal, out=args.out)
        check_asset_root(args.campaign_dir, args.asset_root)
        if (args.replacement_campaign_dir is None) != (args.replacement_campaign_config is None):
            raise ValueError("--replacement-campaign-dir and --replacement-campaign-config go together")
        for extra in (args.replacement_campaign_dir, args.topup_campaign_dir):
            if extra is not None:
                analysis_guard(extra, rehearsal_flag=args.rehearsal, out=args.out)
        if (args.selection_adequacy_report is None) != (args.expected_selection_adequacy_sha256 is None):
            raise ValueError("--selection-adequacy-report and --expected-selection-adequacy-sha256 go together")
        if (args.dev_fit is None) != (args.expected_dev_fit_sha256 is None):
            raise ValueError("--dev-fit and --expected-dev-fit-sha256 go together")
        kernel = (None if args.dev_fit is None
                  else eligible_kernel_from_dev_fit(args.dev_fit, args.expected_dev_fit_sha256))
        if args.selection_adequacy_report is not None:
            gates["G5"] = g5_from_selection_report(args.selection_adequacy_report,
                                                   args.expected_selection_adequacy_sha256)
        attested = {"G1": args.g1, "G3": args.g3_dry_run, "G4": args.g4, "G6": args.g6, "G7": args.g7}
        read: dict[str, Any] = {}
        for gate, path in attested.items():
            if path is not None:
                read[gate] = attested_gate(gate, path)
                gates["G3_DRY_RUN" if gate == "G3" else gate] = read[gate]
        no_kernel = no_kernel_gates_of(read, kernel)  # item 52
    except (RehearsalError, AssetRootMismatchError, ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    # a load or integrity refusal after the guards is exit 2, never a decision (review I-2)
    extra_campaigns = {"replacement_campaign_dir": args.replacement_campaign_dir,
                       "replacement_campaign_config": args.replacement_campaign_config,
                       "topup_campaign_dir": args.topup_campaign_dir}
    try:
        if args.rehearsal:
            with allow_rehearsal_data():
                dev = dev_wp5_inputs(args.campaign_dir, args.asset_root, winning_family=args.winning_family,
                                     **extra_campaigns)
        else:
            dev = dev_wp5_inputs(args.campaign_dir, args.asset_root, winning_family=args.winning_family,
                                 **extra_campaigns)
    except (ValueError, OSError, KeyError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    gates["G2"] = dev["g2"]
    dry = gates.get("G3_DRY_RUN")
    gates["G3"] = {"gate": "G3", "support": dev["g3_support"], "dry_run": dry,
                   "outcome": g3_outcome(dev["g3_support"], None if dry is None else dry["outcome"])}
    gates.pop("G3_DRY_RUN", None)
    for gate in GATES:
        gates.setdefault(gate, {"gate": gate, "outcome": NOT_EVALUATED, "reason": "no input given"})
    outcomes = {g: str(gates[g]["outcome"]) for g in GATES}
    decision = wp5_decision(outcomes, eligible_kernel=None if kernel is None else kernel["eligible"],
                            no_kernel_gates=no_kernel)
    report = {
        "schema_version": REPORT_SCHEMA,
        "record": WP5_RECORD,
        "ledger_sha256": dev["ledger_sha256"],
        "asset_manifest_sha256": dev["asset_manifest_sha256"],
        "gates": {g: gates[g] for g in GATES},
        "outcomes": outcomes,
        "eligible_kernel": kernel,
        "decision": decision,
    }
    if args.rehearsal:
        report["rehearsal"] = True
        report["rehearsal_note"] = "REHEARSAL_NOT_EVIDENCE: never cited, never used for any decision"
    from paper1.nvidia_raw_evidence import write_once

    try:
        write_once(args.out, (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    except FileExistsError:
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    print(json.dumps({"out": str(args.out), "decision": decision["decision"], "outcomes": outcomes}, sort_keys=True))
    return 0 if decision["decision"] == ELIGIBLE else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
