"""Note 2026-11-21 (vLLM metric names, signed): the harness reads vLLM 0.25.0's real per-request
timing names, and only those (M1, M2); the names are pinned to vLLM 0.25.0 (M5).

vLLM 0.25.0 ``PerRequestTimingMetrics`` (image ``vllm/entrypoints/openai/engine/protocol.py:118-123``)
has exactly: time_to_first_token_ms, generation_time_ms, queue_time_ms, mean_itl_ms, tokens_per_second.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from paper1.nvidia_runtime import VLLM_TIMING_FIELD_OF, _extract_api_durations

ROOT = Path(__file__).resolve().parents[1]
VLLM_0_25_0_PER_REQUEST_TIMING_FIELDS = frozenset(
    {"time_to_first_token_ms", "generation_time_ms", "queue_time_ms", "mean_itl_ms", "tokens_per_second"}
)
# Keys never read from vLLM's metrics object in production (note M2): every invented or internal
# name of the removed fallback chain, and the server-declared fields vLLM 0.25.0 never sends.
FORBIDDEN_PRODUCTION_METRIC_KEYS = frozenset({
    "api_queue_ms", "api_ttft_after_schedule_ms", "api_decode_ms", "queue_ms", "ttft_after_schedule_ms",
    "decode_ms", "queue_time", "prefill_time", "decode_time", "inference_time", "model_queue_time",
    "model_ttft", "model_decode_time", "ttft_after_schedule_s", "e2e_latency_ms", "e2e_latency_s",
    "frontend_e2e_wall_ms", "engine_request_id", "response_id", "waiting", "clock_domain_id",
})
REAL_FINAL_CHUNK_METRICS = {
    "time_to_first_token_ms": 12.5, "generation_time_ms": 180.0, "queue_time_ms": 3.25,
    "mean_itl_ms": 1.4, "tokens_per_second": 640.0,
}


def test_the_mapping_is_pinned_to_the_vllm_0_25_0_fields() -> None:
    assert VLLM_TIMING_FIELD_OF == {
        "api_queue_ms": "queue_time_ms",
        "api_ttft_after_schedule_ms": "time_to_first_token_ms",
        "api_decode_ms": "generation_time_ms",
    }
    assert set(VLLM_TIMING_FIELD_OF.values()) <= VLLM_0_25_0_PER_REQUEST_TIMING_FIELDS


def test_real_vllm_metrics_are_read() -> None:
    q, ttft, dec, e2e = _extract_api_durations({"raw_metrics": REAL_FINAL_CHUNK_METRICS},
                                               client_send_ns=1_000_000, client_received_ns=201_000_000)
    assert (q, ttft, dec) == (3.25, 12.5, 180.0)
    assert e2e == 200.0  # client wall time: vLLM sends no end-to-end field


@pytest.mark.parametrize(
    "invented",
    [
        {"api_queue_ms": 3.25, "api_ttft_after_schedule_ms": 12.5, "api_decode_ms": 180.0},
        {"queue_ms": 3.25, "ttft_after_schedule_ms": 12.5, "decode_ms": 180.0},
        {"queue_time": 0.00325, "prefill_time": 0.0125, "decode_time": 0.18, "inference_time": 0.1925},
        {"e2e_latency_ms": 200.0},
    ],
)
def test_invented_or_internal_names_inside_vllm_metrics_are_not_read(invented: dict) -> None:
    q, ttft, dec, e2e = _extract_api_durations({"raw_metrics": invented})
    assert (q, ttft, dec, e2e) == (None, None, None, None), "fallback chain must stay removed (M2)"


def test_a_missing_or_non_finite_real_field_gives_none() -> None:
    partial = {**REAL_FINAL_CHUNK_METRICS, "generation_time_ms": float("nan")}
    partial.pop("queue_time_ms")
    q, ttft, dec, _ = _extract_api_durations({"raw_metrics": partial})
    assert q is None and dec is None and ttft == 12.5


def test_harness_internal_values_on_an_observation_are_kept() -> None:
    obs = {"api_queue_ms": 1.0, "api_ttft_after_schedule_ms": 2.0, "api_decode_ms": 3.0,
           "frontend_e2e_wall_ms": 9.0, "raw_metrics": REAL_FINAL_CHUNK_METRICS}
    assert _extract_api_durations(obs) == (1.0, 2.0, 3.0, 9.0)


def test_no_production_module_reads_an_invented_key_from_vllm_metrics() -> None:
    """Static guard: nothing under src/paper1 subscripts or .get()s vLLM metrics with an invented key."""
    invented = FORBIDDEN_PRODUCTION_METRIC_KEYS
    offenders = []
    for path in sorted((ROOT / "src" / "paper1").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            target = key = None
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                target, key = node.func.value, node.args[0] if node.args else None
            elif isinstance(node, ast.Subscript):
                target, key = node.value, node.slice
            if (
                isinstance(target, ast.Name)
                and target.id in {"raw_metrics", "raw_m"}
                and isinstance(key, ast.Constant)
                and key.value in invented
            ):
                offenders.append(f"{path.name}:{node.lineno}: {target.id}[{key.value!r}]")
    assert offenders == []
