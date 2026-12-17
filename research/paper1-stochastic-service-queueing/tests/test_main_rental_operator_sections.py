"""Every command line of the main-rental operator sections parses with the parser that runs it (OG brief item 2).

``docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md``: the ``bash`` blocks hold ``paper1ctl``
lines (``nvidia_commands._build_parser``), ``python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}"`` lines
(``prepare-operator-inputs.py build_parser``) and ``python -m analysis.main.pipeline_v4`` lines (``_parser``).
Shell variables become a placeholder: ``*_S`` / ``*_USD`` / ``*RATE`` -> ``1``, anything else -> a path."""

from __future__ import annotations

import argparse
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
    from analysis.adapter import __main__ as adapter_cli
    from analysis.preregistered import (
        coverage_gates_v4,
        h1b_scv1,
        sealed_final,
        train_only_report_v4,
        wp5_attest,
        wp5_gates,
    )

    return {"analysis.preregistered.coverage_gates_v4": coverage_gates_v4._parser,  # reviewer round-17 item 64
            "analysis.preregistered.h1b_scv1": h1b_scv1._parser,
            "analysis.preregistered.wp5_attest": wp5_attest._parser,
            "analysis.preregistered.train_only_report_v4": train_only_report_v4._parser,
            "analysis.preregistered.wp5_gates": wp5_gates._parser,
            # reviewer round-19 ruling item 68: the sealed-FINAL digest and the production schedule hashes (C.3)
            "analysis.preregistered.sealed_final": sealed_final._parser,
            "analysis.adapter": adapter_cli._parser}


_MAC_PARSERS = _mac_parsers()


def _parse(line: str):
    if line.startswith("paper1ctl "):
        return "paper1ctl", cmds._build_parser().parse_args(shlex.split(_substitute(line))[1:])
    if line.startswith(f"python3 {PREP} "):
        return "prep", _prep_parser().parse_args(shlex.split(_substitute(line))[2:])
    if line.startswith("python -m analysis.main.pipeline_v4 "):
        return "pipeline_v4", pipeline_v4._parser().parse_args(shlex.split(_substitute(line))[3:])
    # reviewer round-17 ruling item 62 (F1): the closing scope's install and signature (section C)
    if line.startswith("python3 -c ") and "install_active_stage_manifest" in line:
        argv = shlex.split(_substitute(line))
        assert len(argv) == 8 and argv[3] == "/placeholder/PAPER1_PREPARE_INPUTS_SCRIPT", line[:120]
        return "install", argparse.Namespace(mode="install", campaign_dir=argv[4], campaign=argv[5],
                                             stage_scope=argv[6], candidate_stage_manifest=argv[7])
    if line.startswith("p1_sign_auth "):
        argv = shlex.split(_substitute(line))
        assert len(argv) == 4, line[:120]
        return "sign", argparse.Namespace(mode="sign", request=argv[1], authorization=argv[2], signer=argv[3])
    # reviewer round 36 C.9 (gap S1): the main approvals (sign helpers ``p1_sign_approvals``), the L6 collect cap
    # (``mr_checks.py l6-cap``, its JSON answer redirected to a file) and the operator's cost approval (section I, C)
    if line.startswith("p1_sign_approvals "):
        argv = shlex.split(_substitute(line))
        assert len(argv) == 5, line[:120]
        return "sign-approvals", argparse.Namespace(mode="sign-approvals", request=argv[1], approvals=argv[2],
                                                    researcher=argv[3], supervisor=argv[4])
    if "/mr_checks.py l6-cap " in line:
        argv = shlex.split(_substitute(line))
        assert argv[1].endswith("/mr_checks.py") and argv[2] == "l6-cap" and argv[-2] == ">", line[:120]
        return "l6", argparse.Namespace(mode="l6-cap", argv=argv[3:-2], estimate=argv[3], table_cap_h=float(argv[4]),
                                        ceiling_h=float(argv[5]), out=argv[-1])
    if line.startswith("python3 -c ") and "paper1-nvidia-cost-approval-v1" in line:
        argv = shlex.split(_substitute(line))
        assert len(argv) in (7, 9), line[:120]  # <out> <campaign> <signer> then the l6-cap JSON, or s / USD / rate
        return "cost", argparse.Namespace(mode="cost-approval", cost_approval=argv[3], campaign=argv[4],
                                          signer=argv[5], l6=argv[6] if len(argv) == 7 else None)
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
    # reviewer round 36 C.9 (gap S1): DEV / DEV-3B estimate, the L6 cap, the cost approval, the main approvals
    assert "estimate" in seen["paper1ctl"] and {"install-e3-sizes", "copy-calibration"} <= seen["prep"]
    assert {"sign-approvals", "l6", "cost"} <= set(seen)


_ONE_MODEL_CAMPAIGNS = ("nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b")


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
        if a.subcommand == "collect" and str(a.root) == "/workspace/rehearsal":
            # round-20 ruling C.0 (a): the DEV rehearsal (D.1) only; no spool (a rehearsal is exempt and must not
            # write into DEV's spool), no --model (DEV is 7B only, as pilot 2's C8R3)
            assert a.campaign == "nvidia-campaign-v4-dev" and a.spool_dir is None and a.model is None, lines[k]
            continue
        if a.subcommand == "collect" and a.campaign in _ONE_MODEL_CAMPAIGNS:
            # round 36 C.9 (section I): DEV and DEV-3B hold one model; ``--model`` is refused there
            # (``COLLECT_MODEL_NOT_APPLICABLE``), the spool is required as for every v4 collect
            assert a.model is None and a.spool_dir is not None and a.spool_dir.name == a.campaign, lines[k]
            continue
        if a.subcommand == "collect":
            assert a.model is not None and a.spool_dir is not None, lines[k]
            assert a.spool_dir.name == a.campaign
    # the qualify / collect / closing-check order of FINAL (round 36 C.9 added its preflight, freeze, stop-owned and
    # export lines; the per-model order below is unchanged)
    final = [(a.subcommand, getattr(a, "model", None)) for a in parsed if a.campaign == "nvidia-campaign-v4-final"
             and a.subcommand in ("qualify", "collect", "closing-check")]
    assert final == [("qualify", None), ("qualify", "main7b"), ("collect", "main7b"),
                     ("qualify", "external3b"), ("collect", "external3b"), ("closing-check", None)]
    repl = [(a.subcommand, getattr(a, "model", None)) for a in parsed if a.campaign == nc.V4_REPLACEMENT_CAMPAIGN_ID]
    assert repl.index(("qualify", None)) < repl.index(("freeze", None)) < repl.index(("qualify", "main7b"))
    assert ("qualify", "external3b") not in repl and ("estimate", None) not in repl
    # estimate is refused for FINAL, the replacement and the top-up; only DEV and DEV-3B (section I) run it
    assert {a.campaign for a in parsed if a.subcommand == "estimate"} == set(_ONE_MODEL_CAMPAIGNS)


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
            if Path(str(getattr(args, "campaign_dir", ""))).name == "nvidia-campaign-v4-dev-3b":
                continue  # the 3B lines of C.4 (round-19 item 68): 3B has no replacement campaign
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
    from paper1 import (
        nvidia_campaign as camp,  # section F (ruling 2026-12-14 item 53): ALREADY_RESOLVED
    )
    from paper1 import (
        nvidia_feasibility as feas,  # section G (round-24 ruling B.1): the L6 and timing-source names
    )
    from paper1 import (
        nvidia_rehearsal as reh,  # section D.1 (round-20 ruling C.0 (a)): the rehearsal refusals
    )

    code = "".join(inspect.getsource(m) for m in (cmds, cq, nc, rep, pipeline_v4, wp5_attest, train_only_report_v4,
                                                    camp, reh, feas))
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
    attest = {a.gate: (k, a) for k, kind, a in parsed if kind == "wp5_attest" and a.gate != "G1-3B"}
    assert sorted(attest) == ["G1", "G3", "G4", "G6", "G7"]
    # round-19 item 68: G1-3B is the C.4 line, after the 7B freeze and before freeze-3b
    (k_g13,) = [k for k, kind, a in parsed if kind == "wp5_attest" and a.gate == "G1-3B"]
    (k_f3,) = [k for k, kind, a in parsed if kind == "pipeline_v4" and a.cmd == "freeze-3b"]
    (k_f7,) = [k for k, kind, a in parsed if kind == "pipeline_v4" and a.cmd == "freeze"]
    assert k_f7 < k_g13 < k_f3
    (k_report,) = [k for k, kind, _a in parsed if kind == "train_only_report_v4"]
    (k_gates, gates) = next((k, a) for k, kind, a in parsed if kind == "wp5_gates")
    assert max(k for k, _a in attest.values()) < k_gates and k_report < k_gates
    for flag, gate in (("g1", "G1"), ("g3_dry_run", "G3"), ("g4", "G4"), ("g6", "G6"), ("g7", "G7")):
        assert getattr(gates, flag) == attest[gate][1].out
    last_final = max(k for k, kind, a in parsed if kind == "paper1ctl" and a.campaign == "nvidia-campaign-v4-final")
    assert last_final < min(k for k, _a in attest.values())
    text = DOC.read_text(encoding="utf-8")
    assert "STOP_AND_ASK_BEFORE_FREEZE" in text and "--g1-3b" in text and "G1_3B_NOT_PASSED" in text


# Reviewer ruling 2026-12-14 items 53 and 54 (1): the two shell checks of the sheet (``sh`` blocks) run as written.


def _sh_blocks() -> list[str]:
    return [b.strip() for b in _blocks("sh")]


def test_the_resolution_count_line_counts_v1_and_v2_records(tmp_path: Path) -> None:
    import subprocess

    (line,) = [b for b in _sh_blocks() if b.startswith("find ")]
    man = tmp_path / "nvidia-campaign-v4-dev" / "manifest"
    (man / "unconfirmed-stop-resolutions").mkdir(parents=True)
    env = {"PATH": "/usr/bin:/bin", "PAPER1_REMOTE_CAMPAIGN_ROOT": str(tmp_path), "CID": "nvidia-campaign-v4-dev"}

    def count() -> int:
        return int(subprocess.run(["sh", "-c", line], env=env, capture_output=True, text=True, check=True).stdout)

    (man / "campaign-ledger.json").write_text("{}")
    assert count() == 0
    (man / "unconfirmed-stop-resolutions" / "1.json").write_text("{}")
    assert count() == 1
    (man / "unconfirmed-stop-resolution.json").write_text("{}")  # the v1 (rental-1) record counts too
    (man / "unconfirmed-stop-resolutions" / "2.json").write_text("{}")
    assert count() == 3
    assert "stop and wait for the researcher" in DOC.read_text(encoding="utf-8")


def test_the_admission_defect_check_reads_the_inventory_and_fails_on_defects(tmp_path: Path) -> None:
    import io
    import subprocess
    import sys
    import tarfile

    (line,) = [b for b in _sh_blocks() if b.startswith("python3 -c ")]
    line = line.replace("python3 ", f"{sys.executable} ", 1)

    def archive(defects: list[str]) -> Path:
        d = tmp_path / f"exp-{len(defects)}"
        d.mkdir()
        inv = json.dumps({"schema_version": "paper1-nvidia-export-inventory-v1",
                          "admission_evidence_defects": defects}).encode()
        with tarfile.open(d / "nvidia-campaign-v4-dev.tar", "w") as tf:
            info = tarfile.TarInfo("manifest/export-inventory.json")
            info.size = len(inv)
            tf.addfile(info, io.BytesIO(inv))
        return d

    import os

    for defects, rc in (([], 0), (["ADMISSION_SESSION_UNSEALED:logs/admission/a.jsonl"], 1)):
        env = {**os.environ, "MR_EXPORT_DIR": str(archive(defects)), "CID": "nvidia-campaign-v4-dev",
               "PYTHONPATH": os.pathsep.join([str(REPO / "src"), os.environ.get("PYTHONPATH", "")])}
        done = subprocess.run(["sh", "-c", line], env=env, capture_output=True, text=True, check=False)
        assert done.returncode == rc, done.stderr
        assert done.stdout.startswith(f"admission_evidence_defects: {len(defects)}")
        assert all(d in done.stdout for d in defects)


def test_the_train_only_report_runs_before_evaluate_and_does_not_hold_the_freeze() -> None:
    """Reviewer ruling 2026-12-14 item 51: the report starts in the while-rented group (after the pre-FINAL gate and
    the top-up), with --workers; evaluate comes after it (and after the freezes); freeze does not wait for it."""
    lines = _command_lines()
    parsed = [(k, *_parse(ln)) for k, ln in enumerate(lines)]
    (k_report, report) = next((k, a) for k, kind, a in parsed if kind == "train_only_report_v4")
    assert report.workers > 1 and report.topup_campaign_dir is not None
    (k_eval,) = [k for k, kind, a in parsed if kind == "pipeline_v4" and a.cmd == "evaluate"]
    freezes = [k for k, kind, a in parsed if kind == "pipeline_v4" and a.cmd == "freeze"]
    assert k_report < k_eval and max(freezes) < k_eval
    text = DOC.read_text(encoding="utf-8")
    assert "`freeze` does not wait for it" in text and "test -s \"${MR_RESULTS}/gap1-6b-train-report.json\"" in text


# Reviewer round-20 ruling B.1: the C.3 sh line sets MR_FINAL_WORKLOAD_MANIFEST_SHA256 from the FINAL copy's inventory
# entry for workload/manifest.json (never a re-hash) and stops when the entry is missing; schedule-hashes takes it.


def test_the_schedule_hashes_digest_comes_from_the_final_inventory_entry(tmp_path: Path) -> None:
    import hashlib
    import os
    import subprocess
    import sys

    (line,) = [b for b in _sh_blocks() if b.startswith("MR_FINAL_WORKLOAD_MANIFEST_SHA256=")]
    line = line.replace("$(python3 ", f"$({sys.executable} ", 1)
    final = tmp_path / "nvidia-campaign-v4-final"
    (final / "manifest").mkdir(parents=True)
    (final / "workload").mkdir()
    (final / "workload" / "manifest.json").write_text("{}", encoding="utf-8")

    def run(files: dict) -> subprocess.CompletedProcess:
        (final / "manifest" / "export-inventory.json").write_text(json.dumps({"files": files}), encoding="utf-8")
        env = {**os.environ, "MR_COPIES": str(tmp_path)}
        return subprocess.run(["sh", "-c", line + '\nprintf "value=%s\\n" "${MR_FINAL_WORKLOAD_MANIFEST_SHA256:-}"'],
                              env=env, capture_output=True, text=True, check=False)

    entry = "b" * 64
    assert entry != hashlib.sha256(b"{}").hexdigest()
    done = run({"workload/manifest.json": {"sha256": entry}})
    assert f"MR_FINAL_WORKLOAD_MANIFEST_SHA256={entry}" in done.stdout and f"value={entry}" in done.stdout
    assert "STOP" not in done.stdout
    for files in ({}, {"workload/manifest.json": {"bytes": 2}}):
        done = run(files)
        assert "STOP: no workload/manifest.json entry" in done.stdout and "value=\n" in done.stdout
        assert "FINAL_WORKLOAD_MANIFEST_NOT_IN_INVENTORY" in done.stderr
    text = DOC.read_text(encoding="utf-8")
    sched = next(ln for ln in _command_lines() if ln.startswith("python -m analysis.adapter schedule-hashes "))
    assert '--expected-asset-manifest-sha256 "${MR_FINAL_WORKLOAD_MANIFEST_SHA256}"' in sched
    assert text.index("MR_FINAL_WORKLOAD_MANIFEST_SHA256=$(") < text.index(sched)
