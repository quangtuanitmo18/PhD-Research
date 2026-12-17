"""Reviewer round 36 C.9 (P1 §10 gap S1): every DEV, DEV-3B, replacement, top-up and FINAL pod command of the main-rental
operator sheet, in order, equal to the argv of the three-campaign rehearsal driver that ran it end to end.

Driver: ``tests/t3_fake_vllm/rehearsal_three_campaigns.py`` (default path, step order pinned by
``tests/test_rehearsal_contingent_stages.py`` ``DEFAULT_ORDER``; R2 run 4, the full T9 on image 2k, and the DEV part
from ``init`` to ``freeze`` in the reduced T9 on the pod, 2026-12-17, ``t9_reduced_dev.py``). The driver's steps are
recorded with ``_Recorder`` (nothing runs) with the loss and top-up switches of R2 run 4 (one replaceable DEV loss, a
top-up of both models), so the replacement and the top-up run between the DEV exports and FINAL, and mapped to the sheet's form by the bindings below, each one a documented
variable of the sheet (Conventions, Variable bindings, section I) or a seam the driver uses on the fake engine:

- paths: driver campaign root -> ``${PAPER1_REMOTE_CAMPAIGN_ROOT}``, ``PREPARE`` -> ``${PAPER1_PREPARE_INPUTS_SCRIPT}``,
  ``RELEASE`` -> ``${PAPER1_RELEASE_MANIFEST}``, the workload asset root -> ``${PAPER1_WORKLOAD_ASSET_ROOT_V2}``, the
  assets receipt -> ``${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json``, the pilot-2 prior ->
  ``${MR_TIMING_PRIOR}``, spool / exports / operator receipts -> ``${MR_SPOOL_ROOT}`` / ``${MR_EXPORTS}`` /
  ``${MR_RECEIPTS}``, the project -> ``/opt/paper1`` (pod commands run from ``/opt/paper1``);
- values: the driver's stage caps -> the campaign's ``mr-caps.env`` variables, its rate -> ``${MR_RATE}``, its test
  signer and statements -> ``${MR_OPERATOR}``, ``${MR_RESEARCHER_STATEMENT}``, ``${MR_SUPERVISOR_STATEMENT}``;
- seams: ``preflight-seam`` and ``collect-tiny`` run the production ``preflight`` / ``collect`` with these argv
  (``preflight_seam_main``, ``collect_tiny_main``); ``bash -c 'source <helpers>; p1_sign_* "$@"'`` is the sheet's
  ``p1_sign_*`` line; the install snippet takes (stage manifest, scope) in the other order.

Argv are compared as the command head plus the multiset of (flag, value) pairs (argparse does not see the order).
Pod paths: every absolute pod path a sheet command line names exists in the image (``/opt/paper1/<release file>``,
the harness venv) or is made by an earlier sheet step (``mr-mac.sh push-scripts``, a ``>`` redirect, the code-fixed
rehearsal root); the main-rental pod has no ``/workspace/t3`` (round 36 C.9 follow-up).

Sheet-only steps (no driver argv): the L6 cap and the cost approval (the driver writes a fixed cost approval in
Python); they are checked against ``mr_checks.py`` and the driver's cost-approval keys instead.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_main_rental_operator_sections import DOC, _command_lines
from tests.test_operator_sheet_file_writers import sheet_commands
from tests.test_rehearsal_contingent_stages import (
    DEFAULT_ORDER,
    TOPUP_CELLS,
    _dev_ledger,
    _entry,
    _Recorder,
)

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "docs" / "plans" / "2026-12-05-paper1-main-rental-scripts"
CAPS = SCRIPTS / "mr-caps.env"
DEV, DEV_3B, FINAL = drv.DEV, drv.DEV_3B, drv.FINAL
REPL, TOPUP = drv.REPLACEMENT, drv.TOPUP
CAMPAIGNS = (DEV, DEV_3B, FINAL, REPL, TOPUP)
R = "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
CAP_PREFIX = {DEV: "MR_DEV", DEV_3B: "MR_DEV3B", FINAL: "MR_FINAL", REPL: "MR_REPL", TOPUP: "MR_TOPUP"}
SIGN_FUNCS = ("p1_sign_auth", "p1_sign_approvals")


# ---- the driver side ---------------------------------------------------------------------------------------------

def _driver(tmp: Path) -> tuple[_Recorder, list[tuple[str, list[str]]]]:
    """The driver with R2 run 4's switches: one replaceable DEV loss (replacement) and a top-up of both models."""
    from paper1 import nvidia_commands as cmds

    r = _Recorder(tmp, lose_open_dev_selection_run=True, topup_cells=TOPUP_CELLS)
    _dev_ledger(r.root, {drv.first_replaceable_dev_run(): _entry("PARTIAL", cmds.REPLACEMENT_LOSS_REASON),
                         f"{DEV}-tiny-OPEN-DEV-None": _entry("COMPLETE"), f"{DEV}-tiny-CL-MIX1-K04": _entry("COMPLETE")})
    r.all()
    return r, [(step, argv) for step, argv, _env in r.calls]


def _install_code() -> str:
    """The install snippet of the sheet (the closing line of section C, reviewer round-17 item 62)."""
    (line,) = [ln for ln in _command_lines() if ln.startswith("python3 -c ") and "install_active_stage_manifest" in ln
               and " closing " in ln]
    return shlex.split(line)[2]


def _to_sheet(r: _Recorder, step: str, argv: list[str]) -> list[str]:
    """The driver argv in the sheet's form (module docstring)."""
    c = r.chain
    exact = {str(c.PREPARE): "${PAPER1_PREPARE_INPUTS_SCRIPT}", str(c.RELEASE): "${PAPER1_RELEASE_MANIFEST}",
             str(c.WORKLOAD_ROOT): "${PAPER1_WORKLOAD_ASSET_ROOT_V2}",
             str(c.ASSETS_RECEIPT): "${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json",
             str(drv.DEV_TIMING_PRIOR): "${MR_TIMING_PRIOR}", "py": "python3"}
    prefix = [(str(r.root), R), (str(r.scratch / "spool"), "${MR_SPOOL_ROOT}"),
              (str(r.scratch / "exports"), "${MR_EXPORTS}"), (str(r.scratch / "operator-receipts"), "${MR_RECEIPTS}"),
              (str(c.PROJECT), "/opt/paper1")]

    def tok(a: str) -> str:
        if a in exact:
            return exact[a]
        for src, dst in prefix:
            if a == src or a.startswith(src + "/"):
                return dst + a[len(src):]
        return a

    out = [tok(a) for a in argv]
    cid = step.split(".", 1)[0]
    if out[:2] == ["python3", "-m"] and out[3] == "preflight-seam":
        root, release, campaign = out[4:]
        out = ["paper1ctl", "preflight", "--campaign", campaign, "--root", root, "--release", release]
    elif out[:2] == ["python3", "-m"] and out[3] == "collect-tiny":
        root, manifest, release, campaign, _runs, _budget, _target, spool, *model = out[4:]
        out = ["paper1ctl", "collect", "--campaign", campaign, "--root", root, "--manifest", manifest, "--release",
               release, "--spool-dir", spool, *(["--model", model[0]] if model else [])]
    elif out[0] == "paper1ctl" or out[:2] == ["python3", "${PAPER1_PREPARE_INPUTS_SCRIPT}"]:
        pass
    elif out[:2] == ["bash", "-c"]:
        (func,) = [f for f in SIGN_FUNCS if f in out[2]]
        args = out[4:]
        if func == "p1_sign_auth":
            assert args[2] == c.TEST_SIGNER
            out = [func, args[0], args[1], "${MR_OPERATOR}"]
        else:
            assert args[2:] == [c.TEST_SIGNER, c.TEST_SUPERVISOR_STATEMENT]
            out = [func, args[0], args[1], "${MR_RESEARCHER_STATEMENT}", "${MR_SUPERVISOR_STATEMENT}"]
    elif out[:2] == ["python3", "-c"] and "install_active_stage_manifest" in out[2]:
        prep, camp, campaign, manifest, scope = out[3:]
        out = ["python3", "-c", _install_code(), prep, camp, campaign, scope, manifest]
    else:
        raise AssertionError(f"no sheet form for the driver step {step}: {out[:4]}")
    if out[:3] == ["python3", "${PAPER1_PREPARE_INPUTS_SCRIPT}", "stage"]:
        scope = out[out.index("--scope") + 1].upper()
        for flag, suffix in (("--max-seconds", "_S"), ("--max-usd", "_USD")):
            out[out.index(flag) + 1] = f"${{{CAP_PREFIX[cid]}_{scope}{suffix}}}"
        out[out.index("--hourly-rate-usd") + 1] = "${MR_RATE}"
    return out


def _canonical(argv: list[str]) -> tuple[tuple[str, ...], list[tuple[str, str | None]]]:
    """(head before the first flag, sorted (flag, value) pairs); a flag without a value pairs with None."""
    k = next((i for i, a in enumerate(argv) if a.startswith("--")), len(argv))
    pairs, rest = [], argv[k:]
    i = 0
    while i < len(rest):
        if i + 1 < len(rest) and not rest[i + 1].startswith("--"):
            pairs.append((rest[i], rest[i + 1]))
            i += 2
        else:
            pairs.append((rest[i], None))
            i += 1
    return tuple(argv[:k]), sorted(pairs, key=lambda p: (p[0], p[1] or ""))


# ---- the sheet side ----------------------------------------------------------------------------------------------

def _campaign_of(argv: list[str]) -> str | None:
    if len(argv) > 2 and argv[2] in ("name-replacement", "replacement-report"):
        return REPL  # the tool takes --root only
    if "--campaign" in argv:
        return argv[argv.index("--campaign") + 1]
    for a in argv[1:]:
        m = re.match(re.escape(R) + r"/(nvidia-campaign-v4-[a-z0-9-]+)", a)
        if m:
            return m.group(1)
    return None


def _step_of(argv: list[str]) -> str | None:
    """The driver step name a sheet line stands for (None: not a DEV / DEV-3B / FINAL production step)."""
    cid = _campaign_of(argv)
    if cid not in CAMPAIGNS or "/workspace/rehearsal" in argv:
        return None
    head = argv[0]
    if head == "paper1ctl":
        sub = argv[1]
        model = argv[argv.index("--model") + 1] if "--model" in argv else None
        if sub == "qualify" and model:
            return f"{cid}.qualify-{model}"
        if sub == "collect" and cid == FINAL:
            return f"{cid}.collect-sealed-{model}"
        if sub == "collect" and model:
            return f"{cid}.collect-{model}"
        return f"{cid}.{sub}"
    if argv[:2] == ["python3", "${PAPER1_PREPARE_INPUTS_SCRIPT}"]:
        sub = argv[2]
        if sub == "stage":
            return f"{cid}.stage-{argv[argv.index('--scope') + 1]}"
        if sub == "init-campaign":
            return f"{cid}.init"
        if sub == "copy-calibration":
            src = argv[argv.index("--source") + 1].rsplit("/", 1)[-1]
            return f"{cid}.copy-calibration-from-{src.rsplit('-v4-', 1)[-1]}"
        if sub == "name-replacement":
            return f"{cid}.name-replacement-" + ("lost-run" if "--lost-run" in argv else "1")
        if sub == "install-e3-sizes":
            return f"{cid}.copy-e3-sizes-record"
        return f"{cid}.{sub}"
    if head == "python3" and argv[1] == "-c" and "install_active_stage_manifest" in argv[2]:
        return f"{cid}.install-{argv[6]}"
    if head == "p1_sign_auth":
        return f"{cid}.sign-{Path(argv[2]).name.removesuffix('-authorization.json')}"
    if head == "p1_sign_approvals":
        return f"{cid}.sign-approvals"
    if head == "python3" and argv[1] == "-c" and "paper1-nvidia-cost-approval-v1" in argv[2]:
        return f"{cid}.cost-approval"
    if len(argv) > 2 and argv[2] == "l6-cap":
        return f"{cid}.l6-cap"
    return None


def _sheet_steps() -> dict[str, list[tuple[str, list[str]]]]:
    """step -> [(section, argv)] of every sheet command line (argv as written: variables kept, quotes removed)."""
    out: dict[str, list[tuple[str, list[str]]]] = {}
    for _key, section, line in sheet_commands(DOC.read_text(encoding="utf-8")):
        argv = shlex.split(line)
        step = _step_of(argv)
        if step is not None:
            out.setdefault(step, []).append((section, argv))
    return out


def _order_table() -> list[tuple[str, str, str]]:
    """(number or "—", step, section) rows of the section I.1 order table."""
    text = DOC.read_text(encoding="utf-8").split("\n### I.1 ", 1)[1].split("\n### ", 1)[0]
    return re.findall(r"^\| (\d+|—) \| `([^`]+)` \| ([A-I](?:\.\d)?) \|", text, flags=re.MULTILINE)


SHEET_ONLY = ([f"{cid}.{s}" for cid in (DEV, DEV_3B) for s in ("l6-cap", "cost-approval")]
              + [f"{cid}.cost-approval" for cid in (FINAL, REPL, TOPUP)] + [f"{REPL}.name-replacement-lost-run"])


# ---- tests -------------------------------------------------------------------------------------------------------

def test_the_driver_path_is_the_pinned_default_plus_replacement_and_topup(tmp_path: Path) -> None:
    _r, calls = _driver(tmp_path)
    steps = [s for s, _a in calls]
    assert [s for s in steps if not s.startswith((f"{REPL}.", f"{TOPUP}."))] == DEFAULT_ORDER
    assert steps.index(f"{DEV_3B}.export") < steps.index(f"{REPL}.name-replacement-1") < steps.index(f"{TOPUP}.init")
    assert steps.index(f"{TOPUP}.export") < steps.index(f"{FINAL}.init")


def test_the_order_table_lists_the_driver_steps_in_the_driver_order(tmp_path: Path) -> None:
    _r, calls = _driver(tmp_path)
    rows = _order_table()
    numbered = [(int(n), step, sec) for n, step, sec in rows if n != "—"]
    assert [n for n, _s, _sec in numbered] == list(range(1, len(numbered) + 1))
    assert [s for _n, s, _sec in numbered] == [s for s, _a in calls]
    sheet_only = [step for n, step, _sec in rows if n == "—"]
    assert set(SHEET_ONLY) <= set(sheet_only)
    order = [step for _n, step, _sec in rows]
    for cid in (DEV, DEV_3B):  # the L6 cap after estimate (and DEV-3B's copies), then the cost approval, then G.2
        last_before = f"{cid}.source-preflights" if cid == DEV_3B else f"{cid}.estimate"
        assert (order.index(f"{cid}.estimate") <= order.index(last_before) < order.index(f"{cid}.l6-cap")
                < order.index(f"{cid}.cost-approval") < order.index(f"{cid}.candidate-main"))
    assert order.index(f"{FINAL}.copy-e3-sizes-record") < order.index(f"{FINAL}.cost-approval") < order.index(
        f"{FINAL}.candidate-main")
    for cid in (REPL, TOPUP):
        assert (order.index(f"{cid}.name-dev-scenario-freezes") < order.index(f"{cid}.cost-approval")
                < order.index(f"{cid}.candidate-main"))


def test_every_driver_step_is_one_sheet_line_with_the_drivers_argv(tmp_path: Path) -> None:
    r, calls = _driver(tmp_path)
    sheet = _sheet_steps()
    where = {step: sec for _n, step, sec in _order_table()}
    problems = []
    for step, argv in calls:
        hits = sheet.get(step, [])
        if len(hits) != 1:
            problems.append((step, f"{len(hits)} sheet lines"))
            continue
        section, line = hits[0]
        if section != where.get(step):
            problems.append((step, f"in {section}, order table says {where.get(step)}"))
        want = _canonical(_to_sheet(r, step, argv))
        got = _canonical(line)
        if got != want:
            problems.append((step, {"sheet": got, "driver": want}))
    assert not problems, problems
    extra = sorted(set(sheet) - {s for s, _a in calls} - set(SHEET_ONLY))
    assert not extra, extra  # no DEV / DEV-3B / FINAL line the driver does not run, besides the sheet-only steps


def _caps() -> dict[str, str]:
    out = {}
    for raw in CAPS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            k, _sep, v = line.partition("=")
            out[k] = v
    return out


def _l6_lines() -> dict[str, list[str]]:
    return {step.split(".", 1)[0]: argv for step, ((_sec, argv),) in _sheet_steps().items() if step.endswith(".l6-cap")}


def test_the_l6_cap_lines_take_the_table_cap_and_the_ceiling_and_parse(tmp_path: Path) -> None:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import mr_checks as mr
    finally:
        sys.path.remove(str(SCRIPTS))
    caps = _caps()
    lines = _l6_lines()
    assert set(lines) == {DEV, DEV_3B}
    pod_py = re.search(r"MR_PY=\$\{MR_PY:-(\S+)\}", (SCRIPTS / "mr-error.sh").read_text(encoding="utf-8")).group(1)
    for cid, argv in lines.items():
        assert argv[0] == pod_py and argv[1] == f"{_pod_scripts_dir()}/mr_checks.py", argv[:2]
        estimate, table_h, ceiling_h = argv[3:6]
        assert estimate == f"{R}/{cid}/estimate.json"
        prefix = CAP_PREFIX[cid]
        assert float(table_h) * 3600 == int(caps[f"{prefix}_COST_S"])  # the cap table value (P1 §3.2 rows 5, 8)
        assert float(ceiling_h) == mr.L6_CEILING_H[cid]
        opts = argv[6:-2]
        assert opts == ["--timing-prior", "${MR_TIMING_PRIOR}", "--campaign-config", f"{R}/{cid}/manifest/{cid}.toml",
                        "--rate", "${MR_RATE}"]
        assert argv[-2:] == [">", f"${{MR_RECEIPTS}}/{cid}.l6-cap.json"]
        # mr_checks' own parser takes the line: an argparse error would end in SystemExit or ArgumentError; a missing
        # estimate file is the input refusal that comes after parsing
        args = [str(tmp_path / "estimate.json"), table_h, ceiling_h,
                *[str(tmp_path / "x") if a.startswith(("$", R)) else a for a in opts]]
        args[-1] = "2.19"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mr.main(["l6-cap", *args])
        assert rc == 2 and "no eta_estimate" in buf.getvalue() and "ArgumentError" not in buf.getvalue()


def _cost_line(cid: str) -> list[str]:
    ((_sec, argv),) = _sheet_steps()[f"{cid}.cost-approval"]
    return argv


def _run_cost(argv: list[str], tmp: Path, values: dict[str, str]) -> subprocess.CompletedProcess:
    args = [values.get(a, a) for a in argv[3:]]
    return subprocess.run([sys.executable, "-c", argv[2], *args], capture_output=True, text=True, check=False)


def test_the_cost_approval_lines_write_the_drivers_cost_approval(tmp_path: Path) -> None:
    r, _calls = _driver(tmp_path / "drv")
    driver_keys = set(json.loads((r.root / DEV / "manifest" / "operator-cost-approval.json").read_text()))
    l6_dev = tmp_path / "dev.l6-cap.json"
    l6_dev.write_text(json.dumps({"estimate": f"/workspace/campaigns/{DEV}/estimate.json", "cap_h": 61.2,
                                  "max_seconds": 220320, "max_usd": 134.1, "rate_usd_per_h": 2.19, "verdict": "OK"}))
    caps = _caps()
    for cid in (DEV, DEV_3B, FINAL, REPL, TOPUP):
        argv = _cost_line(cid)
        out = tmp_path / f"{cid}-cost.json"
        assert argv[3:6] == [f"{R}/{cid}/manifest/operator-cost-approval.json", cid, "${MR_OPERATOR}"]
        values = {argv[3]: str(out), "${MR_OPERATOR}": "op"}
        if cid in (FINAL, REPL, TOPUP):  # the cap-table value (FINAL, replacement), the C4 ceiling (top-up)
            pfx = CAP_PREFIX[cid]
            assert argv[6:] == [f"${{{pfx}_COST_S}}", f"${{{pfx}_COST_USD}}", "${MR_RATE}"]
            values |= {f"${{{pfx}_COST_S}}": caps[f"{pfx}_COST_S"], f"${{{pfx}_COST_USD}}": caps[f"{pfx}_COST_USD"],
                       "${MR_RATE}": caps["MR_RATE"]}
            want = (float(caps[f"{pfx}_COST_S"]), float(caps[f"{pfx}_COST_USD"]))
        else:
            assert argv[6:] == [f"${{MR_RECEIPTS}}/{cid}.l6-cap.json"]
            body = json.loads(l6_dev.read_text())
            body["estimate"] = f"/workspace/campaigns/{cid}/estimate.json"
            src = tmp_path / f"{cid}.l6.json"
            src.write_text(json.dumps(body))
            values[argv[6]] = str(src)
            want = (220320.0, 134.1)
        done = _run_cost(argv, tmp_path, values)
        assert done.returncode == 0, done.stderr
        payload = json.loads(out.read_text())
        assert set(payload) == driver_keys
        assert (payload["campaign_id"], payload["approved_by"], payload["operator_cost_approved"]) == (cid, "op", True)
        assert (payload["max_seconds"], payload["max_usd"], payload["hourly_rate_usd"]) == (*want, 2.19)
        again = _run_cost(argv, tmp_path, values)  # never overwrites a written cost approval
        assert again.returncode != 0 and "FileExistsError" in again.stderr


@pytest.mark.parametrize("change", [{"verdict": "ABOVE_CEILING_ASK"}, {"estimate": f"/w/{DEV_3B}/estimate.json"}])
def test_the_cost_approval_refuses_an_l6_answer_that_is_not_ok_for_this_campaign(tmp_path: Path, change: dict) -> None:
    argv = _cost_line(DEV)
    body = {"estimate": f"/w/{DEV}/estimate.json", "max_seconds": 1, "max_usd": 1, "rate_usd_per_h": 2.19,
            "verdict": "OK"} | change
    src = tmp_path / "l6.json"
    src.write_text(json.dumps(body))
    out = tmp_path / "cost.json"
    done = _run_cost(argv, tmp_path, {argv[3]: str(out), "${MR_OPERATOR}": "op", argv[6]: str(src)})
    assert done.returncode != 0 and "stop and ask the researcher" in done.stderr and not out.exists()


def test_every_dev_and_dev3b_cap_variable_reaches_a_sheet_line() -> None:
    """Each MR_DEV_* / MR_DEV3B_* variable of mr-caps.env is a ``${VAR}`` of a sheet command line, except the cost
    pair, which the L6 line takes as its table value in hours (``l6-cap`` reads hours): pinned in the L6 test above."""
    used = set(re.findall(r"\$\{(MR_[A-Z0-9_]+)\}", "\n".join(_command_lines())))
    names = [k for k in _caps() if k.startswith(("MR_DEV_", "MR_DEV3B_"))]
    assert len(names) == 12
    missing = sorted(n for n in names if n not in used and "_COST_" not in n)
    assert not missing
    assert {DEV, DEV_3B} == set(_l6_lines())
    # every other cap variable of the file reaches a sheet line too (replacement, top-up, FINAL)
    others = [k for k in _caps() if k not in names and k not in ("MR_RENTAL_CAP_H", "MR_RENTAL_CAP_USD")]
    assert not sorted(n for n in others if n not in used)


def test_the_conventions_point_at_section_i_not_at_a_p1_dev_section() -> None:
    text = DOC.read_text(encoding="utf-8")
    conventions = next(p for p in text.split("\n\n") if p.startswith("**Conventions.**"))
    assert "P1's DEV section" not in text and "section I" in conventions
    assert "\n## I. " in text and "# ... copies, candidate-main, signatures, freeze (P1) ..." not in text


# ---- pod paths (round 36 C.9 follow-up: the main-rental pod has no /workspace/t3) -----------------------------------

POD_PATH = re.compile(r"(?<![\w}$/.])(/(?:opt|workspace|root|tmp|etc|home|srv|data)(?:/[^\s\"';|)]*)?)")


def _pod_scripts_dir() -> str:
    """``S`` of mr-mac.sh: the pod folder ``push-scripts`` fills."""
    return re.search(r"^S=(/\S+)", (SCRIPTS / "mr-mac.sh").read_text(encoding="utf-8"), flags=re.MULTILINE).group(1)


def _pushed_files() -> list[str]:
    mac = (SCRIPTS / "mr-mac.sh").read_text(encoding="utf-8")
    names = re.search(r"^MR_POD_SCRIPTS=\(([^)]*)\)", mac, flags=re.MULTILINE).group(1).split()
    return [f"{_pod_scripts_dir()}/{n}" for n in names]


def _sheet_shell_lines() -> list[str]:
    text = DOC.read_text(encoding="utf-8")
    out = []
    for block in re.findall(r"```(?:bash|sh)\n(.*?)```", text, flags=re.DOTALL):  # document order
        out += [ln.strip() for ln in block.replace("\\\n", " ").splitlines()
                if ln.strip() and not ln.strip().startswith("#")]
    return out


def unmade_pod_paths(lines: list[str], order_rows: list[tuple[str, str, str]]) -> list[str]:
    """Absolute pod paths of ``lines`` that neither the image nor an earlier sheet step makes."""
    import json as _json

    release = set(_json.loads((REPO / "environment" / "nvidia" / "release.json").read_text())["file_digests"])
    dockerfile = (REPO / "environment" / "nvidia" / "Dockerfile").read_text(encoding="utf-8")
    venv = re.search(r"PAPER1_HARNESS_VENV=(\S+)", dockerfile).group(1)
    from paper1 import nvidia_rehearsal as reh

    rehearsal_root = str(reh.REHEARSAL_ROOT)
    order = [step for _n, step, _sec in order_rows]
    pushed = set(_pushed_files())
    redirected: set[str] = set()
    bad = []
    for line in lines:
        made_here = {m.rstrip(";") for m in re.findall(r">\s*(/\S+)", line)}
        for path in POD_PATH.findall(line):
            path = path.rstrip(";")
            if path.startswith("/opt/paper1/") and path.removeprefix("/opt/paper1/") in release:
                continue
            if path == f"{venv}/bin/python":
                continue
            if path == rehearsal_root or path.startswith(rehearsal_root + "/"):
                continue  # made by init-campaign --rehearsal (code-fixed root)
            if path in redirected or path in made_here:
                continue
            if path in pushed and "mac.push-scripts" in order:
                users = [s for s in order if s.endswith(".l6-cap")]
                if all(order.index("mac.push-scripts") < order.index(u) for u in users):
                    continue
            bad.append(path)
        redirected |= made_here
    return bad


def test_every_pod_path_of_the_sheet_is_made_by_the_image_or_an_earlier_step() -> None:
    assert not unmade_pod_paths(_sheet_shell_lines(), _order_table())
    # the l6-cap lines use the pushed copy, and push-scripts comes before the first H re-qualify (mr-mac.sh runs $S there)
    assert all(argv[1] in _pushed_files() for argv in _l6_lines().values())
    order = [(step, sec) for _n, step, sec in _order_table()]
    first_h = min(k for k, (_s, sec) in enumerate(order) if sec == "H")
    assert order.index(("mac.push-scripts", "G.1")) < first_h
    assert not _pod_scripts_dir().startswith("/workspace/t3")  # the T9 bundle layout is not on the main-rental pod


def test_the_path_check_flags_a_t9_layout_path_and_a_late_push() -> None:
    rows = [("—", "mac.push-scripts", "G.1"), ("—", f"{DEV}.l6-cap", "I.2")]
    t9 = "/opt/paper1-harness-venv/bin/python /workspace/t3/docs/plans/x/mr_checks.py l6-cap a 1 2"
    assert unmade_pod_paths([t9], rows) == ["/workspace/t3/docs/plans/x/mr_checks.py"]
    pushed = f"/opt/paper1-harness-venv/bin/python {_pod_scripts_dir()}/mr_checks.py l6-cap a 1 2"
    assert unmade_pod_paths([pushed], rows) == []
    assert unmade_pod_paths([pushed], rows[::-1]) == [f"{_pod_scripts_dir()}/mr_checks.py"]
    assert unmade_pod_paths(["sha256sum /workspace/x > /workspace/y", "diff /workspace/y -"], rows) == ["/workspace/x"]


def test_push_scripts_copies_the_pod_side_scripts_with_their_sha(tmp_path: Path) -> None:
    import os

    env = {**os.environ, "MR_DIR": str(tmp_path / "mr"), "MR_CAMPAIGN_ID": DEV, "MR_DRYRUN": "1"}
    done = subprocess.run(["bash", str(SCRIPTS / "mr-mac.sh"), "push-scripts"], capture_output=True, text=True,
                          env=env, timeout=60, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    import hashlib

    for path in _pushed_files():
        name = path.rsplit("/", 1)[1]
        assert f"{hashlib.sha256((SCRIPTS / name).read_bytes()).hexdigest()}  {name}" in done.stdout
    assert f"root@HOST:{_pod_scripts_dir()}/" in done.stdout
    assert {"mr-lib.sh", "mr-error.sh", "mr_checks.py"} <= {p.rsplit("/", 1)[1] for p in _pushed_files()}
