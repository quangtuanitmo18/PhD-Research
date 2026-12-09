"""The DEV config the replacement rule reads is checked against the release descriptor (reviewer ruling 2026-12-09
Q42/Q43, Q43.3).

``_dev_run_table_order`` orders lost runs by the run table of ``configs/nvidia-campaign-v4-dev.toml``. Before this
ruling it read that file with no digest check. It now compares the file's SHA-256 with
``environment/nvidia/release.json`` ``file_digests`` (beside the config, under the same root) and refuses on a
mismatch (REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH) or when the descriptor does not bind the file
(REPLACEMENT_DEV_CONFIG_UNBOUND). The fixtures build their own release.json: the committed one is stale vs HEAD.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from paper1 import nvidia_replacement as rep
from paper1.nvidia_contract import expand_runs, load_campaign

PROJECT = Path(__file__).resolve().parents[1]
DEV_REL = "configs/nvidia-campaign-v4-dev.toml"
RELEASE_REL = "environment/nvidia/release.json"


def _root(tmp_path: Path, digest: str | None = "self", *, release: object = None) -> Path:
    root = tmp_path / "root"
    (root / "configs").mkdir(parents=True)
    shutil.copy(PROJECT / DEV_REL, root / DEV_REL)
    (root / "environment" / "nvidia").mkdir(parents=True)
    if release is None:
        if digest == "self":
            digest = hashlib.sha256((root / DEV_REL).read_bytes()).hexdigest()
        files = {} if digest is None else {DEV_REL: digest}
        release = {"schema_version": "paper1-nvidia-release-v2", "file_digests": {"README.md": "0" * 64, **files}}
    if release != "absent":
        (root / RELEASE_REL).write_text(json.dumps(release) if not isinstance(release, str) else release,
                                        encoding="utf-8")
    return root


def test_a_bound_dev_config_gives_the_run_table_order(tmp_path: Path) -> None:
    root = _root(tmp_path)
    expected = {str(r.run_id): k for k, r in enumerate(expand_runs(load_campaign(PROJECT / DEV_REL)))}
    assert rep._dev_run_table_order(root) == expected
    assert len(expected) > 0


def test_a_dev_config_whose_digest_differs_from_the_descriptor_is_refused(tmp_path: Path) -> None:
    root = _root(tmp_path, digest="f" * 64)
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH"):
        rep._dev_run_table_order(root)


def test_an_edited_dev_config_is_refused(tmp_path: Path) -> None:
    root = _root(tmp_path)
    with (root / DEV_REL).open("a", encoding="utf-8") as fh:
        fh.write("\n# edited after the release\n")
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH"):
        rep._dev_run_table_order(root)


@pytest.mark.parametrize("release", ["absent", "{not json", ["a list"], {"file_digests": "x"}, {"schema_version": "v"}])
def test_a_descriptor_that_does_not_bind_the_dev_config_is_refused(tmp_path: Path, release: object) -> None:
    root = _root(tmp_path, release=release)
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_UNBOUND"):
        rep._dev_run_table_order(root)


def test_a_descriptor_without_the_dev_config_entry_is_refused(tmp_path: Path) -> None:
    root = _root(tmp_path, digest=None)
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_UNBOUND"):
        rep._dev_run_table_order(root)


def test_the_replacement_plan_refuses_through_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _root(tmp_path, digest="f" * 64)
    monkeypatch.setattr(rep, "_repo_root", lambda: root)
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH"):
        rep.replacement_plan({})
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH"):
        rep.lost_runs_in_dev_table_order({})
