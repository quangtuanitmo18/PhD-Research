"""Item 48 (b) (ii) (reviewer ruling 2026-12-11 item 48): the analysis side binds the DEV config it reads to the DEV
campaign's own copy.

F13 (``pipeline_v4.fewer_selection_runs_v4``) orders the lost runs by DEV's run table, read from the checkout's
``configs/nvidia-campaign-v4-dev.toml`` through ``nvidia_replacement.replacement_plan``. Before this change that file
was checked only against the checkout's own ``environment/nvidia/release.json`` (Q43.3), never against the config
the DEV campaign ran with: ``manifest/nvidia-campaign-v4-dev.toml``, the copy init-campaign writes and the campaign's
``campaign_config_path`` names (the main manifest's ``config_sha256`` is its SHA-256). Now the two SHA-256 must be
equal before the run table is used (refused on mismatch or when the copy is missing).
Synthetic ledgers only; no FINAL data.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from analysis.main import pipeline_v4 as pv4
from tests.analysis.v4_fewer_runs_tree_fixture import ledger_only_world, lost_id, repl_id

CT = ("PARTIAL", "CLIENT_TIMEOUT_CONFIRMED_STOP")
REPO = Path(__file__).resolve().parents[2]
DEV_CONFIG = REPO / "configs" / "nvidia-campaign-v4-dev.toml"


def _world(tmp_path: Path) -> tuple[Path, Path]:
    lost = lost_id("RHO075", 61)
    return ledger_only_world(tmp_path, lost={lost: CT}, selection=[(lost, 127)],
                             replacement_status={repl_id("RHO075", 127): CT})


def test_the_fixture_writes_the_copy_init_campaign_writes(tmp_path: Path) -> None:
    dev, _rep = _world(tmp_path)
    copy = dev / pv4.DEV_CONFIG_COPY_FILE
    assert pv4.DEV_CONFIG_COPY_FILE == "manifest/nvidia-campaign-v4-dev.toml"
    assert copy.read_bytes() == DEV_CONFIG.read_bytes()


def test_an_equal_copy_is_accepted(tmp_path: Path) -> None:
    dev, rep = _world(tmp_path)
    assert pv4.dev_config_campaign_copy_check(dev) == hashlib.sha256(DEV_CONFIG.read_bytes()).hexdigest()
    assert pv4.fewer_selection_runs_v4(dev, rep)["lost_runs"][0]["lost_run_id"] == lost_id("RHO075", 61)


def test_a_different_copy_is_refused_before_the_run_table_is_read(tmp_path: Path, monkeypatch) -> None:
    dev, rep = _world(tmp_path)
    copy = dev / pv4.DEV_CONFIG_COPY_FILE
    copy.write_bytes(copy.read_bytes() + b"\n# another config\n")
    import paper1.nvidia_replacement as rep_mod

    def _never(*_a, **_k):
        raise AssertionError("the run table was read before the campaign copy was compared")

    monkeypatch.setattr(rep_mod, "_dev_run_table_order", _never)
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS") as info:
        pv4.fewer_selection_runs_v4(dev, rep)
    assert hashlib.sha256(copy.read_bytes()).hexdigest() in str(info.value)
    assert hashlib.sha256(DEV_CONFIG.read_bytes()).hexdigest() in str(info.value)


def test_a_missing_copy_is_refused(tmp_path: Path) -> None:
    dev, rep = _world(tmp_path)
    (dev / pv4.DEV_CONFIG_COPY_FILE).unlink()
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS"):
        pv4.fewer_selection_runs_v4(dev, rep)


def test_a_symlinked_copy_is_refused(tmp_path: Path) -> None:
    dev, _rep = _world(tmp_path)
    copy = dev / pv4.DEV_CONFIG_COPY_FILE
    copy.unlink()
    copy.symlink_to(DEV_CONFIG)
    with pytest.raises(ValueError, match="REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS"):
        pv4.dev_config_campaign_copy_check(dev)


def test_nothing_lost_reads_no_config(tmp_path: Path) -> None:
    """No lost run: F13 returns before the run table, so the check is not reached (no new refusal there)."""
    dev, rep = ledger_only_world(tmp_path, lost={}, selection=[])
    (dev / pv4.DEV_CONFIG_COPY_FILE).unlink()
    assert pv4.fewer_selection_runs_v4(dev, rep) is None
