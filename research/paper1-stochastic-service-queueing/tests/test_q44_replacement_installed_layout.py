"""Q44 (batch plan item 44; reviewer ruling 2026-12-10 Q44): the replacement rule in the installed layout of the image.

``paper1.nvidia_replacement`` found ``configs/nvidia-campaign-v4-dev.toml`` and ``environment/nvidia/release.json``
from ``Path(__file__).resolve().parents[2]``. The image installs ``paper1`` non-editable (``uv sync
--no-editable``), so there that path is ``<venv>/lib/python3.12`` and ``name-replacement``, collect/qualify's
replacement-selection check and ``replacement-report`` refused ``REPLACEMENT_DEV_CONFIG_UNBOUND`` (R2 probe,
2026-12-09). The ruling: find both through nvidia_release's existing release-root finder (``release_root``:
``PAPER1_RELEASE_ROOT``, which the image's ``session.env`` sets to ``/opt/paper1``, else a source checkout), no second
finder.

The installed layout is simulated as ``tests/test_release_root_installed_layout.py`` does: the modules' ``__file__``
point into a fake ``site-packages`` tree. The release tree is a fresh root with the DEV config and a descriptor that
binds its digest (the committed descriptor may be stale against HEAD between re-syncs). In the in-image list
(``tests/in_image_suite.txt``, section added after the 2026-11-30 T9 scripts).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

import paper1.nvidia_commands as nc
import paper1.nvidia_release as nrel
import paper1.nvidia_replacement as rep
from paper1.nvidia_contract import V4_REPLACEMENT_CAMPAIGN_ID, expand_runs, load_campaign

PROJECT = Path(__file__).resolve().parents[1]
DEV = "nvidia-campaign-v4-dev"
DEV_REL = f"configs/{DEV}.toml"
RELEASE_REL = "environment/nvidia/release.json"
# The operator script is a release file: in the image it is under T3_PROJECT_ROOT (/opt/paper1); the T9 bundle
# carries tests and configs only (T9 v4 pod run of 2026-12-16 failed here with FileNotFoundError).
PREPARE = Path(os.environ.get("T3_PROJECT_ROOT", str(PROJECT))) / "environment" / "nvidia" / "prepare-operator-inputs.py"
TIMEOUT = ("PARTIAL", rep.REPLACEMENT_LOSS_REASON)


def _lost(cell: str, seed: int) -> str:
    return f"{DEV}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{seed}"


LOST = [_lost("RHO092", 79), _lost("RHO040", 47)]  # out of table order on purpose


@pytest.fixture
def installed_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The package as the image installs it: ``<venv>/lib/python3.12/site-packages/paper1``."""
    site = tmp_path / "venv" / "lib" / "python3.12" / "site-packages" / "paper1"
    site.mkdir(parents=True)
    for module, name in ((nc, "nvidia_commands.py"), (nrel, "nvidia_release.py"), (rep, "nvidia_replacement.py")):
        monkeypatch.setattr(module, "__file__", str(site / name))
    monkeypatch.delenv(nrel.RELEASE_ROOT_ENV, raising=False)
    return site


def _release_tree(tmp_path: Path) -> Path:
    """A release tree (``/opt/paper1`` in the image): the DEV config and a descriptor binding its SHA-256."""
    root = tmp_path / "opt" / "paper1"
    (root / "configs").mkdir(parents=True)
    shutil.copy(PROJECT / DEV_REL, root / DEV_REL)
    (root / "environment" / "nvidia").mkdir(parents=True)
    digest = hashlib.sha256((root / DEV_REL).read_bytes()).hexdigest()
    (root / RELEASE_REL).write_text(json.dumps({"schema_version": "paper1-nvidia-release-v2",
                                                "file_digests": {DEV_REL: digest}}), encoding="utf-8")
    return root


def _dev_ledger(campaigns: Path, lost: list[str]) -> dict:
    """DEV's ledger: every run COMPLETE except ``lost`` (PARTIAL, client timeout after measurement)."""
    entries: dict[str, dict] = {}
    for run in expand_runs(load_campaign(PROJECT / DEV_REL)):
        entries[run.run_id] = {"run_id": run.run_id, "model_id": run.model_id, "replicate_seed": run.replicate_seed,
                               "stage": run.stage, "split": run.split.value, "status": "COMPLETE", "reason": None,
                               "bundle_sha256": "a" * 64}
    for run_id in lost:
        entries[run_id] = {**entries[run_id], "status": TIMEOUT[0], "reason": TIMEOUT[1], "bundle_sha256": None}
    path = campaigns / DEV / "manifest" / "campaign-ledger.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"campaign_id": DEV, "runs": entries}), encoding="utf-8")
    return entries


def test_the_replacement_module_uses_the_release_root_finder(installed_layout: Path, tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    tree = _release_tree(tmp_path)
    monkeypatch.setenv(nrel.RELEASE_ROOT_ENV, str(tree))
    assert rep._repo_root() == tree == nrel.release_root()
    expected = {str(r.run_id): k for k, r in enumerate(expand_runs(load_campaign(PROJECT / DEV_REL)))}
    assert rep._dev_run_table_order() == expected


@pytest.mark.parametrize("module", [rep, nc], ids=["nvidia_replacement", "nvidia_commands"])
def test_replacement_plan_in_the_installed_layout(installed_layout: Path, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch, module) -> None:
    """R2 probe (2026-12-09): ``replacement_plan`` refused REPLACEMENT_DEV_CONFIG_UNBOUND at
    ``<venv>/lib/python3.12/environment/nvidia/release.json``. With the release root it orders the lost runs."""
    monkeypatch.setenv(nrel.RELEASE_ROOT_ENV, str(_release_tree(tmp_path)))
    dev_runs = _dev_ledger(tmp_path / "campaigns", LOST)
    assert module.replacement_plan(dev_runs) == ([_lost("RHO040", 47), _lost("RHO092", 79)], [])
    assert module.replacement_plan({}) == ([], [])


def test_without_a_release_root_the_installed_layout_is_root_not_found(installed_layout: Path) -> None:
    """No ``PAPER1_RELEASE_ROOT`` and no source checkout: the finder's own refusal, naming the variable, never a
    read under the venv."""
    with pytest.raises(nrel.ReleaseRootNotFoundError) as exc:
        rep.replacement_plan({})
    assert "RELEASE_ROOT_NOT_FOUND" in str(exc.value) and nrel.RELEASE_ROOT_ENV in str(exc.value)
    assert isinstance(exc.value, ValueError)  # every caller's ValueError refusal path still applies


def test_name_replacement_in_the_installed_layout(installed_layout: Path, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch,
                                                  capsys: pytest.CaptureFixture[str]) -> None:
    """``prepare-operator-inputs.py name-replacement`` (the operator command, run in-process so the simulated
    layout applies) names the first lost run in DEV run-table order with seed 127."""
    monkeypatch.setenv(nrel.RELEASE_ROOT_ENV, str(_release_tree(tmp_path)))
    campaigns = tmp_path / "campaigns"
    _dev_ledger(campaigns, LOST)
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs_q44", PREPARE)
    assert spec is not None and spec.loader is not None
    prepare = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prepare)
    rc = prepare.main(["name-replacement", "--root", str(campaigns)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0, out
    assert out["status"] == "NAMED"
    assert out["replacement"]["lost_run_id"] == _lost("RHO040", 47) and out["replacement"]["seed"] == 127
    selection = campaigns / V4_REPLACEMENT_CAMPAIGN_ID / nc.REPLACEMENT_SELECTION_NAME
    assert [e["lost_run_id"] for e in json.loads(selection.read_text(encoding="utf-8"))["replacements"]] == [
        _lost("RHO040", 47)]
