"""Replacement campaign ``nvidia-campaign-v4-dev-replacement`` (post-signature batch plan I3).

Signed record 1 of 2026-12-07 §6.1 (a): an OPEN-DEV SELECTION run lost to a client timeout is replaced by one
run with a pre-registered seed, in the order 127, 131, 137, in the same cell and of the same size; at most one
replacement per lost run; during DEV, before the pre-FINAL gate; a lost replacement is accepted and reported;
a new seed, not a rerun (run-limits L5 holds). §6.1 (c): FINAL is never replaced. Signed clarification note
of 2026-12-08 line 1: the replacement takes the lost run's place in every SELECTION analysis. Reviewer ruling
2026-12-08 (I3 follows the top-up pattern of I4/I4b)."""

from __future__ import annotations

import inspect
import json
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from paper1 import nvidia_capacity_qualification as cq
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_contract as nc
from paper1 import nvidia_release as rel
from paper1.nvidia_capacity_qualification import QUALIFICATION_SEEDS
from paper1.nvidia_contract import Split, expand_runs, load_campaign

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"
REPL = nc.V4_REPLACEMENT_CAMPAIGN_ID
REPL_TOML = CONFIGS / f"{REPL}.toml"
DEV = "nvidia-campaign-v4-dev"


def _lost(cell: str, seed: int) -> str:
    return f"{DEV}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{seed}"


def _repl(cell: str, seed: int) -> str:
    return f"{REPL}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{seed}"


# ---- contract, config, release lists -------------------------------------------------------------------


def test_replacement_table_is_the_open_dev_selection_cells_with_seeds_127_131_137() -> None:
    cfg = load_campaign(REPL_TOML)
    plan = expand_runs(cfg)
    assert {(r.stage, r.cell_id) for r in plan} == {("OPEN-DEV", c) for c in ("RHO040", "RHO075", "RHO092")}
    assert {(r.replicate_seed, r.split) for r in plan} == {(s, Split.SELECTION) for s in (127, 131, 137)}
    assert len(plan) == 9 and {r.model_id for r in plan} == {"main7b"}
    assert nc.V4_REPLACEMENT_SEEDS == (127, 131, 137)
    assert nc.MAX_REPLACEMENTS_PER_LOST_RUN == 1
    assert cfg.resolved_contract_mode.value == "DEVELOPMENT"
    # same cell and same size as the lost run (record 1 §6.1 a): every field but the seeds equals DEV's
    dev = nc.v4_cell_table()
    for key, cell in nc.v4_replacement_cell_table().items():
        assert replace(cell, seed_splits=dev[key].seed_splits) == dev[key]
        assert {s.seed for s in dev[key].seed_splits if s.split is Split.SELECTION} == {47, 61, 79}
    assert {r.completion_target for r in plan} == {2_000}
    assert nc.v4_table_for(REPL) == nc.v4_replacement_cell_table()
    assert nc.V4_CAMPAIGNS[REPL] == ((127, 131, 137), ("OPEN-DEV",))


def _raw() -> dict:
    return tomllib.loads(REPL_TOML.read_text(encoding="utf-8"))


def _mutate_train(raw: dict) -> None:
    raw["cells"][0]["seed_splits"] = {"127": "TRAIN", "131": "SELECTION", "137": "SELECTION"}


def _mutate_add_cell(raw: dict) -> None:
    raw["cells"].append({**raw["cells"][0], "cell_id": "RHO020"})


def _mutate_size(raw: dict) -> None:
    raw["cells"][0]["completion_target"], raw["cells"][0]["attempt_budget"] = 1_000, 1_100


def _mutate_root_seed(raw: dict) -> None:
    raw["seeds"] = [127, 131]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_mutate_train, "does not match the signed cell table"),
        (_mutate_add_cell, "cell set mismatch"),
        (_mutate_size, "does not match the signed cell table"),
        (_mutate_root_seed, "seed"),
    ],
)
def test_replacement_config_refusals(mutate, message: str) -> None:
    raw = _raw()
    mutate(raw)
    with pytest.raises(ValueError, match=message):
        cfg = nc._parse_config(raw)
        nc._validate_campaign(cfg)
        nc._validate_v4(cfg, tuple(expand_runs(cfg)))


def test_replacement_seeds_are_unused_elsewhere() -> None:
    used = {s for cid in nc.V4_CAMPAIGNS if cid != REPL for s in nc.V4_CAMPAIGNS[cid][0]}
    assert not set(nc.V4_REPLACEMENT_SEEDS) & (used | set(nc.V4_RESERVE_SEEDS) | set(QUALIFICATION_SEEDS))


def test_replacement_is_a_release_campaign_and_not_part_of_the_main_run_table() -> None:
    assert REPL in rel.V4_RELEASE_CAMPAIGNS
    assert f"configs/{REPL}.toml" in rel.REQUIRED_RELEASE_SOURCE_FILES
    main = load_campaign(CONFIGS / "nvidia-campaign-v4-main.toml")
    assert all(r.replicate_seed not in (127, 131, 137) for r in expand_runs(main))
    assert nc.V4_MAIN_RUNS == 122


# ---- the DEV ledger and the run-limits tool ---------------------------------------------------------


def _dev_ledger(root: Path, runs: dict[str, tuple[str, str | None]], *, extra_attempts: dict | None = None) -> Path:
    """A DEV campaign ledger: every OPEN-DEV SELECTION run of the DEV table COMPLETE, then ``runs`` overrides."""
    entries: dict[str, dict] = {}
    for run in expand_runs(load_campaign(CONFIGS / f"{DEV}.toml")):
        entries[run.run_id] = {"run_id": run.run_id, "model_id": run.model_id, "replicate_seed": run.replicate_seed,
                               "stage": run.stage, "split": run.split.value, "status": "COMPLETE", "reason": None,
                               "bundle_sha256": "a" * 64}
    for run_id, (status, reason) in runs.items():
        entries[run_id] = {**entries[run_id], "status": status, "reason": reason}
        if status != "COMPLETE":
            entries[run_id]["bundle_sha256"] = None
        if extra_attempts and run_id in extra_attempts:
            entries[run_id]["attempts"] = extra_attempts[run_id]
    path = root / DEV / "manifest" / "campaign-ledger.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": "paper1-nvidia-campaign-ledger-v1", "campaign_id": DEV,
                                "state": "CAPTURE_COMPLETE", "authorization_sha256": "b" * 64,
                                "runs": entries}), encoding="utf-8")
    return path


TIMEOUT = ("PARTIAL", "CLIENT_TIMEOUT_CONFIRMED_STOP")


def test_seed_order_follows_the_dev_run_table_order(tmp_path: Path) -> None:
    # reviewer ruling 2026-12-09 Q35: lost runs in DEV run-table order, not in the order the operator types
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO040", 47): TIMEOUT, _lost("RHO092", 79): TIMEOUT})
    first = cmds.name_next_replacement(tmp_path, _lost("RHO040", 47))
    second = cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))
    third = cmds.name_next_replacement(tmp_path, _lost("RHO092", 79))
    assert [e["seed"] for e in (first, second, third)] == [127, 131, 137]
    assert first["replacement_run_id"] == _repl("RHO040", 127)
    assert third["replacement_run_id"] == _repl("RHO092", 137)
    body = json.loads((tmp_path / REPL / cmds.REPLACEMENT_SELECTION_NAME).read_text(encoding="utf-8"))
    assert body["schema"] == cmds.REPLACEMENT_SELECTION_SCHEMA
    assert [(e["lost_run_id"], e["seed"]) for e in body["replacements"]] == [
        (_lost("RHO040", 47), 127), (_lost("RHO075", 61), 131), (_lost("RHO092", 79), 137)]


def test_one_replacement_per_lost_run(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT})
    cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))
    with pytest.raises(ValueError, match="MAX_REPLACEMENTS_PER_LOST_RUN"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))


def test_a_run_lost_before_measurement_is_refused_l5_applies(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): ("FAILED", "WARMUP_TIMEOUT")},
                extra_attempts={_lost("RHO075", 61): [{"attempt": 1}, {"attempt": 2}]})
    with pytest.raises(ValueError, match="REPLACEMENT_LOST_BEFORE_MEASUREMENT.*L5"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))


@pytest.mark.parametrize(("status", "reason"), [("PARTIAL", "INSUFFICIENT_COMPLETIONS"), ("COMPLETE", None)])
def test_only_a_client_timeout_loss_is_replaced(tmp_path: Path, status: str, reason: str | None) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): (status, reason)})
    with pytest.raises(ValueError, match="REPLACEMENT_NOT_A_CLIENT_TIMEOUT_LOSS"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))


@pytest.mark.parametrize(
    "run_id",
    [
        "nvidia-campaign-v4-final-main7b-E3-MIX075-NATURAL_EOS-seed11",  # FINAL: never replaced (§6.1 c)
        f"{DEV}-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11",  # TRAIN: the top-up applies (§6.1 b)
        f"{DEV}-main7b-CL-MIX1-K16-S-NATURAL_EOS-seed47",  # SELECTION but not OPEN-DEV
        _repl("RHO075", 127),  # a lost replacement is accepted, not replaced
    ],
)
def test_runs_outside_open_dev_selection_are_never_replaced(tmp_path: Path, run_id: str) -> None:
    _dev_ledger(tmp_path, {})
    with pytest.raises(ValueError, match="REPLACEMENT_RUN_NOT_ELIGIBLE"):
        cmds.name_next_replacement(tmp_path, run_id)


def test_final_is_never_replaced_message_cites_record_1_6_1_c(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {})
    with pytest.raises(ValueError, match=r"§6.1 \(c\)"):
        cmds.name_next_replacement(tmp_path, "nvidia-campaign-v4-final-main7b-E3-MIX075-NATURAL_EOS-seed11")


def test_refused_before_dev_is_complete(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO040", 79): ("PLANNED_NOT_STARTED", None)})
    with pytest.raises(ValueError, match="REPLACEMENT_BEFORE_DEV_COMPLETE"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))


def test_refused_while_an_l5_rerun_is_still_due(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO040", 79): ("FAILED", "WARMUP_TIMEOUT")})
    with pytest.raises(ValueError, match="REPLACEMENT_BEFORE_DEV_COMPLETE"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))


def test_refused_without_a_dev_ledger(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="REPLACEMENT_BEFORE_DEV_COMPLETE"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))


@pytest.mark.parametrize(
    "marker",
    [
        "nvidia-campaign-v4-dev-topup/manifest/topup-selection.json",
        "nvidia-campaign-v4-dev-topup/manifest/campaign-ledger.json",
        "nvidia-campaign-v4-final/qualification/scenario-freeze.json",
        "nvidia-campaign-v4-final/sealed-final/run-a/bundle.json",
    ],
)
def test_refused_after_the_pre_final_gate(tmp_path: Path, marker: str) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT})
    path = tmp_path / marker
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="REPLACEMENT_AFTER_PRE_FINAL_GATE"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))
    assert cmds.v4_replacement_window_refusal(tmp_path / REPL) is not None


def test_refused_once_the_replacement_collect_has_started(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO040", 47): TIMEOUT})
    cmds.name_next_replacement(tmp_path, _lost("RHO040", 47))  # first in DEV run-table order (Q35)
    ledger = tmp_path / REPL / "manifest" / "campaign-ledger.json"
    ledger.write_text(json.dumps({"runs": {_repl("RHO040", 127): {"status": "COMPLETE"}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="REPLACEMENT_SELECTION_CLOSED"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))


# ---- collect gates ---------------------------------------------------------------------------------------


def _ordered() -> list:
    return list(expand_runs(load_campaign(REPL_TOML)))


def test_collect_runs_only_the_named_replacements(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO092", 47): TIMEOUT})
    cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))  # DEV run-table order (Q35)
    cmds.name_next_replacement(tmp_path, _lost("RHO092", 47))
    refusal, runs = cmds.v4_replacement_selection(tmp_path / REPL, _ordered(), None)
    assert refusal is None
    assert sorted(r.run_id for r in runs) == sorted([_repl("RHO075", 127), _repl("RHO092", 131)])


def test_collect_needs_a_selection(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {})
    refusal, runs = cmds.v4_replacement_selection(tmp_path / REPL, _ordered(), None)
    assert refusal is not None and "REPLACEMENT_SELECTION_MISSING" in refusal and runs == []


def _write_selection(campaign_dir: Path, entries: list[dict]) -> None:
    path = campaign_dir / cmds.REPLACEMENT_SELECTION_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": cmds.REPLACEMENT_SELECTION_SCHEMA, "replacements": entries}),
                    encoding="utf-8")


def _entry(cell: str, lost_seed: int, seed: int) -> dict:
    return {"lost_run_id": _lost(cell, lost_seed), "lost_reason": "CLIENT_TIMEOUT_CONFIRMED_STOP",
            "stage": "OPEN-DEV", "cell_id": cell, "seed": seed, "replacement_run_id": _repl(cell, seed)}


@pytest.mark.parametrize(
    ("entries", "reason"),
    [
        ([], "REPLACEMENT_SELECTION_EMPTY"),
        ([_entry("RHO075", 61, 131)], "REPLACEMENT_SEED_ORDER"),
        ([_entry("RHO075", 61, 127), _entry("RHO075", 61, 131)], "MAX_REPLACEMENTS_PER_LOST_RUN"),
        ([{**_entry("RHO075", 61, 127), "cell_id": "RHO040"}], "REPLACEMENT_CELL_MISMATCH"),
        ([_entry("RHO040", 47, 127)], "REPLACEMENT_NOT_A_CLIENT_TIMEOUT_LOSS"),
    ],
)
def test_selection_refusals(tmp_path: Path, entries: list[dict], reason: str) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT})
    _write_selection(tmp_path / REPL, entries)
    refusal, runs = cmds.v4_replacement_selection(tmp_path / REPL, _ordered(), None)
    assert refusal is not None and reason in refusal and runs == []


def test_resume_needs_the_same_selection(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT})
    cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))
    ok, runs = cmds.v4_replacement_selection(tmp_path / REPL, _ordered(), {_repl("RHO075", 127)})
    assert ok is None and [r.run_id for r in runs] == [_repl("RHO075", 127)]
    refusal, runs = cmds.v4_replacement_selection(tmp_path / REPL, _ordered(), {_repl("RHO075", 127), "x"})
    assert refusal is not None and "REPLACEMENT_SELECTION_CHANGED" in refusal and runs == []


def test_a_lost_replacement_is_accepted_and_reported(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO040", 47): TIMEOUT})
    cmds.name_next_replacement(tmp_path, _lost("RHO040", 47))  # DEV run-table order (Q35)
    cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))
    ledger = tmp_path / REPL / "manifest" / "campaign-ledger.json"
    ledger.write_text(json.dumps({"runs": {
        _repl("RHO075", 131): {"status": "PARTIAL", "reason": "CLIENT_TIMEOUT_CONFIRMED_STOP"},
        _repl("RHO040", 127): {"status": "COMPLETE", "reason": None},
    }}), encoding="utf-8")
    report = cmds.v4_replacement_report(tmp_path)
    by_lost = {e["lost_run_id"]: e for e in report["replacements"]}
    lost = by_lost[_lost("RHO075", 61)]
    assert lost["outcome"] == cmds.REPLACEMENT_LOST_ACCEPTED
    assert lost["cell_runs_present"] == 2 and lost["cell_runs_planned"] == 3
    assert by_lost[_lost("RHO040", 47)]["outcome"] == cmds.REPLACEMENT_COMPLETE
    assert report["replacement_of"] == {_repl("RHO040", 127): _lost("RHO040", 47)}
    # the lost replacement is never replaced itself
    with pytest.raises(ValueError, match="REPLACEMENT_RUN_NOT_ELIGIBLE"):
        cmds.name_next_replacement(tmp_path, _repl("RHO075", 131))


def test_replacement_estimate_is_refused_and_it_uses_the_dev_calibration() -> None:
    cfg = load_campaign(REPL_TOML)
    refusal, models = cmds.v4_estimate_models(REPL, cfg)
    assert models is None and refusal is not None and "DEV calibration" in refusal
    assert cmds.v4_two_campaign_calibration(REPL, cfg, "DEVELOPMENT")


def test_replacement_gates_are_wired_into_freeze_collect_and_qualify() -> None:
    freeze_src = inspect.getsource(cmds._run_freeze_cmd)
    collect_src = inspect.getsource(cmds._run_collect_cmd)
    candidate_src = inspect.getsource(cmds.prepare_candidate_main_manifest)
    assert "v4_replacement_window_refusal" in freeze_src
    assert "v4_replacement_window_refusal" in collect_src and "v4_replacement_selection" in collect_src
    assert "is_v4_replacement_campaign" in candidate_src
    assert cmds.per_model_start_role(REPL) == "REPLACEMENT"


# ---- own start check (top-up rule, record 1 §9; note line 7 applied by analogy: a choice, reported) --------


def _start_entry(replicate: int, seed: int, mu: float) -> dict:
    return {"replicate": replicate, "seed": seed, "status": cq.STATUS_RESOLVED, "reason": None,
            "qualification_completions": 1600, "mu16_rps": mu}


def _replacement_report(mu: float) -> dict:
    entries = [_start_entry(i, s, mu) for i, s in enumerate(cq.QUALIFICATION_SEEDS, start=1)]
    opening = {"lambda_cap_hat_rps": 10.0,
               "replicates": [{"seed": s, "mu16_rps": 10.0} for s in cq.QUALIFICATION_SEEDS]}
    return cq.build_replacement_start_check_report(
        model_id="main7b", opening=opening, opening_sha256="a" * 64, entries=entries,
        aggregate=cq.aggregate_replicates(entries, qualification_completions=1600), qualification_completions=1600,
        replacements=[{"lost_run_id": _lost("RHO075", 61), "replacement_run_id": _repl("RHO075", 127)}])


def test_replacement_start_check_report_and_5_percent_rule() -> None:
    assert cq.start_check_report_name("REPLACEMENT", "main7b") == "replacement-start-capacity-main7b.json"
    rep = _replacement_report(10.51)
    assert rep["schema"] == cq.REPLACEMENT_START_REPORT_SCHEMA and rep["campaign_role"] == "REPLACEMENT"
    assert rep["ratio"] == pytest.approx(1.051) and rep["threshold"] == cq.FINAL_START_STOP_ABOVE
    assert rep["replacement_collect_may_start"] is False and "final_block_may_start" not in rep
    assert rep["decision"] == cq.REPLACEMENT_START_NOT_COLLECTED
    # not collected: each lost run stays lost, its cell is accepted with fewer runs and reported (§6.1 a)
    assert rep["replacements"][0]["status"] == cq.REPLACEMENT_LOST_RUN_ACCEPTED_FEWER_RUNS
    rep = _replacement_report(10.49)
    assert rep["replacement_collect_may_start"] is True and rep["decision"] == cq.FINAL_START_CONTINUE
    assert rep["replacements"][0]["status"] == cq.REPLACEMENT_MAY_COLLECT


def test_replacement_block_gate_reads_its_own_report(tmp_path: Path) -> None:
    camp = tmp_path / REPL
    (camp / "qualification").mkdir(parents=True)
    refusal = cmds.per_model_block_refusal(camp, "REPLACEMENT", "main7b")
    assert refusal is not None and "replacement-start-capacity-main7b.json" in refusal
    (camp / "qualification" / "replacement-start-capacity-main7b.json").write_text(
        json.dumps(_replacement_report(10.51)), encoding="utf-8")
    refusal = cmds.per_model_block_refusal(camp, "REPLACEMENT", "main7b")
    assert refusal is not None and "REPLACEMENT_START_NOT_COLLECTED" in refusal


def test_tool_subcommands_exist() -> None:
    import importlib.util

    script = ROOT / "environment" / "nvidia" / "prepare-operator-inputs.py"
    spec = importlib.util.spec_from_file_location("poi_i3", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    parser = mod.build_parser()
    args = parser.parse_args(["name-replacement", "--root", "/r", "--lost-run", "x"])
    assert args.mode == "name-replacement"
    args = parser.parse_args(["replacement-report", "--root", "/r"])
    assert args.mode == "replacement-report"
    assert REPL in mod.SOURCE_PREFLIGHT_TARGETS and REPL in mod.CALIBRATION_COPY_SOURCES
    assert REPL in mod.DEV_FREEZE_TARGETS


# ---- through the freeze command (three-campaign fixture: DEV, DEV-3B, then the replacement) ----------------


def _seated_replacement(tmp_path: Path):
    from tests.v4_three_campaign_fixture import ThreeCampaigns

    camps = ThreeCampaigns(tmp_path / "three-campaigns")
    camps.build_dev()
    camps.build_dev3b()
    return camps, camps.build_dev_contingent(REPL)


def test_replacement_freeze_equals_the_dev_freezes(tmp_path: Path) -> None:
    camps, repl_dir = _seated_replacement(tmp_path)
    assert camps.freeze(REPL) == 0
    frozen = json.loads((repl_dir / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    dev = json.loads((camps.dir(DEV) / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    assert frozen["capacities_rps"]["main7b"] == dev["capacities_rps"]["main7b"]
    assert frozen["capacity_provenance"]["main7b"]["source_campaign_id"] == DEV


def test_replacement_freeze_is_refused_when_its_calibration_is_not_the_dev_one(tmp_path: Path) -> None:
    camps, _ = _seated_replacement(tmp_path)
    camps.calibrate(REPL, "main7b", config_sha256=camps.config_sha256[DEV])  # own CAP-CAL
    with pytest.raises(ValueError, match="differs from the DEV|preflight|runtime_sha256"):
        camps.candidate(REPL)


def test_replacement_freeze_command_is_refused_after_the_pre_final_gate(tmp_path: Path, capsys) -> None:
    camps, _ = _seated_replacement(tmp_path)
    marker = camps.dir("nvidia-campaign-v4-dev-topup") / "manifest" / "topup-selection.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("{}", encoding="utf-8")
    assert camps.freeze(REPL) == 2
    assert "REPLACEMENT_AFTER_PRE_FINAL_GATE" in capsys.readouterr().err


# ---- qualify --model on the replacement campaign (the top-up rule; a choice, reported) ---------------------


def test_replacement_qualify_model_writes_its_report_and_opens_the_block(tmp_path: Path, capsys) -> None:
    from tests.test_final_start_per_model_qualify import _qualify_model, _seat
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path, REPL)
    _dev_ledger(seeded.root, {_lost("RHO092", 79): TIMEOUT})
    cmds.name_next_replacement(seeded.root, _lost("RHO092", 79))
    runner = _SyntheticRunner()
    assert _qualify_model(seeded, camp, toml, auth, "external3b", capacity_qualification_runner=runner) == 2
    assert "REPLACEMENT_MODEL_HAS_NO_RUN" in capsys.readouterr().err and not runner.requests
    assert _qualify_model(seeded, camp, toml, auth, "main7b", capacity_qualification_runner=runner) == 0, \
        capsys.readouterr().err
    assert "REPLACEMENT_START_CHECK_WRITTEN" in capsys.readouterr().out
    rep = json.loads((camp / "qualification" / "replacement-start-capacity-main7b.json").read_text(encoding="utf-8"))
    assert rep["schema"] == cq.REPLACEMENT_START_REPORT_SCHEMA and rep["replacement_collect_may_start"] is True
    assert rep["replacements"] == [{"lost_run_id": _lost("RHO092", 79), "replacement_run_id": _repl("RHO092", 127),
                                    "status": cq.REPLACEMENT_MAY_COLLECT}]
    assert [(r.model_id, r.seed) for r in runner.requests] == [("main7b", 1101), ("main7b", 1102)]
    assert cmds.per_model_block_refusal(camp, "REPLACEMENT", "main7b") is None


def test_replacement_qualify_model_needs_a_valid_selection(tmp_path: Path, capsys) -> None:
    from tests.test_final_start_per_model_qualify import _qualify_model, _seat
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat(tmp_path, REPL)
    runner = _SyntheticRunner()
    assert _qualify_model(seeded, camp, toml, auth, "main7b", capacity_qualification_runner=runner) == 2
    assert "REPLACEMENT_SELECTION_REFUSED" in capsys.readouterr().err and not runner.requests
