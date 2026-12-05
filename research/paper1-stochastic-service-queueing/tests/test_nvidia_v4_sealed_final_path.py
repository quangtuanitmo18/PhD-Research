"""§6A.9 seal of the signed sample-size record (2026-12-04, §6A.9 and 6D.3).

Run level (plan A1 Task 7): a FINAL run of a v4 campaign has no ``runs/<run_id>/`` mirror, and its
KV-sampler file is written under ``sealed-final/<run_id>/`` (``kv-sampler.jsonl``, then
``kv-sampler.attempt<k>.jsonl``). DEV runs and v2/v3 campaigns keep the old layout.

Session level (plan A1 Task 8): the server logs of a v4 FINAL collect go under ``sealed-final/logs/``,
the FINAL collect owns its server, and no collect mixes FINAL with other runs.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from paper1 import nvidia_campaign as camp
from paper1 import nvidia_commands as cmds
from paper1.nvidia_campaign import (
    CampaignState,
    RunStatus,
    export_campaign_archive,
    verify_campaign_copy,
)
from paper1.nvidia_contract import Split, expand_runs, load_campaign
from tests.test_nvidia_campaign import FakeBackend, _make_test_runner

V4_FINAL_ID = "nvidia-campaign-v4-final"


def _two_runs(first_split: Split, second_split: Split) -> list[Any]:
    runs = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[:2]
    return [dataclasses.replace(runs[0], split=first_split), dataclasses.replace(runs[1], split=second_split)]


def _runner(tmp_path: Path, campaign_id: str, runs: list[Any], monkeypatch: Any) -> Any:
    """The tests/test_nvidia_campaign.py runner; a v4 id also needs an hourly rate (note D4)."""
    import tests.test_nvidia_campaign as base

    def _with_rate(**kw: Any) -> Any:
        return camp.CampaignRunner(**{**kw, "authorized_ceiling": {**kw["authorized_ceiling"],
                                                                   "hourly_rate_usd": 1.99}})

    monkeypatch.setattr(base, "CampaignRunner", _with_rate)
    runner = _make_test_runner(campaign_id=campaign_id, root_dir=tmp_path / "campaign", runs=runs,
                               backend=FakeBackend())
    runner.initialize_ledger()
    return runner


def _commit_complete(runner: Any, run: Any) -> None:
    """Commit one COMPLETE run through ``CampaignRunner._commit_run_bundle`` (a v4 collect with the fake
    backend stops at the raw-evidence check, so the bundle step is driven directly)."""
    outcome = {"run_id": run.run_id, "status": "COMPLETE", "reason": "OK", "completed_count": 1,
               "attempted_count": 1, "unsent_count": 0, "unsent_reason": None}
    digest = runner._commit_run_bundle(run, outcome, {"warmup_load": "cell"}, {"drained": True})
    runner.record_terminal_or_started_state(run.run_id, RunStatus.COMPLETE, reason="OK", bundle_sha256=digest)


# ---- Task 7: run level --------------------------------------------------------------------------------


def test_v4_final_run_has_no_runs_mirror_and_dev_keeps_it(tmp_path: Path, monkeypatch: Any) -> None:
    runs = _two_runs(Split.FINAL, Split.TRAIN)
    runner = _runner(tmp_path, V4_FINAL_ID, runs, monkeypatch)
    for run in runs:
        _commit_complete(runner, run)
    root, final_id, train_id = runner.root_dir, runs[0].run_id, runs[1].run_id
    # sample-size record 2026-12-04 §6A.9: no FINAL value outside sealed-final/
    assert not (root / "runs" / final_id).exists()
    assert (root / "sealed-final" / final_id / "observations.json").is_file()
    assert (root / "runs" / train_id / "observations.json").is_file()
    assert (root / "raw" / train_id / "observations.json").is_file()


def test_v2_final_run_keeps_its_mirror(tmp_path: Path, monkeypatch: Any) -> None:
    runs = _two_runs(Split.FINAL, Split.TRAIN)
    runner = _runner(tmp_path, "nvidia-campaign-v2-main", runs, monkeypatch)
    for run in runs:
        _commit_complete(runner, run)
    root = runner.root_dir
    assert (root / "runs" / runs[0].run_id / "observations.json").is_file()
    assert (root / "sealed-final" / runs[0].run_id / "observations.json").is_file()


class _Inner:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def execute_run(self, run: Any, *args: Any, **kwargs: Any) -> dict[str, str]:
        self.calls.append(str(run.run_id))
        return {"run_id": str(run.run_id)}


class _Proc:
    def terminate(self) -> None:
        pass

    def wait(self, timeout: float | None = None) -> int:
        return 0


def _run(run_id: str, split: Split) -> SimpleNamespace:
    return SimpleNamespace(run_id=run_id, stage="E3", split=split)


def test_kv_file_of_a_final_run_is_under_its_sealed_dir(tmp_path: Path) -> None:
    launched_out_paths: list[Path] = []

    def _launcher(argv: list[str]) -> _Proc:
        out = Path(argv[argv.index("--out") + 1])
        out.write_text("")  # the sampler creates its file
        launched_out_paths.append(out)
        return _Proc()

    tmp = tmp_path
    kv = cmds.KvSampledBackend(_Inner(), url="u", out_dir=tmp / "logs" / "kv-sampler",
                               sealed_root=tmp / "sealed-final", launcher=_launcher)
    kv.execute_run(_run("r-final", Split.FINAL))
    kv.execute_run(_run("r-final", Split.FINAL))
    kv.execute_run(_run("r-dev", Split.TRAIN))
    assert launched_out_paths == [tmp / "sealed-final/r-final/kv-sampler.jsonl",
                                  tmp / "sealed-final/r-final/kv-sampler.attempt2.jsonl",
                                  tmp / "logs/kv-sampler/r-dev.jsonl"]
    assert not (tmp / "logs" / "kv-sampler" / "r-final.jsonl").exists()


def test_kv_file_without_sealed_root_keeps_the_logs_layout(tmp_path: Path) -> None:
    seen: list[Path] = []

    def _launcher(argv: list[str]) -> _Proc:
        seen.append(Path(argv[argv.index("--out") + 1]))
        return _Proc()

    kv = cmds.KvSampledBackend(_Inner(), url="u", out_dir=tmp_path / "kv", launcher=_launcher)
    kv.execute_run(_run("r-final", Split.FINAL))
    kv.execute_run(SimpleNamespace(run_id="r-nosplit", stage="E3"))
    assert seen == [tmp_path / "kv" / "r-final.jsonl", tmp_path / "kv" / "r-nosplit.jsonl"]


def test_kv_file_does_not_block_a_rerun_or_move_with_attempt_1(tmp_path: Path, monkeypatch: Any) -> None:
    """Plan Review Focus 2: run-limits L5 moves only failure-artifact.json to attempt-1/."""
    runs = _two_runs(Split.FINAL, Split.TRAIN)
    runner = _runner(tmp_path, V4_FINAL_ID, runs, monkeypatch)
    final = runs[0]
    runner.record_terminal_or_started_state(final.run_id, RunStatus.FAILED, reason="WARMUP_TIMEOUT")
    run_dir = runner.root_dir / "sealed-final" / final.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "failure-artifact.json").write_text("{}\n")
    (run_dir / "kv-sampler.jsonl").write_text('{"schema": "paper1-kv-sample-v1"}\n')
    assert [r.run_id for r in runner._rerun_candidates()] == [final.run_id]
    runner._begin_rerun(final)
    assert (run_dir / "attempt-1" / "failure-artifact.json").is_file()
    assert not (run_dir / "failure-artifact.json").exists()
    assert (run_dir / "kv-sampler.jsonl").read_text() == '{"schema": "paper1-kv-sample-v1"}\n'
    assert not (run_dir / "attempt-1" / "kv-sampler.jsonl").exists()
    # attempt 2's sampler writes its own file next to attempt 1's
    seen: list[Path] = []

    def _launcher(argv: list[str]) -> _Proc:
        seen.append(Path(argv[argv.index("--out") + 1]))
        return _Proc()

    kv = cmds.KvSampledBackend(_Inner(), url="u", out_dir=runner.root_dir / "logs" / "kv-sampler",
                               sealed_root=runner.root_dir / "sealed-final", launcher=_launcher)
    kv.execute_run(final)
    assert seen == [run_dir / "kv-sampler.attempt2.jsonl"]


def test_verify_accepts_a_final_run_dir_holding_its_kv_file(tmp_path: Path, monkeypatch: Any) -> None:
    runs = _two_runs(Split.FINAL, Split.TRAIN)
    runner = _runner(tmp_path, V4_FINAL_ID, runs, monkeypatch)
    # the sampler file exists before the bundle (it is started around the run's measurement)
    run_dir = runner.root_dir / "sealed-final" / runs[0].run_id
    run_dir.mkdir(parents=True)
    (run_dir / "kv-sampler.jsonl").write_text('{"schema": "paper1-kv-sample-v1"}\n')
    for run in runs:
        _commit_complete(runner, run)
    assert runner._finalize_campaign_state() is CampaignState.CAPTURE_COMPLETE
    assert not (runner.root_dir / "runs" / runs[0].run_id).exists()
    archive, sums = export_campaign_archive(runner.root_dir, tmp_path / "export")
    receipt = verify_campaign_copy(archive, sums_path=sums, receipt_out=tmp_path / "receipt.json")
    assert receipt["state"] == CampaignState.COPY_VERIFIED.value
    assert receipt["completed_runs"] == 2

