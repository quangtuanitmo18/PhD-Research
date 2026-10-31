"""Offline command registration tests for the overhead study."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from paper1 import engine_overhead_commands as commands
from paper1.engine_overhead_commands import register_engine_overhead_commands

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_README = _PROJECT_ROOT / "README.md"
_PROTOCOL = _PROJECT_ROOT / "docs/protocols/mac-engine-events-v1.md"
_SOFTWARE_REVIEW = (
    _PROJECT_ROOT
    / "results/reports/2026-09-27-mac-engine-event-overhead-software-review.md"
)
_PLAN = (
    _PROJECT_ROOT
    / "docs/plans/2026-09-27-mac-engine-event-overhead-implementation-plan.md"
)


# Break caught: omitting the lifecycle argument allows the CLI to silently
# select a caller-controlled subset of evidence.
def test_validate_command_requires_manifest_lifecycle_and_report_root() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    register_engine_overhead_commands(commands)

    args = parser.parse_args([
        "validate-mei-overhead", "--manifest", "manifest.json",
        "--lifecycle-record", "lifecycle.json", "--report-root", "reports",
    ])
    assert args.command == "validate-mei-overhead"


# Break caught: the offline CLI must use the manifest-authorized staging root,
# then stage, verify and publish without adding a prepared-root directory.
def test_validate_command_stages_verifies_and_publishes_in_manifest_roots(tmp_path, monkeypatch) -> None:
    prepared = tmp_path / "prepared"
    staging, reports = prepared / "live/staging", prepared / "reports"
    staging.mkdir(parents=True)
    reports.mkdir()
    manifest = prepared / "manifest.json"
    manifest.write_text("{}")
    lifecycle = tmp_path / "lifecycle.json"
    lifecycle.write_text("{}")
    seen = []
    preparation = SimpleNamespace(paths={"staging_root": str(staging), "report_root": str(reports)})
    monkeypatch.setattr(commands, "load_overhead_manifest", lambda path: preparation)
    monkeypatch.setattr(commands, "stage_independent_overhead_report", lambda *args: seen.append(args) or "staged")
    monkeypatch.setattr(commands, "verify_staged_overhead_report", lambda *args, **kwargs: "verified")
    published = SimpleNamespace(status="INVALID_EVIDENCE", json_path=reports / "aggregate.json",
                                markdown_path=reports / "aggregate.md", reasons=())
    monkeypatch.setattr(commands, "publish_verified_overhead_report", lambda *args: published)
    result = commands._validate_command(SimpleNamespace(
        manifest=manifest, lifecycle_record=lifecycle, report_root=reports
    ))
    assert result == 2 and seen[0][2].parent == staging
    assert {entry.name for entry in prepared.iterdir()} == {"manifest.json", "live", "reports"}


# Break caught: treating the tokenizer's default mapping return as token IDs
# makes every prompt appear to contain the mapping's two keys.
def test_prepare_command_counts_flat_token_ids_with_canonical_chat_template_options(
    tmp_path, monkeypatch, capsys
) -> None:
    class Tokenizer:
        def apply_chat_template(self, messages, **kwargs):
            if kwargs != {
                "tools": None,
                "tokenize": True,
                "add_generation_prompt": True,
                "return_dict": False,
            }:
                return {"input_ids": [1], "attention_mask": [1]}
            prompt = messages[0]["content"]
            return [0] * (1 + prompt.count(" detail") + prompt.count(" note"))

    class AutoTokenizer:
        @staticmethod
        def from_pretrained(_model_snapshot, *, local_files_only):
            if local_files_only is not True:
                raise AssertionError("preparation must remain strictly offline")
            return Tokenizer()

    transformers = ModuleType("transformers")
    transformers.AutoTokenizer = AutoTokenizer
    monkeypatch.setitem(sys.modules, "transformers", transformers)

    captured = {}

    def prepare_overhead_inputs(**kwargs):
        captured["plan"] = kwargs["plan"]
        return tmp_path / "prepared" / "manifest.json"

    from paper1 import engine_overhead_prepare

    model = tmp_path / engine_overhead_prepare.MODEL_REVISION
    model.mkdir()
    (model / "config.json").write_bytes(b"abc")
    monkeypatch.setattr(engine_overhead_prepare, "prepare_overhead_inputs", prepare_overhead_inputs)
    result = commands._prepare_command(SimpleNamespace(
        source_package=tmp_path / "source",
        model_snapshot=model,
        output_dir=tmp_path / "prepared",
        seed=11,
    ))

    assert result == 0
    assert "MEI overhead preparation status: PREPARED_NOT_AUTHORIZED" in capsys.readouterr().out
    attempts = [attempt for run in captured["plan"].runs for attempt in run.attempts]
    assert len(attempts) == 288
    assert {attempt.spec.expected_input_tokens for attempt in attempts} == {64, 256}


def test_prepare_rejects_model_before_importing_tokenizer(tmp_path, monkeypatch):
    from paper1.engine_overhead_prepare import MODEL_REVISION

    model = tmp_path / MODEL_REVISION
    model.mkdir()
    (model / "config.json").symlink_to("missing")
    imported = []
    transformers = ModuleType("transformers")

    def lookup(name):
        imported.append(name)
        raise ImportError("invalid model must be rejected before tokenizer import")

    transformers.__getattr__ = lookup
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    assert commands._prepare_command(SimpleNamespace(
        source_package=tmp_path / "source", model_snapshot=model,
        output_dir=tmp_path / "prepared", seed=11,
    )) == 2
    assert imported == []
    assert not (tmp_path / "prepared").exists()


@pytest.mark.parametrize("drift", [False, True])
def test_prepare_binds_pre_tokenizer_inventory_to_workload_and_publication(
    tmp_path, monkeypatch, drift,
):
    from paper1 import engine_overhead_prepare as preparation

    model = tmp_path / preparation.MODEL_REVISION
    model.mkdir()
    config = model / "config.json"
    config.write_bytes(b"abc")
    captured = []

    class Tokenizer:
        def apply_chat_template(self, messages, **kwargs):
            if drift:
                config.write_bytes(b"xyz")
            prompt = messages[0]["content"]
            return [0] * (1 + prompt.count(" detail") + prompt.count(" note"))

    class AutoTokenizer:
        @staticmethod
        def from_pretrained(path, *, local_files_only):
            assert path == str(model) and local_files_only is True
            return Tokenizer()

    transformers = ModuleType("transformers")
    transformers.AutoTokenizer = AutoTokenizer
    monkeypatch.setitem(sys.modules, "transformers", transformers)

    def publish(**kwargs):
        captured.append(kwargs)
        return tmp_path / "prepared/manifest.json"

    monkeypatch.setattr(preparation, "prepare_overhead_inputs", publish)
    result = commands._prepare_command(SimpleNamespace(
        source_package=tmp_path / "source", model_snapshot=model,
        output_dir=tmp_path / "prepared", seed=11,
    ))
    if drift:
        assert result == 2 and captured == []
    else:
        assert result == 0
        assert captured[0]["expected_model_inventory"] == {
            "config.json": {
                "kind": "regular", "link_target": None, "size_bytes": 3,
                "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            },
        }


def test_overhead_handoff_documents_freeze_all_three_public_states() -> None:
    required = {
        "SOFTWARE_REVIEW_PASSED_PREPARED_NOT_AUTHORIZED",
        "ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN",
        "NOT_ASSESSED",
    }
    for path in (_README, _PROTOCOL):
        text = path.read_text(encoding="utf-8")
        for status in required:
            assert status in text, (path, status)


def test_overhead_handoff_documents_separate_three_evidence_boundaries() -> None:
    required_sentences = (
        "The inner lifecycle record describes the 18 condition launches",
        "The canonical aggregate independently validates retained evidence",
        "The outer-exit artifact records completion after final checks",
    )
    for path in (_README, _PROTOCOL):
        text = path.read_text(encoding="utf-8")
        for sentence in required_sentences:
            assert sentence in text, (path, sentence)


def test_v10_current_status_supersedes_historical_status_literals() -> None:
    paths = (_README, _PROTOCOL, _SOFTWARE_REVIEW, _PLAN)
    current_markers = (
        "ACCEPTED",
        "qualified Mac-pilot evidence",
        "QUALIFIED_MAIN",
    )
    stale_present_tense = (
        "Recorder overhead is `NOT_ASSESSED`",
        "Recorder overhead remains `NOT_ASSESSED`",
        "overhead remains `NOT_ASSESSED`",
        "timing remains `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`",
        "scientific state remains `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`",
        "scientific status remains `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for marker in current_markers:
            assert marker in text, (path, marker)
        for stale in stale_present_tense:
            assert stale not in text, (path, stale)


def test_overhead_software_review_records_prepared_only_audit() -> None:
    text = _SOFTWARE_REVIEW.read_text(encoding="utf-8")
    required = (
        "SOFTWARE_REVIEW_PASSED_PREPARED_NOT_AUTHORIZED",
        "ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN",
        "NOT_ASSESSED",
        "Plan SHA-256",
        "Design SHA-256",
        "Task 9 independent review",
        "Prepared manifest SHA-256",
        "18 launches",
        "72 setup attempts",
        "216 measured attempts",
        "288 total attempts",
        "DONE_PENDING_INDEPENDENT_REVIEW",
    )
    for item in required:
        assert item in text, item
