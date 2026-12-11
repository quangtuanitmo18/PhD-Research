"""Every command line of the main-rental operator sections parses with the parser that runs it (OG brief item 2).

``docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md``: the ``bash`` blocks hold ``paper1ctl``
lines (``nvidia_commands._build_parser``), ``python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}"`` lines
(``prepare-operator-inputs.py build_parser``) and ``python -m analysis.main.pipeline_v4`` lines (``_parser``).
Shell variables become a placeholder: ``*_S`` / ``*_USD`` / ``*RATE`` -> ``1``, anything else -> a path."""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
from pathlib import Path

import pytest

from analysis.main import pipeline_v4
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_contract as nc

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "plans" / "2026-12-09-paper1-main-rental-operator-sections-plan.md"
PREP = '"${PAPER1_PREPARE_INPUTS_SCRIPT}"'


def _prep_parser():
    spec = importlib.util.spec_from_file_location("poi_og", REPO / "environment" / "nvidia" / "prepare-operator-inputs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.build_parser()


def _blocks(lang: str) -> list[str]:
    return re.findall(rf"```{lang}\n(.*?)```", DOC.read_text(encoding="utf-8"), flags=re.DOTALL)


def _command_lines() -> list[str]:
    lines = []
    for block in _blocks("bash"):
        for raw in block.replace("\\\n", " ").splitlines():
            line = raw.strip()
            if line and not line.startswith("#"):
                lines.append(line)
    return lines


def _substitute(line: str) -> str:
    def value(m: re.Match[str]) -> str:
        name = m.group(1)
        return "1" if name.endswith(("_S", "_USD", "RATE")) else f"/placeholder/{name}"

    return re.sub(r"\$\{([A-Z0-9_]+)\}", value, line)


def _mac_parsers() -> dict:
    from analysis.preregistered import train_only_report_v4, wp5_attest, wp5_gates

    return {"analysis.preregistered.wp5_attest": wp5_attest._parser,
            "analysis.preregistered.train_only_report_v4": train_only_report_v4._parser,
            "analysis.preregistered.wp5_gates": wp5_gates._parser}


_MAC_PARSERS = _mac_parsers()


def _parse(line: str):
    if line.startswith("paper1ctl "):
        return "paper1ctl", cmds._build_parser().parse_args(shlex.split(_substitute(line))[1:])
    if line.startswith(f"python3 {PREP} "):
        return "prep", _prep_parser().parse_args(shlex.split(_substitute(line))[2:])
    if line.startswith("python -m analysis.main.pipeline_v4 "):
        return "pipeline_v4", pipeline_v4._parser().parse_args(shlex.split(_substitute(line))[3:])
    # reviewer ruling 2026-12-11 round 11 point 4 / round 13: the after-pod group (section E.2)
    for module, parser in _MAC_PARSERS.items():
        if line.startswith(f"python -m {module} "):
            return module.rsplit(".", 1)[1], parser().parse_args(shlex.split(_substitute(line))[3:])
    raise AssertionError(f"not a command the sections may cite: {line[:120]}")


def test_every_command_line_parses() -> None:
    lines = _command_lines()
    assert len(lines) >= 40
    seen: dict[str, set[str]] = {}
    for line in lines:
        kind, args = _parse(line)
        sub = getattr(args, "subcommand", None) or getattr(args, "mode", None) or getattr(args, "cmd", None)
        seen.setdefault(kind, set()).add(str(sub))
    assert {"name-replacement", "replacement-report", "copy-calibration", "source-preflights",
            "name-dev-scenario-freezes", "init-campaign", "stage", "candidate-main"} <= seen["prep"]
    assert {"preflight", "qualify", "freeze", "collect", "stop-owned", "verify", "export",
            "closing-check"} <= seen["paper1ctl"]
    assert {"fit-dev", "freeze", "wp5-contract"} <= seen["pipeline_v4"]  # reviewer ruling 2026-12-09 WP5 contract writer


def test_per_model_order_and_flags() -> None:
    lines = [ln for ln in _command_lines() if ln.startswith("paper1ctl ")]
    parsed = [cmds._build_parser().parse_args(shlex.split(_substitute(ln))[1:]) for ln in lines]
    # every per-model qualify names its release (required with --model) and is followed at once by that model's
    # collect in the same campaign
    for k, a in enumerate(parsed):
        if a.subcommand == "qualify" and a.model is not None:
            assert a.release is not None
            nxt = parsed[k + 1]
            assert (nxt.subcommand, nxt.campaign, nxt.model) == ("collect", a.campaign, a.model), lines[k]
        if a.subcommand == "collect":
            assert a.model is not None and a.spool_dir is not None, lines[k]
            assert a.spool_dir.name == a.campaign
    final = [(a.subcommand, getattr(a, "model", None)) for a in parsed if a.campaign == "nvidia-campaign-v4-final"]
    assert final == [("qualify", None), ("qualify", "main7b"), ("collect", "main7b"),
                     ("qualify", "external3b"), ("collect", "external3b"), ("closing-check", None)]
    repl = [(a.subcommand, getattr(a, "model", None)) for a in parsed if a.campaign == nc.V4_REPLACEMENT_CAMPAIGN_ID]
    assert repl.index(("qualify", None)) < repl.index(("freeze", None)) < repl.index(("qualify", "main7b"))
    assert ("qualify", "external3b") not in repl and ("estimate", None) not in repl
    assert not any(a.subcommand == "estimate" for a in parsed)


def test_replacement_order_name_before_init_and_report_after_collect() -> None:
    lines = _command_lines()
    first_name = next(k for k, ln in enumerate(lines) if " name-replacement " in ln)
    repl_init = next(k for k, ln in enumerate(lines) if "init-campaign --campaign nvidia-campaign-v4-dev-replacement" in ln)
    repl_collect = next(k for k, ln in enumerate(lines)
                        if ln.startswith("paper1ctl collect --campaign nvidia-campaign-v4-dev-replacement"))
    report = next(k for k, ln in enumerate(lines) if " replacement-report " in ln)
    assert first_name < repl_init < repl_collect < report


def test_fit_dev_and_freeze_pass_the_replacement() -> None:
    for line in _command_lines():
        if line.startswith("python -m analysis.main.pipeline_v4 "):
            _kind, args = _parse(line)
            assert pipeline_v4._replacement_args(args)["replacement_campaign_dir"] is not None
            assert args.replacement_config.name == f"{nc.V4_REPLACEMENT_CAMPAIGN_ID}.toml"


def test_topup_example_selection_is_accepted(tmp_path: Path) -> None:
    (body_text,) = _blocks("json")
    body = json.loads(body_text)
    camp = tmp_path / nc.V4_TOPUP_CAMPAIGN_ID
    (camp / "manifest").mkdir(parents=True)
    (camp / cmds.TOPUP_SELECTION_NAME).write_text(json.dumps(body), encoding="utf-8")
    cfg = nc.load_campaign(REPO / "configs" / f"{nc.V4_TOPUP_CAMPAIGN_ID}.toml")
    refusal, selected = cmds.v4_topup_selection(camp, list(nc.expand_runs(cfg)), None)
    assert refusal is None and {r.model_id for r in selected} == {"main7b", "external3b"}


@pytest.mark.parametrize("figure", ["3.46 h / 7.57 USD", "1.06 h / 2.31 USD", "0.57 h / 1.24 USD",
                                    "0.47 h / 1.02 USD", "6.63 h / 14.52 USD", "3.92 h / 8.58 USD"])
def test_cost_figures_of_the_rulings_are_cited(figure: str) -> None:
    assert figure in DOC.read_text(encoding="utf-8")


def test_refusal_names_cited_exist_in_the_code() -> None:
    import inspect

    from paper1 import nvidia_capacity_qualification as cq
    from paper1 import nvidia_replacement as rep  # reviewer ruling 2026-12-09 Q42/Q43

    text = DOC.read_text(encoding="utf-8")
    from analysis.preregistered import (  # section E.2 (ruling 2026-12-11)
        train_only_report_v4,
        wp5_attest,
    )

    code = "".join(inspect.getsource(m) for m in (cmds, cq, nc, rep, pipeline_v4, wp5_attest, train_only_report_v4))
    names = {n for n in re.findall(r"`([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)`", text)
             if not n.startswith(("PAPER1_", "MR_"))}  # shell variables of session.env / P1
    assert len(names) >= 20
    missing = sorted(n for n in names if n not in code)
    assert not missing


def test_the_unsupported_branch_line_parses_and_comes_before_the_freeze() -> None:
    """Reviewer ruling 2026-12-10 Q47 (1): the sheet's UNSUPPORTED branch runs ``wp5-contract --unsupported`` to the
    same ``--out`` as the FROZEN write, before the 7B freeze, without a re-sign record."""
    lines = [ln for ln in _command_lines() if ln.startswith("python -m analysis.main.pipeline_v4 ")]
    parsed = [_parse(ln)[1] for ln in lines]
    unsupported = [k for k, a in enumerate(parsed) if a.cmd == "wp5-contract" and a.unsupported]
    assert len(unsupported) == 1
    args = parsed[unsupported[0]]
    assert args.resign_record is None and not args.dry_run
    assert '--out "${MR_RESULTS}/wp5-contract"' in lines[unsupported[0]]
    assert unsupported[0] < next(k for k, a in enumerate(parsed) if a.cmd == "freeze")


def test_after_pod_group_attests_every_gate_file_before_the_wp5_decision() -> None:
    """Reviewer ruling 2026-12-11 round 11 points 1-4: wp5-attest writes the G1, G3 dry-run, G4, G6 and G7 files that
    the WP5 decision reads (same paths), the Gap 1/6B TRAIN-only report runs in the same group, all before the decision,
    the decision before wp5-contract, and the group comes after the FINAL commands (the pod is returned)."""
    lines = _command_lines()
    parsed = [(k, *_parse(ln)) for k, ln in enumerate(lines)]
    attest = {a.gate: (k, a) for k, kind, a in parsed if kind == "wp5_attest"}
    assert sorted(attest) == ["G1", "G3", "G4", "G6", "G7"]
    (k_report,) = [k for k, kind, _a in parsed if kind == "train_only_report_v4"]
    (k_gates, gates) = next((k, a) for k, kind, a in parsed if kind == "wp5_gates")
    assert max(k for k, _a in attest.values()) < k_gates and k_report < k_gates
    for flag, gate in (("g1", "G1"), ("g3_dry_run", "G3"), ("g4", "G4"), ("g6", "G6"), ("g7", "G7")):
        assert getattr(gates, flag) == attest[gate][1].out
    last_final = max(k for k, kind, a in parsed if kind == "paper1ctl" and a.campaign == "nvidia-campaign-v4-final")
    assert last_final < min(k for k, _a in attest.values())
    text = DOC.read_text(encoding="utf-8")
    assert "STOP_AND_ASK_BEFORE_FREEZE" in text and "--g1-3b" in text and "G1_3B_NOT_PASSED" in text
