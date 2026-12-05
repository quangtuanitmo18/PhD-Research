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


# ---- Task 8: session level ----------------------------------------------------------------------------

V4_MAIN_ID = "nvidia-campaign-v4-main"


class _PipeProc:
    """A vLLM process stand-in for the production spawn branch (tests/test_nvidia_preflight_pass2d.py)."""

    _next_pid = 53000

    def __init__(self, cmd: Any, **kwargs: Any) -> None:
        import io

        _PipeProc._next_pid += 1
        self.pid = _PipeProc._next_pid
        self.stdout = io.BytesIO(b"INFO Application startup complete.\n")
        self._rc: int | None = None

    def poll(self) -> int | None:
        return self._rc

    def terminate(self) -> None:
        self._rc = 0

    def kill(self) -> None:
        self._rc = -9

    def wait(self, timeout: float | None = None) -> int:
        self._rc = 0
        return 0


def _start_owned_server(camp_dir: Path, rt_cfg: dict[str, Any], monkeypatch: Any) -> Any:
    """Start one Condition C server through the collect path (``_ensure_cli_lifecycle_manager``) with
    the production spawn branch and a fake process (tests/test_nvidia_preflight_pass2d.py fakes)."""
    import time

    from paper1 import nvidia_runtime as rt_mod

    monkeypatch.setattr("subprocess.Popen", _PipeProc)
    monkeypatch.setattr(rt_mod, "is_process_alive", lambda _pid: True)
    monkeypatch.setattr(rt_mod, "get_process_start_identity", lambda _pid: None)
    monkeypatch.setattr(rt_mod.SingleGpuServerLifecycleManager, "_verify_spawned_process_cmdline",
                        lambda *_a: None)
    monkeypatch.setattr(rt_mod.SingleGpuServerLifecycleManager, "wait_healthy", lambda self, timeout_s: True)
    owned: list[Any] = []
    mgr = cmds._ensure_cli_lifecycle_manager(rt_cfg, camp_dir, owned_out=owned)
    assert owned == [mgr]
    mgr.start_server("main7b", "C")
    for _ in range(100):
        if list(camp_dir.rglob("main7b-C-*.log")):
            break
        time.sleep(0.02)
    return mgr


def test_v4_final_session_paths_are_under_the_seal(tmp_path: Path) -> None:
    camp_dir = tmp_path / V4_FINAL_ID
    assert cmds.v4_final_session_paths(camp_dir) == {
        "admission_log_dir": str(camp_dir / "sealed-final" / "logs" / "admission"),
        "vllm_log_dir": str(camp_dir / "sealed-final" / "logs" / "vllm"),
    }
    from paper1.nvidia_campaign import SEALED_FINAL_LOG_SUBDIRS

    assert SEALED_FINAL_LOG_SUBDIRS == ("sealed-final/logs/admission", "sealed-final/logs/vllm")
    assert sorted(Path(p).relative_to(camp_dir).as_posix()
                  for p in cmds.v4_final_session_paths(camp_dir).values()) == list(SEALED_FINAL_LOG_SUBDIRS)


def test_v4_final_collect_writes_server_logs_under_the_seal(tmp_path: Path, monkeypatch: Any) -> None:
    camp_dir = tmp_path / V4_FINAL_ID
    camp_dir.mkdir()
    # init writes admission_log_dir = logs/admission; the FINAL collect overrides it in memory
    rt_cfg: dict[str, Any] = {"single_gpu_lifecycle": True, "admission_log_dir": str(camp_dir / "logs" / "admission")}
    rt_cfg.update(cmds.v4_final_session_paths(camp_dir))
    mgr = _start_owned_server(camp_dir, rt_cfg, monkeypatch)
    sealed = camp_dir / "sealed-final" / "logs"
    assert Path(mgr.active_admission_log_path).parent == sealed / "admission"
    assert list((sealed / "vllm").glob("main7b-C-*.log"))
    assert (sealed / "vllm" / "startup-events.jsonl").is_file()
    assert not (camp_dir / "logs" / "vllm").exists()
    assert not (camp_dir / "logs" / "admission").exists()


def test_dev_collect_keeps_logs_under_logs(tmp_path: Path, monkeypatch: Any) -> None:
    camp_dir = tmp_path / "nvidia-campaign-v4-dev"
    camp_dir.mkdir()
    mgr = _start_owned_server(camp_dir, {"single_gpu_lifecycle": True}, monkeypatch)
    assert Path(mgr.active_admission_log_path).parent == camp_dir / "logs" / "admission"
    assert list((camp_dir / "logs" / "vllm").glob("main7b-C-*.log"))
    assert (camp_dir / "logs" / "vllm" / "startup-events.jsonl").is_file()
    assert not (camp_dir / "sealed-final").exists()


def test_freeze_is_refused_once_a_final_session_log_exists(tmp_path: Path) -> None:
    """Plan Review Focus 3: a FINAL collect that started a server has files under the seal before
    any bundle exists; the scenario freeze is refused on that alone."""
    camp = tmp_path / V4_FINAL_ID
    (camp / "sealed-final/logs/admission").mkdir(parents=True)
    (camp / "sealed-final/logs/vllm").mkdir(parents=True)
    assert cmds.v4_freeze_refusal(camp, V4_FINAL_ID) is None
    (camp / "sealed-final/logs/admission/c-main7b-1.jsonl").write_text("")
    assert "sealed-final/logs/admission/c-main7b-1.jsonl" in cmds.v4_freeze_refusal(camp, V4_FINAL_ID)


def test_v4_main_collect_and_an_external_server_final_collect_are_refused() -> None:
    assert cmds.v4_collect_session_refusal(V4_MAIN_ID, "FULL_STUDY", True, False) == (
        "collect refused: campaign v4 FULL_STUDY is never collected; DEV and FINAL run in separate "
        "campaigns so that no server session mixes them (sample-size record 6A.9)"
    )
    assert cmds.v4_collect_session_refusal(V4_MAIN_ID, None, False, True) is not None
    external = "collect refused: a v4 FINAL collect starts its own server (sample-size record 6A.9, 6D.3)"
    assert cmds.v4_collect_session_refusal(V4_FINAL_ID, "FINAL", False, False) == external
    # the FINAL collect that owns its lifecycle manager, or a test backend, is not refused
    assert cmds.v4_collect_session_refusal(V4_FINAL_ID, "FINAL", True, False) is None
    assert cmds.v4_collect_session_refusal(V4_FINAL_ID, "FINAL", False, True) is None
    # DEV may use an external server; earlier campaigns are not gated
    assert cmds.v4_collect_session_refusal("nvidia-campaign-v4-dev", "DEVELOPMENT", False, False) is None
    assert cmds.v4_collect_session_refusal("nvidia-campaign-v3-final", "FINAL", False, False) is None
    assert cmds.v4_collect_session_refusal("nvidia-campaign-v2-main", "FULL_STUDY", False, False) is None
