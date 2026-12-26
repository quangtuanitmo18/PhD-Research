"""Release-root resolution in the installed (site-packages) layout of the image.

T9 on image 2i (2026-11-27, docs/evidence/t9-2i-2026-11-27/): the v4 capacity qualification verified
the campaign's copy ``manifest/release.json`` through a repository fallback derived from the module's
own location (``Path(__file__).parents[2]``). On the Mac that is the project; in the image the
package lives in ``site-packages``, so the copy never verified and every replicate stopped with
"digests do not verify". Reviewer ruling of 2026-11-27, X1/X2/X4(a): estimate takes ``--release``
exactly as collect does (one resolver for both stages, required for a v4 campaign), and a root that
cannot be located is refused as RELEASE_ROOT_NOT_FOUND naming the paths tried.

Each test fakes the installed layout by pointing the module's ``__file__`` into a fake
``site-packages`` tree, which is what the image has.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import paper1.nvidia_commands as nc
import paper1.nvidia_release as nrel

PROJECT = Path(__file__).resolve().parents[1]
RELEASE = PROJECT / "environment" / "nvidia" / "release.json"
V4 = "nvidia-campaign-v4-pilot"


@pytest.fixture
def installed_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The package as the image installs it: ``<venv>/lib/python3.12/site-packages/paper1``."""
    site = tmp_path / "venv" / "lib" / "python3.12" / "site-packages" / "paper1"
    site.mkdir(parents=True)
    monkeypatch.setattr(nc, "__file__", str(site / "nvidia_commands.py"))
    monkeypatch.setattr(nrel, "__file__", str(site / "nvidia_release.py"))
    monkeypatch.delenv(nrel.RELEASE_ROOT_ENV, raising=False)
    return site


def _campaign_with_copy(tmp_path: Path) -> Path:
    campaign = tmp_path / "campaigns" / V4
    (campaign / "manifest").mkdir(parents=True)
    shutil.copy(RELEASE, campaign / "manifest" / "release.json")
    return campaign


def test_explicit_release_at_its_tree_verifies_in_the_installed_layout(installed_layout: Path, tmp_path: Path) -> None:
    campaign = _campaign_with_copy(tmp_path)
    resolved = nc.resolve_stage_release("estimate", campaign, V4, {}, RELEASE)
    assert resolved.path == RELEASE
    assert resolved.release["schema_version"] == "paper1-nvidia-release-v1"  # the v1 shape the runtime takes


def test_campaign_copy_alone_is_refused_for_a_v4_campaign(installed_layout: Path, tmp_path: Path) -> None:
    campaign = _campaign_with_copy(tmp_path)
    for stage in ("estimate", "collect"):
        with pytest.raises(nc.StageReleaseRefused) as exc:
            nc.resolve_stage_release(stage, campaign, V4, {}, None)
        assert exc.value.code == "RELEASE_ARGUMENT_REQUIRED", stage


def test_a_release_outside_its_tree_is_root_not_found_naming_the_paths_tried(installed_layout: Path, tmp_path: Path) -> None:
    campaign = _campaign_with_copy(tmp_path)
    copy = campaign / "manifest" / "release.json"
    with pytest.raises(nc.StageReleaseRefused) as exc:
        nc.resolve_stage_release("estimate", campaign, V4, {}, copy)
    assert exc.value.code == "RELEASE_ROOT_NOT_FOUND"
    assert str(copy.parent) in exc.value.detail  # the release's own directory
    assert str(installed_layout.parents[1]) in exc.value.detail  # the installed module's parents[2]
    assert "do not verify" not in exc.value.detail


def test_a_tampered_release_in_its_tree_is_digests_do_not_verify(installed_layout: Path, tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    shutil.copytree(PROJECT / "environment", tree / "environment", symlinks=True)
    shutil.copy(PROJECT / "pyproject.toml", tree / "pyproject.toml")
    payload = json.loads(RELEASE.read_text(encoding="utf-8"))
    first = min(payload["file_digests"])
    payload["file_digests"][first] = "0" * 64
    release = tree / "environment" / "nvidia" / "release.json"
    release.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(nc.StageReleaseRefused) as exc:
        nc.resolve_stage_release("estimate", _campaign_with_copy(tmp_path), V4, {}, release)
    assert exc.value.code == "RELEASE_DIGESTS_DO_NOT_VERIFY"


def test_a_missing_release_file_is_refused(installed_layout: Path, tmp_path: Path) -> None:
    with pytest.raises(nc.StageReleaseRefused) as exc:
        nc.resolve_stage_release("collect", _campaign_with_copy(tmp_path), V4, {}, tmp_path / "nope.json")
    assert exc.value.code == "RELEASE_NOT_FOUND"


def test_release_root_without_the_variable_is_root_not_found(installed_layout: Path) -> None:
    with pytest.raises(nrel.ReleaseRootNotFoundError) as exc:
        nrel.release_root()
    assert "RELEASE_ROOT_NOT_FOUND" in str(exc.value)
    assert nrel.RELEASE_ROOT_ENV in str(exc.value)
    assert str(installed_layout.parents[1]) in str(exc.value)


def test_release_root_with_the_variable_is_that_root(installed_layout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(nrel.RELEASE_ROOT_ENV, str(PROJECT))
    assert nrel.release_root() == PROJECT


def test_estimate_cli_refuses_a_v4_campaign_without_release_before_any_server_work(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.test_nvidia_capacity_closed_loop import _deadline_runs, _PoolRunner, _seat

    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    started: list[str] = []
    hooks = {"capacity_runners": {"main7b": _PoolRunner()}, "deadline_calibrations": _deadline_runs(),
             "skeletons": [], "campaign_config_path": str(toml),
             "capacity_qualification_runner": lambda request: started.append(str(request))}
    qual = campaign_dir / "qualification"
    before = {f.relative_to(qual).as_posix(): f.read_bytes() for f in qual.rglob("*") if f.is_file()}
    rc = nc.campaign_main(
        ["estimate", "--campaign", campaign_dir.name, "--root", str(seeded.root), "--authorization", str(auth)],
        runtime_hooks=hooks,
    )
    assert rc == 2
    assert "estimate refused: RELEASE_ARGUMENT_REQUIRED" in capsys.readouterr().err
    assert started == []  # no replicate, no server
    assert {f.relative_to(qual).as_posix(): f.read_bytes() for f in qual.rglob("*") if f.is_file()} == before


def test_estimate_parser_takes_release_as_collect_does() -> None:
    est = nc._build_parser().parse_args(["estimate", "--campaign", V4, "--release", str(RELEASE)])
    col = nc._build_parser().parse_args(["collect", "--campaign", V4, "--manifest", "m.json", "--release", str(RELEASE)])
    assert est.release == col.release == RELEASE
