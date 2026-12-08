"""Batch plan I1b / I4b: FINAL v4 and the DEV top-up qualify on themselves, per model, before each block.

Record 1 of 2026-12-07 §9 (signed); reviewer ruling 2026-12-08 (second) Q17, Q18, Q19, Q22 d:

- Q17 / Q19: ``qualify --model <id>`` in the FINAL v4 campaign runs two closed-loop k = 16 replicates of the
  DEV opening (seeds 1101, 1102) for that model and writes ``qualification/final-start-capacity-<model>.json``;
  ``collect`` refuses a model's FINAL block without ``final_block_may_start = true`` or without that model's
  qualify after the latest server restart. ``estimate`` still refuses FINAL.
- Q22 d: the top-up qualifies on itself like FINAL, only for the model(s) with topped-up cells, against the DEV
  opening; above 5 % the top-up is not collected and the gate stays failed (reported, machine-readable).
- §9.6: no DEV report is copied: the DEV opening capacity files are only read; nothing under
  ``qualification/`` except the new report and the start-check evidence changes (the session record is
  ``manifest/server-sessions.jsonl``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_capacity_qualification as cq
from paper1 import nvidia_commands as cmds

FINAL = "nvidia-campaign-v4-final"
TOPUP = "nvidia-campaign-v4-dev-topup"
MODELS = ("main7b", "external3b")


# ---- pure: the top-up report and the report names ------------------------------------------------------


def _entry(replicate: int, seed: int, mu: float | None) -> dict[str, Any]:
    status = cq.STATUS_RESOLVED if mu is not None else cq.STATUS_UNRESOLVED
    return {"replicate": replicate, "seed": seed, "status": status,
            "reason": None if mu is not None else cq.REASON_D16_SHORT,
            "qualification_completions": 1600, "mu16_rps": mu}


def _opening(mu: float = 10.0) -> dict[str, Any]:
    return {"lambda_cap_hat_rps": mu, "replicates": [{"seed": s, "mu16_rps": mu} for s in cq.QUALIFICATION_SEEDS]}


def _topup_report(final_mu: float, gates: list[dict[str, str]]) -> dict[str, Any]:
    entries = [_entry(i, s, final_mu) for i, s in enumerate(cq.QUALIFICATION_SEEDS, start=1)]
    return cq.build_topup_start_check_report(
        model_id="main7b", opening=_opening(), opening_sha256="a" * 64, entries=entries,
        aggregate=cq.aggregate_replicates(entries, qualification_completions=1600), qualification_completions=1600,
        gates=gates)


def test_start_check_report_names() -> None:
    assert cq.start_check_report_name("FINAL", "main7b") == "final-start-capacity-main7b.json"
    assert cq.start_check_report_name("TOPUP", "external3b") == "topup-start-capacity-external3b.json"
    assert cq.START_CHECK_DIRNAME == "start-check"
    with pytest.raises(ValueError):
        cq.start_check_report_name("DEV", "main7b")


def test_topup_report_keeps_the_gate_failed_above_5pct() -> None:
    """Q22 d: above 5 % no top-up is collected and the gate stays failed, machine-readable."""
    gates = [{"gate": "C_ADM", "stage": "OPEN-DEV", "cell_id": "RHO040"}]
    rep = _topup_report(10.51, gates)
    assert rep["schema"] == cq.TOPUP_START_REPORT_SCHEMA and rep["campaign_role"] == "TOPUP"
    assert rep["ratio"] == pytest.approx(1.051) and rep["threshold"] == cq.FINAL_START_STOP_ABOVE
    assert rep["topup_collect_may_start"] is False and "final_block_may_start" not in rep
    assert rep["decision"] == cq.TOPUP_START_NOT_COLLECTED
    assert rep["gate_status"] == cq.TOPUP_GATE_STAYS_FAILED
    assert rep["gates"] == [{**gates[0], "status": cq.TOPUP_GATE_STAYS_FAILED}]
    assert rep["enters_scenario_freeze"] is False

    rep = _topup_report(10.49, gates)
    assert rep["topup_collect_may_start"] is True and rep["decision"] == cq.FINAL_START_CONTINUE
    assert rep["gate_status"] == cq.TOPUP_MAY_COLLECT and rep["gates"][0]["status"] == cq.TOPUP_MAY_COLLECT


def test_topup_report_without_a_ratio_is_not_collected() -> None:
    entries = [_entry(1, 1101, 10.0), _entry(2, 1102, None)]
    rep = cq.build_topup_start_check_report(
        model_id="main7b", opening=_opening(), opening_sha256="a" * 64, entries=entries,
        aggregate=cq.aggregate_replicates(entries, qualification_completions=1600), qualification_completions=1600,
        gates=[])
    assert rep["ratio"] is None and rep["topup_collect_may_start"] is False
    assert rep["gate_status"] == cq.TOPUP_GATE_STAYS_FAILED


# ---- pure: the server-session record and the block gate --------------------------------------------------


def _seat_journal(camp: Path) -> None:
    (camp / "qualification").mkdir(parents=True, exist_ok=True)
    (camp / "manifest").mkdir(parents=True, exist_ok=True)


def _write_start_report(camp: Path, role: str, model_id: str, *, may_start: bool = True) -> str:
    key = "final_block_may_start" if role == "FINAL" else "topup_collect_may_start"
    schema = cq.FINAL_START_REPORT_SCHEMA if role == "FINAL" else cq.TOPUP_START_REPORT_SCHEMA
    path = camp / "qualification" / cq.start_check_report_name(role, model_id)
    path.write_text(json.dumps({"schema": schema, "model_id": model_id, key: may_start}), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _qualified(camp: Path, role: str, model_id: str, *, may_start: bool = True) -> None:
    cmds.append_server_session(camp, command="qualify --model", model_ids=[model_id])
    sha = _write_start_report(camp, role, model_id, may_start=may_start)
    cmds.append_server_session(camp, command="qualify --model", model_ids=[model_id],
                               event=cmds.START_CHECK_REPORT_EVENT,
                               report=cq.start_check_report_name(role, model_id), report_sha256=sha)


@pytest.mark.parametrize("role", ["FINAL", "TOPUP"])
def test_block_gate_passes_right_after_that_models_qualify(tmp_path: Path, role: str) -> None:
    _seat_journal(tmp_path)
    _qualified(tmp_path, role, "main7b")
    assert cmds.per_model_block_refusal(tmp_path, role, "main7b") is None
    rows = cmds.read_server_sessions(tmp_path)
    assert [r["seq"] for r in rows] == [1, 2] and rows[-1]["event"] == cmds.START_CHECK_REPORT_EVENT


@pytest.mark.parametrize(("setup", "code"), [
    (lambda c: None, "START_CHECK_REPORT_MISSING"),
    (lambda c: _qualified(c, "FINAL", "main7b", may_start=False), "FINAL_START_STOP"),
    (lambda c: (_qualified(c, "FINAL", "main7b"), _qualified(c, "FINAL", "external3b")),
     "QUALIFY_NOT_AFTER_LATEST_RESTART"),
    (lambda c: (_qualified(c, "FINAL", "main7b"),
                cmds.append_server_session(c, command="collect", model_ids=["main7b"])),
     "QUALIFY_NOT_AFTER_LATEST_RESTART"),
    (lambda c: (_qualified(c, "FINAL", "main7b"), (c / "qualification" / "final-start-capacity-main7b.json").write_text(
        json.dumps({"schema": cq.FINAL_START_REPORT_SCHEMA, "model_id": "main7b", "final_block_may_start": True,
                    "ratio": 1.0}), encoding="utf-8")),
     "START_CHECK_REPORT_CHANGED"),
], ids=["no-report", "stop", "other-model-after", "collect-after", "report-changed"])
def test_block_gate_refusals(tmp_path: Path, setup, code: str) -> None:
    _seat_journal(tmp_path)
    setup(tmp_path)
    refusal = cmds.per_model_block_refusal(tmp_path, "FINAL", "main7b")
    assert refusal is not None and code in refusal


def test_block_gate_refuses_after_a_reboot(tmp_path: Path, monkeypatch) -> None:
    _seat_journal(tmp_path)
    monkeypatch.setattr(cmds, "_current_boot_id", lambda: "boot-a")
    _qualified(tmp_path, "FINAL", "main7b")
    monkeypatch.setattr(cmds, "_current_boot_id", lambda: "boot-b")
    refusal = cmds.per_model_block_refusal(tmp_path, "FINAL", "main7b")
    assert refusal is not None and "QUALIFY_NOT_AFTER_LATEST_RESTART" in refusal and "boot" in refusal


def test_topup_gate_refusal_says_the_gate_stays_failed(tmp_path: Path) -> None:
    _seat_journal(tmp_path)
    _qualified(tmp_path, "TOPUP", "external3b", may_start=False)
    refusal = cmds.per_model_block_refusal(tmp_path, "TOPUP", "external3b")
    assert refusal is not None and "TOPUP_START_NOT_COLLECTED" in refusal and cq.TOPUP_GATE_STAYS_FAILED in refusal


def test_server_session_record_refuses_a_symlink(tmp_path: Path) -> None:
    _seat_journal(tmp_path)
    target = tmp_path / "elsewhere.jsonl"
    target.write_text("", encoding="utf-8")
    _write_start_report(tmp_path, "FINAL", "main7b")
    (tmp_path / "manifest" / cmds.SERVER_SESSIONS_NAME).symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        cmds.append_server_session(tmp_path, command="collect", model_ids=["main7b"])
    assert "SERVER_SESSIONS_INVALID" in (cmds.per_model_block_refusal(tmp_path, "FINAL", "main7b") or "")


# ---- pure: the per-model role and block selection --------------------------------------------------------


def test_per_model_role_is_final_v4_and_topup_only() -> None:
    assert cmds.per_model_start_role(FINAL) == "FINAL"
    assert cmds.per_model_start_role(TOPUP) == "TOPUP"
    for other in ("nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v3-final",
                  "nvidia-campaign-v2-final"):
        assert cmds.per_model_start_role(other) is None


class _Run:
    def __init__(self, run_id: str, model_id: str) -> None:
        self.run_id, self.model_id = run_id, model_id


def test_per_model_block_selection() -> None:
    runs = [_Run("a", "main7b"), _Run("b", "main7b"), _Run("c", "external3b")]
    refusal, picked = cmds.per_model_block_selection("FINAL", runs, None)
    assert refusal is not None and "PER_MODEL_BLOCK_REQUIRED" in refusal and picked == []
    refusal, picked = cmds.per_model_block_selection("FINAL", runs, "main7b")
    assert refusal is None and [r.run_id for r in picked] == ["a", "b"]
    refusal, picked = cmds.per_model_block_selection("FINAL", runs[:2], None)
    assert refusal is None and len(picked) == 2
    refusal, _ = cmds.per_model_block_selection("FINAL", runs[:2], "external3b")
    assert refusal is not None and "PER_MODEL_BLOCK_EMPTY" in refusal
    # other campaigns: unchanged, --model is refused
    assert cmds.per_model_block_selection(None, runs, None) == (None, runs)
    refusal, _ = cmds.per_model_block_selection(None, runs, "main7b")
    assert refusal is not None and "COLLECT_MODEL_NOT_APPLICABLE" in refusal


def test_collect_wires_the_block_gate_and_records_its_session() -> None:
    import inspect

    src = inspect.getsource(cmds._run_collect_cmd)
    assert "per_model_block_selection" in src and "per_model_block_refusal" in src
    assert src.index("per_model_block_refusal") < src.index('append_server_session(')
    assert src.index('append_server_session(') < src.index("runner.resume_collection()")


def test_estimate_still_refuses_final_and_takes_no_model() -> None:
    """Q17: estimate still refuses FINAL (and the top-up); it has no --model."""
    from paper1.nvidia_contract import load_campaign
    from tests.operator_workflow_fixtures import REPO_ROOT

    for cid in (FINAL, TOPUP):
        refusal, models = cmds.v4_estimate_models(cid, load_campaign(REPO_ROOT / "configs" / f"{cid}.toml"))
        assert models is None and refusal is not None and "estimate refused" in refusal
    with pytest.raises(SystemExit):
        cmds._build_parser().parse_args(["estimate", "--campaign", FINAL, "--model", "main7b"])
    args = cmds._build_parser().parse_args(["qualify", "--campaign", FINAL, "--model", "main7b"])
    assert args.model == "main7b"


# ---- ``paper1ctl qualify --model`` -------------------------------------------------------------------------


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _opening_file(camp: Path, model_id: str, *, mu: float = 320.0, completions: int = 1600) -> None:
    from tests.test_nvidia_v4_closing_check import _opening_dict

    _write_json(camp / "qualification" / f"capacity-{model_id}.json",
                _opening_dict(mu=[mu, mu], completions=completions, model_id=model_id))


def _seat(tmp_path: Path, campaign_id: str = FINAL, *, stage_scope: str = "qualify"):
    from paper1.nvidia_evidence import build_stage_manifest
    from tests.test_nvidia_capacity_closed_loop import _PoolRunner
    from tests.test_nvidia_v4_freeze_estimate_e2e import _Seeded
    from tests.v4_installed_vllm_fixture import write_stage_authorization

    seeded = _Seeded(tmp_path)
    camp, toml = seeded.seat(campaign_id)
    _write_json(camp / "manifest" / "runtime-config.json",
                {"capacity_qualification_replicates": 2, "capacity_qualification_completions": 1600})
    for model_id in MODELS:
        _opening_file(camp, model_id)
        _write_json(camp / "qualification" / f"capacity-workload-{model_id}.json",
                    {"schema_version": "paper1-cap-cal-evidence-v2", "model_id": model_id,
                     "workload": _PoolRunner().workload_fingerprint})
    if campaign_id == TOPUP:
        _write_json(camp / "manifest" / "topup-selection.json", {
            "schema": cmds.TOPUP_SELECTION_SCHEMA,
            "cells": [{"stage": "OPEN-DEV-3B", "cell_id": "RHO040", "gate": "C_ADM"}]})
    stage = build_stage_manifest(
        campaign_id=campaign_id, stage_scope=stage_scope, source_sha256=seeded.fix.source_sha256,
        config_sha256=seeded.fix.config_sha256, runtime_sha256=seeded.fix.runtime_sha256,
        max_seconds=3600.0, max_usd=15.0,
    )
    auth = seeded.tmp / f"{stage_scope}-authorisation-{campaign_id}.json"
    write_stage_authorization(camp, stage, auth)
    return seeded, camp, toml, auth


def _qualify_model(seeded, camp: Path, toml: Path, auth: Path, model_id: str, **hooks: Any) -> int:
    from tests.test_nvidia_capacity_closed_loop import _PoolRunner

    all_hooks = {"capacity_runners": {m: _PoolRunner() for m in MODELS}, "campaign_config_path": str(toml),
                 "release_manifest": seeded.fix.release_path, **hooks}
    return cmds.campaign_main(
        ["qualify", "--campaign", camp.name, "--root", str(seeded.root), "--authorization", str(auth),
         "--model", model_id],
        runtime_hooks=all_hooks,
    )


def _tree(directory: Path) -> dict[str, str]:
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(directory.rglob("*")) if p.is_file()}


def test_final_qualify_model_writes_the_start_report_and_passes_the_gate(tmp_path: Path, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path)
    dev_copies = {name: sha for name, sha in _tree(camp / "qualification").items()
                  if name.startswith("capacity-")}
    runner = _SyntheticRunner()
    assert _qualify_model(seeded, camp, toml, auth, "main7b", capacity_qualification_runner=runner) == 0, \
        capsys.readouterr().err
    assert "FINAL_START_CHECK_WRITTEN qualification/final-start-capacity-main7b.json" in capsys.readouterr().out
    rep = json.loads((camp / "qualification" / "final-start-capacity-main7b.json").read_text(encoding="utf-8"))
    assert rep["schema"] == cq.FINAL_START_REPORT_SCHEMA and rep["model_id"] == "main7b"
    assert rep["final_block_may_start"] is True and rep["decision"] == cq.FINAL_START_CONTINUE
    assert rep["opening"]["capacity_sha256"] == dev_copies["capacity-main7b.json"]
    assert [r["seed"] for r in rep["final_start"]["replicates"]] == [1101, 1102]
    # only this model, both seeds, evidence under qualification/start-check/
    assert [(r.model_id, r.seed) for r in runner.requests] == [("main7b", 1101), ("main7b", 1102)]
    assert all(r.out_dir.is_relative_to(camp / "qualification" / cq.START_CHECK_DIRNAME) for r in runner.requests)
    # §9.6: the DEV copies are read, never rewritten; no qualification report is written or copied
    after = _tree(camp / "qualification")
    assert {n: s for n, s in after.items() if n.startswith("capacity-")} == dev_copies
    assert cmds.per_model_block_refusal(camp, "FINAL", "main7b") is None
    assert "START_CHECK_REPORT_MISSING" in (cmds.per_model_block_refusal(camp, "FINAL", "external3b") or "")


def test_final_qualify_model_stops_the_block_above_5pct(tmp_path: Path, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path)
    _opening_file(camp, "main7b", mu=100.0)  # the synthetic FINAL-start value is far above it
    assert _qualify_model(seeded, camp, toml, auth, "main7b", capacity_qualification_runner=_SyntheticRunner()) == 2
    err = capsys.readouterr().err
    assert "FINAL_START_STOP" in err and "STOP_BEFORE_FINAL_BLOCK" in err
    rep = json.loads((camp / "qualification" / "final-start-capacity-main7b.json").read_text(encoding="utf-8"))
    assert rep["final_block_may_start"] is False and rep["decision"] == cq.FINAL_START_STOP
    assert "FINAL_START_STOP" in (cmds.per_model_block_refusal(camp, "FINAL", "main7b") or "")


def test_topup_qualify_model_only_for_models_with_topped_up_cells(tmp_path: Path, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path, TOPUP)
    runner = _SyntheticRunner()
    assert _qualify_model(seeded, camp, toml, auth, "main7b", capacity_qualification_runner=runner) == 2
    assert "TOPUP_MODEL_HAS_NO_CELLS" in capsys.readouterr().err and not runner.requests
    assert _qualify_model(seeded, camp, toml, auth, "external3b", capacity_qualification_runner=runner) == 0
    rep = json.loads((camp / "qualification" / "topup-start-capacity-external3b.json").read_text(encoding="utf-8"))
    assert rep["schema"] == cq.TOPUP_START_REPORT_SCHEMA and rep["topup_collect_may_start"] is True
    assert rep["gates"] == [{"gate": "C_ADM", "stage": "OPEN-DEV-3B", "cell_id": "RHO040",
                             "status": cq.TOPUP_MAY_COLLECT}]
    assert cmds.per_model_block_refusal(camp, "TOPUP", "external3b") is None


def test_topup_qualify_model_above_5pct_keeps_the_gate_failed(tmp_path: Path, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path, TOPUP)
    _opening_file(camp, "external3b", mu=100.0)
    assert _qualify_model(seeded, camp, toml, auth, "external3b",
                          capacity_qualification_runner=_SyntheticRunner()) == 2
    err = capsys.readouterr().err
    assert "TOPUP_START_NOT_COLLECTED" in err and cq.TOPUP_GATE_STAYS_FAILED in err
    rep = json.loads((camp / "qualification" / "topup-start-capacity-external3b.json").read_text(encoding="utf-8"))
    assert rep["gate_status"] == cq.TOPUP_GATE_STAYS_FAILED


@pytest.mark.parametrize(("edit", "code"), [
    (lambda c: _write_json(c / "manifest" / "runtime-config.json", {
        "capacity_qualification_replicates": 1, "capacity_qualification_completions": 1600}),
     "START_CHECK_REPLICATES_NOT_2"),
    (lambda c: (c / "qualification" / "capacity-main7b.json").unlink(), "START_CHECK_OPENING_INVALID"),
    (lambda c: _opening_file(c, "main7b", completions=3200), "START_CHECK_OPENING_INVALID"),
    (lambda c: _write_json(c / "qualification" / "capacity-workload-main7b.json",
                           {"workload": {"schema_version": "other"}}), "START_CHECK_POOL_MISMATCH"),
], ids=["replicates", "opening-missing", "opening-n", "pool"])
def test_qualify_model_refusals_run_nothing(tmp_path: Path, edit, code: str, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path)
    edit(camp)
    runner = _SyntheticRunner()
    assert _qualify_model(seeded, camp, toml, auth, "main7b", capacity_qualification_runner=runner) == 2
    assert code in capsys.readouterr().err
    assert not runner.requests and not (camp / "qualification" / "final-start-capacity-main7b.json").exists()


def test_qualify_model_is_refused_outside_final_v4_and_topup(tmp_path: Path, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path, "nvidia-campaign-v4-dev")
    runner = _SyntheticRunner()
    assert _qualify_model(seeded, camp, toml, auth, "main7b", capacity_qualification_runner=runner) == 2
    assert "QUALIFY_MODEL_NOT_APPLICABLE" in capsys.readouterr().err and not runner.requests
    seeded, camp, toml, auth = _seat(tmp_path / "bad-model")
    assert _qualify_model(seeded, camp, toml, auth, "main13b", capacity_qualification_runner=runner) == 2
    assert "QUALIFY_MODEL_UNKNOWN" in capsys.readouterr().err and not runner.requests


def test_qualify_model_needs_a_qualify_authorization(tmp_path: Path, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path, stage_scope="estimate")
    runner = _SyntheticRunner()
    assert _qualify_model(seeded, camp, toml, auth, "main7b", capacity_qualification_runner=runner) == 2
    assert "AUTH_IS_NONE" in capsys.readouterr().err and not runner.requests


def test_final_pool_is_the_labelled_capacity_set(tmp_path: Path, monkeypatch) -> None:
    """§9.1-9.2: in FINAL the pool comes from the labelled capacity-measurement set of FINAL's own assets,
    selected label-free under the DEV opening campaign id; the top-up reads the DEV opening campaign."""
    import inspect

    src = inspect.getsource(cmds._start_check_pool)
    assert "load_capacity_measurement_bundles" in src and "select_cap_cal_prompt_pool_label_free" in src
    assert "S6_OPENING_CAMPAIGN" in src and "_LiveCapProbe" in src


# ---- the runner runs one model's block; the other model's runs stay planned ---------------------------------


def test_runner_block_runs_one_model_and_keeps_the_campaign_resumable(tmp_path: Path) -> None:
    """Ruling Q19 / record 1 §9.5: one collect per model block in one campaign directory. Every run is registered
    in the ledger; the first block leaves the other model's runs PLANNED (campaign PARTIAL, authorization not
    consumed), and the second block completes the campaign."""
    from paper1.nvidia_campaign import CampaignState
    from paper1.nvidia_contract import expand_runs, load_campaign
    from tests.test_nvidia_campaign import FakeBackend, _make_test_runner

    all_runs = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))
    runs = [r for r in all_runs if r.model_id == "main7b"][:2] + [r for r in all_runs if r.model_id == "external3b"][:1]

    def runner():
        return _make_test_runner(campaign_id="p1-nv-20261208T120000Z-blocks", root_dir=tmp_path / "campaign",
                                 runs=runs, backend=FakeBackend())

    first = runner()
    first.initialize_ledger()
    first.block_model_id = "main7b"
    assert first.resume_collection() is CampaignState.PARTIAL
    ledger = json.loads(first.ledger_path.read_text(encoding="utf-8"))
    assert {e["model_id"]: e["status"] for e in ledger["runs"].values() if e["model_id"] == "external3b"} == {
        "external3b": "PLANNED_NOT_STARTED"}
    assert [e["status"] for e in ledger["runs"].values() if e["model_id"] == "main7b"] == ["COMPLETE", "COMPLETE"]
    assert cmds.per_model_block_open_runs(first.ledger_path.parent.parent, "main7b") == []
    second = runner()
    second.block_model_id = "external3b"
    assert second.resume_collection() is CampaignState.CAPTURE_COMPLETE


def test_rehearsal_final_qualifies_each_model_before_its_block() -> None:
    """Record 1 §9.5 in the three-campaign rehearsal driver: 7B qualify --model -> 7B block; 3B qualify --model ->
    3B block; each collect passes --model."""
    import inspect

    from tests.t3_fake_vllm import rehearsal_three_campaigns as driver

    final_src = inspect.getsource(driver.Rehearsal.final)
    assert final_src.index('("main7b", "external3b")') < final_src.index("self.qualify_model(FINAL, model_id)")
    assert final_src.index("self.qualify_model(FINAL, model_id)") < final_src.index("model_id=model_id")
    qualify_src = inspect.getsource(driver.Rehearsal.qualify_model)
    assert '"--model", model_id' in qualify_src and '"--release"' in qualify_src
    assert '"--model", model[0]' in inspect.getsource(driver.collect_tiny_main)
