"""Sample-size record 2026-12-04 §6D.7 (plan A2 Task 12): collect writes spool units between runs;
--spool-dir is required for main campaign ids. Synthetic campaigns with the fake backend only."""

from __future__ import annotations

import json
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
    # A directory where every first unit's .tar.part goes: the write fails for root too (reviewer
    # ruling 2026-12-07, t12 option (a): no root skip). The writer retries seq 1 on each call.
    for run in _runs():
        (ro / CID / f"0001-{run.run_id}.tar.part").mkdir()
    state = failing.resume_collection()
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
            before = len(list((tmp_path / "spool" / CID).glob("*.tar")))
            result = super().execute_run(run_plan, adapter_kind)
            # No unit of any run appears while a run executes: spooling happens between runs only.
            seen.append((run_id, len(list((tmp_path / "spool" / CID).glob("*.tar"))) != before))
            return result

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


@pytest.mark.parametrize("index_body", ["{not json", '{"schema_version": "paper1-spool-index-v1", "campaign_id": "other"}'])
def test_collect_refuses_a_bad_spool_index_before_servers_start(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], index_body: str
) -> None:
    """A2 final review m1: an existing spool index that does not load is refused at collect start, before any
    server starts (otherwise every later unit is lost to one persistent failure)."""
    campaign = "nvidia-campaign-v4-main-synthetic"
    (tmp_path / "campaigns" / campaign).mkdir(parents=True)
    spool = tmp_path / "spool" / campaign
    spool.mkdir(parents=True)
    (spool / "spool-index.json").write_text(index_body)
    rc = campaign_main(_collect_argv(tmp_path, campaign, "--spool-dir", str(spool)))
    assert rc == 2
    err = capsys.readouterr().err
    assert "collect refused: SPOOL_DIR_REFUSED" in err
    assert "SPOOL_INDEX_INVALID" in err


def test_a_good_spool_index_passes_the_start_check(tmp_path: Path) -> None:
    from paper1.nvidia_spool import check_spool_index

    runner = _runner(tmp_path, "ok")
    runner.spool = _spool(runner, tmp_path)
    runner.resume_collection()
    check_spool_index(tmp_path / "spool" / CID, runner.root_dir, CID)  # no exception
    check_spool_index(tmp_path / "empty-spool", runner.root_dir, CID)  # no index yet: fine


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
    assert not (tmp_path / "spool").exists()


def test_a_signal_inside_the_final_spool_copy_still_releases_the_lock(tmp_path: Path) -> None:
    from paper1.nvidia_runtime import SignalTerminated

    calls: list[int] = []

    class SignalSpool:
        def spool_pending(self, *, closing: bool = False) -> list[str]:
            calls.append(1)
            if len(calls) > 4:  # the four calls between runs pass; the one in the finally is signalled
                raise SignalTerminated(15)
            return []

    runner = _runner(tmp_path, "sig")
    released: list[bool] = []
    real_release = runner.release_lock
    runner.release_lock = lambda: (released.append(True), real_release())[1]  # type: ignore[method-assign]
    runner.spool = SignalSpool()
    with pytest.raises(SignalTerminated):
        runner.resume_collection()
    assert len(calls) == 5
    assert released == [True]


def test_the_final_spool_copy_is_skipped_and_recorded_after_a_terminating_signal(tmp_path: Path) -> None:
    import paper1.nvidia_runtime as rt

    runner = _runner(tmp_path, "skip")
    runner.spool = _spool(runner, tmp_path)
    rt._RECEIVED_TERMINATING_SIGNALS.append(15)
    try:
        state = runner.resume_collection()
    finally:
        rt._RECEIVED_TERMINATING_SIGNALS.clear()
    assert state is CampaignState.PARTIAL
    assert list((tmp_path / "spool" / CID).glob("*.tar")) == []
    assert runner.spool.error_count() == 1
    rec = json.loads((runner.root_dir / "logs" / "spool-errors.jsonl").read_text().splitlines()[0])
    assert rec["error_type"] == "SpoolSkipped"
    assert rec["message"] == "TERMINATING_SIGNAL_RECEIVED"


# ---- Task 14: operator stop after the current run (sample-size record 6C; reviewer ruling) ----

STOP_TOKEN = "P1-STOP-AFTER-RUN-V1"


def _stop_backend(tmp_path: Path, after_run_index: int, content: str | None = None) -> FakeBackend:
    stop_path = tmp_path / "spool" / CID / "STOP_AFTER_RUN"

    class StopAfter(FakeBackend):
        def execute_run(self, run_plan: Any, adapter_kind: str) -> dict[str, object]:
            result = super().execute_run(run_plan, adapter_kind)
            if len(self.started_run_ids) == after_run_index:
                stop_path.parent.mkdir(parents=True, exist_ok=True)
                stop_path.write_text(content if content is not None else f"{STOP_TOKEN}\nrental ends at the hour\n")
            return result

    return StopAfter()


def test_a_stop_file_ends_collect_after_the_current_run(tmp_path: Path) -> None:
    runner = _runner(tmp_path, "s1", _stop_backend(tmp_path, 2))
    runner.spool = _spool(runner, tmp_path)
    assert runner.resume_collection() is CampaignState.PARTIAL
    ledger = _ledger(runner)
    assert ledger["state"] == "PARTIAL"
    assert ledger["stop_reason"] == "OPERATOR_STOP_AFTER_RUN"
    assert ledger["planned_stop"]["code"] == "OPERATOR_STOP_AFTER_RUN"
    assert ledger["planned_stop"]["operator_reason"] == "rental ends at the hour"
    statuses = [v["status"] for v in ledger["runs"].values()]
    assert statuses == ["COMPLETE", "COMPLETE", "PLANNED_NOT_STARTED", "PLANNED_NOT_STARTED"]
    spool_dir = tmp_path / "spool" / CID
    assert len(list(spool_dir.glob("*.tar"))) == 2
    # consumed: renamed, so a resume does not stop at once
    assert not (spool_dir / "STOP_AFTER_RUN").exists()
    assert len(list(spool_dir.glob("STOP_AFTER_RUN.consumed-*"))) == 1
    runner.backend = FakeBackend()
    assert runner.resume_collection() is CampaignState.CAPTURE_COMPLETE
    assert [v["status"] for v in _ledger(runner)["runs"].values()] == ["COMPLETE"] * 4


@pytest.mark.parametrize("content", ["", f"{STOP_TOKEN}\n", "wrong-token\nreason\n", "reason only\n"])
def test_a_bare_or_wrong_stop_file_is_invalid_and_collect_keeps_running(tmp_path: Path, content: str) -> None:
    from paper1.nvidia_spool import spool_status

    runner = _runner(tmp_path, "s2", _stop_backend(tmp_path, 1, content))
    runner.spool = _spool(runner, tmp_path)
    assert runner.resume_collection() is CampaignState.CAPTURE_COMPLETE
    spool_dir = tmp_path / "spool" / CID
    assert (spool_dir / "STOP_AFTER_RUN").exists()
    assert spool_status(spool_dir, now=0.0)["stop_after_run"] == "invalid"
    assert "stop_reason" not in _ledger(runner)


def test_a_symlinked_stop_file_is_refused(tmp_path: Path) -> None:
    from paper1.nvidia_spool import read_stop_request

    d = tmp_path / "spool" / CID
    d.mkdir(parents=True)
    target = tmp_path / "real"
    target.write_text(f"{STOP_TOKEN}\nwhy\n")
    (d / "STOP_AFTER_RUN").symlink_to(target)
    assert read_stop_request(d)["state"] == "invalid"
    assert read_stop_request(tmp_path)["state"] == "absent"


def test_collect_help_says_the_stop_file_needs_spool_dir(capsys: pytest.CaptureFixture[str]) -> None:
    from paper1.nvidia_commands import _build_parser

    with pytest.raises(SystemExit):
        _build_parser().parse_args(["collect", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "STOP_AFTER_RUN" in help_text
    assert "not available without --spool-dir" in help_text
