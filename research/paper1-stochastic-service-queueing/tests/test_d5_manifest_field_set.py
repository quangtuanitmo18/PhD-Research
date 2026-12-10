"""D5 (batch plan item 46; reviewer ruling 2026-12-10 Q46): one shared field-set check for the workload manifest.

R2 run 1 stopped at FINAL ``qualify``: ``nvidia_commands._load_verified_asset_manifest`` demanded exactly
``_MANIFEST_FIELDS_V4`` while ``nvidia_workload`` (I1, record 1 of 2026-12-07 §9.1) writes the
``capacity_measurement`` block into FINAL's schema-2.2.0 manifest. The ruling: nvidia_commands calls
nvidia_workload's check (no second copy); ``capacity_measurement`` is required in the campaigns whose init-campaign
builds it and refused in every other one, tested both ways. The builder adds the block exactly when the campaign is
FINAL-only (``capacity_measurement_rows`` / ``capacity_sources_from_configs`` -> ``is_final_only_campaign``); of the
v4 configs that is ``nvidia-campaign-v4-final`` alone (the top-up is TRAIN, the replacement SELECTION).

The trees here are built by the real init-campaign (``environment/nvidia/prepare-operator-inputs.py``) from the
shipped slice, as ``tests/test_nvidia_init_campaign_v4.py`` does.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
from pathlib import Path

import pytest

from tests.test_nvidia_init_campaign_v4 import _helper, _init, _v4_bundle
from tests.test_nvidia_workload_v4 import SliceCountTokenizer


@pytest.fixture(autouse=True)
def _pinned_installed_vllm(monkeypatch):
    from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

    install_pinned_vllm_probe(monkeypatch)


ROOT = Path(__file__).resolve().parents[1]
DEV = "nvidia-campaign-v4-dev"
FINAL = "nvidia-campaign-v4-final"
KEY = "capacity_measurement"


@pytest.fixture(scope="module")
def inited(tmp_path_factory):
    """DEV and FINAL campaigns initialised by the real init-campaign from one built release tree."""
    from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

    bundle, counts = _v4_bundle(tmp_path_factory.mktemp("d5-bundle"))
    helper = _helper()
    with pytest.MonkeyPatch.context() as mp:
        install_pinned_vllm_probe(mp)
        for cid in (DEV, FINAL):
            _init(helper, bundle, counts, cid)
    tokenizer = SliceCountTokenizer(counts)
    return bundle, {"synthetic_tokenizers": {"main7b": tokenizer, "external3b": tokenizer}}


def _workload(bundle: Path, cid: str) -> Path:
    return bundle / "campaigns" / cid / "workload"


def _copy_with(tmp_path: Path, tree: Path, edit) -> Path:
    out = tmp_path / tree.parent.name / "workload"
    shutil.copytree(tree, out)
    path = out / "manifest.json"
    os.chmod(path, 0o644)
    body = json.loads(path.read_bytes())
    edit(body)
    path.write_text(json.dumps(body, sort_keys=True), encoding="utf-8")
    return out


def test_the_builder_adds_the_block_to_final_only() -> None:
    """Which campaigns carry the block, from the builder's own predicate over every v4 config."""
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.nvidia_workload import is_final_only_campaign

    carrying = sorted(
        path.stem for path in (ROOT / "configs").glob("nvidia-campaign-v4-*.toml")
        if is_final_only_campaign(expand_runs(load_campaign(path)))
    )
    assert carrying == [FINAL]


def test_init_campaign_writes_the_block_for_final_and_not_for_dev(inited) -> None:
    bundle, _hooks = inited
    assert KEY in json.loads((_workload(bundle, FINAL) / "manifest.json").read_bytes())
    assert KEY not in json.loads((_workload(bundle, DEV) / "manifest.json").read_bytes())


@pytest.mark.parametrize("cid", [FINAL, DEV])
def test_the_qualify_loader_accepts_the_tree_init_campaign_built(inited, cid) -> None:
    """D5 reproducer: FINAL's tree was refused with 'must carry exactly the v4 field set'."""
    from paper1.nvidia_commands import _load_verified_asset_manifest

    bundle, hooks = inited
    manifest = _load_verified_asset_manifest(_workload(bundle, cid), runtime_hooks=hooks)
    assert manifest.manifest_path == _workload(bundle, cid) / "manifest.json"


def test_the_qualify_loader_refuses_a_final_tree_without_the_block(inited, tmp_path) -> None:
    from paper1.nvidia_commands import _load_verified_asset_manifest

    bundle, hooks = inited
    tree = _copy_with(tmp_path, _workload(bundle, FINAL), lambda body: body.pop(KEY))
    with pytest.raises(ValueError, match=r"v4 manifest field set mismatch: missing \['capacity_measurement'\]"):
        _load_verified_asset_manifest(tree, runtime_hooks=hooks)


def test_the_qualify_loader_refuses_the_block_outside_final(inited, tmp_path) -> None:
    from paper1.nvidia_commands import _load_verified_asset_manifest

    bundle, hooks = inited
    final_block = json.loads((_workload(bundle, FINAL) / "manifest.json").read_bytes())[KEY]
    tree = _copy_with(tmp_path, _workload(bundle, DEV), lambda body: body.__setitem__(KEY, final_block))
    with pytest.raises(ValueError, match=r"unexpected \['capacity_measurement'\]"):
        _load_verified_asset_manifest(tree, runtime_hooks=hooks)


def test_the_qualify_loader_still_refuses_any_other_extra_or_missing_field(inited, tmp_path) -> None:
    from paper1.nvidia_commands import _load_verified_asset_manifest

    bundle, hooks = inited
    extra = _copy_with(tmp_path / "extra", _workload(bundle, FINAL), lambda body: body.__setitem__("extra", 1))
    with pytest.raises(ValueError, match=r"unexpected \['extra'\]"):
        _load_verified_asset_manifest(extra, runtime_hooks=hooks)
    missing = _copy_with(tmp_path / "missing", _workload(bundle, DEV), lambda body: body.pop("slice_mode"))
    with pytest.raises(ValueError, match=r"missing \['slice_mode'\]"):
        _load_verified_asset_manifest(missing, runtime_hooks=hooks)


def test_verify_assets_reports_the_same_field_set_rule(inited, tmp_path) -> None:
    """The asset verifier and the qualify loader apply one rule: same messages, both directions."""
    from paper1.nvidia_workload import manifest_field_set_errors

    bundle, _hooks = inited
    final_raw = json.loads((_workload(bundle, FINAL) / "manifest.json").read_bytes())
    dev_raw = json.loads((_workload(bundle, DEV) / "manifest.json").read_bytes())
    assert manifest_field_set_errors(final_raw, final_only=True) == []
    assert manifest_field_set_errors(dev_raw, final_only=False) == []
    assert manifest_field_set_errors(dev_raw, final_only=True) == [
        "v4 manifest field set mismatch: missing ['capacity_measurement'], unexpected []"]
    assert manifest_field_set_errors(final_raw, final_only=False) == [
        "v4 manifest field set mismatch: missing [], unexpected ['capacity_measurement']"]


def test_nvidia_commands_has_no_second_copy_of_the_field_set() -> None:
    """No ``_MANIFEST_FIELDS*`` name (and no ``set(raw) != ...``) left in nvidia_commands; it calls the shared check."""
    source = (ROOT / "src/paper1/nvidia_commands.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not {n for n in names if n.startswith("_MANIFEST_FIELDS")}
    assert "manifest_field_set_errors_for_tree" in names


def test_the_loader_calls_the_shared_check(inited, monkeypatch) -> None:
    from paper1 import nvidia_workload
    from paper1.nvidia_commands import _load_verified_asset_manifest

    bundle, hooks = inited
    seen: list[Path] = []
    original = nvidia_workload.manifest_field_set_errors_for_tree

    def spy(root, raw):
        seen.append(Path(root))
        return original(root, raw)

    monkeypatch.setattr(nvidia_workload, "manifest_field_set_errors_for_tree", spy)
    _load_verified_asset_manifest(_workload(bundle, FINAL), runtime_hooks=hooks)
    assert seen == [_workload(bundle, FINAL)]


def test_workload_status_accepts_a_final_tree_and_refuses_the_block_elsewhere(inited, tmp_path) -> None:
    """Point 3 (same kind as D5): ``nvidia_release.workload_assets_v2_status`` compared ``set(raw) ==
    _MANIFEST_FIELDS_V4``, so a FINAL tree (the one ``build-assets-v3 --dropped-from`` rebuilds) read INVALID."""
    from paper1.nvidia_release import WORKLOAD_ASSETS_V2_BUILT, workload_assets_v2_status

    bundle, _hooks = inited
    final_block = json.loads((_workload(bundle, FINAL) / "manifest.json").read_bytes())[KEY]
    assert workload_assets_v2_status(_workload(bundle, FINAL) / "manifest.json") == WORKLOAD_ASSETS_V2_BUILT
    assert workload_assets_v2_status(_workload(bundle, DEV) / "manifest.json") == WORKLOAD_ASSETS_V2_BUILT
    dev_with = _copy_with(tmp_path / "dev", _workload(bundle, DEV), lambda body: body.__setitem__(KEY, final_block))
    final_without = _copy_with(tmp_path / "final", _workload(bundle, FINAL), lambda body: body.pop(KEY))
    assert workload_assets_v2_status(dev_with / "manifest.json") == "INVALID"
    assert workload_assets_v2_status(final_without / "manifest.json") == "INVALID"
