"""Closed-loop mu_hat(16) capacity qualification of ``estimate`` (signed uniform-cap amendment B2).

lambda_cap := mu_hat(16) = D16 / tau16 (``nvidia_capacity_cl.mu16_from_trace``) from a closed-loop
k = 16 run per model and replicate, on the v4 label-free CAP-CAL TRAIN pool in a mark-balanced
order. The MIX1 marks of v4 all have the output cap 1 024, so the four marks that the order
balances are the four L values (64, 256, 1 024, 4 096).

- Order: blocks of 4 attempts, one prompt per mark, shuffled within the block with
  ``random.Random(seed)``. The replicate seed also decides each mark's prompt order: the mark's
  prompts are permuted with ``random.Random(f"{seed}|{mark}")`` and drawn in that order, with a new
  permutation on every pass, so that two replicates are independent draws (review of Task 5).
- Size: the run stops claiming attempts as soon as D16 >= n (``qualification_completions``), or at
  the attempt budget ceil(CAPACITY_QUALIFICATION_BUDGET_FACTOR x (n + 116)) (100 skipped
  completions + 16 for the drain; the factor covers the share of completions at c = 16; controller
  ruling P12 sets it to 2.0, R1 intent: never UNRESOLVED on a paid pod).
- Seeds 1101 and 1102 for replicates 1 and 2. ``replicates`` and ``qualification_completions``
  come from the signed ``[capacity_qualification]`` table via the runtime config (R5).
- A replicate is RESOLVED when the estimator runs, D16 >= n and the completion ratio of the run
  (completed / attempted; failed, cancelled and timed-out requests are not completions) is at
  least 0.99. Otherwise it is UNRESOLVED with the first ``reason`` in this order (D3, signed note
  2026-11-28 section 10): no admission-trace sidecar; evidence errors; a completion ratio below 0.99
  (``COMPLETION_RATIO_BELOW_099``); a running count that never reaches k (``NeverAtKError``:
  ``D16_BELOW_TARGET``, a capacity shortfall); any other estimator error (an unreplayable trace, a
  running count above k: ``TRACE_UNREPLAYABLE: <message>``); D16 < n (``D16_BELOW_TARGET``).
  Whenever the estimator raised, ``share_time_at_k`` is still read from the trace with
  ``share_time_at_c`` (None when that replay raises too), whatever the reason.
- Two replicates: relative difference |a - b| / mean(a, b); above 0.05 the report is
  CAPACITY_REPLICATES_DISAGREE; above 0.03 the next qualification size is 3 200.

The runtime part (``run_qualification_replicate``) drives the real ``NvidiaRuntime`` closed-loop
path and writes the run bundle with ``nvidia_campaign.write_run_bundle``, so the evidence under
``qualification/capacity-cl/<model>/rep<r>/`` has the files of a collect run.
"""

from __future__ import annotations

import json
import math
import random
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

QUALIFICATION_K = 16
QUALIFICATION_SKIP_COMPLETIONS = 100
QUALIFICATION_DRAIN_ALLOWANCE = 16
QUALIFICATION_SEEDS: tuple[int, ...] = (1101, 1102)
MIN_COMPLETION_RATIO = 0.99
REPLICATE_AGREEMENT_MAX = 0.05
REPLICATE_RESIZE_ABOVE = 0.03
QUALIFICATION_COMPLETIONS_RESIZED = 3200
CAPACITY_METHOD = "CLOSED_LOOP_MU16"
QUALIFICATION_STAGE = "CAP-QUAL"
# D4 R2 (erratum 2026-11-30 §2): how often the poller of the closed-loop stop reads the trace segment.
# The stop is late by at most this plus one read: at mu_hat(16) of a few req/s (pilot 3.7-6.0) well under
# one attempt, at the fake engine's 160-320 req/s about 3-7 attempts (D16 = n + at most 16 still holds).
TRACE_POLL_INTERVAL_S = 0.02
# Review round 2, item 2 (signed note §3.3: no unbounded wait): how long ``close`` waits for the poller.
POLLER_JOIN_TIMEOUT_S = 5.0
QUALIFICATION_DIRNAME = "capacity-cl"

STATUS_RESOLVED = "RESOLVED"
STATUS_UNRESOLVED = "UNRESOLVED"
STATUS_DISAGREE = "CAPACITY_REPLICATES_DISAGREE"

REASON_D16_SHORT = "D16_BELOW_TARGET"
REASON_RATIO = "COMPLETION_RATIO_BELOW_099"
REASON_TRACE = "TRACE_UNREPLAYABLE"
REASON_NO_TRACE = "ADMISSION_TRACE_NOT_CAPTURED"
REASON_RUN_FAILED = "QUALIFICATION_RUN_FAILED"
REASON_EVIDENCE = "RAW_EVIDENCE_INVALID"
REASON_RUN_STOPPED = "QUALIFICATION_RUN_STOPPED"
STOP_BUDGET = "BUDGET_CEILING_EXCEEDED"
STOP_UNSAFE = "UNSAFE_UNCONFIRMED_STOP"

CAPACITY_QUALIFICATION_CONFIG_MISSING = "CAPACITY_QUALIFICATION_CONFIG_MISSING"
CAPACITY_QUALIFICATION_CONFIG_INVALID = "CAPACITY_QUALIFICATION_CONFIG_INVALID"
# by controller ruling P12 (R1 intent: never UNRESOLVED on a paid pod); reviewer R1 had 1.5
CAPACITY_QUALIFICATION_BUDGET_FACTOR = 2.0
RUNTIME_KEYS = ("capacity_qualification_replicates", "capacity_qualification_completions")

# S6 closing capacity check (signed sample-size record 2026-12-04 §5, form (i)): two closed-loop k = 16
# replicates per model after its last FINAL run, under ``closing/`` only, compared with the opening value
# (the DEV capacity report the FINAL campaign binds). A difference above 5 % is reported, never acted on.
CLOSING_DIRNAME = "closing"
CLOSING_REPLICATES = 2
CLOSING_REPORT_SCHEMA = "paper1-nvidia-closing-capacity-v1"
CLOSING_REPORT_ABOVE = 0.05
CLOSING_ACTION = "NONE_DESCRIPTIVE"
# Record 1 of 2026-12-07 §2 (replaces pre-DEV note §3): the DEV opening runs replicates = 2, so S6 and the
# FINAL-start measurement pair both seeds; the headline ratio is mean(later) / mean(opening) over 1101 and 1102,
# and the per-seed ratios 1101/1101 and 1102/1102 are reported beside it.
CLOSING_PAIRED_SEEDS: tuple[int, ...] = QUALIFICATION_SEEDS
S6_OPENING_CAMPAIGN = {"main7b": "nvidia-campaign-v4-dev", "external3b": "nvidia-campaign-v4-dev-3b"}

# Record 1 of 2026-12-07 §9.4: the FINAL-start / DEV-opening capacity ratio per model. FINAL qualifies on
# itself (§9.1) with the DEV opening's workload, seeds and procedure; if the ratio (replicate means, §2)
# departs from 1 by more than the R4.12 threshold (``nvidia_calibration.HOST_IDENTITY_TOLERANCE``, 5 %),
# that model's FINAL block does not start. The ratio is never a rate: FINAL re-derives nothing (§9.3).
FINAL_START_REPORT_SCHEMA = "paper1-nvidia-final-start-capacity-v1"
FINAL_START_STOP_ABOVE = 0.05
FINAL_START_CONTINUE = "CONTINUE"
FINAL_START_STOP = "STOP_BEFORE_FINAL_BLOCK"


class CapacityQualificationConfigError(ValueError):
    """The runtime config has no signed replicate count or D16 target (``..._MISSING``), or a value
    that is not one (``..._INVALID``) (reviewer R5)."""


def capacity_qualification_from_runtime_config(runtime_cfg: Mapping[str, Any] | None) -> tuple[int, int]:
    """``(replicates, qualification_completions)`` from the runtime config; no default (R5)."""
    cfg = runtime_cfg if isinstance(runtime_cfg, Mapping) else {}
    missing = [key for key in RUNTIME_KEYS if key not in cfg]
    if missing:
        raise CapacityQualificationConfigError(
            f"{CAPACITY_QUALIFICATION_CONFIG_MISSING}: runtime config lacks {missing} "
            "(carried from the signed [capacity_qualification] table by init-campaign)"
        )
    replicates, completions = (cfg[key] for key in RUNTIME_KEYS)
    if type(replicates) is not int or replicates not in (1, len(QUALIFICATION_SEEDS)):
        raise CapacityQualificationConfigError(
            f"{CAPACITY_QUALIFICATION_CONFIG_INVALID}: capacity_qualification_replicates must be 1 or 2, "
            f"got {replicates!r}"
        )
    if type(completions) is not int or completions <= 0:
        raise CapacityQualificationConfigError(
            f"{CAPACITY_QUALIFICATION_CONFIG_INVALID}: capacity_qualification_completions must be a "
            f"positive int, got {completions!r}"
        )
    return replicates, completions


def qualification_attempt_budget(qualification_completions: int) -> int:
    """ceil(CAPACITY_QUALIFICATION_BUDGET_FACTOR x (n + 116)), in exact rational arithmetic."""
    n = int(qualification_completions)
    if n <= 0:
        raise ValueError("qualification_completions must be positive")
    total = n + QUALIFICATION_SKIP_COMPLETIONS + QUALIFICATION_DRAIN_ALLOWANCE
    return math.ceil(Fraction(CAPACITY_QUALIFICATION_BUDGET_FACTOR) * total)


def _check_pool(pool_by_mark: Mapping[str, Sequence[str]]) -> list[str]:
    if len(pool_by_mark) != 4:
        raise ValueError(f"the mark-balanced order needs the four marks, got {sorted(pool_by_mark)}")
    for mark, prompts in pool_by_mark.items():
        if not prompts:
            raise ValueError(f"mark {mark!r} has no prompt")
    return sorted(pool_by_mark)


def mark_balanced_order(pool_by_mark: Mapping[str, Sequence[str]], n_attempts: int, seed: int) -> list[str]:
    """Blocks of 4 (one prompt per mark, in sorted mark order), each shuffled with
    ``random.Random(seed)``. Each mark draws its prompts in a permutation made with
    ``random.Random(f"{seed}|{mark}")``, and a new permutation of the same generator on every
    pass, so the seed decides which prompts meet in a block. Truncated to ``n_attempts``."""
    marks = _check_pool(pool_by_mark)
    if n_attempts < 0:
        raise ValueError("n_attempts must be non-negative")
    rng = random.Random(seed)
    mark_rngs = {mark: random.Random(f"{seed}|{mark}") for mark in marks}
    passes: dict[str, list[str]] = {mark: [] for mark in marks}
    order: list[str] = []
    while len(order) < n_attempts:
        block = []
        for mark in marks:
            if not passes[mark]:
                permutation = list(pool_by_mark[mark])
                mark_rngs[mark].shuffle(permutation)
                passes[mark] = permutation[::-1]  # popped from the end: drawn in permutation order
            block.append(passes[mark].pop())
        rng.shuffle(block)
        order.extend(block)
    return order[:n_attempts]


def mark_balanced_reuse_factor(pool_by_mark: Mapping[str, Sequence[str]], order: Sequence[str]) -> float:
    """Draws per distinct prompt of the most reused mark in ``order`` (the attempts sent).

    1.0 or less means no prompt of any mark was sent twice.
    """
    marks = _check_pool(pool_by_mark)
    mark_by_prompt = {pid: mark for mark in marks for pid in pool_by_mark[mark]}
    draws = dict.fromkeys(marks, 0)
    for pid in order:
        draws[mark_by_prompt[pid]] += 1
    return max(draws[mark] / len(set(pool_by_mark[mark])) for mark in marks)


# ---- live D16 (the stop at D16 = n) ------------------------------------------------------------


class LiveD16Counter:
    """Incremental D16 of a growing admission-trace segment, with ``mu16_from_trace`` semantics.

    A step is a run of consecutive events with one ``monotonic_ns``; it is counted once the next
    step starts. The window opens at the step of the ``skip``-th completion (excluded). D16 only
    grows with the trace, and the final ``mu16_from_trace`` D16 is at least the live value: a
    completion with k running before its step is always inside the final window.
    """

    def __init__(self, *, k: int = QUALIFICATION_K, skip: int = QUALIFICATION_SKIP_COMPLETIONS) -> None:
        self.k, self.skip = k, skip
        self.d16 = 0
        self.completions = 0
        self._running: set[str] = set()
        self._step_ns: int | None = None
        self._before = 0
        self._deaths = 0

    def _close_step(self) -> None:
        if self._step_ns is None or not self._deaths:
            return
        window_open = self.completions >= self.skip
        self.completions += self._deaths
        if window_open and self._before == self.k:
            self.d16 += self._deaths
        self._deaths = 0

    def finish(self) -> int:
        """Count the last, still open step (end of the trace) and return D16."""
        self._close_step()
        return self.d16

    def feed(self, event: Mapping[str, Any]) -> None:
        t_ns = event.get("monotonic_ns")
        if t_ns != self._step_ns:
            self._close_step()
            self._step_ns, self._before, self._deaths = t_ns, len(self._running), 0
        kind, rid = event.get("event_kind"), event.get("engine_request_id")
        if kind in ("FIRST_SCHEDULED", "READMITTED"):
            self._running.add(str(rid))
        elif kind in ("PREEMPTED", "COMPLETED", "CANCELLED", "FAILED"):
            was_running = str(rid) in self._running
            self._running.discard(str(rid))
            if kind == "COMPLETED" and was_running:
                self._deaths += 1


class TraceTailStop:
    """Stop predicate: true once the live D16 of the run's trace segment is at least ``target``.

    D4 R2 (erratum 2026-11-30 §2, the closed-loop clause of R-D4.1): the predicate is called under the
    runtime's ``next_idx_lock`` before each slot claims its next attempt, between a completion and the
    next send, so it reads memory only. A poller thread (``start``) reads the segment as it grows every
    ``interval_s`` and publishes D16; ``close`` stops and joins it and reads the segment a last time.
    The stop is therefore late by at most one interval plus one read: a few extra attempts at
    mu_hat(16). The rule is unchanged (D16 >= target, ``LiveD16Counter`` semantics), and mu_hat(16) is
    still computed from the full trace after the run.

    ``segment_mark`` returns the collector's mark of the run (``source_path``, ``byte_offset``) or
    None; before the mark exists, or without one, the predicate is false (the run then ends at its
    attempt budget). A read problem (OSError, ValueError, TypeError) is counted in ``read_errors`` and
    keeps the run going, as before; ``read_errors`` now counts failed polls (one per interval, plus the
    final read), not failed claims. Any other error of the poller is raised by the next call of the
    predicate (as it was raised by the predicate before) and by ``raise_poller_error``. On the caller's
    thread (the final read in ``close``) only ``Exception`` is caught: a terminating signal there
    propagates unchanged. ``close`` waits at most ``join_timeout_s`` for the poller; if it is still
    reading then, the final read is skipped and ``poller_join_timed_out`` is set.
    """

    def __init__(self, segment_mark: Callable[[], Mapping[str, Any] | None], target: int, *,
                 interval_s: float = TRACE_POLL_INTERVAL_S, join_timeout_s: float = POLLER_JOIN_TIMEOUT_S) -> None:
        self._segment_mark = segment_mark
        self.target = int(target)
        self.interval_s = float(interval_s)
        self.join_timeout_s = float(join_timeout_s)
        self.poller_join_timed_out = False
        self.counter = LiveD16Counter()  # written by the poller only (or by ``close`` after the join)
        self._path: Path | None = None
        self._offset = 0
        self._partial = b""
        self.read_errors = 0  # failed polls (per interval and the final read), not failed claims
        self._d16 = 0  # the published D16: one int, read by the predicate without a lock
        self.d16_at_stop = 0  # the D16 the last call of the predicate compared (live_stop.d16_at_stop)
        self._error: BaseException | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _poll(self) -> None:
        """One read of the segment from the last offset (the poller's file I/O)."""
        if self._path is None:
            mark = self._segment_mark()
            if not mark or "source_path" not in mark:
                return
            self._path, self._offset = Path(str(mark["source_path"])), int(mark.get("byte_offset", 0))
        with self._path.open("rb") as handle:
            handle.seek(self._offset)
            data = handle.read()
        self._offset += len(data)
        data = self._partial + data
        lines = data.split(b"\n")
        self._partial = lines.pop()
        for line in lines:
            if line.strip():
                self.counter.feed(json.loads(line))

    def _read_once(self) -> None:
        """One poll; also the final read on the caller's thread, so a signal (BaseException) propagates."""
        try:
            self._poll()
        except (OSError, ValueError, TypeError):
            self.read_errors += 1
        except Exception as exc:  # noqa: BLE001 - surfaced by the predicate and raise_poller_error
            self._error = exc
        self._d16 = self.counter.d16

    def _run(self) -> None:
        try:
            while self._error is None and not self._stop_event.is_set():
                self._read_once()
                self._stop_event.wait(self.interval_s)
        except BaseException as exc:  # noqa: BLE001 - the poller thread must never die silently
            self._error = exc

    def start(self) -> None:
        """Start the poller (once, with the run)."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="paper1-trace-tail-stop", daemon=True)
        self._thread.start()

    def close(self) -> None:
        """Stop and join the poller, then read the segment a last time (nothing is missed). Idempotent."""
        thread = self._thread
        if thread is None:
            return
        self._stop_event.set()
        thread.join(self.join_timeout_s)
        self._thread = None
        if thread.is_alive():
            # still inside a read: a final read here would race it, so the published D16 stands
            self.poller_join_timed_out = True
            print(
                f"WARNING: trace-tail stop poller did not stop within {self.join_timeout_s:g} s "
                "(trace read blocked); final read skipped",
                file=sys.stderr,
            )
            return
        if self._error is None:
            self._read_once()

    def raise_poller_error(self) -> None:
        """Raise the poller's error, if any (after the run, so that none goes unseen)."""
        if self._error is not None:
            raise RuntimeError(f"trace-tail stop poller failed: {self._error!r}") from self._error

    def __call__(self) -> bool:
        if self._error is not None:
            self.raise_poller_error()
        d16 = self._d16
        self.d16_at_stop = d16
        return d16 >= self.target


def live_stop_record(stop: TraceTailStop) -> dict[str, Any]:
    """``warmup_plan.live_stop`` of a qualification bundle: the keys it always had, plus
    ``poller_join_timed_out`` only when the poller's join timed out (review round 2, item 2)."""
    record: dict[str, Any] = {"d16_at_stop": stop.d16_at_stop, "read_errors": stop.read_errors}
    if stop.poller_join_timed_out:
        record["poller_join_timed_out"] = True
    return record


# ---- evaluation ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class QualificationRequest:
    campaign_id: str
    model_id: str
    replicate: int
    seed: int
    qualification_completions: int
    attempt_budget: int
    prompts: tuple[Mapping[str, Any], ...]  # the mark-balanced order, one row per attempt
    out_dir: Path


@dataclass(frozen=True)
class QualificationRunResult:
    run_id: str
    attempted: int
    completed: int
    bundle_sha256: str | None
    trace_events: Sequence[Mapping[str, Any]] | None
    trace_problem: str | None
    run_status: str
    run_reason: str
    stopped_early: bool
    evidence_errors: tuple[str, ...] = ()
    unsafe_unconfirmed_stop: bool = False
    unconfirmed_stop_reason: str | None = None


class QualificationStopped(Exception):
    """A replicate ended on the budget ceiling or with an unconfirmed stop (final review item 2).

    No further replicate runs. ``entries`` (the stopped replicate last, UNRESOLVED) and their
    ``aggregate`` (UNRESOLVED) are written to ``capacity-<model>.json`` by the caller, which then
    raises ``signal`` (``BudgetExceededError`` or ``UnconfirmedStopError``) so that estimate's
    outer handler and the L8/L9 stop handling run.
    """

    def __init__(self, entries: list[dict[str, Any]], aggregate: dict[str, Any], signal: BaseException) -> None:
        super().__init__(str(signal))
        self.entries = entries
        self.aggregate = aggregate
        self.signal = signal


def outcome_unsafe_stop(outcome: Mapping[str, Any]) -> tuple[bool, str | None]:
    """Whether a runtime outcome ended with an unconfirmed stop, and its reason (read as collect does)."""
    unsafe = outcome.get("unsafe_unconfirmed_stop") is True or outcome.get("stop_confirmed") is False
    reason = outcome.get("unconfirmed_stop_reason") if unsafe else None
    return unsafe, (str(reason) if reason else None)


def _replicate_stop_signal(result: QualificationRunResult) -> tuple[str, BaseException] | None:
    """``(kind, exception to raise)`` when the replicate ended the stage, else None."""
    from paper1.nvidia_runtime import BudgetExceededError, UnconfirmedStopError

    where = f"capacity qualification run {result.run_id} ({result.run_status} {result.run_reason})"
    if result.unsafe_unconfirmed_stop:
        reason = result.unconfirmed_stop_reason or STOP_UNSAFE
        return STOP_UNSAFE, UnconfirmedStopError(
            f"{where}: unconfirmed stop ({reason})",
            stop_confirmed=False, engine_quiescence_confirmed=False,
            unsafe_unconfirmed_stop=True, unconfirmed_stop_reason=reason,
        )
    if result.run_reason == STOP_BUDGET:
        return STOP_BUDGET, BudgetExceededError(f"{where}: budget ceiling exceeded")
    return None


def _finite_or_none(value: Any) -> float | None:
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def evaluate_replicate(
    request: QualificationRequest, result: QualificationRunResult, *, reuse_factor: float
) -> dict[str, Any]:
    """The replicate entry of ``capacity-<model>.json`` (reviewer R1, R2; ruling P10)."""
    from paper1.nvidia_capacity_cl import NeverAtKError, mu16_from_trace, share_time_at_c

    attempted, completed = int(result.attempted), int(result.completed)
    ratio = completed / attempted if attempted > 0 else 0.0
    entry: dict[str, Any] = {
        "replicate": int(request.replicate),
        "seed": int(request.seed),
        "run_id": result.run_id,
        "status": STATUS_UNRESOLVED,
        "reason": None,
        "qualification_completions": int(request.qualification_completions),
        "attempt_budget": int(request.attempt_budget),
        "attempted_requests": attempted,
        "completed_requests": completed,
        "completion_ratio": ratio,
        "stopped_early": bool(result.stopped_early),
        "reuse_factor": round(float(reuse_factor), 6),
        "d16": None, "tau16_s": None, "mu16_rps": None, "completions": None,
        "window_start_ns": None, "window_end_ns": None,
        "share_completions_at_k": None, "share_time_at_k": None,
        "mu16_first_half_rps": None, "mu16_second_half_rps": None,
        "halves_relative_diff": None, "halves_note": None,
        "run_status": result.run_status,
        "run_reason": result.run_reason,
        "evidence_sha256": result.bundle_sha256,
    }
    if result.trace_events is None:
        entry["reason"] = f"{REASON_NO_TRACE}: {result.trace_problem or 'no admission-trace sidecar'}"
        return entry
    est = None
    replay_error: ValueError | None = None
    try:
        est = mu16_from_trace(
            result.trace_events, k=QUALIFICATION_K, skip_first_completions=QUALIFICATION_SKIP_COMPLETIONS
        )
    except ValueError as exc:
        replay_error = exc
    if est is not None:
        entry.update({
            "d16": int(est.d16),
            "tau16_s": float(est.tau16_s),
            "mu16_rps": float(est.mu16_rps),
            "completions": int(est.completions),
            "window_start_ns": int(est.window_start_ns),
            "window_end_ns": int(est.window_end_ns),
            "share_completions_at_k": float(est.share_completions_at_k),
            "share_time_at_k": float(est.share_time_at_k),
            "mu16_first_half_rps": _finite_or_none(est.mu16_first_half_rps),
            "mu16_second_half_rps": _finite_or_none(est.mu16_second_half_rps),
            "halves_relative_diff": _finite_or_none(est.halves_relative_diff),
            "halves_note": est.halves_note,
        })
    if est is None:
        # Final review item 6: whenever the replay failed, the share of time at k is still read from the
        # trace (a separate replay with no cap on the running count); None when that replay raises too.
        with suppress(ValueError):
            entry["share_time_at_k"] = float(share_time_at_c(result.trace_events, QUALIFICATION_K))
    if result.evidence_errors:
        entry["reason"] = f"{REASON_EVIDENCE}: " + ",".join(result.evidence_errors[:8])
    elif ratio < MIN_COMPLETION_RATIO:
        entry["reason"] = REASON_RATIO
    elif isinstance(replay_error, NeverAtKError):
        entry["reason"] = REASON_D16_SHORT
    elif replay_error is not None:
        entry["reason"] = f"{REASON_TRACE}: {replay_error}"
    elif est.d16 < request.qualification_completions:
        entry["reason"] = REASON_D16_SHORT
    elif not math.isfinite(est.mu16_rps) or est.mu16_rps <= 0:
        entry["reason"] = f"{REASON_TRACE}: mu16 is not positive"
    else:
        entry["status"] = STATUS_RESOLVED
    return entry


def relative_difference(a: float, b: float) -> float:
    mean = (a + b) / 2.0
    return 0.0 if mean == 0 else abs(a - b) / mean


def aggregate_replicates(entries: Sequence[Mapping[str, Any]], *, qualification_completions: int) -> dict[str, Any]:
    """Report-level status, lambda_cap_hat, replicate difference and next qualification size."""
    if not entries:
        raise ValueError("no replicate")
    if any(e.get("status") != STATUS_RESOLVED for e in entries):
        return {"status": STATUS_UNRESOLVED, "lambda_cap_hat_rps": None,
                "replicate_relative_diff": None, "next_qualification_completions": None}
    mus = [float(e["mu16_rps"]) for e in entries]
    lam = sum(mus) / len(mus)
    if len(mus) == 1:
        # no replicate difference to act on: the next qualification keeps the size (fix round 1)
        return {"status": STATUS_RESOLVED, "lambda_cap_hat_rps": lam,
                "replicate_relative_diff": None, "next_qualification_completions": int(qualification_completions)}
    diff = relative_difference(mus[0], mus[1])
    return {
        "status": STATUS_DISAGREE if diff > REPLICATE_AGREEMENT_MAX else STATUS_RESOLVED,
        "lambda_cap_hat_rps": lam,
        "replicate_relative_diff": diff,
        "next_qualification_completions": (
            QUALIFICATION_COMPLETIONS_RESIZED if diff > REPLICATE_RESIZE_ABOVE else int(qualification_completions)
        ),
    }


def mark_of(item: Mapping[str, Any]) -> str:
    return f"{int(item['l_bin'])}x{int(item['output_tokens_max'])}"


def ordered_prompts(pool: Sequence[Mapping[str, Any]], n_attempts: int, seed: int) -> tuple[
    tuple[dict[str, Any], ...], dict[str, list[str]]
]:
    """The pool rows in mark-balanced order (one per attempt) and the pool by mark."""
    by_mark: dict[str, list[str]] = {}
    rows: dict[str, Mapping[str, Any]] = {}
    for item in pool:
        pid = str(item["prompt_id"])
        by_mark.setdefault(mark_of(item), []).append(pid)
        rows.setdefault(pid, item)
    order = mark_balanced_order(by_mark, n_attempts, seed)
    prompts = tuple(
        {
            "prompt_id": pid,
            "prompt_text": str(rows[pid]["prompt_text"]),
            "input_tokens": int(rows[pid]["input_tokens"]),
            "output_tokens_max": int(rows[pid]["output_tokens_max"]),
            "generation_mode": "NATURAL_EOS",
        }
        for pid in order
    )
    return prompts, by_mark


def run_qualification(
    *,
    campaign_id: str,
    model_id: str,
    pool: Sequence[Mapping[str, Any]],
    replicates: int,
    qualification_completions: int,
    qual_dir: Path,
    runner: Callable[[QualificationRequest], QualificationRunResult],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run every replicate (each one, also after an UNRESOLVED one) and aggregate them.

    A replicate that returns PARTIAL with BUDGET_CEILING_EXCEEDED, or with an unconfirmed stop, is
    UNRESOLVED (``QUALIFICATION_RUN_STOPPED: <kind>``) and ends the loop: ``QualificationStopped``
    carries the entries so far (final review item 2). A runner exception other than a budget stop, a stop or ownership signal (``OwnershipError``,
    ``ProcessStopError``, ``UnconfirmedStopError`` included) or an interrupt makes that replicate
    UNRESOLVED (``QUALIFICATION_RUN_FAILED``); estimate never crashes on it. The others reach
    estimate's outer handler and the L4/L8/L9 stop handling.
    """
    from paper1.nvidia_runtime import BudgetExceededError, OwnershipError, ProcessStopError

    budget = qualification_attempt_budget(qualification_completions)
    model_dir = Path(qual_dir) / QUALIFICATION_DIRNAME / model_id
    entries: list[dict[str, Any]] = []
    for replicate, seed in enumerate(QUALIFICATION_SEEDS[:replicates], start=1):
        prompts, by_mark = ordered_prompts(pool, budget, seed)
        request = QualificationRequest(
            campaign_id=campaign_id, model_id=model_id, replicate=replicate, seed=seed,
            qualification_completions=int(qualification_completions), attempt_budget=budget,
            prompts=prompts, out_dir=model_dir / f"rep{replicate}",
        )
        try:
            result = runner(request)
        except (BudgetExceededError, OwnershipError, ProcessStopError, KeyboardInterrupt):
            raise  # stop, ownership and budget signals are not replicate outcomes
        except Exception as exc:  # noqa: BLE001 - the replicate records why it failed
            entries.append({
                "replicate": replicate, "seed": seed, "status": STATUS_UNRESOLVED,
                "reason": f"{REASON_RUN_FAILED}: {type(exc).__name__}: {str(exc)[:500]}",
                "qualification_completions": int(qualification_completions), "attempt_budget": budget,
                "attempted_requests": None, "completed_requests": None, "completion_ratio": None,
                "reuse_factor": None, "d16": None, "tau16_s": None, "mu16_rps": None, "completions": None,
                "share_completions_at_k": None, "share_time_at_k": None, "mu16_first_half_rps": None,
                "mu16_second_half_rps": None, "halves_relative_diff": None, "halves_note": None,
                "evidence_sha256": None,
            })
            continue
        sent = [str(row["prompt_id"]) for row in prompts[: max(0, int(result.attempted))]]
        entry = evaluate_replicate(request, result, reuse_factor=mark_balanced_reuse_factor(by_mark, sent))
        stop = _replicate_stop_signal(result)
        if stop is not None:
            kind, signal = stop
            prior = entry.get("reason")
            entry["status"] = STATUS_UNRESOLVED
            entry["reason"] = f"{REASON_RUN_STOPPED}: {kind}" + (f"; {prior}" if prior else "")
            entries.append(entry)
            raise QualificationStopped(
                entries, aggregate_replicates(entries, qualification_completions=qualification_completions), signal
            )
        entries.append(entry)
    return entries, aggregate_replicates(entries, qualification_completions=qualification_completions)


def build_capacity_report_v3(
    *,
    model_id: str,
    entries: Sequence[Mapping[str, Any]],
    aggregate: Mapping[str, Any],
    qualification_completions: int,
    source_sha256: str,
    config_sha256: str,
    runtime_sha256: str,
    raw_file_inventory: Mapping[str, str] | None,
) -> Any:
    """A ``paper1-nvidia-capacity-v3`` CapacityReport with its evidence digest."""
    from dataclasses import replace

    from paper1.nvidia_calibration import CAPACITY_SCHEMA_V3, CapacityReport
    from paper1.nvidia_evidence import canonical_sha256, capacity_report_payload

    lam = aggregate.get("lambda_cap_hat_rps")
    diff = aggregate.get("replicate_relative_diff")
    next_n = aggregate.get("next_qualification_completions")
    provisional = CapacityReport(
        model_id=model_id,
        status=str(aggregate["status"]),
        initial_r0=0.0,
        lambda_cap_hat=float(lam) if lam is not None else None,
        bracket=None,
        probe_count=0,
        probes=(),
        evidence_sha256="",
        source_sha256=source_sha256,
        config_sha256=config_sha256,
        runtime_sha256=runtime_sha256,
        raw_file_inventory=dict(raw_file_inventory) if raw_file_inventory else None,
        schema_version=CAPACITY_SCHEMA_V3,
        method=CAPACITY_METHOD,
        replicates=tuple(dict(e) for e in entries),
        replicate_relative_diff=float(diff) if diff is not None else None,
        qualification_completions=int(qualification_completions),
        next_qualification_completions=int(next_n) if next_n is not None else None,
    )
    return replace(provisional, evidence_sha256=canonical_sha256(capacity_report_payload(provisional)))


def with_check_probe(report: Any, evaluation: Any) -> Any:
    """The v3 report with the X1 check probe recorded in ``probes`` and a new evidence digest.

    Signed uniform-cap amendment X1 (2026-11-25): the probe is evidence, never a verdict on the
    qualification, so the status and lambda_cap_hat are unchanged.
    """
    from dataclasses import replace

    from paper1.nvidia_calibration import CAPACITY_SCHEMA_V3
    from paper1.nvidia_evidence import canonical_sha256, capacity_report_payload

    if report.schema_version != CAPACITY_SCHEMA_V3 or report.status != "RESOLVED" or report.probes:
        raise ValueError("a check probe is recorded once, on a RESOLVED paper1-nvidia-capacity-v3 report")
    probes = (*report.probes, evaluation)
    provisional = replace(report, probes=probes, probe_count=len(probes), evidence_sha256="")
    return replace(provisional, evidence_sha256=canonical_sha256(capacity_report_payload(provisional)))


def _positive_or_none(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


def _resolved_mu_by_seed(entries: Sequence[Mapping[str, Any]], *, require_resolved: bool) -> dict[int, float]:
    """seed -> positive mu_hat(16) of each replicate (RESOLVED only when ``require_resolved``)."""
    out: dict[int, float] = {}
    for entry in entries:
        if not isinstance(entry, Mapping) or "seed" not in entry:
            continue
        if require_resolved and entry.get("status") != STATUS_RESOLVED:
            continue
        mu = _positive_or_none(entry.get("mu16_rps"))
        if mu is not None:
            out[int(entry["seed"])] = mu
    return out


def paired_replicate_ratio(
    opening_by_seed: Mapping[int, float], later_by_seed: Mapping[int, float]
) -> tuple[float | None, list[dict[str, Any]]]:
    """Record 1 of 2026-12-07 §2: (headline ratio, per-seed pairs) of a later measurement against the opening.

    Pure. Each seed of ``CLOSING_PAIRED_SEEDS`` with a positive mu_hat(16) on both sides is a pair
    ``{"seed", "opening_mu16_rps", "later_mu16_rps", "ratio"}`` (later / opening, reported beside the
    headline). The headline is mean(later) / mean(opening) over the replicate means of both seeds; it is
    None unless both seeds are paired (the record pairs both, so one pair alone gives no headline).
    """
    pairs: list[dict[str, Any]] = []
    for seed in CLOSING_PAIRED_SEEDS:
        o_mu, l_mu = opening_by_seed.get(seed), later_by_seed.get(seed)
        if o_mu is None or l_mu is None:
            continue
        pairs.append({"seed": int(seed), "opening_mu16_rps": o_mu, "later_mu16_rps": l_mu, "ratio": l_mu / o_mu})
    if len(pairs) != len(CLOSING_PAIRED_SEEDS):
        return None, pairs
    opening_mean = sum(p["opening_mu16_rps"] for p in pairs) / len(pairs)
    later_mean = sum(p["later_mu16_rps"] for p in pairs) / len(pairs)
    return later_mean / opening_mean, pairs


def build_closing_check_report(
    *,
    model_id: str,
    opening: Mapping[str, Any],
    opening_sha256: str,
    entries: Sequence[Mapping[str, Any]],
    aggregate: Mapping[str, Any],
    qualification_completions: int,
) -> dict[str, Any]:
    """The S6 closing capacity report ``closing/capacity-closing-<model>.json`` (sample-size record §5).

    Pure. ``opening`` is the opening capacity report (``paper1-nvidia-capacity-v3`` dict). ``paired``
    lists each seed with a positive mu_hat(16) in both the opening and a RESOLVED closing replicate, with
    its per-seed ``ratio`` (closing / opening) and ``relative_change`` (ratio - 1).

    Record 1 of 2026-12-07 §2 (replaces pre-DEV note §3, "the 1101 pair only"): the headline ``ratio`` is
    the ratio of the replicate means, mean(closing 1101, 1102) / mean(opening 1101, 1102), from
    ``paired_replicate_ratio``; ``relative_change`` is ratio - 1; both are None unless both seeds are
    paired. ``reported_above_5pct`` is |relative_change| > 0.05. ``relative_change_lambda_vs_opening`` is
    descriptive only: the closing lambda_cap_hat against the opening lambda_cap_hat, None when either is
    unresolved. ``action`` is always ``NONE_DESCRIPTIVE``: the check is reported, never acted on.
    """
    opening_reps = [
        {"seed": int(rep["seed"]), "mu16_rps": rep.get("mu16_rps")}
        for rep in opening.get("replicates") or () if isinstance(rep, Mapping) and "seed" in rep
    ]
    opening_lam = _positive_or_none(opening.get("lambda_cap_hat_rps"))
    ratio, pairs = paired_replicate_ratio(
        _resolved_mu_by_seed(opening_reps, require_resolved=False),
        _resolved_mu_by_seed(entries, require_resolved=True),
    )
    paired = [
        {"seed": p["seed"], "opening_mu16_rps": p["opening_mu16_rps"], "closing_mu16_rps": p["later_mu16_rps"],
         "ratio": p["ratio"], "relative_change": p["ratio"] - 1.0}
        for p in pairs
    ]
    status = str(aggregate["status"])
    closing_lam = _positive_or_none(aggregate.get("lambda_cap_hat_rps"))
    headline = None if ratio is None else ratio - 1.0
    lambda_change = (
        (closing_lam - opening_lam) / opening_lam
        if opening_lam is not None and closing_lam is not None and status != STATUS_UNRESOLVED
        else None
    )
    return {
        "schema": CLOSING_REPORT_SCHEMA,
        "model_id": str(model_id),
        "protocol": {
            "k": QUALIFICATION_K,
            "seeds": list(QUALIFICATION_SEEDS[:CLOSING_REPLICATES]),
            "qualification_completions": int(qualification_completions),
            "method": CAPACITY_METHOD,
            "pool_split": "TRAIN",
        },
        "opening": {"capacity_sha256": str(opening_sha256), "lambda_cap_hat_rps": opening_lam,
                    "replicates": opening_reps},
        "closing": {"replicates": [dict(e) for e in entries], "aggregate": dict(aggregate)},
        "paired": paired,
        "paired_seeds": list(CLOSING_PAIRED_SEEDS),
        "pairing": "REPLICATE_MEANS",
        "ratio": ratio,
        "relative_change": headline,
        "reported_above_5pct": headline is not None and abs(headline) > CLOSING_REPORT_ABOVE,
        "relative_change_lambda_vs_opening": lambda_change,
        "action": CLOSING_ACTION,
        "status": status,
    }


def build_final_start_check_report(
    *,
    model_id: str,
    opening: Mapping[str, Any],
    opening_sha256: str,
    entries: Sequence[Mapping[str, Any]],
    aggregate: Mapping[str, Any],
    qualification_completions: int,
) -> dict[str, Any]:
    """Record 1 of 2026-12-07 §9.4: the FINAL-start capacity check of one model. Pure.

    ``opening`` is the DEV opening capacity report (``paper1-nvidia-capacity-v3`` dict, the verbatim DEV
    copy the FINAL campaign binds); ``entries`` / ``aggregate`` are FINAL's own qualification replicates
    (seeds 1101, 1102). The ratio is FINAL-start / DEV-opening on the replicate means, with the per-seed
    ratios beside it (§2, ``paired_replicate_ratio``). ``final_block_may_start`` is true only when the
    ratio exists and |ratio - 1| <= 0.05 (R4.12: "FINAL may start only if" the new value is within 5 %);
    otherwise ``decision`` is ``STOP_BEFORE_FINAL_BLOCK`` and the stop is reported. The ratio is reported
    descriptively beside S6; it never enters the scenario freeze, rho_nom or a schedule (§9.3), and S7 is
    unchanged.
    """
    opening_reps = [
        {"seed": int(rep["seed"]), "mu16_rps": rep.get("mu16_rps")}
        for rep in opening.get("replicates") or () if isinstance(rep, Mapping) and "seed" in rep
    ]
    ratio, pairs = paired_replicate_ratio(
        _resolved_mu_by_seed(opening_reps, require_resolved=False),
        _resolved_mu_by_seed(entries, require_resolved=True),
    )
    within = ratio is not None and abs(ratio - 1.0) <= FINAL_START_STOP_ABOVE
    if ratio is None:
        reason = "NO_RATIO: both seeds 1101 and 1102 need a positive mu_hat(16) in the DEV opening and a RESOLVED FINAL replicate"
    elif within:
        reason = None
    else:
        reason = f"FINAL_START_CAPACITY_RATIO_OUTSIDE_5PCT: ratio {ratio:.6f}"
    return {
        "schema": FINAL_START_REPORT_SCHEMA,
        "model_id": str(model_id),
        "protocol": {
            "k": QUALIFICATION_K,
            "seeds": list(QUALIFICATION_SEEDS),
            "qualification_completions": int(qualification_completions),
            "method": CAPACITY_METHOD,
            "pool": "CAPACITY_MEASUREMENT (the DEV opening workload, record 1 §9.1)",
        },
        "opening": {"capacity_sha256": str(opening_sha256),
                    "lambda_cap_hat_rps": _positive_or_none(opening.get("lambda_cap_hat_rps")),
                    "replicates": opening_reps},
        "final_start": {"replicates": [dict(e) for e in entries], "aggregate": dict(aggregate)},
        "paired": [
            {"seed": p["seed"], "opening_mu16_rps": p["opening_mu16_rps"],
             "final_start_mu16_rps": p["later_mu16_rps"], "ratio": p["ratio"]}
            for p in pairs
        ],
        "paired_seeds": list(CLOSING_PAIRED_SEEDS),
        "pairing": "REPLICATE_MEANS",
        "ratio": ratio,
        "threshold": FINAL_START_STOP_ABOVE,
        "final_block_may_start": within,
        "decision": FINAL_START_CONTINUE if within else FINAL_START_STOP,
        "reason": reason,
        "enters_scenario_freeze": False,
    }


# Reviewer ruling 2026-12-08 (second) Q17/Q19 and Q22 d: FINAL v4 and the DEV top-up qualify on themselves per
# model (``qualify --model``), immediately before that model's block. The replicate evidence goes under
# ``qualification/start-check/capacity-cl/<model>/rep<r>/``; the report is the file named here.
START_CHECK_DIRNAME = "start-check"
START_CHECK_ROLES = ("FINAL", "TOPUP", "REPLACEMENT")
_START_CHECK_REPORT_NAMES = {"FINAL": "final-start-capacity-{model}.json", "TOPUP": "topup-start-capacity-{model}.json",
                             "REPLACEMENT": "replacement-start-capacity-{model}.json"}
# Q22 d: above 5 % the top-up of that model is not collected and its gates stay failed (reported).
TOPUP_START_REPORT_SCHEMA = "paper1-nvidia-topup-start-capacity-v1"
TOPUP_START_NOT_COLLECTED = "TOPUP_NOT_COLLECTED"
TOPUP_GATE_STAYS_FAILED = "GATE_STAYS_FAILED"
TOPUP_MAY_COLLECT = "TOPUP_MAY_COLLECT"
# Batch plan I3: the replacement campaign (record 1 of 2026-12-07 §6.1 a) follows the top-up rule (note of
# 2026-12-08 line 7 applied by analogy; the records are silent, reported as a choice). Above 5 % no
# replacement is collected: each lost run stays lost and its cell is accepted with fewer runs (§6.1 a).
REPLACEMENT_START_REPORT_SCHEMA = "paper1-nvidia-replacement-start-capacity-v1"
REPLACEMENT_START_NOT_COLLECTED = "REPLACEMENT_NOT_COLLECTED"
REPLACEMENT_LOST_RUN_ACCEPTED_FEWER_RUNS = "LOST_RUN_ACCEPTED_FEWER_RUNS"
REPLACEMENT_MAY_COLLECT = "REPLACEMENT_MAY_COLLECT"


def start_check_report_name(role: str, model_id: str) -> str:
    """``final-start-capacity-<model>.json`` (FINAL), ``topup-start-capacity-<model>.json`` (TOPUP) or
    ``replacement-start-capacity-<model>.json`` (REPLACEMENT)."""
    if role not in _START_CHECK_REPORT_NAMES:
        raise ValueError(f"no per-model start check for role {role!r} (FINAL v4, the top-up and the replacement only)")
    return _START_CHECK_REPORT_NAMES[role].format(model=model_id)


def build_topup_start_check_report(
    *,
    model_id: str,
    opening: Mapping[str, Any],
    opening_sha256: str,
    entries: Sequence[Mapping[str, Any]],
    aggregate: Mapping[str, Any],
    qualification_completions: int,
    gates: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    """Reviewer ruling 2026-12-08 (second) Q22 d: the top-up's own start check of one model. Pure.

    The ratio and the 5 % rule are those of :func:`build_final_start_check_report` (the same pure decision,
    record 1 §9.4); only the reading differs: ``topup_collect_may_start`` replaces ``final_block_may_start``,
    and when it is false the top-up of this model is not collected (``decision`` ``TOPUP_NOT_COLLECTED``) and
    every gate it was to top up stays failed (``gate_status`` and each ``gates[i].status``
    ``GATE_STAYS_FAILED``). ``gates`` are the selection entries of this model (``gate``, ``stage``,
    ``cell_id``). The opening is the DEV opening report (the verbatim copy the top-up binds); no DEV report
    is copied into the top-up.
    """
    report = build_final_start_check_report(
        model_id=model_id, opening=opening, opening_sha256=opening_sha256, entries=entries,
        aggregate=aggregate, qualification_completions=qualification_completions,
    )
    may_start = bool(report.pop("final_block_may_start"))
    status = TOPUP_MAY_COLLECT if may_start else TOPUP_GATE_STAYS_FAILED
    report["protocol"] = {**report["protocol"],
                          "pool": "the DEV opening CAP-CAL workload of this model (reviewer ruling 2026-12-08 Q22 d)"}
    report.update({
        "schema": TOPUP_START_REPORT_SCHEMA,
        "campaign_role": "TOPUP",
        "topup_collect_may_start": may_start,
        "decision": FINAL_START_CONTINUE if may_start else TOPUP_START_NOT_COLLECTED,
        "gate_status": status,
        "gates": [{"gate": str(g["gate"]), "stage": str(g["stage"]), "cell_id": str(g["cell_id"]), "status": status}
                  for g in gates],
    })
    if not may_start and report["reason"] is not None:
        report["reason"] = report["reason"].replace("FINAL_START_", "TOPUP_START_")
    return report


def build_replacement_start_check_report(
    *,
    model_id: str,
    opening: Mapping[str, Any],
    opening_sha256: str,
    entries: Sequence[Mapping[str, Any]],
    aggregate: Mapping[str, Any],
    qualification_completions: int,
    replacements: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    """Batch plan I3: the replacement campaign's own start check of one model. Pure.

    The ratio and the 5 % rule of :func:`build_final_start_check_report` (record 1 §9.4), read as the top-up
    reads them (note of 2026-12-08 line 7, applied by analogy): ``replacement_collect_may_start``; when false
    no replacement is collected (``decision`` ``REPLACEMENT_NOT_COLLECTED``) and every lost run named stays
    lost, its cell accepted with fewer runs and reported (record 1 §6.1 a). ``replacements`` are the selection
    entries (``lost_run_id``, ``replacement_run_id``). No DEV report is copied.
    """
    report = build_final_start_check_report(
        model_id=model_id, opening=opening, opening_sha256=opening_sha256, entries=entries,
        aggregate=aggregate, qualification_completions=qualification_completions,
    )
    may_start = bool(report.pop("final_block_may_start"))
    status = REPLACEMENT_MAY_COLLECT if may_start else REPLACEMENT_LOST_RUN_ACCEPTED_FEWER_RUNS
    report["protocol"] = {**report["protocol"],
                          "pool": "the DEV opening CAP-CAL workload of this model (batch plan I3, top-up rule)"}
    report.update({
        "schema": REPLACEMENT_START_REPORT_SCHEMA,
        "campaign_role": "REPLACEMENT",
        "replacement_collect_may_start": may_start,
        "decision": FINAL_START_CONTINUE if may_start else REPLACEMENT_START_NOT_COLLECTED,
        "replacements": [{"lost_run_id": str(e["lost_run_id"]), "replacement_run_id": str(e["replacement_run_id"]),
                          "status": status} for e in replacements],
    })
    if not may_start and report["reason"] is not None:
        report["reason"] = report["reason"].replace("FINAL_START_", "REPLACEMENT_START_")
    return report


# ---- the real closed-loop run --------------------------------------------------------------------


def qualification_run_id(campaign_id: str, model_id: str, replicate: int, seed: int) -> str:
    return f"{campaign_id}-{model_id}-{QUALIFICATION_STAGE}-rep{replicate}-seed{seed}"


def qualification_run_plan(request: QualificationRequest, *, limits: Mapping[str, Any]) -> Any:
    """The RunPlan of one closed-loop k = 16 qualification run (TRAIN, NATURAL_EOS, MIX1)."""
    from paper1.nvidia_contract import ArrivalMode, GenerationMode, RunPlan, Split

    return RunPlan(
        run_id=qualification_run_id(request.campaign_id, request.model_id, request.replicate, request.seed),
        model_id=request.model_id,
        stage=QUALIFICATION_STAGE,
        cell_id=f"{QUALIFICATION_STAGE}-rep{request.replicate}",
        generation_mode=GenerationMode.NATURAL_EOS,
        replicate_seed=int(request.seed),
        split=Split.TRAIN,
        completion_target=int(request.qualification_completions),
        attempt_budget=int(request.attempt_budget),
        timeout_s=int(limits["request_timeout_s"]),
        warmup_min=0,
        warmup_max=0,
        input_tokens=None,
        output_max_tokens=None,
        client_concurrency=QUALIFICATION_K,
        workload_id="MIX1",
        rho_nominal=None,
        arrival_mode=ArrivalMode.CLOSED_LOOP,
        phase_period_s=None,
        phase_low_seconds=None,
        phase_low_rho=None,
        phase_high_rho=None,
        warmup_attempt_ceiling=0,
        warmup_timeout_s=0,
        drain_timeout_s=int(limits["drain_timeout_s"]),
        outstanding_cap=int(limits["outstanding_cap"]),
    )


def read_trace_sidecar(run_dir: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    path = Path(run_dir) / "evidence" / "admission-trace.jsonl"
    if not path.is_file() or path.is_symlink():
        return None, f"no evidence/admission-trace.jsonl in {run_dir}"
    events = [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]
    return events, None


def run_qualification_replicate(
    request: QualificationRequest,
    *,
    runtime: Any,
    run_plan: Any,
    segment_mark: Callable[[str], Mapping[str, Any] | None] | None,
) -> QualificationRunResult:
    """One replicate on ``runtime`` (an ``NvidiaRuntime`` built with this run's workload bundle).

    Drain check before the run, closed-loop execution with the stop at D16 = n, bundle and
    sidecars written as for a collect run, raw evidence verified, trace sidecar read back.
    """
    from paper1 import nvidia_raw_evidence as raw_evidence
    from paper1.nvidia_campaign import write_run_bundle

    run_id = str(run_plan.run_id)
    out_dir = Path(request.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    runtime.set_run_artifact_dir(run_id, out_dir)
    stop = TraceTailStop(
        (lambda: segment_mark(run_id)) if segment_mark is not None else (lambda: None),
        request.qualification_completions,
    )
    runtime.set_closed_loop_stop(run_id, stop)
    drain_evidence = runtime.drain_queue(run_id)
    stop.start()  # D4 R2: the trace is read by the poller, never on the slot path
    try:
        outcome = runtime.execute_run(run_plan, "closed_loop")
    finally:
        stop.close()
    stop.raise_poller_error()
    warmup_plan = {
        "stage": QUALIFICATION_STAGE,
        "warmup": "NONE",
        "skip_first_completions": QUALIFICATION_SKIP_COMPLETIONS,
        "qualification_completions": int(request.qualification_completions),
        "attempt_budget": int(request.attempt_budget),
        "seed": int(request.seed),
        "live_stop": live_stop_record(stop),
    }
    bundle_sha = write_run_bundle(
        out_dir, None, campaign_id=request.campaign_id, run=run_plan, outcome=outcome,
        warmup_plan=warmup_plan, drain_evidence=drain_evidence,
    )
    report = raw_evidence.verify_run_evidence(out_dir)
    events, problem = read_trace_sidecar(out_dir)
    stop_info = outcome.get("closed_loop_stop") if isinstance(outcome, Mapping) else None
    unsafe, unsafe_reason = outcome_unsafe_stop(outcome) if isinstance(outcome, Mapping) else (False, None)
    if unsafe:
        # as collect does: the watchdog carries the unconfirmed stop to the L9 handling
        mark = getattr(getattr(runtime, "watchdog", None), "mark_unconfirmed_stop", None)
        if callable(mark):
            mark(unsafe_reason or "UNCONFIRMED_STOP_IN_EXECUTE_RUN",
                 engine_quiescent=bool(outcome.get("engine_quiescence_confirmed", False)))
    return QualificationRunResult(
        run_id=run_id,
        attempted=int(outcome.get("attempted_count", 0)),
        completed=int(outcome.get("completed_count", 0)),
        bundle_sha256=bundle_sha,
        trace_events=events,
        trace_problem=problem,
        run_status=str(outcome.get("status", "")),
        run_reason=str(outcome.get("reason", "")),
        stopped_early=bool(stop_info.get("stopped_by_predicate")) if isinstance(stop_info, Mapping) else False,
        evidence_errors=tuple(report.errors) if not report.ok else (),
        unsafe_unconfirmed_stop=unsafe,
        unconfirmed_stop_reason=unsafe_reason,
    )
