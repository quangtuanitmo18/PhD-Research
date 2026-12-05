"""Sample-size record 2026-12-04 §6D.7 (plan A2 Task 12): collect writes spool units between runs;
--spool-dir is required for main campaign ids. Synthetic campaigns with the fake backend only."""

from __future__ import annotations

import json
import os
import tarfile
from pathlib import Path
from typing import Any

import pytest

from paper1.nvidia_campaign import CampaignState
from paper1.nvidia_commands import campaign_main
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_spool import SpoolWriter
from tests.test_nvidia_campaign import FakeBackend, _make_test_runner

CID = "p1-nv-20261015T120000Z-spool"


def _runs() -> Any:
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    return expand_runs(config)[:4]


def _runner(tmp_path: Path, name: str, backend: FakeBackend | None = None) -> Any:
    runner = _make_test_runner(
        campaign_id=CID, root_dir=tmp_path / name, runs=_runs(), backend=backend or FakeBackend()
    )
    runner.initialize_ledger()
    return runner


def _ledger(runner: Any) -> dict[str, Any]:
    return json.loads((runner.root_dir / "manifest" / "campaign-ledger.json").read_text())


def _spool(runner: Any, tmp_path: Path, name: str = "spool") -> SpoolWriter:
    return SpoolWriter(tmp_path / name / CID, runner.root_dir, CID, sealed=False)


def test_collect_writes_one_unit_per_terminal_run(tmp_path: Path) -> None:
    runner = _runner(tmp_path, "c1")
    runner.spool = _spool(runner, tmp_path)
    assert runner.resume_collection() is CampaignState.CAPTURE_COMPLETE
    spool_dir = tmp_path / "spool" / CID
    units = sorted(spool_dir.glob("*.tar"))
    assert len(units) == 4
    ledger = _ledger(runner)
    invs = [json.loads((u.with_name(u.name[:-4] + ".inventory.json")).read_text()) for u in units]
    assert [i["seq"] for i in invs] == [1, 2, 3, 4]
    assert [i["run_id"] for i in invs] == list(ledger["runs"])
    for inv in invs:
        assert inv["status"] == ledger["runs"][inv["run_id"]]["status"]
    with tarfile.open(units[-1]) as tf:
        assert f"raw/{invs[-1]['run_id']}/bundle.json" in tf.getnames()


def test_a_spool_failure_never_changes_a_run_status(tmp_path: Path) -> None:
    plain = _runner(tmp_path, "plain")
    plain.resume_collection()

    failing = _runner(tmp_path, "failing")
    ro = tmp_path / "ro"
    (ro / CID).mkdir(parents=True)
    failing.spool = SpoolWriter(ro / CID, failing.root_dir, CID, sealed=False)
    (ro / CID).chmod(0o500)
    try:
        state = failing.resume_collection()
    finally:
        (ro / CID).chmod(0o700)
    assert state is CampaignState.CAPTURE_COMPLETE
    assert failing.spool.error_count() >= 1
    a, b = _ledger(plain), _ledger(failing)
    assert {k: v["status"] for k, v in a["runs"].items()} == {k: v["status"] for k, v in b["runs"].items()}
    assert a["state"] == b["state"]


def test_spool_runs_between_runs_not_inside_one(tmp_path: Path) -> None:
    seen: list[tuple[str, bool]] = []

    class Probe(FakeBackend):
        def execute_run(self, run_plan: Any, adapter_kind: str) -> dict[str, object]:
            run_id = str(run_plan.run_id)
            exists = any(p.name.endswith(f"-{run_id}.tar") for p in (tmp_path / "spool" / CID).glob("*.tar"))
            seen.append((run_id, exists))
            return super().execute_run(run_plan, adapter_kind)

    runner = _runner(tmp_path, "c3", Probe())
    runner.spool = _spool(runner, tmp_path)
    runner.resume_collection()
    assert len(seen) == 4
    assert not any(exists for _rid, exists in seen)
    assert len(list((tmp_path / "spool" / CID).glob("*.tar"))) == 4


def _collect_argv(tmp_path: Path, campaign: str, *extra: str) -> list[str]:
    manifest = tmp_path / "auth.json"
    manifest.write_text("{}")
    return ["collect", "--campaign", campaign, "--manifest", str(manifest), "--root", str(tmp_path / "campaigns"), *extra]


def test_collect_refuses_a_spool_dir_inside_the_campaign_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    campaign = "nvidia-campaign-v4-main-synthetic"
    root = tmp_path / "campaigns" / campaign
    root.mkdir(parents=True)
    rc = campaign_main(_collect_argv(tmp_path, campaign, "--spool-dir", str(root / "spool")))
    assert rc == 2
    err = capsys.readouterr().err
    assert "collect refused: SPOOL_DIR_REFUSED" in err
    assert "SPOOL_DIR_INSIDE_CAMPAIGN" in err
    assert not (root / "spool").exists()


def test_collect_requires_a_spool_dir_for_a_main_campaign_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for campaign in ("nvidia-campaign-v4-dev-x", "nvidia-campaign-v4-final-x", "nvidia-campaign-v4-main-x"):
        (tmp_path / "campaigns" / campaign).mkdir(parents=True)
        rc = campaign_main(_collect_argv(tmp_path, campaign))
        assert rc == 2
        assert "collect refused: SPOOL_DIR_REQUIRED" in capsys.readouterr().err


def test_a_pilot_id_is_not_asked_for_a_spool_dir(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "campaigns" / CID).mkdir(parents=True)
    campaign_main(_collect_argv(tmp_path, CID))
    assert "SPOOL_DIR_REQUIRED" not in capsys.readouterr().err
    assert os.path.exists(tmp_path)
