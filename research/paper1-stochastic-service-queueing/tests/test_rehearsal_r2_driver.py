"""Rehearsal driver changes for batch plan (iii) R2 (2026-12-09), Category A test harness.

1. q41-report point 4 (the driver gap): ``mac-fit-dev`` passes the top-up campaign beside the DEV copy, as it
   already passes the replacement, so that the Mac 7B ``fit-dev`` pools the COMPLETE top-up TRAIN runs (reviewer
   ruling 2026-12-09 Q41).
2. ``--all-planned-runs``: every planned run of DEV, DEV-3B and FINAL is collected at the tiny size, so that the
   Mac side reaches ``fit-dev`` (nine OPEN-DEV SELECTION runs, ``dev_row_sets``), G2 (every RHO040/075/092 seed)
   and S6 ``closing-check`` (every planned FINAL run terminal, ``_closing_check_preconditions``). Without it the
   2026-12-07 order and run picks are unchanged (``test_rehearsal_contingent_stages.test_default_path_is_unchanged``).

New file: ``tests/test_rehearsal_contingent_stages.py`` is left as it is.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_contract as nc
from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_rehearsal_contingent_stages import DEFAULT_ORDER, _Recorder

REPO = Path(__file__).resolve().parents[1]
DEV, DEV_3B, FINAL = drv.DEV, drv.DEV_3B, drv.FINAL
REPL = nc.V4_REPLACEMENT_CAMPAIGN_ID
TOPUP = nc.V4_TOPUP_CAMPAIGN_ID


def _planned(cid: str) -> list[str]:
    return [str(r.run_id) for r in nc.expand_runs(nc.load_campaign(REPO / "configs" / f"{cid}.toml"))]


# ---- 1. mac-fit-dev passes the top-up ------------------------------------------------------------------------------


def test_fit_dev_argv_names_the_top_up_and_parses(tmp_path: Path) -> None:
    from analysis.main import pipeline_v4

    dev_dir, top_dir = tmp_path / DEV, tmp_path / TOPUP
    argv = drv.fit_dev_argv("python", dev_dir, tmp_path / "assets", tmp_path / "out", topup_campaign_dir=top_dir)
    args = pipeline_v4._parser().parse_args(argv[3:])
    assert args.cmd == "fit-dev" and args.model_id == "main7b" and args.rehearsal
    assert args.topup_campaign_dir == top_dir
    assert args.topup_config == top_dir / "manifest" / f"{TOPUP}.toml"
    assert pipeline_v4._topup_args(args) == {"topup_campaign_dir": top_dir,
                                             "topup_campaign_config": top_dir / "manifest" / f"{TOPUP}.toml"}
    assert args.replacement_campaign_dir is None


def test_fit_dev_argv_without_a_top_up_is_unchanged(tmp_path: Path) -> None:
    dev_dir = tmp_path / DEV
    plain = drv.fit_dev_argv("python", dev_dir, tmp_path, tmp_path / "o")
    assert drv.fit_dev_argv("python", dev_dir, tmp_path, tmp_path / "o", topup_campaign_dir=None) == plain
    assert not any(a.startswith("--topup") for a in plain)


def test_fit_dev_argv_with_both_contingent_campaigns(tmp_path: Path) -> None:
    from analysis.main import pipeline_v4

    dev_dir, repl_dir, top_dir = tmp_path / DEV, tmp_path / REPL, tmp_path / TOPUP
    argv = drv.fit_dev_argv("python", dev_dir, tmp_path, tmp_path / "o", replacement_campaign_dir=repl_dir,
                            topup_campaign_dir=top_dir)
    args = pipeline_v4._parser().parse_args(argv[3:])
    assert args.replacement_campaign_dir == repl_dir and args.topup_campaign_dir == top_dir


def test_fit_dev_finds_the_top_up_beside_dev(tmp_path: Path) -> None:
    dev_dir = tmp_path / DEV
    dev_dir.mkdir()
    assert drv.topup_dir_beside(dev_dir) is None
    (tmp_path / TOPUP / "manifest").mkdir(parents=True)  # a top-up directory without a selection is not one
    assert drv.topup_dir_beside(dev_dir) is None
    (tmp_path / TOPUP / cmds.TOPUP_SELECTION_NAME).write_text("{}", encoding="utf-8")
    assert drv.topup_dir_beside(dev_dir) == tmp_path / TOPUP


def test_mac_fit_dev_passes_the_replacement_and_the_top_up(tmp_path: Path, monkeypatch: Any) -> None:
    import subprocess

    dev_dir = tmp_path / DEV
    dev_dir.mkdir()
    (tmp_path / REPL / "manifest").mkdir(parents=True)
    (tmp_path / REPL / cmds.REPLACEMENT_SELECTION_NAME).write_text("{}", encoding="utf-8")
    (tmp_path / TOPUP / "manifest").mkdir(parents=True)
    (tmp_path / TOPUP / cmds.TOPUP_SELECTION_NAME).write_text("{}", encoding="utf-8")
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: Any) -> Any:
        seen.append([str(a) for a in cmd])
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert drv.mac_fit_dev_main([str(dev_dir), str(tmp_path / "assets"), str(tmp_path / "out")]) == 0
    (cmd,) = seen
    assert cmd[cmd.index("--replacement-campaign-dir") + 1] == str(tmp_path / REPL)
    assert cmd[cmd.index("--topup-campaign-dir") + 1] == str(tmp_path / TOPUP)
    assert cmd[cmd.index("--topup-config") + 1] == str(tmp_path / TOPUP / "manifest" / f"{TOPUP}.toml")


# ---- 2. --all-planned-runs ------------------------------------------------------------------------------------------


def test_size_option_parse_leaves_the_other_options() -> None:
    sizes, rest = drv.split_size_options(["--all-planned-runs", "--topup", "OPEN-DEV/RHO092"])
    assert sizes == {"all_planned_runs": True}
    assert rest == ["--topup", "OPEN-DEV/RHO092"]
    assert drv.split_size_options(["--lose-open-dev-selection-run"]) == (
        {"all_planned_runs": False}, ["--lose-open-dev-selection-run"])


def _all_runs(tmp_path: Path, **options: Any) -> _Recorder:
    r = _Recorder(tmp_path, **options)
    r.set_sizes(all_planned_runs=True)
    return r


def test_all_planned_runs_collects_every_planned_run_of_the_three_campaigns(tmp_path: Path) -> None:
    r = _all_runs(tmp_path)
    r.all()
    assert r.steps() == DEFAULT_ORDER  # same order, only the run lists differ
    for step, cid in ((f"{DEV}.collect", DEV), (f"{DEV_3B}.collect", DEV_3B)):
        _s, argv, _e = r.call(step)
        assert argv[argv.index(cid) + 1].split(",") == _planned(cid)
    for model_id in ("main7b", "external3b"):
        _s, argv, _e = r.call(f"{FINAL}.collect-sealed-{model_id}")
        assert argv[argv.index(FINAL) + 1].split(",") == _planned(FINAL)
        assert argv[-1] == model_id
    # the tiny size is unchanged
    _s, argv, _e = r.call(f"{DEV}.collect")
    i = argv.index(DEV) + 2
    assert argv[i:i + 2] == [str(drv.TINY_BUDGET), str(drv.TINY_TARGET)]


def test_all_planned_runs_keeps_the_contingent_run_lists(tmp_path: Path) -> None:
    r = _all_runs(tmp_path, topup_cells=(("OPEN-DEV", "RHO092"),))
    r.all()
    _s, argv, _e = r.call(f"{TOPUP}.collect-main7b")
    cfg = nc.load_campaign(REPO / "configs" / f"{TOPUP}.toml")
    _refusal, selected = cmds.v4_topup_selection(r.root / TOPUP, list(nc.expand_runs(cfg)), None)
    assert argv[argv.index(TOPUP) + 1].split(",") == [str(x.run_id) for x in selected if x.model_id == "main7b"]


def test_all_planned_runs_with_the_loss_switch_collects_the_lost_run_once(tmp_path: Path) -> None:
    from tests.test_rehearsal_contingent_stages import _dev_ledger, _entry

    r = _all_runs(tmp_path, lose_open_dev_selection_run=True)
    lost = drv.first_replaceable_dev_run()
    _dev_ledger(r.root, {rid: (_entry("PARTIAL", cmds.REPLACEMENT_LOSS_REASON) if rid == lost else _entry("COMPLETE"))
                         for rid in _planned(DEV)})
    r.all()
    _s, argv, env = r.call(f"{DEV}.collect")
    runs = argv[argv.index(DEV) + 1].split(",")
    assert runs == _planned(DEV) and runs.count(lost) == 1
    assert env["FAKE_VLLM_STALL_MID_STREAM_MATCH"] == f"{lost}-req-"


def test_collect_timeout_grows_with_the_run_count(tmp_path: Path) -> None:
    timeouts: list[float] = []
    r = _Recorder(tmp_path)

    def run(step: str, campaign: str | None, argv: list[str], *, timeout: float = 7200, **_kw: Any) -> bool:
        timeouts.append(timeout)
        return True

    r.run = run  # type: ignore[method-assign]
    r.collect(DEV, ["a", "b"])
    r.collect(DEV, _planned(DEV))
    assert timeouts[0] == 7200  # the 2026-12-07 value for the tiny picks
    assert timeouts[1] == len(_planned(DEV)) * drv.COLLECT_TIMEOUT_PER_RUN_S > 7200


def test_without_the_option_the_tiny_picks_are_used(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    r.all()
    _s, argv, _e = r.call(f"{DEV}.collect")
    assert argv[argv.index(DEV) + 1].split(",") == [f"{DEV}-tiny-OPEN-DEV-None", f"{DEV}-tiny-CL-MIX1-K04"]
