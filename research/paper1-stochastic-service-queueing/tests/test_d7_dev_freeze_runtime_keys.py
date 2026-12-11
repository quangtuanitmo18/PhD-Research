"""D7 (batch plan item 49; reviewer ruling 2026-12-11 item 49): the DEV scenario-freeze keys of runtime-config.json.

R2 run 2 stopped at FINAL and top-up ``qualify --model``: ``prepare-operator-inputs.py name-dev-scenario-freezes``
writes ``dev_scenario_freeze_path`` and ``dev3b_scenario_freeze_path`` into ``manifest/runtime-config.json``, and
``nvidia_commands.validate_v4_runtime_config``'s allow-list lacked both (``RUNTIME_CONFIG_KEY_NOT_ALLOWED``). The
ruling: both keys are allowed only in the campaigns of ``DEV_FREEZE_TARGETS`` (FINAL, top-up, replacement), refused
elsewhere by name; one source of truth for the target set. The runtime configs here are written by the real
init-campaign and the real ``name-dev-scenario-freezes``; the validator is the real one.

Point 2 of the brief: before this change only the PATH of each copy was bound. Its content was checked for
self-consistency (``freeze_sha256`` recomputes) and against the other copy and the campaign's own freeze, so the
DEV-3B freeze put in the DEV slot passed every check. The copy is now bound to the ``scenario_freeze_sha256`` that
the source DEV campaign's sealed main manifest records.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from tests.test_nvidia_init_campaign_v4 import _helper, _init, _v4_bundle
from tests.test_prepare_operator_inputs_copy_steps import (
    PREP,
    _copy_calibration,
    _install_sizes,
    _name_freezes,
    _run,
)
from tests.v4_three_campaign_fixture import DEV, DEV_3B, FINAL, REPLACEMENT, TOPUP, ThreeCampaigns

KEYS = (cmds.DEV_SCENARIO_FREEZE_PATH_KEY, cmds.DEV3B_SCENARIO_FREEZE_PATH_KEY)


@pytest.fixture(autouse=True)
def _pinned_installed_vllm(monkeypatch):
    from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

    install_pinned_vllm_probe(monkeypatch)


@pytest.fixture(scope="module")
def inited(tmp_path_factory) -> Path:
    """DEV, FINAL, top-up and replacement initialised by the real init-campaign from one built release tree."""
    from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

    bundle, counts = _v4_bundle(tmp_path_factory.mktemp("d7-bundle"))
    helper = _helper()
    with pytest.MonkeyPatch.context() as mp:
        install_pinned_vllm_probe(mp)
        for cid in (DEV, FINAL, TOPUP, REPLACEMENT):
            _init(helper, bundle, counts, cid)
    return bundle / "campaigns"


@pytest.fixture(scope="module")
def dev_sources(tmp_path_factory) -> ThreeCampaigns:
    """Frozen DEV and DEV-3B campaigns (the real freeze command) to name from."""
    camps = ThreeCampaigns(tmp_path_factory.mktemp("d7-sources"))
    camps.build_dev()
    camps.build_dev3b()
    return camps


def _campaign_copy(inited: Path, tmp_path: Path, cid: str) -> Path:
    root = tmp_path / "campaigns"
    shutil.copytree(inited / cid, root / cid, symlinks=True)
    return root


def _runtime_config(root: Path, cid: str) -> dict:
    return json.loads((root / cid / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))


def _name(root: Path, cid: str, sources: ThreeCampaigns, receipt: Path):
    return _run(receipt.parent, "name-dev-scenario-freezes", "--campaign", cid, "--root", str(root),
                "--source", str(sources.dir(DEV)), "--source", str(sources.dir(DEV_3B)), "--receipt-out", str(receipt))


def test_one_source_of_truth_for_the_target_set() -> None:
    assert cmds.DEV_FREEZE_TARGETS == frozenset({FINAL, TOPUP, REPLACEMENT})
    assert PREP.DEV_FREEZE_TARGETS is cmds.DEV_FREEZE_TARGETS
    script = (Path(PREP.__file__)).read_text(encoding="utf-8")
    assert "DEV_FREEZE_TARGETS: frozenset" not in script  # imported, no second list


@pytest.mark.parametrize("cid", sorted({FINAL, TOPUP, REPLACEMENT}))
def test_the_real_writer_output_passes_the_real_validator(inited, dev_sources, tmp_path, cid) -> None:
    root = _campaign_copy(inited, tmp_path, cid)
    before = _runtime_config(root, cid)
    assert before["schema_version"] == "paper1-nvidia-runtime-config-v1" and before["campaign_id"] == cid
    cmds.validate_v4_runtime_config(before, root / cid)  # the init-written config passes as it is
    named = _name(root, cid, dev_sources, tmp_path / "receipt.json")
    assert named.rc == 0, named.out + named.err
    after = _runtime_config(root, cid)
    assert set(after) - set(before) == set(KEYS)
    cmds.validate_v4_runtime_config(after, root / cid)  # R2 run 2: RUNTIME_CONFIG_KEY_NOT_ALLOWED


@pytest.mark.parametrize("cid", sorted({FINAL, TOPUP, REPLACEMENT}))
def test_any_other_key_is_still_refused_in_a_target(inited, dev_sources, tmp_path, cid) -> None:
    root = _campaign_copy(inited, tmp_path, cid)
    assert _name(root, cid, dev_sources, tmp_path / "receipt.json").rc == 0
    rt = {**_runtime_config(root, cid), "dev_scenario_freeze_sha256": "0" * 64}
    with pytest.raises(ValueError, match=r"RUNTIME_CONFIG_KEY_NOT_ALLOWED: \['dev_scenario_freeze_sha256'\]"):
        cmds.validate_v4_runtime_config(rt, root / cid)


@pytest.mark.parametrize("keys", [KEYS, KEYS[:1], KEYS[1:]])
def test_the_keys_are_refused_by_name_outside_the_targets(inited, dev_sources, tmp_path, keys) -> None:
    """DEV is not a target: the writer refuses it, and the validator refuses the keys if they appear anyway."""
    root = _campaign_copy(inited, tmp_path, DEV)
    refused = _name(root, DEV, dev_sources, tmp_path / "receipt.json")
    assert refused.rc == 2 and "signed pod order" in refused.record["error"]
    rt = _runtime_config(root, DEV)
    cmds.validate_v4_runtime_config(rt, root / DEV)
    rt.update({key: f"manifest/{key}.json" for key in keys})
    with pytest.raises(ValueError, match="RUNTIME_CONFIG_DEV_FREEZE_KEY_OUTSIDE_TARGETS") as info:
        cmds.validate_v4_runtime_config(rt, root / DEV)
    assert str(sorted(keys)) in str(info.value) and DEV in str(info.value)


# ---- point 2: the content of the copies is bound to the DEV campaigns' sealed main manifests ----------------


@pytest.fixture
def final_named(tmp_path: Path) -> ThreeCampaigns:
    """FINAL seated by the three operator tools, ready to freeze (as in test_prepare_operator_inputs_copy_steps)."""
    camps = ThreeCampaigns(tmp_path)
    camps.build_dev()
    camps.build_dev3b()
    camps.seat(FINAL)
    receipts = tmp_path / "receipts"
    assert _copy_calibration(camps, FINAL, DEV_3B, "main7b", "external3b", receipt=receipts / "cal.json").rc == 0
    camps.copy_preflight(DEV, FINAL)
    camps.copy_preflight(DEV_3B, FINAL)
    assert _name_freezes(camps, FINAL, receipts / "freezes.json").rc == 0
    assert _install_sizes(camps, receipts / "sizes.json").rc == 0
    return camps


def test_the_named_copies_are_bound_to_the_dev_main_manifests(final_named: ThreeCampaigns) -> None:
    camps = final_named
    assert cmds.v4_dev_freeze_copy_binding_refusal(camps.dir(FINAL), camps.hooks(FINAL), {
        key: f"manifest/{name}" for key, name in zip(KEYS, ("dev-scenario-freeze.json", "dev3b-scenario-freeze.json"))
    }) is None
    assert camps.freeze(FINAL) == 0


def test_the_dev3b_freeze_in_the_dev_slot_is_refused(final_named: ThreeCampaigns) -> None:
    """Every check before this change accepted it: it recomputes, its 7B part equals the other copy's and FINAL's."""
    camps = final_named
    slot = camps.dir(FINAL) / "manifest" / "dev-scenario-freeze.json"
    slot.chmod(0o644)
    slot.write_bytes((camps.dir(DEV_3B) / "qualification" / "scenario-freeze.json").read_bytes())
    rt = json.loads((camps.dir(FINAL) / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))
    assert cmds.v4_dev_7b_copy_refusal(camps.dir(FINAL), camps.hooks(FINAL), rt) is None
    message = cmds.v4_dev_freeze_copy_binding_refusal(camps.dir(FINAL), camps.hooks(FINAL), rt)
    assert message is not None and "DEV_SCENARIO_FREEZE_COPY_DIGEST_MISMATCH" in message
    assert cmds.DEV_SCENARIO_FREEZE_PATH_KEY in message and DEV in message
    with pytest.raises(ValueError, match="DEV_SCENARIO_FREEZE_COPY_DIGEST_MISMATCH"):
        camps.candidate(FINAL)  # the candidate main manifest that freeze and candidate-main both sign


def test_a_copy_without_a_sealed_source_manifest_is_refused(final_named: ThreeCampaigns) -> None:
    camps = final_named
    (camps.dir(DEV_3B) / "manifest" / "main-manifest.json").unlink()
    rt = json.loads((camps.dir(FINAL) / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))
    message = cmds.v4_dev_freeze_copy_binding_refusal(camps.dir(FINAL), camps.hooks(FINAL), rt)
    assert message is not None and "DEV_SCENARIO_FREEZE_COPY_UNBOUND" in message and DEV_3B in message
    with pytest.raises(ValueError, match="DEV_SCENARIO_FREEZE_COPY_UNBOUND"):
        camps.candidate(FINAL)


def test_a_tampered_source_manifest_is_refused(final_named: ThreeCampaigns) -> None:
    camps = final_named
    path = camps.dir(DEV) / "manifest" / "main-manifest.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body["scenario_freeze_sha256"] = "0" * 64
    path.chmod(0o644)
    path.write_text(json.dumps(body), encoding="utf-8")
    rt = json.loads((camps.dir(FINAL) / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))
    message = cmds.v4_dev_freeze_copy_binding_refusal(camps.dir(FINAL), camps.hooks(FINAL), rt)
    assert message is not None and "DEV_SCENARIO_FREEZE_COPY_UNBOUND" in message and DEV in message
