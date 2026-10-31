"""Offline-only checks for the NVIDIA campaign's frozen workload assets."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from paper1.nvidia_contract import load_campaign
from paper1.nvidia_workload import (
    AssetBuildConfig,
    SnapshotFile,
    SnapshotPath,
    build_assets,
    freeze_schedules,
    map_e4_integrated_intensity,
    verify_assets,
)
from paper1.pilot_workload import canonical_json_bytes
from paper1.tokenization import count_chat_input_tokens

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_PATH = ROOT / "configs" / "nvidia-campaign-v1.toml"


class FixtureTokenizer:
    """Synthetic tokenizer fixture; it is not evidence for a Qwen tokenizer."""

    def apply_chat_template(self, messages, **kwargs):
        assert kwargs["tools"] is None
        assert kwargs["add_generation_prompt"] is True
        return list(range(4 + len(messages[0]["content"].split())))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _synthetic_snapshot(root: Path, model_id: str) -> SnapshotPath:
    snapshot = root / model_id
    snapshot.mkdir(parents=True)
    files = {
        "tokenizer.json": b'{"fixture":true}\n',
        "LICENSE": b"Synthetic fixture license; not a model license.\n",
        "REVISION": b"synthetic-fixture-v1\n",
    }
    for name, contents in files.items():
        (snapshot / name).write_bytes(contents)
    return SnapshotPath(
        path=snapshot,
        tokenizer=FixtureTokenizer(),
        provenance_kind="SYNTHETIC_FIXTURE",
        revision="synthetic-fixture-v1",
        files=(
            SnapshotFile("tokenizer.json", "TOKENIZER_INPUT", _sha256(snapshot / "tokenizer.json")),
            SnapshotFile("LICENSE", "LICENSE", _sha256(snapshot / "LICENSE")),
            SnapshotFile("REVISION", "REVISION", _sha256(snapshot / "REVISION")),
        ),
    )


@pytest.fixture(scope="module")
def asset_fixture(tmp_path_factory):
    root = tmp_path_factory.mktemp("nvidia-assets")
    source_root = root / "source"
    source_root.mkdir()
    (source_root / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    config = AssetBuildConfig(
        campaign=load_campaign(CAMPAIGN_PATH),
        source_root=source_root,
        source_allowlist=("harness.py",),
        tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
    )
    return build_assets(
        config,
        {
            model_id: _synthetic_snapshot(root / "snapshots", model_id)
            for model_id in ("main7b", "external3b")
        },
        root / "published-assets",
    )


def _iter_rows(*paths: Path):
    for path in paths:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                yield json.loads(line)


def _copy_manifest(manifest, destination: Path):
    shutil.copytree(manifest.root, destination, symlinks=True)
    return replace(
        manifest,
        root=destination,
        manifest_path=destination / "manifest.json",
        prompt_bank_path=destination / "workloads" / "prompt-bank.json",
        campaign_path=destination / "workloads" / "campaign.json",
        measurement_closed_path=destination / "workloads" / "measurement-closed-inventory.jsonl",
        measurement_open_path=destination / "workloads" / "measurement-open-skeleton.jsonl",
        warmup_closed_path=destination / "workloads" / "warmup-closed-inventory.jsonl",
        warmup_open_path=destination / "workloads" / "warmup-open-skeleton.jsonl",
    )


def _synthetic_tokenizers():
    """Return explicit fixture adapters for synthetic verification only."""
    return {model_id: FixtureTokenizer() for model_id in ("main7b", "external3b")}


def _rewrite_first_row(path: Path, update: dict[str, object]) -> None:
    temporary = path.with_name(path.name + ".tampered")
    with path.open(encoding="utf-8") as source, temporary.open("wb") as target:
        first = json.loads(next(source))
        first.update(update)
        target.write(canonical_json_bytes(first))
        for line in source:
            target.write(line.encode("utf-8"))
    os.replace(temporary, path)


def _refresh_manifest_file_hash(manifest, changed_path: Path):
    raw = json.loads(manifest.manifest_path.read_text(encoding="utf-8"))
    relative = changed_path.relative_to(manifest.root).as_posix()
    raw["files"][relative] = _sha256(changed_path)
    manifest.manifest_path.write_bytes(canonical_json_bytes(raw))
    return replace(manifest, manifest_sha256=_sha256(manifest.manifest_path))


def test_assets_keep_families_variants_targets_and_text_disjoint(asset_fixture):
    prompts = json.loads(asset_fixture.prompt_bank_path.read_text(encoding="utf-8"))
    groups = {
        split: {row["prompt_group_id"] for row in prompts if row["split"] == split}
        for split in ("TRAIN", "SELECTION", "FINAL")
    }
    variants = {
        split: {row["variant_id"] for row in prompts if row["split"] == split}
        for split in ("TRAIN", "SELECTION", "FINAL")
    }
    text_hashes = {
        split: {row["prompt_sha256"] for row in prompts if row["split"] == split}
        for split in ("TRAIN", "SELECTION", "FINAL")
    }

    for left, right in (("TRAIN", "SELECTION"), ("TRAIN", "FINAL"), ("SELECTION", "FINAL")):
        assert not (groups[left] & groups[right])
        assert not (variants[left] & variants[right])
        assert not (text_hashes[left] & text_hashes[right])
    assert {row["task_class"] for row in prompts} == {
        "SYNTHETIC_RETRIEVAL",
        "BOUNDED_SUMMARIZATION",
        "TEXT_CONTINUATION",
    }
    variants_per_key = Counter(
        (row["model_id"], row["split"], row["task_class"], row["expected_input_tokens"])
        for row in prompts
    )
    assert set(variants_per_key.values()) == {8}
    assert all(row["max_content_repetitions"] == 8192 for row in prompts)
    assert all(
        count_chat_input_tokens(FixtureTokenizer(), row["messages"][0]["content"])
        == row["expected_input_tokens"]
        for row in prompts
    )
    assert all(row["expected_input_tokens"] + row["output_tokens_max"] <= 8192 for row in prompts)


def test_assets_separate_measurement_warmup_and_closed_open_inventories(asset_fixture):
    measurement_count = sum(
        1
        for _ in _iter_rows(
            asset_fixture.measurement_closed_path, asset_fixture.measurement_open_path
        )
    )
    warmup_count = sum(
        1
        for _ in _iter_rows(asset_fixture.warmup_closed_path, asset_fixture.warmup_open_path)
    )

    assert measurement_count == 369_600
    assert warmup_count == 58_080
    assert all(
        row["phase"] == "MEASUREMENT"
        for row in _iter_rows(
            asset_fixture.measurement_closed_path, asset_fixture.measurement_open_path
        )
    )
    assert all(
        row["phase"] == "WARMUP"
        for row in _iter_rows(asset_fixture.warmup_closed_path, asset_fixture.warmup_open_path)
    )
    assert all(
        "unit_rate_exponential_increment" not in row
        for row in _iter_rows(asset_fixture.measurement_closed_path)
    )
    assert all(
        "unit_rate_exponential_increment" in row
        for row in _iter_rows(asset_fixture.measurement_open_path)
    )
    assert asset_fixture.repeated_prompts_within_split is True
    assert asset_fixture.tokenizer_validation == "SYNTHETIC_FIXTURE_ONLY"
    assert verify_assets(asset_fixture, synthetic_tokenizers=_synthetic_tokenizers()).ok


def test_snapshot_provenance_cannot_be_fabricated_from_an_empty_directory(tmp_path):
    snapshot_root = tmp_path / "empty"
    snapshot_root.mkdir()
    source_root = tmp_path / "source"
    source_root.mkdir()
    (source_root / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    config = AssetBuildConfig(
        load_campaign(CAMPAIGN_PATH), source_root, ("harness.py",), "not-verified"
    )
    fabricated = SnapshotPath(
        snapshot_root,
        None,
        "LOCAL_TOKENIZER_SNAPSHOT",
        "a09a35458c702b33eeacc393d103063234e8bc28",
        (),
    )
    with pytest.raises(ValueError, match="tokenizer, license, and revision"):
        build_assets(
            config,
            {"main7b": fabricated, "external3b": fabricated},
            tmp_path / "assets",
        )


def test_local_snapshot_cannot_bind_verified_files_to_a_supplied_adapter(tmp_path):
    snapshot = _synthetic_snapshot(tmp_path / "snapshots", "main7b")
    local = replace(
        snapshot,
        provenance_kind="LOCAL_TOKENIZER_SNAPSHOT",
        revision="a09a35458c702b33eeacc393d103063234e8bc28",
    )
    source = tmp_path / "source"
    source.mkdir()
    (source / "harness.py").write_text("x = 1\n", encoding="utf-8")
    config = AssetBuildConfig(load_campaign(CAMPAIGN_PATH), source, ("harness.py",), "local")
    with pytest.raises(ValueError, match="loads its own tokenizer"):
        build_assets(
            config,
            {"main7b": local, "external3b": local},
            tmp_path / "assets",
        )


def test_snapshot_rejects_unlisted_nonweight_inputs_visible_to_tokenizer(tmp_path):
    snapshot_root = tmp_path / "snapshots"
    snapshots = {
        model_id: _synthetic_snapshot(snapshot_root, model_id)
        for model_id in ("main7b", "external3b")
    }
    (snapshots["main7b"].path / "tokenizer_config.json").write_text(
        '{"unverified":true}\n', encoding="utf-8"
    )
    source = tmp_path / "source"
    source.mkdir()
    (source / "harness.py").write_text("x = 1\n", encoding="utf-8")
    config = AssetBuildConfig(load_campaign(CAMPAIGN_PATH), source, ("harness.py",), "synthetic")
    with pytest.raises(ValueError, match="exact non-weight file inventory"):
        build_assets(config, snapshots, tmp_path / "assets")


def test_synthetic_snapshot_is_never_promoted_to_full_model_evidence(asset_fixture):
    raw = json.loads(asset_fixture.manifest_path.read_text(encoding="utf-8"))
    assert raw["tokenizer_validation"] == "SYNTHETIC_FIXTURE_ONLY"
    assert raw["full_weights_verified"] is False
    assert set(raw["snapshot_inputs"]) == {"main7b", "external3b"}
    for model in raw["snapshot_inputs"].values():
        assert model["provenance_kind"] == "SYNTHETIC_FIXTURE"
        assert model["full_weights_verified"] is False
        assert {item["role"] for item in model["files"]} == {
            "TOKENIZER_INPUT",
            "LICENSE",
            "REVISION",
        }


def test_e4_measurement_is_piecewise_but_warmup_is_steady_point_six(asset_fixture):
    measurement = next(
        row
        for row in _iter_rows(asset_fixture.measurement_open_path)
        if "-E4-" in row["run_id"]
    )
    warmup = next(
        row for row in _iter_rows(asset_fixture.warmup_open_path) if "-E4-" in row["run_id"]
    )
    assert measurement["schedule_mapping"] == "E4_MEASUREMENT_PIECEWISE_0_2_1_0"
    assert warmup["schedule_mapping"] == "E4_WARMUP_STEADY_0_6"

    # Over one 20-second cycle: 10s * .2 + 10s * 1.0 = 12 intensity units.
    assert map_e4_integrated_intensity(12.0, lambda_cap=1.0) == pytest.approx(20.0)
    assert map_e4_integrated_intensity(2.0, lambda_cap=1.0) == pytest.approx(10.0)
    assert map_e4_integrated_intensity(3.0, lambda_cap=1.0) == pytest.approx(11.0)


def test_freeze_schedules_maps_unit_draws_deterministically_and_without_replacement(
    asset_fixture, tmp_path
):
    first = freeze_schedules(
        asset_fixture,
        {"main7b": 2.0, "external3b": 1.0},
        tmp_path / "schedule-a",
        synthetic_tokenizers=_synthetic_tokenizers(),
    )
    second = freeze_schedules(
        asset_fixture,
        {"main7b": 2.0, "external3b": 1.0},
        tmp_path / "schedule-b",
        synthetic_tokenizers=_synthetic_tokenizers(),
    )
    assert first.schedule_sha256 == second.schedule_sha256
    assert first.row_count == second.row_count == 174_240
    assert first.source_asset_manifest_sha256 == asset_fixture.manifest_sha256
    schedule_manifest = json.loads(first.manifest_path.read_text(encoding="utf-8"))
    assert schedule_manifest["phase_counts"] == {
        "MEASUREMENT": 158_400,
        "WARMUP": 15_840,
    }
    assert set(schedule_manifest["run_schedule_sha256"]) == {"MEASUREMENT", "WARMUP"}
    assert {
        phase: len(hashes)
        for phase, hashes in schedule_manifest["run_schedule_sha256"].items()
    } == {"MEASUREMENT": 36, "WARMUP": 36}

    rows = _iter_rows(first.schedule_path)
    e4_measurement = next(
        row for row in rows if "-E4-" in row["run_id"] and row["phase"] == "MEASUREMENT"
    )
    rows = _iter_rows(first.schedule_path)
    e4_warmup = next(
        row for row in rows if "-E4-" in row["run_id"] and row["phase"] == "WARMUP"
    )
    assert e4_measurement["scheduled_offset_s"] == pytest.approx(
        map_e4_integrated_intensity(e4_measurement["integrated_intensity_draw"], lambda_cap=2.0)
    )
    assert e4_warmup["scheduled_offset_s"] == pytest.approx(
        e4_warmup["integrated_intensity_draw"] / (0.6 * 2.0)
    )

    emitted_rows = list(_iter_rows(first.schedule_path))
    recomputed_hashes: dict[str, dict[str, hashlib._Hash]] = {
        "MEASUREMENT": {},
        "WARMUP": {},
    }
    for row in emitted_rows:
        digest = recomputed_hashes[row["phase"]].setdefault(
            row["run_id"], hashlib.sha256()
        )
        digest.update(canonical_json_bytes(row))
    assert schedule_manifest["run_schedule_sha256"] == {
        phase: {run_id: digest.hexdigest() for run_id, digest in hashes.items()}
        for phase, hashes in recomputed_hashes.items()
    }
    with pytest.raises(FileExistsError):
        freeze_schedules(
            asset_fixture,
            {"main7b": 2.0, "external3b": 1.0},
            first.root,
            synthetic_tokenizers=_synthetic_tokenizers(),
        )


def test_asset_verifier_rejects_corruption_unexpected_files_and_symlinks(
    asset_fixture, tmp_path
):
    copied = _copy_manifest(asset_fixture, tmp_path / "copy")
    copied.prompt_bank_path.write_text("[]\n", encoding="utf-8")
    assert not verify_assets(copied).ok

    copied = _copy_manifest(asset_fixture, tmp_path / "unexpected")
    (copied.root / "unexpected.bin").write_bytes(b"no")
    assert not verify_assets(copied).ok

    copied = _copy_manifest(asset_fixture, tmp_path / "symlink")
    (copied.root / "link").symlink_to(copied.prompt_bank_path)
    assert not verify_assets(copied).ok


def test_asset_verifier_replays_semantics_after_attacker_recalculates_hashes(
    asset_fixture, tmp_path
):
    copied = _copy_manifest(asset_fixture, tmp_path / "tampered")
    _rewrite_first_row(copied.measurement_closed_path, {"attempt_index": 999})
    copied = _refresh_manifest_file_hash(copied, copied.measurement_closed_path)

    report = verify_assets(copied)
    assert not report.ok
    assert any("semantic replay" in error for error in report.errors)


def test_asset_verifier_recounts_every_prompt_after_prompt_hash_refresh(asset_fixture, tmp_path):
    copied = _copy_manifest(asset_fixture, tmp_path / "token-count-tampered")
    prompts = json.loads(copied.prompt_bank_path.read_text(encoding="utf-8"))
    row = prompts[0]
    text = row["messages"][0]["content"] + " fact"
    row["content_repetitions"] += 1
    row["messages"] = [{"role": "user", "content": text}]
    row["prompt_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    copied.prompt_bank_path.write_bytes(canonical_json_bytes(prompts))
    copied = _refresh_manifest_file_hash(copied, copied.prompt_bank_path)

    report = verify_assets(copied, synthetic_tokenizers=_synthetic_tokenizers())
    assert not report.ok
    assert any("token count" in error for error in report.errors)


def test_asset_verifier_rejects_refreshed_synthetic_to_local_provenance_metadata(
    asset_fixture, tmp_path
):
    copied = _copy_manifest(asset_fixture, tmp_path / "provenance-tampered")
    raw = json.loads(copied.manifest_path.read_text(encoding="utf-8"))
    raw["tokenizer_validation"] = "LOCAL_TOKENIZER_INPUTS_CHECKED"
    raw["tokenizer_label"] = "forged-local-label"
    raw["prompt_bank_policy"]["selection"] = "forged-policy"
    raw["snapshot_inputs"]["main7b"]["provenance_kind"] = "LOCAL_TOKENIZER_SNAPSHOT"
    raw["snapshot_inputs"]["main7b"]["adapter_provenance"] = {
        "loader": "forged",
        "library": "transformers",
        "version": "999",
        "local_files_only": True,
        "trust_remote_code": False,
        "adapter_class": "ForgedTokenizer",
        "chat_template_sha256": "0" * 64,
    }
    copied.manifest_path.write_bytes(canonical_json_bytes(raw))
    copied = replace(copied, manifest_sha256=_sha256(copied.manifest_path))

    report = verify_assets(copied, synthetic_tokenizers=_synthetic_tokenizers())
    assert not report.ok
    assert any("snapshot" in error or "tokenizer" in error for error in report.errors)


def test_build_refuses_unreachable_32_token_budget(tmp_path):
    class ImpossibleTokenizer:
        def apply_chat_template(self, messages, **kwargs):
            return list(range(33))

    snapshot_root = tmp_path / "snapshots"
    snapshots = {
        model_id: replace(
            _synthetic_snapshot(snapshot_root, model_id), tokenizer=ImpossibleTokenizer()
        )
        for model_id in ("main7b", "external3b")
    }
    source = tmp_path / "source"
    source.mkdir()
    (source / "harness.py").write_text("x = 1\n", encoding="utf-8")
    config = AssetBuildConfig(load_campaign(CAMPAIGN_PATH), source, ("harness.py",), "synthetic")
    with pytest.raises(ValueError, match="target 32"):
        build_assets(config, snapshots, tmp_path / "assets")


def test_pinned_qwen25_vocabularies_retain_single_token_identities_for_32_token_budget():
    from paper1.nvidia_workload import _CONTENT_UNITS, _IDENTITIES, _TASK_PREFIXES

    for snap_name in (
        "qwen2.5-7b-instruct-a09a3545-tokenizer",
        "qwen2.5-3b-instruct-aa8e7253-tokenizer",
    ):
        vocab_path = ROOT / "inputs" / "upstream" / snap_name / "vocab.json"
        if not vocab_path.is_file():
            pytest.skip(f"Pinned tokenizer snapshot {snap_name} not present")
        vocab = json.loads(vocab_path.read_text(encoding="utf-8"))
        all_words = [word for words in _IDENTITIES.values() for word in words]
        assert len(all_words) == 32
        assert len(set(all_words)) == 32
        assert all(word in vocab for word in all_words)
        assert all(prefix in vocab for prefix in _TASK_PREFIXES.values())
        assert all(unit.replace(" ", "Ġ") in vocab for unit in _CONTENT_UNITS.values())


def test_local_tokenizer_snapshots_are_strictly_tokenizer_only_and_not_execution_ready():
    from paper1.nvidia_release import (
        PINNED_MODEL_ASSET_DESCRIPTORS,
        AssetStatus,
        verify_model_asset_directory,
    )

    for model_key, desc in PINNED_MODEL_ASSET_DESCRIPTORS.items():
        tok_dir = ROOT / desc.local_tokenizer_dir
        assert tok_dir.is_dir(), f"Missing local tokenizer directory {tok_dir}"

        tok_report = verify_model_asset_directory(
            tok_dir,
            desc,
            require_full_weights=False,
            allow_tokenizer_only=True,
        )
        assert tok_report.verified is True
        assert tok_report.status == AssetStatus.TOKENIZER_ONLY.value
        assert tok_report.full_weights_ready is False
        assert tok_report.execution_ready is False
        assert set(tok_report.missing_weight_files) == set(desc.required_weight_files)

        full_report = verify_model_asset_directory(
            tok_dir,
            desc,
            require_full_weights=True,
            allow_tokenizer_only=False,
        )
        assert full_report.verified is False
        assert full_report.full_weights_ready is False
        assert full_report.execution_ready is False
        assert set(full_report.missing_files) == set(desc.required_weight_files)
        assert f"FULL_WEIGHTS_REQUIRED_BUT_MISSING:{model_key}" in full_report.errors


