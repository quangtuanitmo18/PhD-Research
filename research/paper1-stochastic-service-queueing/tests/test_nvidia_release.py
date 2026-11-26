"""Tests for offline release packaging and planning-only budget arithmetic."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

import paper1.nvidia_release as release_module
from paper1.nvidia_contract import ArrivalMode, expand_runs, load_campaign
from paper1.nvidia_release import RateProbe, estimate_budget, package_release_sources

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_PATH = ROOT / "configs" / "nvidia-campaign-v1.toml"


def test_budget_two_sequential_100_request_plans_at_two_per_second_is_110_seconds():
    plan = expand_runs(load_campaign(CAMPAIGN_PATH))[0]
    plans = (
        replace(plan, run_id="a", attempt_budget=100),
        replace(plan, run_id="b", attempt_budget=100),
    )
    report = estimate_budget(
        plans, {"a": RateProbe(2.0), "b": RateProbe(2.0)}, 10.0, 3.0
    )

    assert report.lower_seconds == 110.0
    assert report.base_seconds == 110.0
    assert report.upper_seconds == 160.0
    assert report.cost_lower == pytest.approx(3.0 * 110.0 / 3600.0)
    assert report.cost_base == pytest.approx(3.0 * 110.0 / 3600.0)
    assert report.is_estimate is True
    assert "known fixed time" in report.lower_assumption
    assert "calibrated drain" in report.base_assumption
    assert "planning buffer" in report.upper_assumption
    assert [variable.run_id for variable in report.variables] == ["a", "b"]


def test_open_loop_budget_uses_last_offset_and_drain_without_fake_throughput():
    plan = next(
        run
        for run in expand_runs(load_campaign(CAMPAIGN_PATH))
        if run.arrival_mode is ArrivalMode.POISSON_RHO
    )
    report = estimate_budget(
        (replace(plan, run_id="open", attempt_budget=100),),
        {
            "open": RateProbe(
                requests_per_second=None,
                last_scheduled_arrival_offset_s=47.5,
                calibrated_drain_seconds=3.0,
                source="frozen schedule plus measured drain",
            )
        },
        10.0,
        1.0,
    )

    assert report.lower_seconds == 57.5
    assert report.base_seconds == 60.5
    assert report.upper_seconds == 85.75
    assert report.variables[0].requests_per_second is None
    assert report.variables[0].last_scheduled_arrival_offset_s == 47.5
    assert "600-second safety ceiling" in report.upper_assumption


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda plans, probes: ((plans[0], plans[0]), probes), "duplicate run_id"),
        (
            lambda plans, probes: ((replace(plans[0], attempt_budget=0),), probes),
            "attempt budget",
        ),
        (
            lambda plans, probes: (plans, {plans[0].run_id: RateProbe(float("nan"))}),
            "probe rate",
        ),
    ],
)
def test_budget_rejects_duplicate_or_invalid_plan_inputs(mutation, message):
    plan = expand_runs(load_campaign(CAMPAIGN_PATH))[0]
    plans, probes = mutation((plan,), {plan.run_id: RateProbe(2.0)})
    with pytest.raises(ValueError, match=message):
        estimate_budget(plans, probes, 0.0, 1.0)


def test_source_package_includes_explicit_untracked_source_and_dependency_locks(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "untracked.py").write_text("x = 1\n", encoding="utf-8")
    (source / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    inventory = package_release_sources(
        source, ("untracked.py", "uv.lock"), tmp_path / "package"
    )
    assert {row.path for row in inventory.files} == {"untracked.py", "uv.lock"}
    assert inventory.lock_files == ("uv.lock",)
    assert inventory.build_code_sha256


def test_source_package_allows_nested_project_destination_and_no_replace(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "sourcefile.py").write_text("x = 1\n", encoding="utf-8")
    (project / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    destination = project / "data" / "staging" / "source"

    inventory = package_release_sources(
        project, ("sourcefile.py", "uv.lock"), destination
    )

    assert {row.path for row in inventory.files} == {"sourcefile.py", "uv.lock"}
    assert (destination / "sourcefile.py").read_text(encoding="utf-8") == "x = 1\n"
    with pytest.raises(FileExistsError):
        package_release_sources(project, ("sourcefile.py", "uv.lock"), destination)
    assert (destination / "sourcefile.py").read_text(encoding="utf-8") == "x = 1\n"


@pytest.mark.parametrize(
    "name",
    [".env", ".env.local", ".env.production", "raw/data.py", "models/config.py", "id_rsa"],
)
def test_source_package_rejects_secret_raw_and_model_paths(tmp_path, name):
    source = tmp_path / "source"
    path = source / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not secret\n", encoding="utf-8")
    with pytest.raises(ValueError, match="forbidden"):
        package_release_sources(source, (name,), tmp_path / "package")


def test_source_package_detects_raw_secret_values_but_allows_variable_names(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "settings.py").write_text(
        'OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]\n', encoding="utf-8"
    )
    package_release_sources(source, ("settings.py",), tmp_path / "safe")

    (source / "leaked.txt").write_text(
        "token = sk-abcdefghijklmnopqrstuvwxyz123456\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="credential material"):
        package_release_sources(source, ("leaked.txt",), tmp_path / "leaked")


def test_source_package_rejects_path_escape_and_symlink_ancestors(tmp_path):
    real = tmp_path / "real"
    source = real / "source"
    source.mkdir(parents=True)
    (source / "module.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="allowlist"):
        package_release_sources(source, ("../escape",), tmp_path / "escape")

    linked = tmp_path / "linked"
    linked.symlink_to(real, target_is_directory=True)
    with pytest.raises(OSError, match="no-follow"):
        package_release_sources(linked / "source", ("module.py",), tmp_path / "linked-copy")


def test_source_package_atomic_no_replace_preserves_competing_destination(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "module.py").write_text("x = 1\n", encoding="utf-8")
    destination = tmp_path / "package"
    original = release_module._rename_no_replace

    def competing_publish(staging, target):
        target.mkdir()
        (target / "owner.txt").write_text("existing\n", encoding="utf-8")
        original(staging, target)

    monkeypatch.setattr(release_module, "_rename_no_replace", competing_publish)
    with pytest.raises(FileExistsError):
        package_release_sources(source, ("module.py",), destination)
    assert (destination / "owner.txt").read_text(encoding="utf-8") == "existing\n"


def _make_valid_safetensors_bytes(
    tensor_name: str = "weight", payload: bytes = b"\x00" * 16
) -> bytes:
    import json as _json

    header = _json.dumps(
        {
            tensor_name: {
                "dtype": "F16",
                "shape": [2, 4],
                "data_offsets": [0, len(payload)],
            }
        }
    ).encode("utf-8")
    return len(header).to_bytes(8, byteorder="little", signed=False) + header + payload


def _populate_verified_model_dir(
    target_dir: Path,
    model_key: str,
    *,
    include_weights: bool = True,
) -> None:
    import json as _json
    import shutil as _shutil

    desc = release_module.PINNED_MODEL_ASSET_DESCRIPTORS[model_key]
    src_tok = ROOT / desc.local_tokenizer_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    for item in src_tok.iterdir():
        if item.is_file():
            _shutil.copy2(item, target_dir / item.name)
    if include_weights:
        shards = [
            w for w in desc.required_weight_files if w != "model.safetensors.index.json"
        ]
        payload = b"\x00" * 16
        weight_map = {f"layers.{idx}.weight": shard for idx, shard in enumerate(shards)}
        (target_dir / "model.safetensors.index.json").write_text(
            _json.dumps(
                {
                    "metadata": {"total_size": len(shards) * len(payload)},
                    "weight_map": weight_map,
                }
            ),
            encoding="utf-8",
        )
        for idx, shard in enumerate(shards):
            (target_dir / shard).write_bytes(
                _make_valid_safetensors_bytes(f"layers.{idx}.weight", payload)
            )


def _write_test_release_json_with_weight_digests(
    out_path: Path,
    *,
    payload: bytes = b"\x00" * 16,
) -> Path:
    import hashlib as _hashlib
    import json as _json

    base_release = _json.loads(
        (ROOT / "environment" / "nvidia" / "release.json").read_text(encoding="utf-8")
    )
    for model_key, desc in release_module.PINNED_MODEL_ASSET_DESCRIPTORS.items():
        shards = [
            w for w in desc.required_weight_files if w != "model.safetensors.index.json"
        ]
        weight_map = {f"layers.{idx}.weight": shard for idx, shard in enumerate(shards)}
        idx_bytes = _json.dumps(
            {
                "metadata": {"total_size": len(shards) * len(payload)},
                "weight_map": weight_map,
            }
        ).encode("utf-8")
        digests = {
            "model.safetensors.index.json": _hashlib.sha256(idx_bytes).hexdigest()
        }
        for idx, shard in enumerate(shards):
            shard_bytes = _make_valid_safetensors_bytes(
                f"layers.{idx}.weight", payload
            )
            digests[shard] = _hashlib.sha256(shard_bytes).hexdigest()
        base_release["models"][model_key]["weight_file_digests"] = digests
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        _json.dumps(base_release, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return out_path


def test_r14_prepare_assets_fails_closed_on_empty_missing_or_mismatched_files(tmp_path):
    release_json = _write_test_release_json_with_weight_digests(
        tmp_path / "test-release.json"
    )

    # 1. Empty asset root -> verified=False, no passing receipt
    empty_root = tmp_path / "empty-assets"
    empty_root.mkdir()
    res_empty = release_module.prepare_release_assets(
        release_json_path=release_json,
        asset_root=empty_root,
        require_full_weights=True,
    )
    assert res_empty.verified is False
    assert res_empty.full_weights_ready is False
    assert len(res_empty.missing_files) > 0
    assert not (empty_root / "prepared-assets-receipt.json").exists()

    # 2. Missing weight shard -> verified=False, exact missing shard reported
    missing_shard_root = tmp_path / "missing-shard"
    _populate_verified_model_dir(
        missing_shard_root / "main7b", "main7b", include_weights=True
    )
    _populate_verified_model_dir(
        missing_shard_root / "external3b", "external3b", include_weights=True
    )
    (missing_shard_root / "main7b" / "model-00004-of-00004.safetensors").unlink()
    res_shard = release_module.prepare_release_assets(
        release_json_path=release_json,
        asset_root=missing_shard_root,
        require_full_weights=True,
    )
    assert res_shard.verified is False
    assert "main7b/model-00004-of-00004.safetensors" in res_shard.missing_files
    assert not (missing_shard_root / "prepared-assets-receipt.json").exists()

    # 3. Missing config.json, tokenizer.json, LICENSE -> verified=False, exact missing files reported
    for missing_meta in ("config.json", "tokenizer.json", "LICENSE"):
        meta_root = tmp_path / f"missing-{missing_meta}"
        _populate_verified_model_dir(
            meta_root / "main7b", "main7b", include_weights=True
        )
        _populate_verified_model_dir(
            meta_root / "external3b", "external3b", include_weights=True
        )
        (meta_root / "main7b" / missing_meta).unlink()
        res_meta = release_module.prepare_release_assets(
            release_json_path=release_json,
            asset_root=meta_root,
            require_full_weights=True,
        )
        assert res_meta.verified is False
        assert f"main7b/{missing_meta}" in res_meta.missing_files
        assert not (meta_root / "prepared-assets-receipt.json").exists()

    # 4. Mismatched REVISION / SHA-256 -> verified=False, exact mismatched file reported
    bad_rev_root = tmp_path / "bad-revision"
    _populate_verified_model_dir(
        bad_rev_root / "main7b", "main7b", include_weights=True
    )
    _populate_verified_model_dir(
        bad_rev_root / "external3b", "external3b", include_weights=True
    )
    (bad_rev_root / "external3b" / "REVISION").write_text(
        "0" * 40 + "\n", encoding="utf-8"
    )
    res_rev = release_module.prepare_release_assets(
        release_json_path=release_json,
        asset_root=bad_rev_root,
        require_full_weights=True,
    )
    assert res_rev.verified is False
    assert "external3b/REVISION" in res_rev.mismatched_files
    assert any("REVISION_MISMATCH" in err for err in res_rev.errors)
    assert not (bad_rev_root / "prepared-assets-receipt.json").exists()


def test_r14_r15_receipt_tampering_and_tokenizer_only_separation(tmp_path):
    import json as _json

    release_json = ROOT / "environment" / "nvidia" / "release.json"
    tok_root = tmp_path / "tok-only-assets"
    _populate_verified_model_dir(tok_root / "main7b", "main7b", include_weights=False)
    _populate_verified_model_dir(
        tok_root / "external3b", "external3b", include_weights=False
    )

    # Full-weights required by default -> fails closed on tokenizer-only directory
    res_default = release_module.prepare_release_assets(
        release_json_path=release_json,
        asset_root=tok_root,
        require_full_weights=True,
        allow_tokenizer_only=False,
    )
    assert res_default.verified is False
    assert res_default.status == release_module.AssetStatus.TOKENIZER_ONLY.value
    assert res_default.full_weights_ready is False
    assert res_default.execution_ready is False

    # Explicit allow_tokenizer_only=True records TOKENIZER_ONLY, never FULL_WEIGHTS_READY
    res_tok = release_module.prepare_release_assets(
        release_json_path=release_json,
        asset_root=tok_root,
        require_full_weights=False,
        allow_tokenizer_only=True,
    )
    assert res_tok.verified is True
    assert res_tok.status == release_module.AssetStatus.TOKENIZER_ONLY.value
    assert res_tok.full_weights_ready is False
    assert res_tok.execution_ready is False
    receipt_path = tok_root / "prepared-assets-receipt.json"
    assert receipt_path.is_file()

    # Tamper with receipt on disk to claim FULL_WEIGHTS_READY & full_weights_ready=True
    tampered = _json.loads(receipt_path.read_text(encoding="utf-8"))
    tampered["status"] = release_module.AssetStatus.FULL_WEIGHTS_READY.value
    tampered["full_weights_ready"] = True
    tampered["execution_ready"] = True
    for m in tampered["models"].values():
        m["status"] = release_module.AssetStatus.FULL_WEIGHTS_READY.value
        m["full_weights_ready"] = True
        m["execution_ready"] = True
    receipt_path.write_text(_json.dumps(tampered, indent=2), encoding="utf-8")

    recheck = release_module.verify_prepared_assets_receipt(
        tok_root,
        release_json_path=release_json,
        require_full_weights=True,
    )
    assert recheck.verified is False
    assert recheck.full_weights_ready is False
    assert recheck.execution_ready is False
    assert any(
        "RECEIPT_ON_DISK_STATUS_MISMATCH" in err
        or "FULL_WEIGHTS_REQUIRED_BUT_MISSING" in err
        for err in recheck.errors
    )


def test_r14_safetensors_extent_key_total_size_and_weight_digest_validation(tmp_path):
    import json as _json

    release_json = _write_test_release_json_with_weight_digests(
        tmp_path / "test-release.json"
    )

    # 1. Truncated safetensors payload -> SAFETENSORS_EXTENT_MISMATCH
    trunc_root = tmp_path / "trunc-shard"
    _populate_verified_model_dir(trunc_root / "main7b", "main7b", include_weights=True)
    _populate_verified_model_dir(
        trunc_root / "external3b", "external3b", include_weights=True
    )
    shard1 = trunc_root / "main7b" / "model-00001-of-00004.safetensors"
    shard1.write_bytes(shard1.read_bytes()[:-2])
    res_trunc = release_module.prepare_release_assets(
        release_json_path=release_json,
        asset_root=trunc_root,
        require_full_weights=True,
    )
    assert res_trunc.verified is False
    assert "main7b/model-00001-of-00004.safetensors" in res_trunc.mismatched_files
    assert any("INVALID_SAFETENSORS_SHARD" in err for err in res_trunc.errors)

    # 2. Mismatched tensor key vs model.safetensors.index.json["weight_map"]
    key_root = tmp_path / "bad-tensor-key"
    _populate_verified_model_dir(key_root / "main7b", "main7b", include_weights=True)
    _populate_verified_model_dir(
        key_root / "external3b", "external3b", include_weights=True
    )
    (key_root / "main7b" / "model-00001-of-00004.safetensors").write_bytes(
        _make_valid_safetensors_bytes("wrong.tensor.name", b"\x00" * 16)
    )
    res_key = release_module.prepare_release_assets(
        release_json_path=release_json,
        asset_root=key_root,
        require_full_weights=True,
    )
    assert res_key.verified is False
    assert any("SHARD_WEIGHT_MAP_KEYS_MISMATCH" in err for err in res_key.errors)

    # 3. Mismatched metadata.total_size vs sum of shard tensor bytes
    size_root = tmp_path / "bad-total-size"
    _populate_verified_model_dir(size_root / "main7b", "main7b", include_weights=True)
    _populate_verified_model_dir(
        size_root / "external3b", "external3b", include_weights=True
    )
    idx_path = size_root / "external3b" / "model.safetensors.index.json"
    idx_payload = _json.loads(idx_path.read_text(encoding="utf-8"))
    idx_payload["metadata"]["total_size"] = 999999
    idx_path.write_text(_json.dumps(idx_payload), encoding="utf-8")
    res_size = release_module.prepare_release_assets(
        release_json_path=release_json,
        asset_root=size_root,
        require_full_weights=True,
    )
    assert res_size.verified is False
    assert any("WEIGHT_INDEX_TOTAL_SIZE_MISMATCH" in err for err in res_size.errors)

    # 4. Pinned weight_file_digests mismatch fails closed
    base_desc = release_module.PINNED_MODEL_ASSET_DESCRIPTORS["external3b"]
    pinned_desc = replace(
        base_desc,
        weight_file_digests={
            w: "f" * 64 for w in base_desc.required_weight_files
        },
    )
    good_root = tmp_path / "good-dir"
    _populate_verified_model_dir(
        good_root / "external3b", "external3b", include_weights=True
    )
    rep_pinned = release_module.verify_model_asset_directory(
        good_root / "external3b",
        pinned_desc,
        require_full_weights=True,
        allow_tokenizer_only=False,
    )
    assert rep_pinned.verified is False
    assert "model-00001-of-00002.safetensors" in rep_pinned.mismatched_files
    assert any("WEIGHT_SHA256_MISMATCH" in err for err in rep_pinned.errors)


def test_r17_vllm_patch_and_dockerfile_contract(tmp_path):
    vllm_src = ROOT / release_module.PINNED_UPSTREAM_VLLM_RELPATH
    patch_path = ROOT / release_module.PINNED_PATCH_RELPATH
    assert release_module.verify_vllm_patch_applies(vllm_src, patch_path) is True

    dockerfile = ROOT / "environment" / "nvidia" / "Dockerfile"
    release_payload = release_module.build_release_descriptor_payload(ROOT)
    ok, errors = release_module.verify_dockerfile_contract(dockerfile, release_payload)
    assert ok is True, f"Dockerfile contract failed: {errors}"

    # Bare python3 -c "import vllm" or unlocked pip install must fail contract verification
    bad_df = tmp_path / "Dockerfile.bad"
    bad_df.write_text(
        dockerfile.read_text(encoding="utf-8")
        + '\nRUN python3 -c "import vllm"\nRUN pip install -e .\n',
        encoding="utf-8",
    )
    ok_bad, bad_errors = release_module.verify_dockerfile_contract(
        bad_df, release_payload
    )
    assert ok_bad is False
    assert "DOCKERFILE_USES_BARE_PYTHON3_FOR_VLLM" in bad_errors
    assert "DOCKERFILE_USES_UNLOCKED_PIP_INSTALL" in bad_errors


def test_p1_1_production_release_rejects_synthetic_weights_and_enforces_pinned_weight_digests(
    tmp_path,
):
    import hashlib as _hashlib
    import json as _json

    prod_release_json = ROOT / "environment" / "nvidia" / "release.json"
    synth_root = tmp_path / "synth-assets"
    _populate_verified_model_dir(
        synth_root / "main7b", "main7b", include_weights=True
    )
    _populate_verified_model_dir(
        synth_root / "external3b", "external3b", include_weights=True
    )

    # 1. Synthetic 714-byte shards MUST fail closed against the production release.json. The
    # reason follows the state of the descriptor (signed 2026-11-17): no digest pinned ->
    # MISSING_PINNED_WEIGHT_DIGEST; digests pinned (PP-2) -> WEIGHT_SHA256_MISMATCH.
    prod_pinned = bool(
        _json.loads(prod_release_json.read_text(encoding="utf-8"))["models"]["main7b"].get("weight_file_digests")
    )
    prod_res = release_module.prepare_release_assets(
        release_json_path=prod_release_json,
        asset_root=synth_root,
        require_full_weights=True,
    )
    assert prod_res.verified is False
    assert prod_res.full_weights_ready is False
    assert prod_res.execution_ready is False
    if prod_pinned:
        assert any(err.startswith("WEIGHT_SHA256_MISMATCH:main7b:") for err in prod_res.errors)
        assert not any(err.startswith("MISSING_PINNED_WEIGHT_DIGEST") for err in prod_res.errors)
    else:
        assert any(
            err == "MISSING_PINNED_WEIGHT_DIGEST:main7b:model.safetensors.index.json"
            for err in prod_res.errors
        )
    shard_reason = "WEIGHT_SHA256_MISMATCH" if prod_pinned else "MISSING_PINNED_WEIGHT_DIGEST"
    assert any(
        err == f"{shard_reason}:main7b:model-00001-of-00004.safetensors"
        or err.startswith(f"{shard_reason}:main7b:model-00001-of-00004.safetensors:")
        for err in prod_res.errors
    )
    assert not (synth_root / "prepared-assets-receipt.json").exists()

    # 2. Dedicated test release descriptor with full 64-hex weight_file_digests succeeds
    test_release_json = _write_test_release_json_with_weight_digests(
        tmp_path / "test-release.json"
    )
    ok_res = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=synth_root,
        require_full_weights=True,
    )
    assert ok_res.verified is True
    assert ok_res.status == release_module.AssetStatus.FULL_WEIGHTS_READY.value
    assert ok_res.full_weights_ready is True
    assert ok_res.execution_ready is True
    receipt_path = synth_root / "prepared-assets-receipt.json"
    assert receipt_path.is_file()

    # 3. Replacing a shard on disk AND self-updating observed_weight_digests in receipt still fails closed against release.json
    alt_shard_bytes = _make_valid_safetensors_bytes("layers.0.weight", b"\x01" * 16)
    (synth_root / "main7b" / "model-00001-of-00004.safetensors").write_bytes(
        alt_shard_bytes
    )
    forged_rec = _json.loads(receipt_path.read_text(encoding="utf-8"))
    forged_rec["models"]["main7b"]["observed_weight_digests"][
        "model-00001-of-00004.safetensors"
    ] = _hashlib.sha256(alt_shard_bytes).hexdigest()
    receipt_path.write_text(_json.dumps(forged_rec, indent=2), encoding="utf-8")

    recheck = release_module.verify_prepared_assets_receipt(
        synth_root,
        release_json_path=test_release_json,
        require_full_weights=True,
    )
    assert recheck.verified is False
    assert recheck.full_weights_ready is False
    assert recheck.execution_ready is False
    assert "main7b/model-00001-of-00004.safetensors" in recheck.mismatched_files
    assert any("WEIGHT_SHA256_MISMATCH:main7b:model-00001-of-00004.safetensors" in e for e in recheck.errors)


def test_p1_2_malformed_and_mismatched_receipts_fail_closed(tmp_path):
    import json as _json

    prod_release_json = ROOT / "environment" / "nvidia" / "release.json"
    test_release_json = _write_test_release_json_with_weight_digests(
        tmp_path / "test-release.json"
    )
    asset_root = tmp_path / "assets"
    _populate_verified_model_dir(asset_root / "main7b", "main7b", include_weights=True)
    _populate_verified_model_dir(
        asset_root / "external3b", "external3b", include_weights=True
    )
    prep = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=asset_root,
        require_full_weights=True,
    )
    assert prep.verified is True
    assets_receipt_path = asset_root / "prepared-assets-receipt.json"
    valid_assets_rec = _json.loads(assets_receipt_path.read_text(encoding="utf-8"))

    # 1. Prepared-assets receipt malformed root types ([], {}, null) and missing/mismatched fields
    for bad_content in (
        "[]",
        "{}",
        "null",
        _json.dumps({**valid_assets_rec, "schema_version": "wrong-v1"}),
        _json.dumps({**valid_assets_rec, "release_descriptor_sha256": "0" * 64}),
        _json.dumps({**valid_assets_rec, "models": {}}),
        _json.dumps(
            {
                **valid_assets_rec,
                "models": {"main7b": valid_assets_rec["models"]["main7b"]},
            }
        ),
    ):
        assets_receipt_path.write_text(bad_content, encoding="utf-8")
        res = release_module.verify_prepared_assets_receipt(
            asset_root,
            release_json_path=test_release_json,
            require_full_weights=True,
        )
        assert res.verified is False
        assert res.full_weights_ready is False
        assert res.execution_ready is False
        assert len(res.errors) > 0

    # Restore valid assets receipt, then verify against a DIFFERENT release.json (prod_release_json) -> mismatch
    assets_receipt_path.write_text(
        _json.dumps(valid_assets_rec, indent=2), encoding="utf-8"
    )
    mismatch_res = release_module.verify_prepared_assets_receipt(
        asset_root,
        release_json_path=prod_release_json,
        require_full_weights=False,
    )
    assert mismatch_res.verified is False
    assert "RECEIPT_RELEASE_DESCRIPTOR_SHA256_MISMATCH" in mismatch_res.errors

    # 2. Layer-2 build receipt malformed root types ([], {}, null) and missing/mismatched fields
    build_rec_path = tmp_path / "build-receipt.json"
    # Expectations follow the state of the shipped release-assets-v2 tree (R27; decision of
    # 2026-11-16). Placeholder: a build receipt alone makes the release ready. Built tree: the
    # same receipt is NOT ready until it also binds the tokenizer recount run in the built image.
    tree_built = (
        release_module.workload_assets_v2_status(ROOT / release_module.WORKLOAD_ASSETS_V2_MANIFEST)
        == release_module.WORKLOAD_ASSETS_V2_BUILT
    )
    valid_build_rec = release_module.write_build_delivery_receipt(
        release_json_path=prod_release_json,
        receipt_path=build_rec_path,
        repo_root=ROOT,
        built_image_digest="sha256:" + "b" * 64,
    )
    if tree_built:
        without_recount = release_module.verify_release_and_receipt(
            prod_release_json,
            repo_root=ROOT,
            receipt_path=build_rec_path,
        )
        assert without_recount.release_ready is False
        assert "RECEIPT_MISSING_TOKENIZER_RECOUNT" in without_recount.errors
        assert "G2_TOKENIZER_RECOUNT" in without_recount.pending_gates
        build_rec_path = tmp_path / "build-receipt-with-recount.json"
        valid_build_rec = release_module.write_build_delivery_receipt(
            release_json_path=prod_release_json,
            receipt_path=build_rec_path,
            repo_root=ROOT,
            built_image_digest="sha256:" + "b" * 64,
            built_image_id="sha256:" + "b" * 64,
            recount_manifest_sha256="c" * 64,
            recount_image_id="sha256:" + "b" * 64,
        )
    assert (
        release_module.verify_release_and_receipt(
            prod_release_json,
            repo_root=ROOT,
            receipt_path=build_rec_path,
        ).release_ready
        is True
    )

    for bad_build_content in (
        "[]",
        "{}",
        "null",
        _json.dumps({**valid_build_rec, "schema_version": "wrong-v1"}),
        _json.dumps({**valid_build_rec, "release_descriptor_sha256": "0" * 64}),
        _json.dumps({**valid_build_rec, "build_code_sha256": "0" * 64}),
        _json.dumps(
            {
                k: v
                for k, v in valid_build_rec.items()
                if k != "release_descriptor_sha256"
            }
        ),
    ):
        build_rec_path.write_text(bad_build_content, encoding="utf-8")
        rep = release_module.verify_release_and_receipt(
            prod_release_json,
            repo_root=ROOT,
            receipt_path=build_rec_path,
        )
        assert rep.release_ready is False
        assert "G2_DOCKER_IMAGE_BUILD" in rep.pending_gates
        assert len(rep.errors) > 0


def test_p1_3_non_destructive_staging_and_no_overwrite_guarantees(tmp_path):
    test_release_json = _write_test_release_json_with_weight_digests(
        tmp_path / "test-release.json"
    )
    source_root = tmp_path / "source-models"
    _populate_verified_model_dir(
        source_root / "main7b", "main7b", include_weights=True
    )
    _populate_verified_model_dir(
        source_root / "external3b", "external3b", include_weights=True
    )

    # 1. Existing non-empty asset_root with sentinel.txt must NOT be deleted or overwritten
    existing_dest = tmp_path / "existing-dest"
    existing_dest.mkdir()
    sentinel = existing_dest / "sentinel.txt"
    sentinel.write_text("DO_NOT_DELETE\n", encoding="utf-8")
    res_exist = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=existing_dest,
        source_root=source_root,
        require_full_weights=True,
    )
    assert res_exist.verified is False
    assert "DESTINATION_ALREADY_EXISTS_NON_EMPTY" in res_exist.errors
    assert sentinel.read_text(encoding="utf-8") == "DO_NOT_DELETE\n"

    # 2. Failed materialization (second model missing in source_root) leaves no partial target or receipt
    partial_source = tmp_path / "partial-source"
    _populate_verified_model_dir(
        partial_source / "main7b", "main7b", include_weights=True
    )
    clean_dest = tmp_path / "clean-dest"
    res_fail = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=clean_dest,
        source_root=partial_source,
        require_full_weights=True,
    )
    assert res_fail.verified is False
    assert not clean_dest.exists()

    # 3. Successful materialization followed by re-run refuses to overwrite existing receipt/assets
    res_ok = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=clean_dest,
        source_root=source_root,
        require_full_weights=True,
    )
    assert res_ok.verified is True
    receipt_path = clean_dest / "prepared-assets-receipt.json"
    original_receipt_bytes = receipt_path.read_bytes()

    res_rerun = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=clean_dest,
        source_root=source_root,
        require_full_weights=True,
    )
    assert res_rerun.verified is False
    assert "EXISTING_RECEIPT_REFUSED_NO_OVERWRITE" in res_rerun.errors
    assert receipt_path.read_bytes() == original_receipt_bytes

    # 4. Symlink destination or receipt path is rejected without following symlink
    real_dir = tmp_path / "real-target"
    real_dir.mkdir()
    (real_dir / "keep.txt").write_text("SAFE\n", encoding="utf-8")
    symlink_dest = tmp_path / "symlink-dest"
    symlink_dest.symlink_to(real_dir, target_is_directory=True)
    res_sym = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=symlink_dest,
        source_root=source_root,
        require_full_weights=True,
    )
    assert res_sym.verified is False
    assert "SYMLINK_PATH_REJECTED" in res_sym.errors
    assert (real_dir / "keep.txt").read_text(encoding="utf-8") == "SAFE\n"

    # 5. stage_docker_build_context and package_release_transfer_bundle refuse existing dirs and symlinks
    with pytest.raises(FileExistsError):
        release_module.stage_docker_build_context(
            repo_root=ROOT,
            stage_dir=existing_dest,
        )
    assert sentinel.read_text(encoding="utf-8") == "DO_NOT_DELETE\n"

    with pytest.raises(FileExistsError):
        release_module.package_release_transfer_bundle(
            repo_root=ROOT,
            out_dir=existing_dest,
        )
    assert sentinel.read_text(encoding="utf-8") == "DO_NOT_DELETE\n"

    with pytest.raises((FileExistsError, OSError)):
        release_module.stage_docker_build_context(
            repo_root=ROOT,
            stage_dir=symlink_dest,
        )
    assert (real_dir / "keep.txt").read_text(encoding="utf-8") == "SAFE\n"


def test_p1_4_download_authorization_requires_exact_release_sha256_and_prepare_assets_scope(
    tmp_path,
):
    import hashlib as _hashlib

    test_release_json = _write_test_release_json_with_weight_digests(
        tmp_path / "test-release.json"
    )
    actual_release_sha = _hashlib.sha256(test_release_json.read_bytes()).hexdigest()
    calls: list[tuple[str, str, Path]] = []

    def fake_downloader(repo_id: str, revision: str, dest: Path) -> None:
        calls.append((repo_id, revision, dest))
        model_key = "main7b" if "7B" in repo_id else "external3b"
        _populate_verified_model_dir(dest, model_key, include_weights=True)

    # 1. Wrong manifest_sha256 -> blocked before any download call
    res_bad_sha = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=tmp_path / "dl-bad-sha",
        require_full_weights=True,
        download_pinned_snapshot=True,
        authorization={
            "manifest_sha256": "a" * 64,
            "run_scope": "prepare-assets",
            "stage_scope": "prepare-assets",
            "max_seconds": 300.0,
            "max_usd": 5.0,
            "authorized_by": "supervisor",
        },
        snapshot_downloader=fake_downloader,
    )
    assert res_bad_sha.verified is False
    assert "MANIFEST_SHA256_MISMATCH" in res_bad_sha.errors
    assert len(calls) == 0

    # 2. Campaign execution scopes ("main", "qualify", "pilot") rejected for prepare-assets
    for forbidden_scope in ("main", "qualify", "pilot"):
        res_bad_scope = release_module.prepare_release_assets(
            release_json_path=test_release_json,
            asset_root=tmp_path / f"dl-bad-scope-{forbidden_scope}",
            require_full_weights=True,
            download_pinned_snapshot=True,
            authorization={
                "manifest_sha256": actual_release_sha,
                "run_scope": forbidden_scope,
                "stage_scope": forbidden_scope,
                "max_seconds": 300.0,
                "max_usd": 5.0,
                "authorized_by": "supervisor",
            },
            snapshot_downloader=fake_downloader,
        )
        assert res_bad_scope.verified is False
        assert "SCOPE_MISMATCH:expected=prepare-assets" in res_bad_scope.errors
        assert len(calls) == 0

    # 3. Exact release_descriptor_sha256 + "prepare-assets" scope succeeds and invokes downloader
    res_good = release_module.prepare_release_assets(
        release_json_path=test_release_json,
        asset_root=tmp_path / "dl-good",
        require_full_weights=True,
        download_pinned_snapshot=True,
        authorization={
            "manifest_sha256": actual_release_sha,
            "run_scope": "prepare-assets",
            "stage_scope": "prepare-assets",
            "max_seconds": 300.0,
            "max_usd": 5.0,
            "authorized_by": "supervisor",
        },
        snapshot_downloader=fake_downloader,
    )
    assert res_good.verified is True
    assert res_good.full_weights_ready is True
    assert len(calls) == 2


@pytest.mark.parametrize("status", [[], {}])
def test_r3_receipt_status_wrong_type_returns_failed_report(tmp_path, status):
    import json

    release = _write_test_release_json_with_weight_digests(tmp_path / "release.json")
    assets = tmp_path / "assets"
    for key in ("main7b", "external3b"):
        _populate_verified_model_dir(assets / key, key, include_weights=True)
    assert release_module.prepare_release_assets(
        release_json_path=release, asset_root=assets
    ).verified
    receipt = assets / "prepared-assets-receipt.json"
    payload = json.loads(receipt.read_text())
    payload["status"] = status
    receipt.write_text(json.dumps(payload))
    report = release_module.verify_prepared_assets_receipt(
        assets, release_json_path=release
    )
    assert not report.verified
    assert not report.execution_ready
    assert any(error.startswith("INVALID_RECEIPT_STATUS:") for error in report.errors)


def test_r3_materialization_refuses_existing_empty_destination(tmp_path):
    release = _write_test_release_json_with_weight_digests(tmp_path / "release.json")
    source = tmp_path / "source"
    for key in ("main7b", "external3b"):
        _populate_verified_model_dir(source / key, key, include_weights=True)
    destination = tmp_path / "destination"
    destination.mkdir()
    result = release_module.prepare_release_assets(
        release_json_path=release, source_root=source, asset_root=destination
    )
    assert not result.verified
    assert list(destination.iterdir()) == []


def test_r3_materialization_refuses_external_receipt_before_publishing(tmp_path):
    release = _write_test_release_json_with_weight_digests(tmp_path / "release.json")
    source = tmp_path / "source"
    for key in ("main7b", "external3b"):
        _populate_verified_model_dir(source / key, key, include_weights=True)
    destination = tmp_path / "destination"
    external = tmp_path / "external-receipt.json"
    result = release_module.prepare_release_assets(
        release_json_path=release, source_root=source,
        asset_root=destination, receipt_out=external,
    )
    assert not result.verified
    assert not destination.exists()
    assert not external.exists()


@pytest.mark.parametrize("failure_at", ["receipt", "publish"])
def test_r3_materialization_failure_leaves_no_output_and_can_retry(
    tmp_path, monkeypatch, failure_at,
):
    release = _write_test_release_json_with_weight_digests(tmp_path / "release.json")
    source = tmp_path / "source"
    for key in ("main7b", "external3b"):
        _populate_verified_model_dir(source / key, key, include_weights=True)
    destination = tmp_path / "destination"
    write = release_module._atomic_write_no_replace
    rename = release_module._rename_no_replace

    def failing_write(path, data):
        if failure_at == "receipt" and path.name == "prepared-assets-receipt.json":
            raise OSError("injected receipt write failure")
        return write(path, data)

    def failing_publish(src, dst):
        if failure_at == "publish" and dst == destination:
            raise OSError("injected final publication failure")
        return rename(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(release_module, "_atomic_write_no_replace", failing_write)
        patch.setattr(release_module, "_rename_no_replace", failing_publish)
        result = release_module.prepare_release_assets(
            release_json_path=release, source_root=source, asset_root=destination
        )
    assert not result.verified
    assert not destination.exists()
    assert not list(tmp_path.glob(".destination.prepare-*"))
    result = release_module.prepare_release_assets(
        release_json_path=release, source_root=source, asset_root=destination,
        receipt_out=destination / "prepared-assets-receipt.json",
    )
    assert result.verified
    assert release_module.verify_prepared_assets_receipt(
        destination, release_json_path=release
    ).verified
