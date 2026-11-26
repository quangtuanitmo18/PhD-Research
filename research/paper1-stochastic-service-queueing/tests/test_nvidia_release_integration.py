"""Integration tests for Task T6 release verification, asset preparation, and Docker staging."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from paper1.nvidia_commands import campaign_main
from paper1.nvidia_release import (
    PINNED_MODEL_ASSET_DESCRIPTORS,
    PINNED_UPSTREAM_VLLM_RELPATH,
    REQUIRED_RELEASE_SOURCE_FILES,
    AssetStatus,
    build_release_descriptor_payload,
    compute_build_code_sha256,
    package_release_transfer_bundle,
    stage_docker_build_context,
    verify_prepared_assets_receipt,
    verify_release_and_receipt,
    verify_release_descriptor,
    write_build_delivery_receipt,
)

ROOT = Path(__file__).resolve().parents[1]
RELEASE_JSON = ROOT / "environment" / "nvidia" / "release.json"


def _make_valid_safetensors_bytes(
    tensor_name: str = "weight", payload: bytes = b"\x00" * 32
) -> bytes:
    header = json.dumps(
        {
            tensor_name: {
                "dtype": "F16",
                "shape": [4, 4],
                "data_offsets": [0, len(payload)],
            }
        }
    ).encode("utf-8")
    return len(header).to_bytes(8, byteorder="little", signed=False) + header + payload


def _populate_model_dir(
    target_dir: Path,
    model_key: str,
    *,
    include_weights: bool = True,
) -> None:
    desc = PINNED_MODEL_ASSET_DESCRIPTORS[model_key]
    src_tok = ROOT / desc.local_tokenizer_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    for item in src_tok.iterdir():
        if item.is_file():
            shutil.copy2(item, target_dir / item.name)
    if include_weights:
        shards = [
            w for w in desc.required_weight_files if w != "model.safetensors.index.json"
        ]
        payload = b"\x00" * 32
        weight_map = {f"layers.{idx}.weight": shard for idx, shard in enumerate(shards)}
        (target_dir / "model.safetensors.index.json").write_text(
            json.dumps(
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
    payload: bytes = b"\x00" * 32,
) -> Path:
    import hashlib as _hashlib

    base_release = json.loads(RELEASE_JSON.read_text(encoding="utf-8"))
    for model_key, desc in PINNED_MODEL_ASSET_DESCRIPTORS.items():
        shards = [
            w for w in desc.required_weight_files if w != "model.safetensors.index.json"
        ]
        weight_map = {f"layers.{idx}.weight": shard for idx, shard in enumerate(shards)}
        idx_bytes = json.dumps(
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
        json.dumps(base_release, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return out_path


def test_cli_prepare_assets_failure_and_success_modes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Empty asset root fails closed with exit code 2
    empty_root = tmp_path / "empty"
    empty_root.mkdir()
    rc = campaign_main(
        [
            "prepare-assets",
            "--release",
            str(RELEASE_JSON),
            "--asset-root",
            str(empty_root),
        ]
    )
    assert rc == 2
    out = json.loads(capsys.readouterr().out)
    assert out["verified"] is False
    assert out["full_weights_ready"] is False
    assert len(out["missing_files"]) > 0
    assert not (empty_root / "prepared-assets-receipt.json").exists()

    # 2. Unapproved network download flag fails closed with exit code 2
    dl_root = tmp_path / "dl-blocked"
    rc_dl = campaign_main(
        [
            "prepare-assets",
            "--release",
            str(RELEASE_JSON),
            "--asset-root",
            str(dl_root),
            "--download-pinned-snapshot",
        ]
    )
    assert rc_dl == 2
    out_dl = json.loads(capsys.readouterr().out)
    assert out_dl["verified"] is False
    assert "UNAPPROVED_NETWORK_DOWNLOAD_BLOCKED" in out_dl["errors"]
    assert not (dl_root / "prepared-assets-receipt.json").exists()

    # 3a. Synthetic 714-byte shards against production RELEASE_JSON (weight_file_digests={}) fail closed
    full_root = tmp_path / "full-ready"
    _populate_model_dir(full_root / "main7b", "main7b", include_weights=True)
    _populate_model_dir(full_root / "external3b", "external3b", include_weights=True)
    rc_prod_synth = campaign_main(
        [
            "prepare-assets",
            "--release",
            str(RELEASE_JSON),
            "--asset-root",
            str(full_root),
        ]
    )
    assert rc_prod_synth == 2
    out_prod_synth = json.loads(capsys.readouterr().out)
    assert out_prod_synth["verified"] is False
    assert out_prod_synth["full_weights_ready"] is False
    assert out_prod_synth["execution_ready"] is False
    # The reason follows the state of the descriptor (signed 2026-11-17): unpinned ->
    # MISSING_PINNED_WEIGHT_DIGEST; digests pinned (PP-2) -> WEIGHT_SHA256_MISMATCH. Either way
    # the synthetic shards are refused.
    prod_pinned = bool(json.loads(RELEASE_JSON.read_text(encoding="utf-8"))["models"]["main7b"].get("weight_file_digests"))
    expected_reason = "WEIGHT_SHA256_MISMATCH" if prod_pinned else "MISSING_PINNED_WEIGHT_DIGEST"
    assert any(expected_reason in err for err in out_prod_synth["errors"])
    assert not (full_root / "prepared-assets-receipt.json").exists()

    # 3b. Full verified model directories with test release descriptor containing pinned weight_file_digests succeed
    test_release_json = _write_test_release_json_with_weight_digests(
        tmp_path / "test-release.json"
    )
    rc_ok = campaign_main(
        [
            "prepare-assets",
            "--release",
            str(test_release_json),
            "--asset-root",
            str(full_root),
        ]
    )
    assert rc_ok == 0
    out_ok = json.loads(capsys.readouterr().out)
    assert out_ok["verified"] is True
    assert out_ok["status"] == AssetStatus.FULL_WEIGHTS_READY.value
    assert out_ok["full_weights_ready"] is True
    assert out_ok["execution_ready"] is True
    assert (full_root / "prepared-assets-receipt.json").is_file()

    # 4. Deleting a weight shard after receipt creation is caught on re-verification
    (full_root / "external3b" / "model-00002-of-00002.safetensors").unlink()
    recheck = verify_prepared_assets_receipt(
        full_root,
        release_json_path=test_release_json,
        require_full_weights=True,
    )
    assert recheck.verified is False
    assert "external3b/model-00002-of-00002.safetensors" in recheck.missing_files


def test_tokenizer_only_assets_blocked_across_all_execution_commands(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tok_root = tmp_path / "tok-only"
    _populate_model_dir(tok_root / "main7b", "main7b", include_weights=False)
    _populate_model_dir(tok_root / "external3b", "external3b", include_weights=False)

    rc_tok = campaign_main(
        [
            "prepare-assets",
            "--release",
            str(RELEASE_JSON),
            "--asset-root",
            str(tok_root),
            "--allow-tokenizer-only",
        ]
    )
    assert rc_tok == 0
    out_tok = json.loads(capsys.readouterr().out)
    assert out_tok["verified"] is True
    assert out_tok["status"] == AssetStatus.TOKENIZER_ONLY.value
    assert out_tok["full_weights_ready"] is False
    assert out_tok["execution_ready"] is False

    # Forge the receipt on disk to claim FULL_WEIGHTS_READY
    receipt_path = tok_root / "prepared-assets-receipt.json"
    forged = json.loads(receipt_path.read_text(encoding="utf-8"))
    forged["status"] = AssetStatus.FULL_WEIGHTS_READY.value
    forged["full_weights_ready"] = True
    forged["execution_ready"] = True
    receipt_path.write_text(json.dumps(forged, indent=2), encoding="utf-8")

    # Configure a campaign root pointing to the tokenizer-only asset_root
    campaigns_root = tmp_path / "campaigns"
    campaign_id = "p1-nv-20261023T120000Z-tokblock"
    campaign_dir = campaigns_root / campaign_id
    manifest_dir = campaign_dir / "manifest"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(RELEASE_JSON, manifest_dir / "release.json")
    shutil.copy2(receipt_path, manifest_dir / "prepared-assets-receipt.json")

    auth_path = tmp_path / "auth.json"
    auth_path.write_text(
        json.dumps(
            {
                "manifest_sha256": "a" * 64,
                "run_scope": campaign_id,
                "stage_scope": "qualify",
                "max_seconds": 300.0,
                "max_usd": 5.0,
            }
        ),
        encoding="utf-8",
    )

    for cmd_args in (
        [
            "preflight",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--release",
            str(RELEASE_JSON),
        ],
        [
            "qualify",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--authorization",
            str(auth_path),
        ],
        [
            "estimate",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--authorization",
            str(auth_path),
        ],
        [
            "freeze",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--approvals",
            str(auth_path),
        ],
        [
            "collect",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--manifest",
            str(auth_path),
        ],
    ):
        rc = campaign_main(cmd_args)
        assert rc == 2, f"Expected exit code 2 for {cmd_args[0]}, got {rc}"

    # Deleting prepared-assets-receipt.json (or replacing with a symlink) when v2 release.json is present also fails closed
    (manifest_dir / "prepared-assets-receipt.json").unlink()
    for cmd_args in (
        [
            "preflight",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--release",
            str(RELEASE_JSON),
        ],
        [
            "qualify",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--authorization",
            str(auth_path),
        ],
        [
            "estimate",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--authorization",
            str(auth_path),
        ],
        [
            "freeze",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--approvals",
            str(auth_path),
        ],
        [
            "collect",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--manifest",
            str(auth_path),
        ],
    ):
        rc = campaign_main(cmd_args)
        assert rc == 2, f"Expected exit code 2 without receipt for {cmd_args[0]}, got {rc}"


def _assets_v2_built() -> bool:
    from paper1.nvidia_release import (
        WORKLOAD_ASSETS_V2_BUILT,
        WORKLOAD_ASSETS_V2_MANIFEST,
        workload_assets_v2_status,
    )

    return workload_assets_v2_status(ROOT / WORKLOAD_ASSETS_V2_MANIFEST) == WORKLOAD_ASSETS_V2_BUILT


def _copy_built_assets_v2(repo_copy: Path) -> None:
    """Follow the state of the shipped tree (decision of 2026-11-16): with release-assets-v2
    built, the descriptor verifies the whole tree, so an isolated repo copy must carry it (the
    subfolders are gitignored and are not in REQUIRED_RELEASE_SOURCE_FILES). Placeholder: no-op."""
    from paper1.nvidia_release import WORKLOAD_ASSETS_V2_DIR

    if _assets_v2_built():
        shutil.copytree(ROOT / WORKLOAD_ASSETS_V2_DIR, repo_copy / WORKLOAD_ASSETS_V2_DIR, dirs_exist_ok=True)


def _recount_receipt_fields(image_digest: str) -> dict[str, str]:
    """Receipt fields that bind the tokenizer recount, required once the tree is built."""
    if not _assets_v2_built():
        return {}
    return {"built_image_id": image_digest, "recount_manifest_sha256": "c" * 64, "recount_image_id": image_digest}


def test_release_check_complete_inventory_and_one_byte_mutation_detection(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = verify_release_descriptor(RELEASE_JSON, repo_root=ROOT)
    assert report.descriptor_verified is True
    assert report.verified_file_count == len(REQUIRED_RELEASE_SOURCE_FILES)
    assert report.errors == ()

    payload = json.loads(RELEASE_JSON.read_text(encoding="utf-8"))
    assert "environment/nvidia/release.json" not in payload["file_digests"]
    assert "release.json" not in payload["file_digests"]
    for req_file in (
        "src/paper1/backends/openai_stream.py",
        "src/paper1/vllm_admission.py",
        "src/paper1/nvidia_runtime.py",
        "src/paper1/nvidia_commands.py",
        "src/paper1/nvidia_release.py",
        "experiments/patches/vllm-0.25.0-admission.patch",
        "environment/nvidia/Dockerfile",
        "environment/nvidia/build-release.sh",
        "environment/nvidia/entrypoint.sh",
        "uv.lock",
        "pyproject.toml",
    ):
        assert req_file in payload["file_digests"]

    # Descriptor-only check exits 0 on clean repository
    assert (
        campaign_main(
            [
                "release-check",
                "--release",
                str(RELEASE_JSON),
                "--descriptor-only",
                "--offline",
            ]
        )
        == 0
    )
    _ = capsys.readouterr()

    # --require-full-weights without --asset-root must fail closed even if --descriptor-only is passed
    assert (
        campaign_main(
            [
                "release-check",
                "--release",
                str(RELEASE_JSON),
                "--descriptor-only",
                "--require-full-weights",
                "--offline",
            ]
        )
        == 2
    )
    out_req_fw = json.loads(capsys.readouterr().out)
    assert out_req_fw["release_ready"] is False
    assert "MISSING_ASSET_ROOT_FOR_FULL_WEIGHTS" in out_req_fw["errors"]

    # Without --descriptor-only and without a Layer 2 build receipt, G2 is pending -> exits 2
    assert (
        campaign_main(
            [
                "release-check",
                "--release",
                str(RELEASE_JSON),
                "--offline",
            ]
        )
        == 2
    )
    out_pending = json.loads(capsys.readouterr().out)
    assert out_pending["descriptor_verified"] is True
    assert out_pending["release_ready"] is False
    assert "G2_DOCKER_IMAGE_BUILD" in out_pending["pending_gates"]

    # Stage an isolated copy of the repo to test Layer 2 build receipt and 1-byte mutations
    repo_copy = tmp_path / "repo"
    for relpath in REQUIRED_RELEASE_SOURCE_FILES:
        src = ROOT / relpath
        dst = repo_copy / relpath
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    workload_manifest_rel = "environment/nvidia/release-assets-v1/manifest.json"
    wm_dst = repo_copy / workload_manifest_rel
    wm_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / workload_manifest_rel, wm_dst)
    for desc in PINNED_MODEL_ASSET_DESCRIPTORS.values():
        shutil.copytree(
            ROOT / desc.local_tokenizer_dir,
            repo_copy / desc.local_tokenizer_dir,
        )
    shutil.copytree(
        ROOT / PINNED_UPSTREAM_VLLM_RELPATH,
        repo_copy / PINNED_UPSTREAM_VLLM_RELPATH,
    )
    _copy_built_assets_v2(repo_copy)
    rel_copy = repo_copy / "environment" / "nvidia" / "release.json"
    shutil.copy2(RELEASE_JSON, rel_copy)

    build_receipt_path = tmp_path / "release-build-receipt.json"
    write_build_delivery_receipt(
        release_json_path=rel_copy,
        receipt_path=build_receipt_path,
        repo_root=repo_copy,
        built_image_digest="sha256:" + "d" * 64,
        **_recount_receipt_fields("sha256:" + "d" * 64),
    )
    assert (
        campaign_main(
            [
                "release-check",
                "--release",
                str(rel_copy),
                "--receipt",
                str(build_receipt_path),
                "--offline",
            ]
        )
        == 0
    )
    _ = capsys.readouterr()

    # Mutate 1 byte in each critical file and verify release-check fails closed (even if receipt is refreshed)
    critical_targets = (
        "src/paper1/backends/openai_stream.py",
        "src/paper1/vllm_admission.py",
        "src/paper1/nvidia_runtime.py",
        "src/paper1/nvidia_commands.py",
        "experiments/patches/vllm-0.25.0-admission.patch",
        "environment/nvidia/Dockerfile",
        "environment/nvidia/entrypoint.sh",
        "uv.lock",
    )
    for target_rel in critical_targets:
        target_file = repo_copy / target_rel
        original_bytes = target_file.read_bytes()
        try:
            target_file.write_bytes(original_bytes + b"\n")
            assert (
                campaign_main(
                    [
                        "release-check",
                        "--release",
                        str(rel_copy),
                        "--descriptor-only",
                        "--offline",
                    ]
                )
                == 2
            ), f"1-byte mutation in {target_rel} was not caught by descriptor check"
            _ = capsys.readouterr()

            # Even if an attacker refreshes build_code_sha256 in the Layer 2 receipt without updating release.json:
            tampered_digests = dict(payload["file_digests"])
            import hashlib as _hashlib

            tampered_digests[target_rel] = _hashlib.sha256(
                target_file.read_bytes()
            ).hexdigest()
            rec_data = json.loads(build_receipt_path.read_text(encoding="utf-8"))
            rec_data["build_code_sha256"] = compute_build_code_sha256(tampered_digests)
            build_receipt_path.write_text(
                json.dumps(rec_data, indent=2), encoding="utf-8"
            )
            chk = verify_release_and_receipt(
                rel_copy,
                repo_root=repo_copy,
                receipt_path=build_receipt_path,
            )
            assert chk.descriptor_verified is False
            assert chk.release_ready is False
            assert target_rel in chk.mismatched_files
        finally:
            target_file.write_bytes(original_bytes)

    # Self-referential release.json in file_digests must be rejected
    self_ref_payload = build_release_descriptor_payload(repo_copy)
    self_ref_payload["file_digests"]["environment/nvidia/release.json"] = "a" * 64
    rel_copy.write_text(json.dumps(self_ref_payload, indent=2), encoding="utf-8")
    self_ref_report = verify_release_descriptor(rel_copy, repo_root=repo_copy)
    assert self_ref_report.descriptor_verified is False
    assert any(
        "SELF_REFERENTIAL_FILE_DIGEST" in err for err in self_ref_report.errors
    )


def test_build_release_staging_and_transfer_bundle_exclusions(tmp_path: Path) -> None:
    # 1. Verify build-release.sh --verify-context-only and --stage-only
    stage_dir = tmp_path / "docker-stage"
    script_path = ROOT / "environment" / "nvidia" / "build-release.sh"
    proc_verify = subprocess.run(
        [str(script_path), "--verify-context-only"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_verify.returncode == 0, proc_verify.stderr

    proc_stage = subprocess.run(
        [str(script_path), "--stage-only", str(stage_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_stage.returncode == 0, proc_stage.stderr
    assert (stage_dir / ".dockerignore").is_file()
    assert (stage_dir / "environment" / "nvidia" / "Dockerfile").is_file()
    assert (stage_dir / "uv.lock").is_file()

    # 2. Pollute a repo copy with forbidden weights, keys, .env, and raw/history/sealed-final dirs
    repo_copy = tmp_path / "polluted-repo"
    for relpath in REQUIRED_RELEASE_SOURCE_FILES:
        src = ROOT / relpath
        dst = repo_copy / relpath
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    wm_rel = "environment/nvidia/release-assets-v1/manifest.json"
    wm_dst = repo_copy / wm_rel
    wm_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / wm_rel, wm_dst)
    for desc in PINNED_MODEL_ASSET_DESCRIPTORS.values():
        shutil.copytree(
            ROOT / desc.local_tokenizer_dir,
            repo_copy / desc.local_tokenizer_dir,
        )
    shutil.copytree(
        ROOT / PINNED_UPSTREAM_VLLM_RELPATH,
        repo_copy / PINNED_UPSTREAM_VLLM_RELPATH,
    )
    _copy_built_assets_v2(repo_copy)
    shutil.copy2(RELEASE_JSON, repo_copy / "environment" / "nvidia" / "release.json")

    # Add forbidden files in the repo working tree
    (repo_copy / "model-00001-of-00004.safetensors").write_bytes(b"weight-bytes")
    (repo_copy / "id_ed25519").write_text("PRIVATE KEY", encoding="utf-8")
    (repo_copy / "secret.pem").write_text("PRIVATE PEM", encoding="utf-8")
    (repo_copy / ".env.production").write_text("HF_TOKEN=secret", encoding="utf-8")
    (repo_copy / "campaigns" / "c1" / "raw").mkdir(parents=True, exist_ok=True)
    (repo_copy / "campaigns" / "c1" / "raw" / "run.parquet").write_bytes(b"raw")
    (repo_copy / "campaigns" / "c1" / "history").mkdir(parents=True, exist_ok=True)
    (repo_copy / "campaigns" / "c1" / "history" / "old.json").write_text("{}", encoding="utf-8")
    (repo_copy / "campaigns" / "c1" / "sealed-final").mkdir(parents=True, exist_ok=True)
    (repo_copy / "campaigns" / "c1" / "sealed-final" / "final.json").write_text("{}", encoding="utf-8")

    transfer_out = tmp_path / "transfer-out"
    receipt = package_release_transfer_bundle(
        repo_root=repo_copy,
        out_dir=transfer_out,
    )
    bundle_root = Path(receipt["bundle_root"])
    bundled_relpaths = {
        p.relative_to(bundle_root).as_posix()
        for p in bundle_root.rglob("*")
        if p.is_file()
    }
    assert "model-00001-of-00004.safetensors" not in bundled_relpaths
    assert "id_ed25519" not in bundled_relpaths
    assert "secret.pem" not in bundled_relpaths
    assert ".env.production" not in bundled_relpaths
    assert not any("raw/" in p or "history/" in p or "sealed-final/" in p for p in bundled_relpaths)

    for relpath in REQUIRED_RELEASE_SOURCE_FILES:
        assert relpath in receipt["files"]
        entry = receipt["files"][relpath]
        assert entry["canonical_relpath"] == relpath
        assert Path(entry["absolute_path"]).is_absolute()
        assert Path(entry["absolute_path"]).is_file()


def test_p1_2_p1_4_p1_5_cli_receipts_download_auth_and_clean_bundle_self_verification(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import hashlib as _hashlib

    # 1. [P1-2] CLI release-check with malformed build receipt ([], {}, null, wrong release_descriptor_sha256)
    bad_build_receipt = tmp_path / "bad-build-receipt.json"
    for content in (
        "[]",
        "{}",
        "null",
        json.dumps(
            {
                "schema_version": "paper1-nvidia-build-receipt-v2",
                "release_descriptor_sha256": "0" * 64,
                "build_code_sha256": "1" * 64,
                "built_image_digest": "sha256:" + "d" * 64,
                "built_image_digest_status": "IMAGE_BUILT",
                "qualification_status": "PENDING_GPU_QUALIFICATION",
            }
        ),
    ):
        bad_build_receipt.write_text(content, encoding="utf-8")
        rc = campaign_main(
            [
                "release-check",
                "--release",
                str(RELEASE_JSON),
                "--receipt",
                str(bad_build_receipt),
                "--offline",
            ]
        )
        assert rc == 2
        rep_out = json.loads(capsys.readouterr().out)
        assert rep_out["release_ready"] is False
        assert "G2_DOCKER_IMAGE_BUILD" in rep_out["pending_gates"]
        assert len(rep_out["errors"]) > 0

    # 2. [P1-4] CLI prepare-assets --download-pinned-snapshot with wrong manifest_sha256 or "main" scope fails closed
    actual_rel_sha = _hashlib.sha256(RELEASE_JSON.read_bytes()).hexdigest()
    for idx, auth_payload in enumerate(
        (
            {
                "manifest_sha256": "f" * 64,
                "run_scope": "prepare-assets",
                "stage_scope": "prepare-assets",
                "max_seconds": 300.0,
                "max_usd": 5.0,
                "authorized_by": "supervisor",
            },
            {
                "manifest_sha256": actual_rel_sha,
                "run_scope": "main",
                "stage_scope": "main",
                "max_seconds": 300.0,
                "max_usd": 5.0,
                "authorized_by": "supervisor",
            },
        )
    ):
        auth_file = tmp_path / f"bad-auth-{idx}.json"
        auth_file.write_text(json.dumps(auth_payload), encoding="utf-8")
        rc_dl = campaign_main(
            [
                "prepare-assets",
                "--release",
                str(RELEASE_JSON),
                "--asset-root",
                str(tmp_path / f"dl-out-{idx}"),
                "--download-pinned-snapshot",
                "--authorization",
                str(auth_file),
            ]
        )
        assert rc_dl == 2
        dl_out = json.loads(capsys.readouterr().out)
        assert dl_out["verified"] is False
        assert "UNAPPROVED_NETWORK_DOWNLOAD_BLOCKED" in dl_out["errors"]

    # 3. [P1-5] Stage and package into a clean directory, copy to an isolated directory, and self-verify
    staged_context = tmp_path / "clean-staged-context"
    stage_docker_build_context(repo_root=ROOT, stage_dir=staged_context)
    isolated_context = tmp_path / "isolated-context-copy"
    shutil.copytree(staged_context, isolated_context)

    rep_ctx = verify_release_descriptor(
        isolated_context / "environment" / "nvidia" / "release.json",
        repo_root=isolated_context,
    )
    assert rep_ctx.descriptor_verified is True
    assert rep_ctx.missing_files == ()
    assert rep_ctx.mismatched_files == ()
    assert rep_ctx.errors == ()

    rc_ctx = campaign_main(
        [
            "release-check",
            "--release",
            str(isolated_context / "environment" / "nvidia" / "release.json"),
            "--descriptor-only",
            "--offline",
        ]
    )
    assert rc_ctx == 0
    ctx_out = json.loads(capsys.readouterr().out)
    assert ctx_out["descriptor_verified"] is True
    assert ctx_out["missing_files"] == []
    assert ctx_out["mismatched_files"] == []
    assert ctx_out["errors"] == []

    # Verify packaged transfer bundle also self-verifies in an isolated copy
    pkg_dir = tmp_path / "clean-transfer-pkg"
    pkg_receipt = package_release_transfer_bundle(repo_root=ROOT, out_dir=pkg_dir)
    isolated_bundle = tmp_path / "isolated-bundle-copy"
    shutil.copytree(Path(pkg_receipt["bundle_root"]), isolated_bundle)

    rc_pkg = campaign_main(
        [
            "release-check",
            "--release",
            str(isolated_bundle / "environment" / "nvidia" / "release.json"),
            "--descriptor-only",
            "--offline",
        ]
    )
    assert rc_pkg == 0
    pkg_out = json.loads(capsys.readouterr().out)
    assert pkg_out["descriptor_verified"] is True
    assert pkg_out["missing_files"] == []
    assert pkg_out["mismatched_files"] == []
    assert pkg_out["errors"] == []


def test_r3_docker_copy_layout_contains_self_verifiable_release(tmp_path):
    """Exercise project COPY destinations offline; not a Docker build/smoke test."""
    import shlex

    context = tmp_path / "context"
    stage_docker_build_context(repo_root=ROOT, stage_dir=context)
    image = tmp_path / "image-root"
    for line in (context / "environment/nvidia/Dockerfile").read_text().splitlines():
        if not line.startswith("COPY "):
            continue
        args = shlex.split(line)[1:]
        if args[0].startswith("--from="):
            continue  # External uv binary is outside this offline project-layout test.
        destination = image / args[-1].lstrip("/")
        destination.mkdir(parents=True, exist_ok=True)
        for source in args[:-1]:
            src = context / source
            if src.is_dir():
                shutil.copytree(src, destination, dirs_exist_ok=True)
            else:
                shutil.copy2(src, destination / src.name)
    installed = image / "opt/paper1"
    report = verify_release_descriptor(
        installed / "environment/nvidia/release.json", repo_root=installed,
    )
    assert report.descriptor_verified, report.errors


def test_r3_transfer_refuses_existing_empty_destination(tmp_path):
    destination = tmp_path / "transfer"
    destination.mkdir()
    with pytest.raises(FileExistsError):
        package_release_transfer_bundle(repo_root=ROOT, out_dir=destination)
    assert list(destination.iterdir()) == []


@pytest.mark.parametrize("failure_at", ["receipt", "publish"])
def test_r3_transfer_failure_leaves_no_output_and_can_retry(
    tmp_path, monkeypatch, failure_at,
):
    import paper1.nvidia_release as module

    destination = tmp_path / "transfer"
    write = module._atomic_write_no_replace
    rename = module._rename_no_replace

    def failing_write(path, data):
        if failure_at == "receipt" and path.name == "transfer-receipt.json":
            raise OSError("injected receipt write failure")
        return write(path, data)

    def failing_publish(src, dst):
        if failure_at == "publish" and dst == destination:
            raise OSError("injected final publication failure")
        return rename(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(module, "_atomic_write_no_replace", failing_write)
        patch.setattr(module, "_rename_no_replace", failing_publish)
        with pytest.raises(OSError, match="injected"):
            package_release_transfer_bundle(repo_root=ROOT, out_dir=destination)
    assert not destination.exists()
    assert not list(tmp_path.glob(".transfer.transfer-*"))
    receipt = package_release_transfer_bundle(repo_root=ROOT, out_dir=destination)
    assert (destination / "transfer-receipt.json").is_file()
    bundle = Path(receipt["bundle_root"])
    assert verify_release_descriptor(
        bundle / "environment/nvidia/release.json", repo_root=bundle,
    ).descriptor_verified


def test_t7_operator_helper_and_handoff_survive_staging_and_docker_copy_layout(
    tmp_path: Path,
) -> None:
    import os
    import shlex
    import sys

    assert "environment/nvidia/prepare-operator-inputs.py" in REQUIRED_RELEASE_SOURCE_FILES
    assert "environment/nvidia/OPERATOR_HANDOFF.md" in REQUIRED_RELEASE_SOURCE_FILES

    context = tmp_path / "context"
    stage_docker_build_context(repo_root=ROOT, stage_dir=context)
    assert (context / "environment/nvidia/prepare-operator-inputs.py").is_file()
    assert (context / "environment/nvidia/OPERATOR_HANDOFF.md").is_file()
    assert not (context / "tests/operator_workflow_fixtures.py").exists()

    image = tmp_path / "image-root"
    for line in (context / "environment/nvidia/Dockerfile").read_text().splitlines():
        if not line.startswith("COPY "):
            continue
        args = shlex.split(line)[1:]
        if args[0].startswith("--from="):
            continue
        destination = image / args[-1].lstrip("/")
        destination.mkdir(parents=True, exist_ok=True)
        for source in args[:-1]:
            src = context / source
            if src.is_dir():
                shutil.copytree(src, destination, dirs_exist_ok=True)
            else:
                shutil.copy2(src, destination / src.name)
    installed = image / "opt/paper1"
    helper_in_image = installed / "environment/nvidia/prepare-operator-inputs.py"
    handoff_in_image = installed / "environment/nvidia/OPERATOR_HANDOFF.md"
    assert helper_in_image.is_file()
    assert handoff_in_image.is_file()

    env = dict(os.environ)
    env["PYTHONPATH"] = str(installed / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, str(helper_in_image), "--help"],
        cwd=installed,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "stage" in proc.stdout
    assert "candidate-main" in proc.stdout
