"""The bounded preflight must check all four budgets and preserve provenance."""

import hashlib
import json
from dataclasses import replace

import pytest

from experiments import tokenizer_preflight as preflight
from paper1.backends import openai_stream
from paper1.backends.base import BackendResult
from paper1.records import RequestStatus


def make_fixture():
    return {
        "model_snapshot": "/local/pinned/model",
        "requests": [
            {
                "request_id": f"contract-{budget}", "expected_input_tokens": budget,
                "prompt": f"prompt-{budget}",
                "prompt_sha256": hashlib.sha256(f"prompt-{budget}".encode()).hexdigest(),
            }
            for budget in [64, 256, 1024, 4096]
        ],
    }


@pytest.fixture
def checker(tmp_path, monkeypatch):
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps(make_fixture()))
    attempts = []

    class Backend:
        _client = None

        def __init__(self, **kwargs):
            pass

        async def generate(self, spec):
            attempts.append(spec)
            return BackendResult(
                request_id=spec.request_id, content="one", input_tokens=spec.expected_input_tokens,
                output_tokens_actual=1, request_status=RequestStatus.COMPLETED,
            )

    monkeypatch.setattr(openai_stream, "OpenAIStreamingBackend", Backend)
    return path, attempts, Backend


@pytest.mark.parametrize("indices", [[], [0], [0, 1, 2], [0, 0, 0, 0]])
async def test_incomplete_or_duplicate_budgets_are_rejected_before_dispatch(checker, indices):
    path, attempts, _ = checker
    payload = make_fixture()
    payload["requests"] = [payload["requests"][index] for index in indices]
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="64, 256, 1024, 4096"):
        await preflight.check(path)
    assert attempts == []


@pytest.mark.parametrize("bad_budget", [True, 64.0, 32])
async def test_invalid_budget_rejected_before_dispatch(checker, bad_budget):
    path, attempts, _ = checker
    payload = make_fixture()
    payload["requests"][0]["expected_input_tokens"] = bad_budget
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="64, 256, 1024, 4096"):
        await preflight.check(path)
    assert attempts == []


async def test_duplicate_request_ids_rejected(checker):
    path, attempts, _ = checker
    payload = make_fixture()
    payload["requests"][1]["request_id"] = payload["requests"][0]["request_id"]
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="request IDs"):
        await preflight.check(path)
    assert attempts == []


async def test_bad_final_prompt_hash_rejected_before_any_dispatch(checker):
    path, attempts, _ = checker
    payload = make_fixture()
    payload["requests"][-1]["prompt"] = "changed"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="checksum"):
        await preflight.check(path)
    assert attempts == []


async def test_valid_quartet_passes_and_keeps_natural_eos_with_cap(checker):
    path, attempts, _ = checker
    report = await preflight.check(path)
    assert report["passed"] is True
    assert [spec.expected_input_tokens for spec in attempts] == [64, 256, 1024, 4096]
    assert all(spec.output_tokens_max == 16 for spec in attempts)
    assert report["generation_mode"] == "NATURAL_EOS"
    assert report["server_service_time_evaluated"] is False


@pytest.mark.parametrize("observed_count", [None, 99])
async def test_missing_or_mismatched_server_counts_fail_and_retain_all_attempts(checker, observed_count):
    path, attempts, backend = checker
    generate = backend.generate

    async def wrong_count(self, spec):
        return replace(await generate(self, spec), input_tokens=observed_count)

    backend.generate = wrong_count
    report = await preflight.check(path)
    assert report["passed"] is False
    assert len(attempts) == len(report["requests"]) == 4


async def test_report_hash_describes_loaded_bytes_even_if_file_changes(checker):
    path, _, backend = checker
    original_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    generate = backend.generate

    async def mutate_file(self, spec):
        path.write_text("changed while probing")
        return await generate(self, spec)

    backend.generate = mutate_file
    report = await preflight.check(path)
    assert report["workload_sha256"] == original_hash
