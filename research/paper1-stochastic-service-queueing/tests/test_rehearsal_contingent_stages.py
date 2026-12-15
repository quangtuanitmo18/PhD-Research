"""The three-campaign rehearsal driver's contingent stages (post-signature batch plan I3, I4/I4b, F11; Round-5/6
answers; OG brief item 1).

Signed record 1 of 2026-12-07 §6.1 (a)/(b): a lost OPEN-DEV SELECTION run is replaced by the replacement campaign
(own preflight, plain A/B/C qualify, ``qualify --model main7b``, collect; reviewer ruling 2026-12-09 Q38: always
full self-qualification); a failed coverage gate is topped up by the top-up campaign (seed 113, same
self-qualification, per-model blocks). The driver runs either stage only when asked: a fake-hardware switch forces
one client-timeout loss in an OPEN-DEV SELECTION run of DEV, and ``--topup`` names the cells the (Mac-side) gate
failed. Without either, the step order is the one of the 2026-12-07 rehearsal (pinned below).

Every step here is recorded, not run: the fake ``run`` keeps the step name, argv and extra environment and
answers 0, so these tests need neither the T3 harness venv nor the workload assets.
"""

from __future__ import annotations

import json
import tomllib
import types
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_contract as nc
from tests.t3_fake_vllm import rehearsal_three_campaigns as drv

REPO = Path(__file__).resolve().parents[1]
DEV, DEV_3B, FINAL = drv.DEV, drv.DEV_3B, drv.FINAL
REPL = nc.V4_REPLACEMENT_CAMPAIGN_ID
TOPUP = nc.V4_TOPUP_CAMPAIGN_ID


class _Recorder(drv.Rehearsal):
    """The driver with every subprocess step recorded and answered 0 (no harness venv, no assets)."""

    def __init__(self, tmp: Path, **options: Any) -> None:  # no super().__init__: nothing is prepared
        from tests.t3_fake_vllm import chain

        self.chain = types.SimpleNamespace(**{k: getattr(chain, k) for k in dir(chain) if k.isupper()},
                                           venv_paper1_file=lambda _env: "<venv>")
        self.scratch = tmp / "scratch"
        self.out = tmp / "out"
        self.out.mkdir(parents=True)
        self.root = self.scratch / "campaigns"
        for cid in (DEV, DEV_3B, FINAL, REPL, TOPUP):  # init-campaign would make these
            (self.root / cid / "manifest").mkdir(parents=True)
        self.logs = self.scratch / "logs"
        self.logs.mkdir(parents=True)
        self.env: dict[str, str] = {}
        self.py, self.ctl = "py", "paper1ctl"
        self.outcomes = self.out / "outcomes.jsonl"
        self.stopped: set[str] = set()
        self.calls: list[tuple[str, list[str], dict[str, str]]] = []
        self.set_options(**options)

    def run(self, step: str, campaign: str | None, argv: list[str], *, extra_env: dict[str, str] | None = None,
            timeout: float = 7200, sealed: bool = False, stdout_to: Path | None = None) -> bool:
        self.calls.append((step, [str(a) for a in argv], dict(extra_env or {})))
        self.record(step, campaign, argv, 0, 0.0, "PASS")
        return True

    def tiny_run_ids(self, cid: str, picks: list[tuple[str, str | None]]) -> list[str]:
        return [f"{cid}-tiny-{stage}-{cell}" for stage, cell in picks]

    def steps(self) -> list[str]:
        return [c[0] for c in self.calls]

    def call(self, step: str) -> tuple[str, list[str], dict[str, str]]:
        (hit,) = [c for c in self.calls if c[0] == step]
        return hit

    def outcome_rows(self) -> list[dict[str, Any]]:
        return [json.loads(x) for x in self.outcomes.read_text(encoding="utf-8").splitlines()]


def _dev_ledger(root: Path, runs: dict[str, dict[str, Any]]) -> None:
    path = root / DEV / "manifest" / "campaign-ledger.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"runs": runs}), encoding="utf-8")


def _entry(status: str, reason: str | None = None) -> dict[str, Any]:
    return {"status": status, "reason": reason, "attempts": [{}], "model_id": "main7b"}


# The step order of the 2026-12-07 rehearsal (driver at 59ba0b4), by step name: the default path must not move.
# One ruled change: reviewer round-17 ruling item 62 (F1) makes ``--closing-auth`` the driver default, so S6 is
# staged, installed and signed before ``closing-check`` (install-closing, sign-closing added; nothing else moves).
_FRONT = ["init", "preflight", "stage-qualify", "install-qualify", "sign-qualify", "qualify"]
_FREEZE = ["candidate-main", "sign-approvals", "sign-main", "freeze"]
DEFAULT_ORDER = (
    [f"{DEV}.{s}" for s in [*_FRONT, "stage-estimate", "install-estimate", "sign-estimate", "estimate", *_FREEZE,
                             "collect", "stop-owned", "verify"]]
    + [f"{DEV_3B}.{s}" for s in [*_FRONT, "stage-estimate", "install-estimate", "sign-estimate", "estimate",
                                  "copy-calibration-from-dev", "source-preflights", *_FREEZE, "collect", "stop-owned",
                                  "verify"]]
    + [f"{DEV}.export", f"{DEV_3B}.export"]
    + [f"{FINAL}.{s}" for s in [*_FRONT, "copy-calibration-from-dev-3b", "source-preflights",
                                 "name-dev-scenario-freezes", "copy-e3-sizes-record", *_FREEZE, "qualify-main7b",
                                 "collect-sealed-main7b", "qualify-external3b", "collect-sealed-external3b",
                                 "stop-owned", "stage-closing", "install-closing", "sign-closing",
                                 "closing-check", "export"]]
)


def test_default_path_is_unchanged(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    r.all()
    assert r.steps() == DEFAULT_ORDER
    assert not any(REPL in s or TOPUP in s for s in r.steps())
    dev_collect = r.call(f"{DEV}.collect")
    assert not any(k.startswith("FAKE_VLLM_STALL") for k in dev_collect[2])
    not_run = [row["step"] for row in r.outcome_rows() if row.get("status") == "NOT_RUN"]
    assert not_run == ["pre-FINAL-gate"]


# ---- the fake-hardware loss switch ------------------------------------------------------------------------------


def test_the_forced_loss_is_the_first_replaceable_run_in_dev_table_order() -> None:
    lost = drv.first_replaceable_dev_run()
    assert lost in cmds.replaceable_dev_runs()
    order = cmds._dev_run_table_order()
    assert all(order[lost] <= order[other] for other in cmds.replaceable_dev_runs())
    plan = nc.expand_runs(nc.load_campaign(REPO / "configs" / f"{DEV}.toml"))
    (run,) = [p for p in plan if str(p.run_id) == lost]
    assert str(run.stage) == "OPEN-DEV" and run.split is nc.Split.SELECTION


def test_loss_env_stalls_only_the_first_measured_request_of_that_run_past_the_client_timeout() -> None:
    timeout = float(tomllib.loads((REPO / "configs" / f"{DEV}.toml").read_text(encoding="utf-8"))
                    ["limits"]["request_timeout_s"])
    lost = drv.first_replaceable_dev_run()
    env = drv.client_timeout_loss_env(lost, timeout)
    # request ids are "<run_id>-req-<k>" (nvidia_runtime); warm-up ids "warmup-<run_id>-a<k>" do not match
    assert env == {"FAKE_VLLM_STALL_MID_STREAM_MATCH": f"{lost}-req-", "FAKE_VLLM_STALL_MID_STREAM_COUNT": "1",
                   "FAKE_VLLM_STALL_MID_STREAM_S": str(timeout + drv.LOSS_STALL_MARGIN_S)}
    assert f"warmup-{lost}-a0001".find(env["FAKE_VLLM_STALL_MID_STREAM_MATCH"]) == -1
    assert drv.LOSS_STALL_MARGIN_S > 0


def _lossy(tmp_path: Path) -> tuple[_Recorder, str]:
    r = _Recorder(tmp_path, lose_open_dev_selection_run=True)
    lost = drv.first_replaceable_dev_run()
    _dev_ledger(r.root, {lost: _entry("PARTIAL", cmds.REPLACEMENT_LOSS_REASON),
                         f"{DEV}-tiny-OPEN-DEV-None": _entry("COMPLETE"),
                         f"{DEV}-tiny-CL-MIX1-K04": _entry("COMPLETE")})
    return r, lost


def test_loss_switch_collects_the_lost_run_with_the_stall_on_dev_only(tmp_path: Path) -> None:
    r, lost = _lossy(tmp_path)
    r.all()
    _step, argv, env = r.call(f"{DEV}.collect")
    assert lost in argv[argv.index(DEV) + 1].split(",")
    assert env["FAKE_VLLM_STALL_MID_STREAM_MATCH"] == f"{lost}-req-"
    for step, _argv, other_env in r.calls:
        if step != f"{DEV}.collect":
            assert not any(k.startswith("FAKE_VLLM_STALL") for k in other_env), step
    checks = [row for row in r.outcome_rows() if row["step"] == f"{DEV}.loss-check"]
    assert checks and checks[0]["status"] == "PASS" and checks[0]["lost_run_id"] == lost


def test_loss_check_refuses_when_the_run_was_not_lost_to_a_client_timeout(tmp_path: Path) -> None:
    r, lost = _lossy(tmp_path)
    _dev_ledger(r.root, {lost: _entry("COMPLETE"), f"{DEV}-tiny-OPEN-DEV-None": _entry("COMPLETE")})
    r.all()
    checks = [row for row in r.outcome_rows() if row["step"] == f"{DEV}.loss-check"]
    assert checks[0]["status"] == "REFUSED" and "COMPLETE" in checks[0]["reason"]
    # DEV did not end as the switch asked: nothing after DEV runs (DEV-3B copies DEV's calibration)
    assert not any(s.startswith((f"{REPL}.", f"{FINAL}.")) for s in r.steps())


def test_replacement_stage_order(tmp_path: Path) -> None:
    r, lost = _lossy(tmp_path)
    r.all()
    steps = r.steps()
    repl = [s for s in steps if s.startswith(f"{REPL}.")]
    assert repl == [f"{REPL}.{s}" for s in [
        "name-replacement-1", "init", "preflight", "stage-qualify", "install-qualify", "sign-qualify", "qualify",
        "copy-calibration-from-dev-3b", "source-preflights", "name-dev-scenario-freezes", *_FREEZE,
        "qualify-main7b", "collect-main7b", "stop-owned", "verify", "replacement-report", "export"]]
    # after DEV and DEV-3B are exported, before the pre-FINAL gate and FINAL (record 1 §6.1 a)
    assert steps.index(f"{DEV_3B}.export") < steps.index(f"{REPL}.name-replacement-1")
    assert steps.index(f"{REPL}.export") < steps.index(f"{FINAL}.init")
    rows = [row["step"] for row in r.outcome_rows()]
    assert rows.index(f"{REPL}.export") < rows.index("pre-FINAL-gate")
    # the tool, not the driver, names the run (DEV run-table order, ruling 2026-12-09 Q35)
    _s, argv, _e = r.call(f"{REPL}.name-replacement-1")
    assert argv[1:] == [str(r.chain.PREPARE), "name-replacement", "--root", str(r.root)]
    # the replacement's own qualification: plain A/B/C, then the two capacity repeats of main7b right before
    _s, argv, _e = r.call(f"{REPL}.qualify-main7b")
    assert argv[1:4] == ["qualify", "--campaign", REPL] and argv[argv.index("--model") + 1] == "main7b"
    # its collect runs the named replacement only, as main7b's block
    _s, argv, _e = r.call(f"{REPL}.collect-main7b")
    cell = cmds.replaceable_dev_runs()[lost][0]
    assert argv[argv.index(REPL) + 1] == cmds._replacement_run_id(cell, nc.V4_REPLACEMENT_SEEDS[0])
    assert argv[-1] == "main7b"
    _s, argv, _e = r.call(f"{REPL}.copy-calibration-from-dev-3b")
    assert argv[argv.index("--source") + 1] == str(r.root / DEV_3B) and argv.count("--model") == 2
    _s, argv, _e = r.call(f"{REPL}.source-preflights")
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "--source"] == [str(r.root / DEV), str(r.root / DEV_3B)]
    _s, argv, _e = r.call(f"{REPL}.replacement-report")
    assert argv[1:] == [str(r.chain.PREPARE), "replacement-report", "--root", str(r.root)]


def test_replacement_names_every_lost_run_up_to_three(tmp_path: Path) -> None:
    r, _ = _lossy(tmp_path)
    lost = sorted(cmds.replaceable_dev_runs(), key=cmds._dev_run_table_order().__getitem__)
    _dev_ledger(r.root, {rid: _entry("PARTIAL", cmds.REPLACEMENT_LOSS_REASON) for rid in lost[:4]})
    r.replacement()  # False here only because the recorder writes no export archive
    assert [s for s in r.steps() if "name-replacement" in s] == [f"{REPL}.name-replacement-{k}" for k in (1, 2, 3)]
    _s, argv, _e = r.call(f"{REPL}.collect-main7b")
    want = [cmds._replacement_run_id(cmds.replaceable_dev_runs()[rid][0], seed)
            for rid, seed in zip(lost[:3], nc.V4_REPLACEMENT_SEEDS, strict=True)]
    assert argv[argv.index(REPL) + 1].split(",") == want


def test_replacement_qualify_stop_is_not_collected_but_reported(tmp_path: Path) -> None:
    r, _ = _lossy(tmp_path)

    def run(step: str, campaign: str | None, argv: list[str], **kw: Any) -> bool:
        r.calls.append((step, [str(a) for a in argv], dict(kw.get("extra_env") or {})))
        return step != f"{REPL}.qualify-main7b"  # the 5 % start stop (exit 2)

    r.run = run  # type: ignore[method-assign]
    assert r.replacement() is False
    steps = r.steps()
    assert f"{REPL}.collect-main7b" not in steps and f"{REPL}.replacement-report" in steps
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{REPL}.collect-main7b"]["status"] == "NOT_RUN"


# ---- the top-up --------------------------------------------------------------------------------------------------


TOPUP_CELLS = (("OPEN-DEV", "RHO040"), ("CL-MIX1-3B", "K04"))


def test_topup_stage_order_and_selection(tmp_path: Path) -> None:
    r = _Recorder(tmp_path, topup_cells=TOPUP_CELLS)
    r.all()
    steps = r.steps()
    top = [s for s in steps if s.startswith(f"{TOPUP}.")]
    assert top == [f"{TOPUP}.{s}" for s in [
        "init", "preflight", "stage-qualify", "install-qualify", "sign-qualify", "qualify",
        "copy-calibration-from-dev-3b", "source-preflights", "name-dev-scenario-freezes", *_FREEZE,
        "qualify-main7b", "collect-main7b", "qualify-external3b", "collect-external3b", "stop-owned", "verify",
        "export"]]
    rows = [row["step"] for row in r.outcome_rows()]
    # after the pre-FINAL gate (top-ups follow the gate, sample-size record §6A.4), before FINAL
    assert rows.index("pre-FINAL-gate") < rows.index(f"{TOPUP}.topup-selection") < rows.index(f"{TOPUP}.init")
    assert steps.index(f"{TOPUP}.export") < steps.index(f"{FINAL}.init")
    body = json.loads((r.root / TOPUP / cmds.TOPUP_SELECTION_NAME).read_text(encoding="utf-8"))
    assert body == {"schema": cmds.TOPUP_SELECTION_SCHEMA, "cells": [
        {"stage": "OPEN-DEV", "cell_id": "RHO040", "gate": "C_ADM"},
        {"stage": "CL-MIX1-3B", "cell_id": "K04", "gate": "R2.6"}]}
    cfg = nc.load_campaign(REPO / "configs" / f"{TOPUP}.toml")
    refusal, selected = cmds.v4_topup_selection(r.root / TOPUP, list(nc.expand_runs(cfg)), None)
    assert refusal is None
    for model_id in ("main7b", "external3b"):
        _s, argv, _e = r.call(f"{TOPUP}.collect-{model_id}")
        assert argv[-1] == model_id
        assert argv[argv.index(TOPUP) + 1].split(",") == [str(x.run_id) for x in selected if x.model_id == model_id]
    assert not any(s.startswith(f"{REPL}.") for s in steps)


def test_topup_of_one_model_qualifies_only_that_model(tmp_path: Path) -> None:
    r = _Recorder(tmp_path, topup_cells=(("CL-MIX1", "K04"),))
    r.all()
    steps = r.steps()
    assert f"{TOPUP}.qualify-main7b" in steps and f"{TOPUP}.qualify-external3b" not in steps
    assert f"{TOPUP}.collect-external3b" not in steps


def test_topup_selection_refuses_a_cell_outside_the_table(tmp_path: Path) -> None:
    r = _Recorder(tmp_path, topup_cells=(("E3", "RHO040"),))
    assert r.topup() is False
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{TOPUP}.topup-selection"]["status"] == "REFUSED"
    assert "TOPUP_CELL_UNKNOWN" in rows[f"{TOPUP}.topup-selection"]["reason"]
    assert not r.calls


def test_topup_start_stop_is_not_collected(tmp_path: Path) -> None:
    r = _Recorder(tmp_path, topup_cells=TOPUP_CELLS)

    def run(step: str, campaign: str | None, argv: list[str], **kw: Any) -> bool:
        r.calls.append((step, [str(a) for a in argv], dict(kw.get("extra_env") or {})))
        return step != f"{TOPUP}.qualify-main7b"

    r.run = run  # type: ignore[method-assign]
    assert r.topup() is False
    steps = r.steps()
    assert f"{TOPUP}.collect-main7b" not in steps
    assert f"{TOPUP}.qualify-external3b" in steps and f"{TOPUP}.collect-external3b" in steps


# ---- command line --------------------------------------------------------------------------------------------------


def test_run_options_parse() -> None:
    opts = drv.parse_run_options(["--lose-open-dev-selection-run", "--topup", "OPEN-DEV/RHO040",
                                  "--topup", "CL-MIX1-3B/K04"])
    assert opts == {"lose_open_dev_selection_run": True, "topup_cells": TOPUP_CELLS}
    assert drv.parse_run_options([]) == {"lose_open_dev_selection_run": False, "topup_cells": ()}
    with pytest.raises(SystemExit):
        drv.parse_run_options(["--topup", "RHO040"])


# ---- fit-dev sees the replacement (I3 analysis side) -------------------------------------------------------------


def test_fit_dev_argv_names_the_replacement_and_parses(tmp_path: Path) -> None:
    from analysis.main import pipeline_v4

    dev_dir, repl_dir = tmp_path / DEV, tmp_path / REPL
    argv = drv.fit_dev_argv("python", dev_dir, tmp_path / "assets", tmp_path / "out", replacement_campaign_dir=repl_dir)
    assert argv[:3] == ["python", "-m", "analysis.main.pipeline_v4"]
    args = pipeline_v4._parser().parse_args(argv[3:])
    assert args.cmd == "fit-dev" and args.model_id == "main7b" and args.rehearsal
    assert args.campaign_dir == dev_dir and args.config == dev_dir / "manifest" / f"{DEV}.toml"
    assert args.replacement_campaign_dir == repl_dir
    assert args.replacement_config == repl_dir / "manifest" / f"{REPL}.toml"
    assert pipeline_v4._replacement_args(args) == {"replacement_campaign_dir": repl_dir,
                                                   "replacement_campaign_config": repl_dir / "manifest" / f"{REPL}.toml"}
    plain = pipeline_v4._parser().parse_args(drv.fit_dev_argv("python", dev_dir, tmp_path, tmp_path / "o")[3:])
    assert plain.replacement_campaign_dir is None and plain.replacement_config is None


def test_fit_dev_finds_the_replacement_beside_dev(tmp_path: Path) -> None:
    dev_dir = tmp_path / DEV
    dev_dir.mkdir()
    assert drv.replacement_dir_beside(dev_dir) is None
    sel = tmp_path / REPL / cmds.REPLACEMENT_SELECTION_NAME
    sel.parent.mkdir(parents=True)
    sel.write_text("{}", encoding="utf-8")
    assert drv.replacement_dir_beside(dev_dir) == tmp_path / REPL
