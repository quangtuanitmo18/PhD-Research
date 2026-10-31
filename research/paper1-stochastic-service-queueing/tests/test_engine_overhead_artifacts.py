"""Immutable bundle publication and hostile path/checksum boundaries."""

import hashlib
import json
import os
import time
from pathlib import Path

import pytest

from paper1.engine_overhead_evidence import (
    ConditionBundleManifest,
    ConditionExecution,
    FileDigest,
    canonical_protected_source_hashes,
)
from tests.test_engine_overhead_client_worker import prepared as prepared_fixture
from tests.test_engine_overhead_collection import Backend
from tests.test_engine_overhead_evidence import _execution_payload
from tests.test_engine_overhead_prepare import (
    fake_runtime_installation,  # noqa: F401
    preparation_inputs,  # noqa: F401
)


@pytest.fixture(name="prepared")
def _prepared(request, tmp_path):
    return prepared_fixture.__wrapped__(request, tmp_path)


async def inputs(prepared, condition):
    from paper1.engine_overhead_collection import collect_overhead_condition
    _, prep = prepared
    plan = prep.plan.runs["ABC".index(condition)]
    stage = Path(prep.paths["staging_root"]) / plan.run_id
    stage.mkdir(parents=True)
    client = stage / "client"
    ids = {}
    collection = await collect_overhead_condition(
        plan, Backend(ids), staging_dir=client, response_ids=ids,
        stop_requested=lambda: False, condition_deadline=time.monotonic() + 2,
    )
    payload = _execution_payload(condition)
    keys = [a.pair_key for a in plan.attempts]
    payload.update(study_id=prep.study_id, run_id=plan.run_id,
                   planned_pair_keys=keys, attempted_pair_keys=keys, terminal_pair_keys=keys,
                   started_at_utc=collection.started_at_utc, finished_at_utc=collection.finished_at_utc)
    source = getattr(prep.source_preparation, f"{condition.lower()}_root")
    protected = canonical_protected_source_hashes(
        FileDigest(f.relative_path, f.sha256, f.size_bytes)
        for f in prep.source_preparation.protected_files if f.condition == condition
    )
    payload["source_root"] = str(source)
    payload["protected_source_hashes"] = [
        f.to_payload()
        for f in protected]
    module = next(f for f in protected if f.relative_path.endswith("__init__.py"))
    payload["resolved_module_paths"] = [{"module_name": "mlx_lm",
        "resolved_path": str(source / module.relative_path), "sha256": module.sha256}]
    for entry in payload["instrumentation_environment"]:
        if entry["name"] == "PAPER1_MEI_RUN_ID":
            entry["value"] = plan.run_id
        if entry["name"] == "PAPER1_MEI_STAGING_DIR":
            entry["value"] = str(stage / "engine")
    engine = None
    if condition == "C":
        engine = stage / "engine"
        engine.mkdir()
        (engine / "events.jsonl").write_bytes(b'{"fixture_event":true}\n')
        (engine / "joins.json").write_bytes(b'[]\n')
        (engine / "recorder-health.json").write_bytes(b'{"flushed":true}\n')
    bundle = Path(prep.paths["condition_bundle_root"]) / plan.run_id
    bundle.parent.mkdir(parents=True, exist_ok=True)
    return {"preparation": prep, "collection": collection,
            "execution": ConditionExecution.from_payload(payload), "client_staging": client,
            "engine_staging": engine, "condition_bundle_dir": bundle}


@pytest.mark.parametrize("condition", ["A", "B", "C"])
async def test_exact_bundle_layout_manifest_digest_and_roundtrip(prepared, condition):
    from paper1.engine_overhead_artifacts import attest_condition_bundle, publish_condition_bundle
    kwargs = await inputs(prepared, condition)
    published = publish_condition_bundle(**kwargs)
    raw = (published.path / "manifest.json").read_bytes()
    manifest = ConditionBundleManifest.from_json_bytes(raw)
    assert raw == manifest.to_json_bytes()
    assert published.condition_bundle_manifest_sha256 == hashlib.sha256(raw).hexdigest()
    assert attest_condition_bundle(published.path) == published
    names = {p.relative_to(published.path).as_posix() for p in published.path.rglob("*") if p.is_file()}
    expected = {"manifest.json", "collection.json", "requests.jsonl", "condition-execution.json"}
    if condition == "C":
        expected |= {"engine/events.jsonl", "engine/joins.json", "engine/recorder-health.json"}
    assert names == expected
    assert {f.relative_path for f in manifest.files} == expected - {"manifest.json"}
    for p in published.path.rglob("*"):
        assert not p.stat().st_mode & 0o222
        if p.is_file():
            assert b"DO_NOT_RETAIN_GENERATED_TEXT" not in p.read_bytes()
    with pytest.raises(FileExistsError):
        publish_condition_bundle(**kwargs)


@pytest.mark.parametrize("attack", ["client_symlink", "client_hardlink", "extra", "tamper",
                                   "output_escape", "output_symlink", "engine_ab", "collection_swap"])
async def test_publication_rejects_unsafe_or_unbound_inputs(prepared, attack, tmp_path):
    from paper1.engine_overhead_artifacts import publish_condition_bundle
    kwargs = await inputs(prepared, "A")
    client = kwargs["client_staging"]
    requests = client / "requests.jsonl"
    if attack in {"client_symlink", "client_hardlink"}:
        outside = tmp_path / "outside"
        requests.rename(outside)
        if attack == "client_symlink":
            requests.symlink_to(outside)
        else:
            os.link(outside, requests)
    elif attack == "extra":
        (client / "extra.json").write_bytes(b"{}\n")
    elif attack == "tamper":
        requests.write_bytes(requests.read_bytes() + b"\n")
    elif attack == "output_escape":
        kwargs["condition_bundle_dir"] = tmp_path / "escaped"
    elif attack == "output_symlink":
        kwargs["condition_bundle_dir"].symlink_to(tmp_path, target_is_directory=True)
    elif attack == "engine_ab":
        kwargs["engine_staging"] = tmp_path
    else:
        from dataclasses import replace
        kwargs["collection"] = replace(kwargs["collection"], stop_reasons=("forged",))
    with pytest.raises((ValueError, OSError)):
        publish_condition_bundle(**kwargs)


@pytest.mark.parametrize("attack", ["missing", "symlink", "hardlink", "extra"])
async def test_c_engine_tree_must_be_exact_regular_exclusive_files(prepared, attack, tmp_path):
    from paper1.engine_overhead_artifacts import publish_condition_bundle
    kwargs = await inputs(prepared, "C")
    event = kwargs["engine_staging"] / "events.jsonl"
    if attack == "missing":
        event.unlink()
    elif attack == "extra":
        (kwargs["engine_staging"] / "generated.txt").write_text("unsafe")
    else:
        outside = tmp_path / "outside"
        event.rename(outside)
        if attack == "symlink":
            event.symlink_to(outside)
        else:
            os.link(outside, event)
    with pytest.raises((ValueError, OSError)):
        publish_condition_bundle(**kwargs)


async def test_post_publication_checksum_mutation_is_rejected(prepared):
    from paper1.engine_overhead_artifacts import attest_condition_bundle, publish_condition_bundle
    published = publish_condition_bundle(**await inputs(prepared, "C"))
    path = published.path / "engine/events.jsonl"
    path.chmod(0o644)
    path.write_bytes(b"changed\n")
    path.chmod(0o444)
    with pytest.raises(ValueError, match="digest|checksum"):
        attest_condition_bundle(published.path)


async def test_execution_schema_is_not_an_arbitrary_mapping(prepared):
    from paper1.engine_overhead_artifacts import publish_condition_bundle
    kwargs = await inputs(prepared, "A")
    kwargs["execution"] = json.loads(kwargs["execution"].to_json_bytes())
    with pytest.raises(TypeError):
        publish_condition_bundle(**kwargs)


async def test_external_manifest_digest_and_symlink_ancestor_are_rejected(prepared, tmp_path):
    from paper1.engine_overhead_artifacts import attest_condition_bundle, publish_condition_bundle
    published = publish_condition_bundle(**await inputs(prepared, "A"))
    with pytest.raises(ValueError, match="digest"):
        attest_condition_bundle(published.path, expected_manifest_sha256="0" * 64)
    alias = tmp_path / "alias"
    alias.symlink_to(published.path.parent, target_is_directory=True)
    with pytest.raises(OSError):
        attest_condition_bundle(alias / published.path.name)


async def test_publication_race_cannot_replace_existing_destination(prepared, monkeypatch):
    from paper1 import engine_overhead_artifacts as module
    kwargs = await inputs(prepared, "A")
    real_rename = module._rename_at_no_replace

    def race(fd, source, target):
        kwargs["condition_bundle_dir"].mkdir()
        (kwargs["condition_bundle_dir"] / "sentinel").write_bytes(b"owned elsewhere")
        real_rename(fd, source, target)

    monkeypatch.setattr(module, "_rename_at_no_replace", race)
    with pytest.raises(FileExistsError):
        module.publish_condition_bundle(**kwargs)
    assert (kwargs["condition_bundle_dir"] / "sentinel").read_bytes() == b"owned elsewhere"


async def test_sealing_never_chmods_a_substituted_hardlink(prepared, monkeypatch, tmp_path):
    from paper1 import engine_overhead_artifacts as module
    kwargs = await inputs(prepared, "A")
    outside = tmp_path / "outside"
    outside.write_bytes(b"owned elsewhere")
    outside.chmod(0o600)
    real_chmod = module.os.chmod

    def attack(name, mode, **options):
        if name == "collection.json" and "dir_fd" in options:
            fd = options["dir_fd"]
            os.unlink(name, dir_fd=fd)
            os.link(outside, name, dst_dir_fd=fd)
        return real_chmod(name, mode, **options)

    monkeypatch.setattr(module.os, "chmod", attack)
    try:
        module.publish_condition_bundle(**kwargs)
    except ValueError:
        pass
    assert outside.stat().st_mode & 0o777 == 0o600
