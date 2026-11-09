"""Raw-evidence persistence tests (spec 2026-11-09-nvidia-raw-evidence-persistence)."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

from tests.raw_evidence_dryrun import ABSENT, canon, run_dryrun_campaign

GOLDEN_PATH = Path(__file__).parent / "fixtures" / "raw_evidence" / "golden-pre-v13.json"


def _observation_keys(outcome: dict) -> list[str]:
    obs = outcome.get("observations") or []
    keys: set[str] = set()
    for o in obs:
        keys.update(o.keys())
    return sorted(keys)


def _snapshot(tmp_path: Path) -> dict:
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    snap: dict[str, dict] = {}
    for run_dir in dry.run_dirs:
        # bundle.json holds the full outcome; observations.json is a reduced copy without admission_valid.
        outcome = json.loads((run_dir / "bundle.json").read_text(encoding="utf-8"))["outcome"]
        snap[run_dir.name] = {
            "request_rows_canon": canon(outcome["request_rows"]),
            "status": outcome["status"],
            "admission_valid": outcome.get("admission_valid"),
            "observation_keys": _observation_keys(outcome),
        }
    return snap


def test_golden_pre_v13_request_rows_capture(tmp_path: Path) -> None:
    snap = _snapshot(tmp_path)
    if os.environ.get("P1_UPDATE_GOLDEN") == "1":
        GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN_PATH.write_text(
            json.dumps(snap, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert snap == golden


def _bundle_outcome(run_dir: Path) -> dict:
    return json.loads((run_dir / "bundle.json").read_text(encoding="utf-8"))["outcome"]


def test_golden_admission_valid_is_a_real_boolean() -> None:
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert golden
    for entry in golden.values():
        assert isinstance(entry["admission_valid"], bool)
        assert entry["status"] == "COMPLETE"


def test_harness_per_run_traces_are_read_by_runtime(tmp_path: Path) -> None:
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2, shared_trace=False)
    trace_dir = tmp_path / "per-run-admission"
    for run_dir in dry.run_dirs:
        run_id = run_dir.name
        trace = trace_dir / f"{run_id}.jsonl"
        assert trace.is_file()
        text = trace.read_text(encoding="utf-8")
        assert text.count(f"{run_id}-req-0") > 0 and text.count(f"{run_id}-req-1") > 0
        for other in dry.run_dirs:
            if other != run_dir:
                assert other.name not in text
        # the shared file must not hold this run's events, so rows can only come from the dir
        assert run_id not in dry.trace_path.read_text(encoding="utf-8")
        outcome = _bundle_outcome(run_dir)
        assert outcome["status"] == "COMPLETE"
        assert len(outcome["request_rows"]) == 2
        for row in outcome["request_rows"]:
            assert row["state_qualified"] is True
            assert row["C_adm"] is not None


def test_harness_crlf_trace_lines_end_in_crlf_and_run_completes(tmp_path: Path) -> None:
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2, crlf_trace=True)
    raw = dry.trace_path.read_bytes()
    assert raw
    assert raw.count(b"\n") == raw.count(b"\r\n")
    assert raw.endswith(b"\r\n")
    for run_dir in dry.run_dirs:
        assert _bundle_outcome(run_dir)["status"] == "COMPLETE"


def test_harness_sends_every_mean_itl_variant(tmp_path: Path) -> None:
    variants = (12.5, -5.0, float("nan"), True, None, ABSENT)
    # 2 measurement requests per run, so 3 runs cover all 6 variants once.
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=variants, runs=3)
    expected_ids = [f"{run_dir.name}-req-{i}" for run_dir in dry.run_dirs for i in range(2)]
    assert sorted(dry.sent_metrics) == sorted(expected_ids)
    assert sorted(dry.sent_usage) == sorted(expected_ids)
    for idx, req_id in enumerate(expected_ids):
        sent = dry.sent_metrics[req_id]
        variant = variants[idx % len(variants)]
        assert dry.sent_usage[req_id]["completion_tokens"] is not None
        if variant is ABSENT:
            assert "mean_itl_ms" not in sent
        elif isinstance(variant, float) and math.isnan(variant):
            assert math.isnan(sent["mean_itl_ms"])
        else:
            assert sent["mean_itl_ms"] == variant
            assert type(sent["mean_itl_ms"]) is type(variant) or variant is None


def test_sse_final_metadata_keeps_usage_verbatim() -> None:
    from paper1.backends.openai_stream import OpenAIStreamingBackend, _parse_sse_chunk_dict

    usage = {
        "prompt_tokens": 64,
        "completion_tokens": 7,
        "total_tokens": 71,
        "prompt_tokens_details": None,
        "x_extra": 1,
    }
    chunk = _parse_sse_chunk_dict({"id": "c1", "choices": [], "usage": usage})
    input_tokens, output_tokens, _metrics, raw_usage = OpenAIStreamingBackend._final_metadata(chunk)
    assert (input_tokens, output_tokens) == (64, 7)
    assert raw_usage == usage
    assert list(raw_usage) == list(usage)
    assert raw_usage is not usage

    no_usage = _parse_sse_chunk_dict({"id": "c2", "choices": []})
    assert OpenAIStreamingBackend._final_metadata(no_usage)[3] is None
    assert OpenAIStreamingBackend._final_metadata(None) == (None, None, {}, None)


def test_final_metadata_sdk_usage_uses_model_dump_exclude_unset() -> None:
    from types import SimpleNamespace

    from paper1.backends.openai_stream import OpenAIStreamingBackend

    class _Usage:
        prompt_tokens = 3
        completion_tokens = 4

        def model_dump(self, *, exclude_unset: bool = False) -> dict[str, object]:
            assert exclude_unset is True
            return {"prompt_tokens": 3, "completion_tokens": 4}

    chunk = SimpleNamespace(usage=_Usage(), model_extra={}, metrics=None)
    assert OpenAIStreamingBackend._final_metadata(chunk)[3] == {
        "prompt_tokens": 3,
        "completion_tokens": 4,
    }
    chunk2 = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=1, completion_tokens=2))
    assert OpenAIStreamingBackend._final_metadata(chunk2)[3] is None


def test_backend_result_raw_usage_defaults_none() -> None:
    from paper1.backends.base import BackendResult

    result = BackendResult(request_id="r", content="", input_tokens=None, output_tokens_actual=None)
    assert result.raw_usage is None
