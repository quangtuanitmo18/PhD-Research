"""Task 12 / Task 8: release descriptor block for assets v2, v3 init_campaign, recount-slice (R0-R4)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_release import (
    REQUIRED_RELEASE_SOURCE_FILES,
    build_release_descriptor_payload,
    verify_release_descriptor,
)
from tests.test_nvidia_workload_v2 import (
    SliceCountTokenizer,
    _slice_counts,
    _v3_slice,
    _v3_verified_build,
)


# pass 2e T1: init-campaign v4 derives source manifests (note D5)
@pytest.fixture(autouse=True)
def _pinned_installed_vllm(monkeypatch):
    from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

    install_pinned_vllm_probe(monkeypatch)


ROOT = Path(__file__).resolve().parents[1]
RELEASE_JSON = ROOT / "environment" / "nvidia" / "release.json"
V2_MANIFEST_REL = "environment/nvidia/release-assets-v2/manifest.json"
V3_IDS = (
    "nvidia-campaign-v3-pilot",
    "nvidia-campaign-v3-dev",
    "nvidia-campaign-v3-final",
    "nvidia-campaign-v3-main",
)
V2_IDS = (
    "nvidia-campaign-v2-pilot",
    "nvidia-campaign-v2-dev",
    "nvidia-campaign-v2-final",
)
PLACEHOLDER = {
    "schema_version": "2.1.0-placeholder",
    "status": "AWAITING_SLICE",
    "note": (
        "built locally by build_assets from the v3 main config and release-assets-v2/slice "
        "after plan Tasks 9-11 produce slices/p1a-v1; init_campaign on the pod requires the "
        "built manifest"
    ),
}
# GAMMA_RENEWAL is an open-loop mode too (campaign v4, E6); no v3 config has such a run
OPEN_MODES = {"POISSON_RHO", "PERIODIC_POISSON", "GAMMA_RENEWAL"}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _expected_counts(campaign_id: str) -> dict[str, int]:
    runs = expand_runs(load_campaign(ROOT / "configs" / f"{campaign_id}.toml"))
    closed = [r for r in runs if r.arrival_mode.value not in OPEN_MODES]
    opened = [r for r in runs if r.arrival_mode.value in OPEN_MODES]
    return {
        "MEASUREMENT": sum(r.attempt_budget for r in runs),
        "MEASUREMENT_CLOSED": sum(r.attempt_budget for r in closed),
        "MEASUREMENT_OPEN": sum(r.attempt_budget for r in opened),
        "WARMUP_CLOSED": sum(r.warmup_attempt_ceiling for r in closed),
        "WARMUP_OPEN": sum(r.warmup_attempt_ceiling for r in opened),
        "WARMUP_POTENTIAL": sum(r.warmup_attempt_ceiling for r in runs),
    }


# ---- descriptor block ----


def test_descriptor_has_workload_assets_v2_block():
    manifest_path = ROOT / V2_MANIFEST_REL
    # Ruling R27: expectations follow the committed manifest's state (placeholder or built),
    # so replacing the placeholder with a real build needs no hand edit here.
    status = _current_status()
    raw = json.loads(manifest_path.read_bytes())
    if status == "AWAITING_SLICE":
        assert raw == PLACEHOLDER
        expected_validation = "AWAITING_SLICE"
    else:
        assert status == "ASSETS_BUILT"
        # a built tree is the labelled v3 tree (2.1.0) or the label-free v4 tree (2.2.0)
        assert raw["schema_version"] in ("2.1.0", "2.2.0")
        expected_validation = raw["tokenizer_validation"]
    for campaign_id in V3_IDS:
        assert f"configs/{campaign_id}.toml" in REQUIRED_RELEASE_SOURCE_FILES
    assert V2_MANIFEST_REL in REQUIRED_RELEASE_SOURCE_FILES
    payload = build_release_descriptor_payload(ROOT)
    block = payload["workload_assets_v2"]
    assert block["asset_dir"] == "environment/nvidia/release-assets-v2"
    assert block["asset_root"] == "environment/nvidia/release-assets-v2"
    assert block["manifest_path"] == V2_MANIFEST_REL
    assert block["manifest_sha256"] == _sha(manifest_path)
    assert block["status"] == status  # R27: state-derived
    assert block["tokenizer_validation"] == expected_validation  # R27: state-derived
    assert block["slice_dir"] == "environment/nvidia/release-assets-v2/slice"
    # the counts are those of the campaigns the shipped tree serves (P5): v4 for a 2.2.0 tree
    from paper1.nvidia_release import V4_RELEASE_CAMPAIGNS

    served_ids = V4_RELEASE_CAMPAIGNS if raw.get("schema_version") == "2.2.0" else V3_IDS
    assert block["attempt_counts"] == {cid: _expected_counts(cid) for cid in served_ids}
    # the v1 block and the v2 phase entries are unchanged; v3 phase entries are added
    assert payload["workload_assets"]["manifest_path"] == (
        "environment/nvidia/release-assets-v1/manifest.json"
    )
    assert payload["study_contract"]["campaign_id"] == "nvidia-campaign-v2-main"
    phases = payload["phase_campaigns"]
    assert set(phases) == {"PILOT", "DEVELOPMENT", "FINAL"}  # R20: the v2 key set is unchanged
    assert [phases[p]["campaign_id"] for p in ("PILOT", "DEVELOPMENT", "FINAL")] == list(V2_IDS)
    phases_v3 = payload["phase_campaigns_v3"]
    v3_keys = ("PILOT", "DEVELOPMENT", "FINAL", "FULL_STUDY")
    assert tuple(phases_v3) == v3_keys
    assert [phases_v3[k]["campaign_id"] for k in v3_keys] == list(V3_IDS)
    for key in v3_keys:
        entry = phases_v3[key]
        assert set(entry) == set(phases["PILOT"])
        assert entry["contract_sha256"] == _sha(ROOT / entry["contract_path"])
    # the committed release.json carries the same block
    committed = json.loads(RELEASE_JSON.read_bytes())
    assert committed["workload_assets_v2"] == block
    assert committed["phase_campaigns"] == phases
    assert committed["phase_campaigns_v3"] == phases_v3


def _tampered_release(tmp_path: Path, edit) -> Path:
    payload = json.loads(RELEASE_JSON.read_bytes())
    edit(payload)
    out = tmp_path / "release.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out


def test_verify_release_descriptor_checks_v2_block(tmp_path):
    from paper1.nvidia_commands import _verify_release_digests

    report = verify_release_descriptor(RELEASE_JSON, repo_root=ROOT)
    assert report.descriptor_verified, report.errors
    status = _current_status()
    assert report.workload_assets_v2_status == status  # R27: state-derived
    # R27: the tamper case claims the opposite of the current state
    opposite = "ASSETS_BUILT" if status == "AWAITING_SLICE" else "AWAITING_SLICE"

    def wrong_sha(p):
        p["workload_assets_v2"]["manifest_sha256"] = "0" * 64

    bad = verify_release_descriptor(_tampered_release(tmp_path / "a", wrong_sha), repo_root=ROOT)
    assert not bad.descriptor_verified
    assert "WORKLOAD_ASSETS_V2_MANIFEST_SHA256_MISMATCH" in bad.errors

    def claims_opposite(p):
        p["workload_assets_v2"]["status"] = opposite

    bad = verify_release_descriptor(
        _tampered_release(tmp_path / "b", claims_opposite), repo_root=ROOT
    )
    assert f"WORKLOAD_ASSETS_V2_STATUS_MISMATCH:{status}" in bad.errors

    def unsafe_path(p):
        p["workload_assets_v2"]["manifest_path"] = "../manifest.json"

    rel = _tampered_release(tmp_path / "c", unsafe_path)
    bad = verify_release_descriptor(rel, repo_root=ROOT)
    assert "INVALID_WORKLOAD_ASSETS_V2_SECTION" in bad.errors
    assert _verify_release_digests(rel, json.loads(rel.read_bytes())) is False

    def v3_phase_sha(p):
        p["phase_campaigns_v3"]["FINAL"]["contract_sha256"] = "1" * 64

    bad = verify_release_descriptor(_tampered_release(tmp_path / "d", v3_phase_sha), repo_root=ROOT)
    assert "PHASE_CAMPAIGN_V3_SHA256_MISMATCH:FINAL" in bad.errors

    def drop_v3_phase(p):
        del p["phase_campaigns_v3"]["PILOT"]

    bad = verify_release_descriptor(_tampered_release(tmp_path / "e", drop_v3_phase), repo_root=ROOT)
    assert "MISSING_PHASE_CAMPAIGN_V3:PILOT" in bad.errors

    def swap_v3_id(p):
        p["phase_campaigns_v3"]["DEVELOPMENT"]["campaign_id"] = "nvidia-campaign-v2-dev"

    bad = verify_release_descriptor(_tampered_release(tmp_path / "g", swap_v3_id), repo_root=ROOT)
    assert "PHASE_CAMPAIGN_V3_ID_MISMATCH:DEVELOPMENT" in bad.errors

    def drop_v3_block(p):
        del p["phase_campaigns_v3"]

    bad = verify_release_descriptor(_tampered_release(tmp_path / "h", drop_v3_block), repo_root=ROOT)
    assert "MISSING_PHASE_CAMPAIGNS_V3" in bad.errors

    # a descriptor without the block (frozen v12/v13 shape) reports ABSENT, no block error
    def no_block(p):
        del p["workload_assets_v2"]
        del p["phase_campaigns_v3"]

    report = verify_release_descriptor(_tampered_release(tmp_path / "f", no_block), repo_root=ROOT)
    assert report.descriptor_verified, report.errors
    assert report.workload_assets_v2_status == "ABSENT"


def test_stage_docker_build_context_ships_assets_v2(tmp_path):
    # Final review T2: the whole release-assets-v2 tree (slice/, workloads/, ...) is staged byte
    # for byte, not only the manifest that REQUIRED_RELEASE_SOURCE_FILES already carries.
    from paper1.nvidia_release import stage_docker_build_context

    tree = ROOT / "environment/nvidia/release-assets-v2"
    added: list[Path] = []
    if _current_status() == "AWAITING_SLICE":
        # The placeholder tree has only manifest.json; the descriptor does not walk the tree in
        # this state, so probe files (gitignored subfolders) stand in for a built tree.
        for rel, data in (
            ("slice/t2-probe-slice.json", b'{"probe": "slice"}\n'),
            ("workloads/t2-probe/inventory.jsonl", b'{"probe": "workloads"}\n'),
        ):
            path = tree / rel
            assert not path.exists()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            added.append(path)
    try:
        expected = {
            f.relative_to(ROOT).as_posix(): f.read_bytes()
            for f in sorted(tree.rglob("*"))
            if f.is_file()
        }
        context = tmp_path / "context"
        info = stage_docker_build_context(repo_root=ROOT, stage_dir=context)
    finally:
        for path in added:
            path.unlink()
        for sub in ("slice", "workloads/t2-probe", "workloads"):
            if added and (tree / sub).is_dir() and not any((tree / sub).iterdir()):
                (tree / sub).rmdir()
    assert any("/slice/" in rel for rel in expected)
    assert any("/workloads/" in rel for rel in expected)
    staged = info["staged_files"]
    assert staged[V2_MANIFEST_REL] == _sha(ROOT / V2_MANIFEST_REL)
    for rel, data in expected.items():
        assert rel in staged, rel
        assert (context / rel).read_bytes() == data, rel
        assert staged[rel] == hashlib.sha256(data).hexdigest(), rel
    for campaign_id in V3_IDS:
        assert f"configs/{campaign_id}.toml" in staged


def test_build_receipt_records_recount_manifest_sha(tmp_path):
    from paper1.nvidia_release import write_build_delivery_receipt

    digest = "sha256:" + "a" * 64
    receipt = write_build_delivery_receipt(
        release_json_path=RELEASE_JSON,
        receipt_path=tmp_path / "r1.json",
        repo_root=ROOT,
        built_image_digest=digest,
    )
    assert receipt["recount_manifest_sha256"] is None
    receipt = write_build_delivery_receipt(
        release_json_path=RELEASE_JSON,
        receipt_path=tmp_path / "r2.json",
        repo_root=ROOT,
        built_image_digest=digest,
        built_image_id=digest,
        recount_manifest_sha256="b" * 64,
        recount_image_id=digest,
    )
    written = json.loads((tmp_path / "r2.json").read_bytes())
    assert written["recount_manifest_sha256"] == "b" * 64
    assert written["recount_image_id"] == written["built_image_id"] == digest
    # R24: the recount must have run in the shipped image, and its id is required
    with pytest.raises(ValueError, match="did not run in the shipped image"):
        write_build_delivery_receipt(
            release_json_path=RELEASE_JSON,
            receipt_path=tmp_path / "r4.json",
            repo_root=ROOT,
            built_image_digest=digest,
            built_image_id=digest,
            recount_manifest_sha256="b" * 64,
            recount_image_id="sha256:" + "c" * 64,
        )
    with pytest.raises(ValueError, match="recount_image_id is required"):
        write_build_delivery_receipt(
            release_json_path=RELEASE_JSON,
            receipt_path=tmp_path / "r5.json",
            repo_root=ROOT,
            built_image_digest=digest,
            recount_manifest_sha256="b" * 64,
        )
    with pytest.raises(ValueError, match="recount_manifest_sha256"):
        write_build_delivery_receipt(
            release_json_path=RELEASE_JSON,
            receipt_path=tmp_path / "r3.json",
            repo_root=ROOT,
            built_image_digest=digest,
            recount_manifest_sha256="not-hex",
        )


# ---- final review I3: v3 readiness gate (tokenizer recount receipt) ----


def _receipt(tmp_path: Path, name: str, **recount) -> Path:
    from paper1.nvidia_release import expected_digest_pull_refs, write_build_delivery_receipt

    digest = "sha256:" + "a" * 64
    path = tmp_path / name
    # G2 since 2026-11-16: v3 readiness needs the by-digest pulls of both images in the receipt.
    recount.setdefault(
        "digest_pulls",
        {name_: {"ref": ref, "pulled": True} for name_, ref in expected_digest_pull_refs().items()},
    )
    write_build_delivery_receipt(
        release_json_path=RELEASE_JSON,
        receipt_path=path,
        repo_root=ROOT,
        built_image_digest=digest,
        built_image_id=digest,
        **recount,
    )
    return path


def _as_status(monkeypatch, status: str) -> None:
    """Report the descriptor's workload_assets_v2 status as ``status`` (built-tree states)."""
    import dataclasses

    import paper1.nvidia_release as release

    real = release.verify_release_descriptor

    def patched(*args, **kwargs):
        return dataclasses.replace(real(*args, **kwargs), workload_assets_v2_status=status)

    monkeypatch.setattr(release, "verify_release_descriptor", patched)


def _current_status() -> str:
    from paper1.nvidia_release import workload_assets_v2_status

    return workload_assets_v2_status(ROOT / V2_MANIFEST_REL)


def test_v3_release_ready_is_false_while_assets_v2_await_the_slice(tmp_path, monkeypatch):
    from paper1.nvidia_release import verify_release_and_receipt

    _as_status(monkeypatch, "AWAITING_SLICE")
    receipt = _receipt(
        tmp_path, "r.json", recount_manifest_sha256="b" * 64, recount_image_id="sha256:" + "a" * 64
    )
    for kwargs in ({"descriptor_only": True}, {"receipt_path": receipt}):
        report = verify_release_and_receipt(RELEASE_JSON, repo_root=ROOT, **kwargs)
        assert report.descriptor_verified, report.errors
        assert report.workload_assets_v2_status == "AWAITING_SLICE"
        assert report.v3_release_ready is False
        assert "G2_TOKENIZER_RECOUNT" not in report.pending_gates  # v2 use is not gated


def test_built_assets_v2_require_the_recount_in_the_receipt(tmp_path, monkeypatch):
    from paper1.nvidia_release import verify_release_and_receipt

    _as_status(monkeypatch, "ASSETS_BUILT")
    report = verify_release_and_receipt(
        RELEASE_JSON, repo_root=ROOT, receipt_path=_receipt(tmp_path, "none.json")
    )
    assert "G2_TOKENIZER_RECOUNT" in report.pending_gates
    assert "RECEIPT_MISSING_TOKENIZER_RECOUNT" in report.errors
    assert report.release_ready is False and report.v3_release_ready is False
    # descriptor-only cannot see a receipt: never v3-ready
    report = verify_release_and_receipt(RELEASE_JSON, repo_root=ROOT, descriptor_only=True)
    assert report.v3_release_ready is False


def test_built_assets_v2_with_recount_receipt_are_v3_ready(tmp_path, monkeypatch):
    from paper1.nvidia_release import verify_release_and_receipt

    _as_status(monkeypatch, "ASSETS_BUILT")
    receipt = _receipt(
        tmp_path, "r.json", recount_manifest_sha256="b" * 64, recount_image_id="sha256:" + "a" * 64
    )
    report = verify_release_and_receipt(RELEASE_JSON, repo_root=ROOT, receipt_path=receipt)
    assert "G2_TOKENIZER_RECOUNT" not in report.pending_gates
    assert report.release_ready, report.errors
    assert report.v3_release_ready is True
    # a receipt whose recount image is not the built image is refused
    body = json.loads(receipt.read_bytes())
    body["recount_image_id"] = "sha256:" + "c" * 64
    receipt.write_text(json.dumps(body), encoding="utf-8")
    report = verify_release_and_receipt(RELEASE_JSON, repo_root=ROOT, receipt_path=receipt)
    assert "G2_TOKENIZER_RECOUNT" in report.pending_gates and not report.v3_release_ready


def test_release_check_require_v3_exits_nonzero_unless_v3_ready(tmp_path, monkeypatch, capsys):
    from paper1.nvidia_commands import main as nvidia_main

    receipt = _receipt(
        tmp_path, "r.json", recount_manifest_sha256="b" * 64, recount_image_id="sha256:" + "a" * 64
    )
    base = ["release-check", "--release", str(RELEASE_JSON)]
    # the committed descriptor in its current state (the placeholder until the slice lands)
    assert nvidia_main([*base, "--descriptor-only"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["v3_release_ready"] is False
    assert nvidia_main([*base, "--descriptor-only", "--require-v3"]) != 0
    capsys.readouterr()
    if _current_status() == "AWAITING_SLICE":
        assert nvidia_main([*base, "--receipt", str(receipt), "--require-v3"]) != 0
        capsys.readouterr()
    _as_status(monkeypatch, "ASSETS_BUILT")
    assert nvidia_main([*base, "--receipt", str(receipt), "--require-v3"]) == 0
    assert json.loads(capsys.readouterr().out)["v3_release_ready"] is True


# ---- init_campaign v3 ----


def _helper():
    spec = importlib.util.spec_from_file_location(
        "init_v3_helper", ROOT / "environment/nvidia/prepare-operator-inputs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V3_PILOT = "nvidia-campaign-v3-pilot"
TOKENIZER_DIRS = ("qwen2.5-7b-instruct-a09a3545-tokenizer", "qwen2.5-3b-instruct-aa8e7253-tokenizer")


def _fake_recount(slice_dir: Path, path: Path, non_final=(), final=(), **overrides) -> Path:
    """A minimal REBUILD_REQUIRED recount manifest: the fields --dropped-from reads (N1)."""
    body = {
        "schema_version": "paper1-recount-slice-v1",
        "slice_manifest_sha256": _sha(slice_dir / "slice-manifest.json"),
        "verdict": "REBUILD_REQUIRED",
        "exit_code": 3,
        "probe": {"passed": True},
        "image_id": "sha256:" + "d" * 64,
        "recount": {"dropped_prompt_ids": sorted(non_final), "dropped_prompt_ids_final": sorted(final)},
    }
    body.update(overrides)
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def _v3_bundle(
    tmp_path: Path,
    *,
    mode: str,
    drops: tuple = ((), ()),
    stray: dict | None = None,
    build_campaign: str = V3_PILOT,
    bins: tuple | None = None,
) -> tuple[Path, dict]:
    """A minimal bundle: configs, locks, synthetic tokenizer dirs and release-assets-v2.

    ``mode``: "placeholder", "none" (no manifest) or "built" (built locally by
    build_release_assets_v3 from the v3 pilot config and a synthetic slice, R21).
    """
    from paper1.nvidia_commands import build_release_assets_v3

    bundle = Path(os.path.realpath(tmp_path)) / "bundle"
    (bundle / "configs").mkdir(parents=True)
    for campaign_id in sorted({V3_PILOT, build_campaign}):
        shutil.copy2(ROOT / f"configs/{campaign_id}.toml", bundle / "configs")
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy2(ROOT / name, bundle / name)
    (bundle / "environment/nvidia").mkdir(parents=True)
    (bundle / "environment/nvidia/release.json").write_text("{}\n", encoding="utf-8")
    for name in TOKENIZER_DIRS:
        tok = bundle / "inputs/upstream" / name
        tok.mkdir(parents=True)
        (tok / "tokenizer.json").write_bytes(b'{"fixture":true}\n')
        (tok / "LICENSE").write_bytes(b"Synthetic fixture license; not a model license.\n")
        # the revision file binds the configured model revision (copied from the bundled snapshot)
        shutil.copy2(ROOT / "inputs/upstream" / name / "REVISION", tok / "REVISION")
    assets_v2 = bundle / "environment/nvidia/release-assets-v2"
    assets_v2.mkdir()
    source_slice = _v3_slice(bundle / "slices", **({} if bins is None else {"bins": bins}))
    counts = _slice_counts(source_slice)
    for name, data in (stray or {}).items():  # files in the input dir that are not slice files
        (source_slice / name).write_bytes(data)
    if mode == "placeholder":
        (assets_v2 / "manifest.json").write_text(json.dumps(PLACEHOLDER), encoding="utf-8")
        shutil.copytree(source_slice, assets_v2 / "slice")
    elif mode == "built":
        (assets_v2 / "manifest.json").write_text(json.dumps(PLACEHOLDER), encoding="utf-8")
        tokenizer = SliceCountTokenizer(counts)
        dropped_from = None
        if any(drops):
            dropped_from = _fake_recount(source_slice, bundle / "recount.json", *drops)
        build_release_assets_v3(
            config_path=bundle / f"configs/{build_campaign}.toml",
            slice_dir=source_slice,
            snapshot_dirs={
                "main7b": bundle / "inputs/upstream" / TOKENIZER_DIRS[0],
                "external3b": bundle / "inputs/upstream" / TOKENIZER_DIRS[1],
            },
            out_dir=assets_v2,
            dropped_from=dropped_from,
            synthetic_tokenizers={"main7b": tokenizer, "external3b": tokenizer},
            source_root=bundle,
        )
    return bundle, counts


def _init(helper, bundle: Path, counts: dict, workload_root: Path):
    tokenizer = SliceCountTokenizer(counts)
    return helper.init_campaign(
        campaign_id=V3_PILOT,
        root=bundle / "campaigns",
        workload_root=workload_root,
        release_path=bundle / "environment/nvidia/release.json",
        synthetic_tokenizers={"main7b": tokenizer, "external3b": tokenizer},
    )


def _workload(bundle: Path) -> Path:
    return bundle / f"campaigns/{V3_PILOT}/workload"


def test_init_campaign_v3_reproduces_the_shipped_tree(tmp_path):
    # R23: the pod rebuild uses the shipped drops (FINAL apart, R25) and reproduces the tree
    helper = _helper()
    drops = (("P1A-F1-64-WARMUP-05",), ("xf-64-FINAL-000",))
    bundle, counts = _v3_bundle(tmp_path, mode="built", drops=drops)
    assets_v2 = bundle / "environment/nvidia/release-assets-v2"
    shipped = json.loads((assets_v2 / "manifest.json").read_bytes())
    assert shipped["dropped_prompt_ids"] == ["P1A-F1-64-WARMUP-05"]
    assert shipped["dropped_prompt_ids_final"] == ["xf-64-FINAL-000"]
    _init(helper, bundle, counts, bundle / "absent-workload")
    raw = json.loads((_workload(bundle) / "manifest.json").read_bytes())
    for key in ("prompt_bank_v2_sha256", "slice_bindings", "dropped_prompt_ids",
                "dropped_prompt_ids_final", "dropped_prompts"):
        assert raw[key] == shipped[key], key
    for name in ("measurement-closed-inventory.jsonl", "warmup-closed-inventory.jsonl"):
        assert raw["files"][f"workloads/{name}"] == shipped["files"][f"workloads/{name}"]
    bank = (_workload(bundle) / "workloads/prompt-bank-v2.jsonl").read_text()
    assert "P1A-F1-64-WARMUP-05" not in bank and "xf-64-FINAL-000" not in bank
    # a pre-built workload root of the same campaign is rebuilt and checked too
    shutil.rmtree(bundle / "campaigns")
    _init(helper, bundle, counts, assets_v2)
    assert json.loads((_workload(bundle) / "manifest.json").read_bytes())[
        "prompt_bank_v2_sha256"
    ] == shipped["prompt_bank_v2_sha256"]


def test_production_shape_main_tree_and_pod_pilot_build(tmp_path):
    # Final review T1 (rulings R21/R23/R26): the shipped tree is built from the v3 MAIN config
    # against a seven-bin slice (no MIX2 weights yet: its MIX2 runs are BLOCKED_UNTIL_WEIGHTS);
    # the pod builds the v3 PILOT campaign from the shipped slice/ and must pass the R23 check.
    from paper1.nvidia_release import _verify_built_assets_v2_tree, workload_assets_v2_status
    from tests.test_nvidia_workload_v2 import L_BINS

    helper = _helper()
    main_id = "nvidia-campaign-v3-main"
    bundle, counts = _v3_bundle(
        tmp_path, mode="built", build_campaign=main_id, bins=tuple(L_BINS)
    )
    assets_v2 = bundle / "environment/nvidia/release-assets-v2"
    assert workload_assets_v2_status(assets_v2 / "manifest.json") == "ASSETS_BUILT"
    assert _verify_built_assets_v2_tree(assets_v2) == []
    shipped = json.loads((assets_v2 / "manifest.json").read_bytes())
    main_runs = expand_runs(load_campaign(ROOT / f"configs/{main_id}.toml"))
    blocked = sorted(r.run_id for r in main_runs if r.weights_required)
    assert blocked
    assert shipped["mix2_status"] == "BLOCKED_UNTIL_WEIGHTS"
    assert shipped["mix2_blocked_run_ids"] == blocked
    assert shipped["mix2_weights_sha256"] is None
    built = [r for r in main_runs if not r.weights_required]
    assert shipped["attempt_counts"]["MEASUREMENT"] == sum(r.attempt_budget for r in built)
    _init(helper, bundle, counts, bundle / "absent-workload")
    raw = json.loads((_workload(bundle) / "manifest.json").read_bytes())
    assert raw["mix2_status"] == "NOT_REQUIRED" and raw["mix2_blocked_run_ids"] == []
    for key in helper._V3_REPRODUCED_KEYS:
        assert raw[key] == shipped[key], key
    pilot = json.loads((_workload(bundle) / "workloads/campaign.json").read_bytes())
    assert pilot["campaign_id"] == V3_PILOT


def test_init_campaign_v3_refuses_a_tampered_shipped_tree(tmp_path):
    helper = _helper()
    bundle, counts = _v3_bundle(tmp_path / "a", mode="built")
    manifest_path = bundle / "environment/nvidia/release-assets-v2/manifest.json"
    shipped = json.loads(manifest_path.read_bytes())
    shipped["prompt_bank_v2_sha256"] = "0" * 64
    shipped["files"]["workloads/warmup-open-skeleton.jsonl"] = "1" * 64
    os.chmod(manifest_path, 0o644)
    manifest_path.write_text(json.dumps(shipped), encoding="utf-8")
    with pytest.raises(ValueError, match="does not reproduce") as refusal:
        _init(helper, bundle, counts, bundle / "absent-workload")
    assert "prompt_bank_v2_sha256" in str(refusal.value)
    assert "workloads/warmup-open-skeleton.jsonl" in str(refusal.value)
    assert not (_workload(bundle) / "manifest.json").exists()

    # the served slice/ copy must be the gated one
    bundle, counts = _v3_bundle(tmp_path / "b", mode="built")
    served = bundle / "environment/nvidia/release-assets-v2/slice/slice-manifest.json"
    os.chmod(served, 0o644)
    served.write_bytes(served.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="slice_manifest_sha256"):
        _init(helper, bundle, counts, bundle / "absent-workload")


def test_v3_reproduction_compares_mix2_gate_only_for_the_same_campaign(tmp_path):
    # Ruling R26: mix2_status / mix2_blocked_run_ids depend on the campaign
    helper = _helper()
    shipped = {key: None for key in helper._V3_REPRODUCED_KEYS} | {
        "mix2_status": "BLOCKED_UNTIL_WEIGHTS",
        "mix2_blocked_run_ids": ["run-a"],
        "files": {},
    }
    rebuilt = dict(shipped, mix2_status="NOT_REQUIRED", mix2_blocked_run_ids=[])
    for same_campaign in (False, True):
        workload = tmp_path / f"w-{same_campaign}"
        workload.mkdir()
        (workload / "manifest.json").write_text(json.dumps(rebuilt), encoding="utf-8")
        if same_campaign:
            with pytest.raises(ValueError, match="mix2_status.*mix2_blocked_run_ids"):
                helper._require_v3_reproduction("c", workload, shipped, same_campaign=True)
            assert not workload.exists()
        else:
            helper._require_v3_reproduction("c", workload, shipped, same_campaign=False)


def test_init_campaign_v3_refuses_placeholder_and_missing_slice(tmp_path):
    helper = _helper()
    bundle, counts = _v3_bundle(tmp_path / "a", mode="placeholder")
    with pytest.raises(ValueError, match="AWAITING_SLICE"):
        _init(helper, bundle, counts, bundle / "absent-workload")
    with pytest.raises(ValueError, match="AWAITING_SLICE"):  # a pre-built workload too
        _init(helper, bundle, counts, bundle / "environment/nvidia/release-assets-v2")
    assert not (_workload(bundle) / "manifest.json").exists()

    bundle, counts = _v3_bundle(tmp_path / "b", mode="none")
    with pytest.raises(ValueError, match="release-assets-v2/manifest.json"):
        _init(helper, bundle, counts, bundle / "absent-workload")

    bundle, counts = _v3_bundle(tmp_path / "c", mode="built")
    shutil.rmtree(bundle / "environment/nvidia/release-assets-v2/slice")
    with pytest.raises(FileNotFoundError, match="slice"):
        _init(helper, bundle, counts, bundle / "absent-workload")

    bundle, counts = _v3_bundle(tmp_path / "d", mode="built")
    (bundle / "environment/nvidia/release-assets-v2/slice/mix1-weights.json").unlink()
    with pytest.raises(FileNotFoundError, match="mix1-weights.json"):
        _init(helper, bundle, counts, bundle / "absent-workload")


def test_build_assets_v3_ships_only_the_vetted_slice_copy(tmp_path):
    # final review I2: slice/ is copied from the built workloads/slice/, never from the input dir
    from paper1.nvidia_release import _verify_built_assets_v2_tree

    stray = {".DS_Store": b"finder", "vault-manifest.json": b'{"vault": true}\n'}
    bundle, _counts = _v3_bundle(tmp_path, mode="built", stray=stray)
    assets_v2 = bundle / "environment/nvidia/release-assets-v2"
    shipped = sorted(p.name for p in (assets_v2 / "slice").iterdir())
    gated = sorted(p.name for p in (assets_v2 / "workloads/slice").iterdir())
    assert shipped == gated
    assert not set(stray) & set(shipped)
    for name in shipped:
        assert (assets_v2 / "slice" / name).read_bytes() == (
            assets_v2 / "workloads/slice" / name
        ).read_bytes()
    assert _verify_built_assets_v2_tree(assets_v2) == []


def test_gitignore_tracks_only_the_assets_v2_manifest():
    # final review I2: only release-assets-v2/manifest.json is release-tracked
    import subprocess

    inside = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT, check=False, capture_output=True
    )
    if inside.returncode != 0:
        pytest.skip("not a git work tree (staged bundle)")
    base = "environment/nvidia/release-assets-v2"
    for sub in ("slice", "workloads", "snapshots", "source"):
        probe = f"{base}/{sub}/probe.json"
        result = subprocess.run(
            ["git", "check-ignore", "-q", probe], cwd=ROOT, check=False
        )
        assert result.returncode == 0, probe
    result = subprocess.run(
        ["git", "check-ignore", "-q", f"{base}/manifest.json"], cwd=ROOT, check=False
    )
    assert result.returncode == 1


def test_build_assets_v3_replaces_only_placeholder_or_rebuilds(tmp_path):
    from paper1.nvidia_commands import build_release_assets_v3
    from paper1.nvidia_release import _verify_built_assets_v2_tree, workload_assets_v2_status

    bundle, counts = _v3_bundle(tmp_path, mode="built")
    assets_v2 = bundle / "environment/nvidia/release-assets-v2"
    assert workload_assets_v2_status(assets_v2 / "manifest.json") == "ASSETS_BUILT"
    assert _verify_built_assets_v2_tree(assets_v2) == []
    tokenizer = SliceCountTokenizer(counts)
    kwargs = {
        "config_path": bundle / f"configs/{V3_PILOT}.toml",
        "slice_dir": bundle / "slices/slice",
        "snapshot_dirs": {
            "main7b": bundle / "inputs/upstream" / TOKENIZER_DIRS[0],
            "external3b": bundle / "inputs/upstream" / TOKENIZER_DIRS[1],
        },
        "out_dir": assets_v2,
        "synthetic_tokenizers": {"main7b": tokenizer, "external3b": tokenizer},
        "source_root": bundle,
    }
    with pytest.raises(FileExistsError, match="refusing to replace"):
        build_release_assets_v3(**kwargs)
    recount = _fake_recount(bundle / "slices/slice", tmp_path / "r.json", ["P1A-F1-64-WARMUP-05"])
    build_release_assets_v3(**kwargs, dropped_from=recount)
    raw = json.loads((assets_v2 / "manifest.json").read_bytes())
    assert raw["dropped_prompt_ids"] == ["P1A-F1-64-WARMUP-05"]
    assert _verify_built_assets_v2_tree(assets_v2) == []
    # tampering: the served slice copy and an inventory file
    mix1 = assets_v2 / "slice/mix1-weights.json"
    os.chmod(mix1, 0o644)
    mix1.write_bytes(mix1.read_bytes() + b" ")
    bank = assets_v2 / "workloads/prompt-bank-v2.jsonl"
    os.chmod(bank, 0o644)
    bank.write_bytes(bank.read_bytes() + b"\n")
    errors = _verify_built_assets_v2_tree(assets_v2)
    assert "WORKLOAD_ASSETS_V2_SLICE_COPY_MISMATCH:mix1-weights.json" in errors
    assert "WORKLOAD_ASSETS_V2_FILE_INVENTORY:hash mismatch workloads/prompt-bank-v2.jsonl" in errors
    # a recount of another slice is refused as a drop source
    other = _fake_recount(bundle / "slices/slice", tmp_path / "o.json")
    body = json.loads(other.read_bytes())
    body["slice_manifest_sha256"] = "2" * 64
    other.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(ValueError, match="another slice"):
        build_release_assets_v3(**kwargs, dropped_from=other)


# ---- recount-slice (tokenizer gate R0-R4) ----

TEMPLATE = "{{ fixture chat template, not Qwen }}"


def _snapshot_dir(tmp_path: Path) -> Path:
    snap = tmp_path / "tok-snapshot"
    snap.mkdir(parents=True)
    (snap / "tokenizer_config.json").write_text(
        json.dumps({"chat_template": TEMPLATE}), encoding="utf-8"
    )
    for name in ("tokenizer.json", "merges.txt", "vocab.json"):
        (snap / name).write_bytes(f"fixture {name}\n".encode())
    return snap


def _expectations(snap: Path, **overrides) -> dict:
    # SliceCountTokenizer counts unknown text as 4 + words: "" -> 4, the pinned sentence -> 13.
    base = {
        "empty_content_tokens": 4,
        "pinned_sentence_tokens": 13,
        "chat_template_sha256": hashlib.sha256(TEMPLATE.encode()).hexdigest(),
        "tokenizer_file_sha256": {
            name: _sha(snap / name)
            for name in ("merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json")
        },
    }
    return base | overrides


class OffByOne:
    """Counts every bank prompt one token high; probe texts stay correct."""

    def __init__(self, inner, shifted: set[str] | None = None):
        self.inner, self.shifted = inner, shifted

    def apply_chat_template(self, messages, **kwargs):
        ids = self.inner.apply_chat_template(messages, **kwargs)
        text = messages[0]["content"]
        if text in self.inner.counts and (self.shifted is None or text in self.shifted):
            return [*ids, 0]
        return ids


def _recount(manifest, tokenizer, snap, out, **kwargs):
    from paper1.nvidia_commands import recount_slice

    return recount_slice(
        assets_dir=manifest.root,
        snapshot_dir=snap,
        out_path=out,
        tokenizer=tokenizer,
        probe_expectations=kwargs.pop("probe_expectations", _expectations(snap)),
        **kwargs,
    )


def test_recount_slice_probe_and_thresholds(tmp_path):
    manifest, tokenizers = _v3_verified_build(tmp_path)
    tokenizer = tokenizers["main7b"]
    snap = _snapshot_dir(tmp_path)
    raw = json.loads(manifest.manifest_path.read_bytes())
    bank = [
        json.loads(line)
        for line in (manifest.root / "workloads/prompt-bank-v2.jsonl").read_text().splitlines()
    ]

    out = tmp_path / "pass" / "recount-manifest.json"
    code, body = _recount(manifest, tokenizer, snap, out)
    assert code == 0, body
    assert json.loads(out.read_bytes()) == body
    assert body["schema_version"] == "paper1-recount-slice-v1"
    assert body["verdict"] == "PASS"
    assert body["slice_manifest_sha256"] == raw["slice_bindings"]["slice_manifest_sha256"]
    assert body["prompt_bank_v2_sha256"] == raw["prompt_bank_v2_sha256"]
    assert body["probe"]["passed"] is True
    assert body["recount"]["total"] == len(bank)
    assert body["recount"]["exact_match"] == len(bank)
    assert body["recount"]["exact_match_rate"] == 1.0
    assert body["recount"]["delta_histogram"] == {"0": len(bank)}
    assert body["recount"]["dropped_prompt_ids"] == []
    assert body["recount"]["dropped_prompt_ids_final"] == []
    assert body["recount"]["pending_drop_count"] == 0
    assert body["thresholds"]["r4c_cells_below_floor"] == []
    assert body["tokenizer"]["file_sha256"] == _expectations(snap)["tokenizer_file_sha256"]
    assert set(body["library_versions"]) == {"transformers", "tokenizers", "jinja2"}
    # write-once
    with pytest.raises(FileExistsError):
        _recount(manifest, tokenizer, snap, out)

    # off by one on every bank prompt: R4(b) and every prompt id that leaves its bin or target
    off = OffByOne(tokenizer)
    code, body = _recount(manifest, off, snap, tmp_path / "off" / "r.json")
    assert code == 2
    assert body["verdict"] == "STOP_R5"
    assert body["probe"]["passed"] is True
    assert body["recount"]["exact_match_rate"] == 0.0
    assert body["recount"]["delta_histogram"] == {"1": len(bank)}
    assert body["thresholds"]["r4b_exact_match_below_0_990"] is True
    leaving = sorted(
        r["prompt_id"]
        for r in bank
        if (r["prompt_source"] == "exact-fit")
        or r["input_tokens"] + 1 > {64: 85, 256: 341, 1024: 1365, 4096: 5461}[r["l_bin"]]
    )
    final_ids = {r["prompt_id"] for r in bank if r["split"] == "FINAL"}
    # R25: FINAL ids are kept apart (a rebuild input), the rest in dropped_prompt_ids
    assert body["recount"]["dropped_prompt_ids"] == [i for i in leaving if i not in final_ids]
    assert body["recount"]["dropped_prompt_ids_final"] == [i for i in leaving if i in final_ids]
    assert body["recount"]["dropped_prompt_ids"] and body["recount"]["dropped_prompt_ids_final"]
    per_cell = body["recount"]["leaves_bin_per_cell"]
    assert sum(per_cell.values()) == sum(1 for r in bank if r["prompt_source"] == "p1a-v1" and r["prompt_id"] in leaving)

    # probe failure alone: R4(a)
    code, body = _recount(
        manifest, tokenizer, snap, tmp_path / "probe" / "r.json",
        probe_expectations=_expectations(snap, empty_content_tokens=29),
    )
    assert code == 2
    assert body["probe"]["passed"] is False
    assert body["thresholds"]["r4a_probe_failed"] is True
    code, body = _recount(
        manifest, tokenizer, snap, tmp_path / "tmpl" / "r.json",
        probe_expectations=_expectations(snap, chat_template_sha256="0" * 64),
    )
    assert code == 2 and body["probe"]["chat_template_sha256"]["passed"] is False

    # a few shifts below 1 %: exact-match passes, but every cell has 64 prompts, so one drop
    # in a served TRAIN cell breaks the R4(c) floor
    victim = next(r for r in bank if r["prompt_id"] == "P1A-F1-64-TRAIN-37")
    assert victim["input_tokens"] == 85  # the top bin edge: +1 leaves the bin
    code, body = _recount(
        manifest, OffByOne(tokenizer, {victim["prompt_text"]}), snap, tmp_path / "c" / "r.json"
    )
    assert code == 2
    assert body["recount"]["exact_match_rate"] >= 0.99
    assert body["thresholds"]["r4b_exact_match_below_0_990"] is False
    assert body["recount"]["dropped_prompt_ids"] == ["P1A-F1-64-TRAIN-37"]
    assert body["thresholds"]["r4c_cells_below_floor"] == [
        {"cell": "F1|64|TRAIN", "kept": 63, "floor": 64}
    ]

    # an exact-fit block whose non-dropped entries fall below `needed` (3 of 8 stored)
    shifted = {r["prompt_text"] for r in bank if r["prompt_id"].startswith("xf-256-SELECTION-")}
    code, body = _recount(manifest, OffByOne(tokenizer, shifted), snap, tmp_path / "x" / "r.json")
    assert code == 2
    assert body["thresholds"]["r4c_exact_fit_blocks_unfillable"] == [
        {"block": "256|SELECTION", "usable": 0, "needed": 3}
    ]


def test_recount_slice_binds_slice_manifest_sha(tmp_path):
    manifest, tokenizers = _v3_verified_build(tmp_path)
    snap = _snapshot_dir(tmp_path)
    out = tmp_path / "r.json"
    with pytest.raises(ValueError, match="slice manifest"):
        _recount(manifest, tokenizers["main7b"], snap, out, slice_manifest_sha="f" * 64)
    assert not out.exists()


def test_recount_slice_cli(tmp_path, monkeypatch, capsys):
    import paper1.nvidia_commands as commands

    manifest, tokenizers = _v3_verified_build(tmp_path)
    snap = _snapshot_dir(tmp_path)
    monkeypatch.setattr(commands, "_load_recount_tokenizer", lambda path: tokenizers["main7b"])
    monkeypatch.setattr(commands, "_default_probe_expectations", lambda: _expectations(snap))
    out = tmp_path / "cli" / "recount-manifest.json"
    raw = json.loads(manifest.manifest_path.read_bytes())
    argv = [
        "recount-slice", "--assets", str(manifest.root), "--snapshot", str(snap),
        "--out", str(out), "--slice-manifest-sha", raw["slice_bindings"]["slice_manifest_sha256"],
    ]
    assert commands.campaign_main(argv) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["verdict"] == "PASS"
    assert summary["recount_manifest_sha256"] == _sha(out)
    assert commands.campaign_main(argv) == 4  # write-once: refused input (N2)
    monkeypatch.setattr(commands, "_load_recount_tokenizer", lambda path: OffByOne(tokenizers["main7b"]))
    argv[argv.index("--out") + 1] = str(tmp_path / "cli2.json")
    assert commands.campaign_main(argv) == 2


def test_default_probe_expectations_are_the_gate_record_values():
    from paper1.nvidia_commands import _default_probe_expectations
    from paper1.nvidia_release import PINNED_MODEL_ASSET_DESCRIPTORS

    expected = _default_probe_expectations()
    assert expected["empty_content_tokens"] == 29
    assert expected["pinned_sentence_tokens"] == 39
    assert expected["chat_template_sha256"] == (
        "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
    )
    pinned = PINNED_MODEL_ASSET_DESCRIPTORS["main7b"].required_metadata_files
    assert expected["tokenizer_file_sha256"] == {
        name: pinned[name].sha256
        for name in ("merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json")
    }
    # the bundled 7B tokenizer_config.json carries exactly that template
    config = json.loads(
        (ROOT / "inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer/tokenizer_config.json").read_bytes()
    )
    assert hashlib.sha256(config["chat_template"].encode()).hexdigest() == expected["chat_template_sha256"]


def test_load_verified_asset_manifest_accepts_schema_2_1_0(tmp_path):
    from paper1.nvidia_commands import _load_verified_asset_manifest

    manifest, tokenizers = _v3_verified_build(tmp_path)
    loaded = _load_verified_asset_manifest(
        manifest.root, runtime_hooks={"synthetic_tokenizers": tokenizers}
    )
    assert loaded.prompt_bank_path.name == "prompt-bank-v2.jsonl"
    with pytest.raises(ValueError, match="tokenizer_validation"):
        _load_verified_asset_manifest(manifest.root)
    raw = json.loads(manifest.manifest_path.read_bytes())
    raw["unexpected"] = True
    os.chmod(manifest.manifest_path, 0o644)
    manifest.manifest_path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="v2 field set"):
        _load_verified_asset_manifest(
            manifest.root, runtime_hooks={"synthetic_tokenizers": tokenizers}
        )


def test_recount_pending_drops_require_a_rebuild_then_pass(tmp_path):
    # R22: drops pending against the recounted assets give exit 3 (REBUILD_REQUIRED); the
    # local rebuild with --dropped-from converges to PASS (exit 0).
    from paper1.nvidia_commands import build_release_assets_v3
    from paper1.nvidia_workload import _load_manifest

    bundle, counts = _v3_bundle(tmp_path, mode="built")
    assets_v2 = bundle / "environment/nvidia/release-assets-v2"
    manifest = _load_manifest(assets_v2)
    bank = {
        json.loads(line)["prompt_id"]: json.loads(line)
        for line in (assets_v2 / "workloads/prompt-bank-v2.jsonl").read_text().splitlines()
    }
    warm = bank["P1A-F1-64-WARMUP-37"]  # top bin edge (85) of a WARMUP cell: no R4(c) floor
    final_xf = bank["xf-64-FINAL-000"]  # one of 8 stored entries, 3 needed
    assert warm["input_tokens"] == 85
    shifted = OffByOne(SliceCountTokenizer(counts), {warm["prompt_text"], final_xf["prompt_text"]})
    snap = _snapshot_dir(tmp_path)
    first = tmp_path / "recount-1.json"
    code, body = _recount(manifest, shifted, snap, first, image_id="sha256:" + "e" * 64)
    assert code == 3 and body["verdict"] == "REBUILD_REQUIRED"
    assert body["thresholds"]["r4b_exact_match_below_0_990"] is False
    assert body["thresholds"]["r4c_cells_below_floor"] == []
    assert body["recount"]["dropped_prompt_ids"] == ["P1A-F1-64-WARMUP-37"]
    assert body["recount"]["dropped_prompt_ids_final"] == ["xf-64-FINAL-000"]
    assert body["recount"]["pending_drop_count"] == 1
    assert body["recount"]["pending_drop_count_final"] == 1
    build_release_assets_v3(
        config_path=bundle / f"configs/{V3_PILOT}.toml",
        slice_dir=bundle / "slices/slice",
        snapshot_dirs={
            "main7b": bundle / "inputs/upstream" / TOKENIZER_DIRS[0],
            "external3b": bundle / "inputs/upstream" / TOKENIZER_DIRS[1],
        },
        out_dir=assets_v2,
        dropped_from=first,
        synthetic_tokenizers={"main7b": shifted.inner, "external3b": shifted.inner},
        source_root=bundle,
    )
    code, body = _recount(_load_manifest(assets_v2), shifted, snap, tmp_path / "recount-2.json")
    assert code == 0 and body["verdict"] == "PASS"
    assert body["recount"]["pending_drop_count"] == 0
    # the cumulative drop lists carry over from the rebuilt manifest
    assert body["recount"]["dropped_prompt_ids"] == ["P1A-F1-64-WARMUP-37"]
    assert body["recount"]["dropped_prompt_ids_final"] == ["xf-64-FINAL-000"]


def test_verify_release_descriptor_checks_every_v2_block_field(tmp_path):
    def wrong_validation(p):
        # a value that is wrong in the current tree state (it was hard-coded to the value a
        # built tree really has)
        current = p["workload_assets_v2"]["tokenizer_validation"]
        p["workload_assets_v2"]["tokenizer_validation"] = (
            "AWAITING_SLICE" if current == "LOCAL_TOKENIZER_INPUTS_CHECKED" else "LOCAL_TOKENIZER_INPUTS_CHECKED"
        )

    bad = verify_release_descriptor(_tampered_release(tmp_path / "a", wrong_validation), repo_root=ROOT)
    assert "WORKLOAD_ASSETS_V2_FIELD_MISMATCH:tokenizer_validation" in bad.errors

    def extra_key(p):
        p["workload_assets_v2"]["extra"] = 1

    bad = verify_release_descriptor(_tampered_release(tmp_path / "b", extra_key), repo_root=ROOT)
    assert "WORKLOAD_ASSETS_V2_SECTION_KEYS_MISMATCH" in bad.errors

    def wrong_slice_dir(p):
        p["workload_assets_v2"]["slice_dir"] = "environment/nvidia/release-assets-v2/workloads/slice"

    bad = verify_release_descriptor(_tampered_release(tmp_path / "c", wrong_slice_dir), repo_root=ROOT)
    assert "WORKLOAD_ASSETS_V2_FIELD_MISMATCH:slice_dir" in bad.errors


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"verdict": "STOP_R5", "exit_code": 2}, "verdict"),
        ({"verdict": "PASS", "exit_code": 0}, "verdict"),
        ({"exit_code": 2}, "exit_code"),
        ({"probe": {"passed": False}}, "probe.passed"),
        ({"probe": None}, "probe.passed"),
        ({"image_id": None}, "image_id"),
        ({"schema_version": "paper1-recount-slice-v0"}, "schema_version"),
        ({"slice_manifest_sha256": "2" * 64}, "slice_manifest_sha256"),
    ],
)
def test_dropped_from_accepts_only_a_rebuild_required_recount(tmp_path, overrides, field):
    # N1: a STOP_R5 (or any non-REBUILD_REQUIRED) recount must never become a drop list
    from paper1.nvidia_commands import _dropped_from_recount

    slice_dir = _v3_slice(tmp_path / "src")
    good = _fake_recount(slice_dir, tmp_path / "good.json", ["P1A-F1-64-WARMUP-05"])
    assert _dropped_from_recount(good, slice_dir) == frozenset({"P1A-F1-64-WARMUP-05"})
    bad = _fake_recount(slice_dir, tmp_path / "bad.json", ["P1A-F1-64-WARMUP-05"], **overrides)
    with pytest.raises(ValueError, match=field.replace(".", r"\.")):
        _dropped_from_recount(bad, slice_dir)


def test_recount_slice_refused_input_exits_4(tmp_path, monkeypatch, capsys):
    # N2: refused input exits 4, distinct from 2 (STOP_R5) and 3 (REBUILD_REQUIRED)
    import paper1.nvidia_commands as commands

    manifest, tokenizers = _v3_verified_build(tmp_path)
    snap = _snapshot_dir(tmp_path)
    monkeypatch.setattr(commands, "_load_recount_tokenizer", lambda path: tokenizers["main7b"])
    monkeypatch.setattr(commands, "_default_probe_expectations", lambda: _expectations(snap))
    out = tmp_path / "r.json"
    argv = ["recount-slice", "--assets", str(manifest.root), "--snapshot", str(snap),
            "--out", str(out), "--slice-manifest-sha", "f" * 64]
    assert commands.campaign_main(argv) == 4
    assert "recount-slice refused" in capsys.readouterr().err
    assert not out.exists()
    argv[argv.index("--slice-manifest-sha") + 1] = json.loads(
        manifest.manifest_path.read_bytes())["slice_bindings"]["slice_manifest_sha256"]
    monkeypatch.setattr(commands, "_load_recount_tokenizer", lambda path: OffByOne(tokenizers["main7b"]))
    assert commands.campaign_main(argv) == 2  # STOP_R5 keeps exit 2
