"""Reviewer round-15 ruling (recorded in the batch plan's round-16 answers), points (b) and (c).

(b) Every command line of the main-rental operator sheet that reads the 7B DEV copy names the same campaign set: the
    DEV copy plus every companion campaign its parser can read (the replacement campaign and the top-up campaign, each
    with its own config copy). A tool without a replacement option (the TRAIN-only report: replacement runs are
    OPEN-DEV SELECTION runs, not TRAIN) is not asked for one.
(c) The operator sheet and the three-campaign rehearsal driver (``tests/t3_fake_vllm/rehearsal_three_campaigns.py``)
    agree: the Mac 7B ``fit-dev`` has the same flags and campaigns, and every pod command the driver issues that the
    sheet also cites uses no flag the sheet does not use for that command.
"""

from __future__ import annotations

import ast
import shlex
from pathlib import Path

from paper1 import nvidia_contract as nc
from tests.test_main_rental_operator_sections import _command_lines, _parse, _substitute

REPO = Path(__file__).resolve().parents[1]
DRIVER = REPO / "tests" / "t3_fake_vllm" / "rehearsal_three_campaigns.py"
DEV = "nvidia-campaign-v4-dev"
COMPANIONS = {  # directory option -> (config option(s), campaign id)
    "replacement_campaign_dir": (("replacement_config", "replacement_campaign_config"), nc.V4_REPLACEMENT_CAMPAIGN_ID),
    "topup_campaign_dir": (("topup_config",), nc.V4_TOPUP_CAMPAIGN_ID),
}


def _reads_dev(args) -> bool:
    for name in ("campaign_dir", "dev_campaign_dir"):
        value = getattr(args, name, None)
        if value is not None and Path(value).name == DEV:
            return True
    return False


def _dev_reading_lines() -> list[tuple[str, str, object]]:
    out = []
    for line in _command_lines():
        if line.startswith(("paper1ctl ", 'python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}"')):
            continue
        kind, args = _parse(line)
        if _reads_dev(args):
            out.append((line, kind, args))
    return out


# Q41 (reviewer ruling 2026-12-09): each gate is reported before and after the top-up; the "before" coverage report is
# the one that decides the top-up, so it cannot name the top-up campaign (sheet E.1 item 3 (a)).
BEFORE_TOPUP_OUTS = {("coverage_gates_v4", "coverage-gates-main7b.json")}


def test_every_dev_reading_command_names_the_same_campaign_set() -> None:
    lines = _dev_reading_lines()
    kinds = {(kind, getattr(a, "cmd", None) or getattr(a, "gate", None)) for _l, kind, a in lines}
    # reviewer round-17 ruling item 64: the pre-FINAL gate's coverage and H1b lines are covered too (h1b_scv1 has no
    # top-up option: its signed rule names seeds 11 and 29 only, DR-1 H1b)
    assert {("pipeline_v4", "fit-dev"), ("pipeline_v4", "freeze"), ("pipeline_v4", "wp5-contract"),
            ("pipeline_v4", "evaluate"), ("train_only_report_v4", None), ("wp5_gates", None),
            ("coverage_gates_v4", None), ("h1b_scv1", None)} <= kinds
    defects = []
    for line, kind, args in lines:
        if (kind, Path(str(getattr(args, "out", ""))).name) in BEFORE_TOPUP_OUTS:
            continue
        named = {DEV}
        expected = {DEV}
        for opt, (cfg_opts, cid) in COMPANIONS.items():
            if not hasattr(args, opt):
                continue  # the tool cannot read this campaign
            expected.add(cid)
            d = getattr(args, opt)
            if d is None:
                continue
            assert Path(d).name == cid, (opt, line[:120])
            named.add(cid)
            for cfg in cfg_opts:
                if hasattr(args, cfg):
                    c = getattr(args, cfg)
                    if c is None:
                        defects.append((kind, getattr(args, "cmd", None), f"--{cfg.replace('_', '-')} missing"))
                    else:
                        assert Path(c).name == f"{cid}.toml" and Path(c).parent.parent.name == cid, line[:120]
        if named != expected:
            defects.append((kind, getattr(args, "cmd", None) or getattr(args, "gate", None),
                            sorted(expected - named)))
    assert not defects


# (c) sheet vs rehearsal driver


def _flags(argv: list[str]) -> set[str]:
    return {a for a in argv if a.startswith("--")}


def _sheet_fit_dev_lines() -> list[list[str]]:
    out = []
    for line in _command_lines():
        if line.startswith("python -m analysis.main.pipeline_v4 fit-dev ") and "--model-id main7b" in line:
            out.append(shlex.split(_substitute(line)))  # the 3B fit-dev (C.4) has no driver counterpart
    return out


def test_the_sheet_fit_dev_matches_the_driver_fit_dev() -> None:
    from tests.t3_fake_vllm import rehearsal_three_campaigns as drv

    copies = Path("/copies")
    argv = drv.fit_dev_argv("python", copies / DEV, Path("/assets"), Path("/out"),
                            replacement_campaign_dir=copies / nc.V4_REPLACEMENT_CAMPAIGN_ID,
                            topup_campaign_dir=copies / nc.V4_TOPUP_CAMPAIGN_ID)
    driver_flags = _flags(argv) - {"--rehearsal"}
    driver_campaigns = {Path(argv[k + 1]).name for k, a in enumerate(argv)
                        if a in ("--campaign-dir", "--replacement-campaign-dir", "--topup-campaign-dir")}
    sheet = _sheet_fit_dev_lines()
    assert len(sheet) >= 2
    for line in sheet:
        assert _flags(line) == driver_flags, sorted(_flags(line) ^ driver_flags)
        campaigns = {Path(line[k + 1]).name for k, a in enumerate(line)
                     if a in ("--campaign-dir", "--replacement-campaign-dir", "--topup-campaign-dir")}
        assert campaigns == driver_campaigns


_PAPER1CTL = {"preflight", "qualify", "estimate", "freeze", "collect", "stop-owned", "verify", "export",
              "closing-check", "resolve-unconfirmed-stop"}


def _driver_pod_commands() -> dict[tuple[str, str], set[str]]:
    """``(tool, subcommand) -> flags`` of every argv list literal of the driver (``self.ctl`` / ``PREPARE`` lists, and
    the reduced-collect list that starts with ``"collect"``)."""
    tree = ast.parse(DRIVER.read_text(encoding="utf-8"))
    found: dict[tuple[str, str], set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.List) or not node.elts:
            continue
        consts = [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        head = ast.unparse(node.elts[0])
        if head == "self.ctl" and len(node.elts) > 1 and isinstance(node.elts[1], ast.Constant):
            key = ("paper1ctl", node.elts[1].value)
        elif head == "self.py" and len(node.elts) > 2 and "PREPARE" in ast.unparse(node.elts[1]) \
                and isinstance(node.elts[2], ast.Constant):
            key = ("prep", node.elts[2].value)
        elif isinstance(node.elts[0], ast.Constant) and node.elts[0].value in _PAPER1CTL:
            key = ("paper1ctl", node.elts[0].value)
        else:
            continue
        found.setdefault(key, set()).update(c for c in consts if c.startswith("--"))
    return found


def _sheet_pod_commands() -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    for line in _command_lines():
        argv = shlex.split(_substitute(line))
        if line.startswith("paper1ctl "):
            key = ("paper1ctl", argv[1])
        elif line.startswith('python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}"'):
            key = ("prep", argv[2])
        else:
            continue
        found.setdefault(key, set()).update(_flags(argv))
    return found


# Flags the driver uses only because it is a rehearsal on the Mac (none is a production option the sheet forgot).
DRIVER_ONLY = {
    # the ``probe.*`` FINAL init on a second root (labelled probe, not a rehearsal result): the A' reuse path
    ("prep", "init-campaign"): {"--reuse-calibration-from"},
}


def test_every_driver_pod_command_uses_only_sheet_flags() -> None:
    driver, sheet = _driver_pod_commands(), _sheet_pod_commands()
    shared = sorted(set(driver) & set(sheet))
    assert ("paper1ctl", "qualify") in shared and ("paper1ctl", "collect") in shared and ("prep", "stage") in shared
    extra = {key: sorted(driver[key] - sheet[key] - DRIVER_ONLY.get(key, set())) for key in shared}
    assert not {k: v for k, v in extra.items() if v}


# Reviewer round-17 ruling item 62 (F1): the closing scope is staged, installed and signed in the sheet, in the same
# order and with the same files as the driver's default S6 (``Rehearsal.closing`` via ``stage_auth``).


def _sheet_closing_steps() -> list[tuple[str, list[str]]]:
    """(step, argv) of the sheet lines that stage, install or sign the FINAL closing scope, then closing-check."""
    out = []
    for line in _command_lines():
        argv = shlex.split(_substitute(line))
        if line.startswith('python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage ') and "closing" in argv:
            out.append(("stage-closing", argv))
        elif line.startswith("python3 -c ") and "install_active_stage_manifest" in line and "closing" in argv:
            out.append(("install-closing", argv))
        elif line.startswith("p1_sign_auth ") and "closing-authorization.json" in line:
            out.append(("sign-closing", argv))
        elif line.startswith("paper1ctl closing-check "):
            out.append(("closing-check", argv))
    return out


def test_the_sheet_stages_installs_and_signs_the_closing_scope_like_the_driver(tmp_path: Path) -> None:
    from tests.test_rehearsal_contingent_stages import _Recorder

    sheet = _sheet_closing_steps()
    assert [s for s, _a in sheet] == ["stage-closing", "install-closing", "sign-closing", "closing-check"], sheet
    stage, install, sign, check = (a for _s, a in sheet)
    final = "nvidia-campaign-v4-final"
    assert stage[stage.index("--campaign") + 1] == final and stage[stage.index("--scope") + 1] == "closing"
    out_dir = Path(stage[stage.index("--output-dir") + 1])
    assert out_dir.parts[-3:] == (final, "manifest", "prepared-closing")
    assert install[-4:] == [str(out_dir.parent.parent), final, "closing", str(out_dir / "stage-manifest.json")]
    auth = Path(check[check.index("--authorization") + 1])
    assert sign[1:3] == [str(out_dir / "authorization.request.json"), str(auth)]
    assert auth.parts[-3:] == (final, "manifest", "closing-authorization.json")

    r = _Recorder(tmp_path)
    r.closing()
    drv = {step.split(".", 1)[1]: argv for step, argv, _env in r.calls}
    assert list(drv) == [s for s, _a in sheet]
    assert _flags(drv["stage-closing"]) == _flags(stage)
    assert drv["stage-closing"][drv["stage-closing"].index("--scope") + 1] == "closing"
    d_out = Path(drv["stage-closing"][drv["stage-closing"].index("--output-dir") + 1])
    assert d_out.parts[-3:] == out_dir.parts[-3:]
    assert drv["install-closing"][-2:] == [str(d_out / "stage-manifest.json"), "closing"]
    d_auth = Path(drv["closing-check"][drv["closing-check"].index("--authorization") + 1])
    assert d_auth.parts[-3:] == auth.parts[-3:]
    assert drv["sign-closing"][-3:-1] == [str(d_out / "authorization.request.json"), str(d_auth)]
    assert _flags(drv["closing-check"]) == _flags(check)
