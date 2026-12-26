"""D3: reason order of the capacity qualification's UNRESOLVED outcome (note section 10)."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_capacity_qualification as cq
from paper1.nvidia_capacity_cl import NeverAtKError, mu16_from_trace, share_time_at_c
from tests.test_nvidia_capacity_cl import MS, S, _cycle_trace, _drop_event, _events_from_steps


def _request() -> cq.QualificationRequest:
    return cq.QualificationRequest(
        campaign_id="c", model_id="m", replicate=1, seed=1,
        qualification_completions=1000, attempt_budget=1100, prompts=(), out_dir=Path("."),
    )


def _result(events: Any, *, attempted: int, completed: int, errors: tuple[str, ...] = ()) -> cq.QualificationRunResult:
    return cq.QualificationRunResult(
        run_id="r", attempted=attempted, completed=completed, bundle_sha256="x",
        trace_events=events, trace_problem=None, run_status="OK", run_reason="",
        stopped_early=False, evidence_errors=errors,
    )


def _evaluate(events: Any, *, attempted: int = 1000, completed: int = 1000, errors: tuple[str, ...] = ()) -> dict[str, Any]:
    return cq.evaluate_replicate(
        _request(), _result(events, attempted=attempted, completed=completed, errors=errors), reuse_factor=1.0
    )


def _short_trace(n: int, *, at_once: int) -> list[dict[str, Any]]:
    """Closed loop at ``at_once`` running (never k=16 when at_once < 16), ``n`` requests in all."""
    steps: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for i in range(n):
        t_q = 0 if i < at_once else (i - at_once + 1) * S
        steps[t_q].append(("QUEUED", f"q{i}"))
        steps[t_q + MS].append(("FIRST_SCHEDULED", f"q{i}"))
        steps[t_q + S].append(("COMPLETED", f"q{i}"))
    return _events_from_steps(steps)


def test_ratio_first_even_when_trace_does_not_replay() -> None:
    events = _short_trace(16, at_once=16)  # 16 completions, fewer than the skip: no window
    with pytest.raises(ValueError, match="completions"):
        mu16_from_trace(events, k=16, skip_first_completions=100)
    entry = _evaluate(events, attempted=1000, completed=950)
    assert entry["reason"] == cq.REASON_RATIO


def test_never_at_k_is_d16_below_target_with_share() -> None:
    events = _short_trace(300, at_once=10)
    with pytest.raises(NeverAtKError):
        mu16_from_trace(events, k=16, skip_first_completions=100)
    entry = _evaluate(events, attempted=1000, completed=1000)
    assert entry["reason"] == cq.REASON_D16_SHORT
    assert entry["share_time_at_k"] == 0.0


def test_unreplayable_trace_keeps_its_reason() -> None:
    events, _ends = _cycle_trace([(100, 0.8, 0.2), (100, 0.8, 0.2)])
    broken = _drop_event(events, "QUEUED", "req-00150")
    entry = _evaluate(broken, attempted=1000, completed=1000)
    assert entry["reason"].startswith(cq.REASON_TRACE + ": ")


def test_evidence_errors_still_first() -> None:
    entry = _evaluate(_short_trace(300, at_once=10), attempted=1000, completed=900, errors=("E1",))
    assert entry["reason"] == f"{cq.REASON_EVIDENCE}: E1"
    entry = cq.evaluate_replicate(
        _request(),
        cq.QualificationRunResult("r", 1000, 1000, None, None, "no sidecar", "OK", "", False),
        reuse_factor=1.0,
    )
    assert entry["reason"].startswith(cq.REASON_NO_TRACE)


def test_share_time_at_c_counts_the_span_at_or_above_c() -> None:
    events, _ends = _cycle_trace([(100, 0.8, 0.2)])
    share = share_time_at_c(events, 16)
    assert 0.0 < share < 1.0
    assert share_time_at_c(events, 17) == 0.0


# ---------------------------------------------------------------- final review item 6


def test_ratio_low_with_a_failing_replay_still_reports_the_share() -> None:
    """The reason stays COMPLETION_RATIO_BELOW_099 (reason order unchanged), and share_time_at_k is read
    from the trace whenever the replay failed (T9-2j: ratio 0.95, the share is still the operator's cue)."""
    events = _short_trace(16, at_once=16)  # 16 at k at once, fewer completions than the skip: no window
    with pytest.raises(ValueError):
        mu16_from_trace(events, k=16, skip_first_completions=100)
    expected = share_time_at_c(events, 16)
    assert expected > 0.0
    entry = _evaluate(events, attempted=1000, completed=950)
    assert entry["reason"] == cq.REASON_RATIO
    assert entry["share_time_at_k"] == expected
    assert entry["mu16_rps"] is None


def test_evidence_errors_beat_a_failing_replay_and_the_share_is_kept() -> None:
    events = _short_trace(16, at_once=16)
    entry = _evaluate(events, attempted=1000, completed=1000, errors=("E1", "E2"))
    assert entry["reason"] == f"{cq.REASON_EVIDENCE}: E1,E2"
    assert entry["share_time_at_k"] == share_time_at_c(events, 16)


def test_an_unreplayable_trace_has_no_share_and_keeps_its_reason() -> None:
    """share_time_at_c replays the same trace: when even that raises, the share stays None."""
    events, _ends = _cycle_trace([(100, 0.8, 0.2), (100, 0.8, 0.2)])
    broken = _drop_event(events, "QUEUED", "req-00150")
    entry = _evaluate(broken, attempted=1000, completed=950)
    assert entry["reason"] == cq.REASON_RATIO
    assert entry["share_time_at_k"] is None


def test_share_time_at_c_exact_value_on_a_hand_built_trace() -> None:
    """Span 0..4 s; two requests run from 1 s, one completes at 3 s, the other at 4 s.
    Running >= 2 for 2 s of 4 s (0.5); running >= 1 for 3 s of 4 s (0.75)."""
    steps: dict[int, list[tuple[str, str]]] = defaultdict(list)
    steps[0] += [("QUEUED", "a"), ("QUEUED", "b")]
    steps[1 * S] += [("FIRST_SCHEDULED", "a"), ("FIRST_SCHEDULED", "b")]
    steps[3 * S].append(("COMPLETED", "a"))
    steps[4 * S].append(("COMPLETED", "b"))
    events = _events_from_steps(steps)
    assert share_time_at_c(events, 2) == 0.5
    assert share_time_at_c(events, 1) == 0.75
    assert share_time_at_c(events, 3) == 0.0
