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
OPEN_MODES = {"POISSON_RHO", "PERIODIC_POISSON"}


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
    assert json.loads(manifest_path.read_bytes()) == PLACEHOLDER
    for campaign_id in V3_IDS:
        assert f"configs/{campaign_id}.toml" in REQUIRED_RELEASE_SOURCE_FILES
    assert V2_MANIFEST_REL in REQUIRED_RELEASE_SOURCE_FILES
    payload = build_release_descriptor_payload(ROOT)
    block = payload["workload_assets_v2"]
    assert block["asset_dir"] == "environment/nvidia/release-assets-v2"
    assert block["asset_root"] == "environment/nvidia/release-assets-v2"
    assert block["manifest_path"] == V2_MANIFEST_REL
    assert block["manifest_sha256"] == _sha(manifest_path)
    assert block["status"] == "AWAITING_SLICE"
    assert block["tokenizer_validation"] == "AWAITING_SLICE"
    assert block["slice_dir"] == "environment/nvidia/release-assets-v2/slice"
    assert block["attempt_counts"] == {cid: _expected_counts(cid) for cid in V3_IDS}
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
    assert report.workload_assets_v2_status == "AWAITING_SLICE"

    def wrong_sha(p):
        p["workload_assets_v2"]["manifest_sha256"] = "0" * 64

    bad = verify_release_descriptor(_tampered_release(tmp_path / "a", wrong_sha), repo_root=ROOT)
    assert not bad.descriptor_verified
    assert "WORKLOAD_ASSETS_V2_MANIFEST_SHA256_MISMATCH" in bad.errors

    def claims_built(p):
        p["workload_assets_v2"]["status"] = "ASSETS_BUILT"

    bad = verify_release_descriptor(_tampered_release(tmp_path / "b", claims_built), repo_root=ROOT)
    assert "WORKLOAD_ASSETS_V2_STATUS_MISMATCH:AWAITING_SLICE" in bad.errors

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
    from paper1.nvidia_release import stage_docker_build_context

    info = stage_docker_build_context(repo_root=ROOT, stage_dir=tmp_path / "context")
    staged = info["staged_files"]
    assert staged[V2_MANIFEST_REL] == _sha(ROOT / V2_MANIFEST_REL)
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
        recount_manifest_sha256="b" * 64,
    )
    assert json.loads((tmp_path / "r2.json").read_bytes())["recount_manifest_sha256"] == "b" * 64
    with pytest.raises(ValueError, match="recount_manifest_sha256"):
        write_build_delivery_receipt(
            release_json_path=RELEASE_JSON,
            receipt_path=tmp_path / "r3.json",
            repo_root=ROOT,
            built_image_digest=digest,
            recount_manifest_sha256="not-hex",
        )


# ---- init_campaign v3 ----


def _helper():
    spec = importlib.util.spec_from_file_location(
        "init_v3_helper", ROOT / "environment/nvidia/prepare-operator-inputs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _built_manifest() -> dict:
    from paper1.nvidia_workload import _MANIFEST_FIELDS_V2

    return dict.fromkeys(_MANIFEST_FIELDS_V2) | {"schema_version": "2.1.0"}


def _v3_bundle(tmp_path: Path, *, manifest: dict | None, with_slice: bool = True) -> tuple[Path, dict]:
    """A minimal bundle: configs, locks, synthetic tokenizer dirs and release-assets-v2."""
    bundle = Path(os.path.realpath(tmp_path)) / "bundle"
    (bundle / "configs").mkdir(parents=True)
    shutil.copy2(ROOT / "configs/nvidia-campaign-v3-pilot.toml", bundle / "configs")
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy2(ROOT / name, bundle / name)
    (bundle / "environment/nvidia").mkdir(parents=True)
    (bundle / "environment/nvidia/release.json").write_text("{}\n", encoding="utf-8")
    for name in ("qwen2.5-7b-instruct-a09a3545-tokenizer", "qwen2.5-3b-instruct-aa8e7253-tokenizer"):
        tok = bundle / "inputs/upstream" / name
        tok.mkdir(parents=True)
        (tok / "tokenizer.json").write_bytes(b'{"fixture":true}\n')
        (tok / "LICENSE").write_bytes(b"Synthetic fixture license; not a model license.\n")
        # the revision file binds the configured model revision (copied from the bundled snapshot)
        shutil.copy2(ROOT / "inputs/upstream" / name / "REVISION", tok / "REVISION")
    assets_v2 = bundle / "environment/nvidia/release-assets-v2"
    assets_v2.mkdir()
    if manifest is not None:
        (assets_v2 / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    counts: dict = {}
    if with_slice:
        slice_dir = _v3_slice(assets_v2)
        counts = _slice_counts(slice_dir)
    return bundle, counts


def _init(helper, bundle: Path, counts: dict, workload_root: Path):
    tokenizer = SliceCountTokenizer(counts)
    return helper.init_campaign(
        campaign_id="nvidia-campaign-v3-pilot",
        root=bundle / "campaigns",
        workload_root=workload_root,
        release_path=bundle / "environment/nvidia/release.json",
        synthetic_tokenizers={"main7b": tokenizer, "external3b": tokenizer},
    )


def test_init_campaign_v3_builds_from_slice(tmp_path):
    helper = _helper()
    bundle, counts = _v3_bundle(tmp_path, manifest=_built_manifest())
    _init(helper, bundle, counts, bundle / "absent-workload")
    workload = bundle / "campaigns/nvidia-campaign-v3-pilot/workload"
    raw = json.loads((workload / "manifest.json").read_bytes())
    assert raw["schema_version"] == "2.1.0"
    slice_dir = bundle / "environment/nvidia/release-assets-v2/slice"
    assert raw["slice_bindings"]["slice_manifest_sha256"] == _sha(slice_dir / "slice-manifest.json")
    campaign = json.loads((workload / "workloads/campaign.json").read_bytes())
    assert campaign["campaign_id"] == "nvidia-campaign-v3-pilot"
    assert (workload / "workloads/prompt-bank-v2.jsonl").is_file()


def test_init_campaign_v3_refuses_placeholder_and_missing_slice(tmp_path):
    helper = _helper()
    bundle, counts = _v3_bundle(tmp_path / "a", manifest=PLACEHOLDER)
    with pytest.raises(ValueError, match="AWAITING_SLICE"):
        _init(helper, bundle, counts, bundle / "absent-workload")
    with pytest.raises(ValueError, match="AWAITING_SLICE"):  # a pre-built workload too
        _init(helper, bundle, counts, bundle / "environment/nvidia/release-assets-v2")
    assert not (bundle / "campaigns/nvidia-campaign-v3-pilot/workload/manifest.json").exists()

    bundle, counts = _v3_bundle(tmp_path / "b", manifest=None)
    with pytest.raises(ValueError, match="release-assets-v2/manifest.json"):
        _init(helper, bundle, counts, bundle / "absent-workload")

    bundle, _ = _v3_bundle(tmp_path / "c", manifest=_built_manifest(), with_slice=False)
    with pytest.raises(FileNotFoundError, match="slice"):
        _init(helper, bundle, {}, bundle / "absent-workload")

    bundle, counts = _v3_bundle(tmp_path / "d", manifest=_built_manifest())
    (bundle / "environment/nvidia/release-assets-v2/slice/mix1-weights.json").unlink()
    with pytest.raises(FileNotFoundError, match="mix1-weights.json"):
        _init(helper, bundle, counts, bundle / "absent-workload")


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
    assert body["recount"]["dropped_prompt_ids"] == leaving
    assert body["recount"]["dropped_prompt_ids"]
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
    assert commands.campaign_main(argv) == 2  # write-once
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
