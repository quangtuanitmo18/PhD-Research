"""The Mac side of the main rental, run from the operator sheet's own command lines (reviewer round-19 ruling item 68).

Every Mac command from after the DEV export to ``evaluate`` is a line of the operator sheet
(``docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md``). This runner reads those lines from the sheet
(``python -m analysis.*`` lines of its ``bash`` blocks), orders them by the sheet's execution ranks
(``tests/test_operator_sheet_file_writers.RANK``; a line repeated in two sections runs once), and changes them only by
the sheet's own rules, each named in ``RULES``:

- no replacement copy: the replacement flags are left out (C.2, E.2);
- no top-up copy: the top-up flags are left out and the "with top-up" coverage line is not run (E.1 item 3 a, E.2);
- no eligible 7B kernel: ``--winning-family`` is left out (Mac-side values), the C.4 lines are not run and
  ``evaluate`` takes ``--external3b-not-frozen`` instead of the three 3B flags (C.4, E.4);
- a decision that is not ELIGIBLE: only the C.2 UNSUPPORTED line runs; an ELIGIBLE one runs the dry run and stops
  before the write, which needs the researcher's re-sign record (C.2 step 2);
- the TRAIN-only report starts detached and ``evaluate`` waits until it is written (E.1 item 5, E.4).

Values come from the sheet's "Mac-side values" table (``derive_*`` below). The test
``tests/test_operator_sheet_mac_side.py`` checks that every argv this runner builds is a sheet line changed only by
those rules (item 68.2). Rendering has no production command and is not a sheet line; ``display`` runs the R2
inline renderer and is labelled as not from the sheet.

Usage (from P, with the main .venv python; HOME pointed at a scratch home, outputs under
``$HOME/paper1-results/rehearsal/<label>/``):

    python -m tests.t3_fake_vllm.mac_side_sheet <scratch with copies/ and receipts/> <label> <release commit>

Fake-engine rehearsal data only; never NVIDIA evidence. FINAL is opened only by ``evaluate``.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SHEET = REPO / "docs" / "plans" / "2026-12-09-paper1-main-rental-operator-sections-plan.md"
DEV, DEV3, FINAL = "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final"
REPL, TOPUP = "nvidia-campaign-v4-dev-replacement", "nvidia-campaign-v4-dev-topup"
REPLACEMENT_FLAGS = ("--replacement-campaign-dir", "--replacement-config", "--replacement-campaign-config")
TOPUP_FLAGS = ("--topup-campaign-dir", "--topup-config")
THREE_B_EVALUATE_FLAGS = ("--manifest-3b", "--receipt-3b", "--receipt-3b-sha256")
RULES = {
    "NO_REPLACEMENT": "C.2 / E.2: without a replacement campaign the replacement flags are left out",
    "NO_TOPUP": "E.1 item 3 (a) / E.2: without a top-up campaign the top-up flags and the second coverage line are left out",
    "NO_KERNEL": "Mac-side values / C.4 / E.4: no eligible 7B kernel: no --winning-family, no C.4 lines, "
                 "evaluate --external3b-not-frozen",
    "NOT_ELIGIBLE": "C.2: a decision that is not ELIGIBLE runs only the UNSUPPORTED line",
    "ELIGIBLE": "C.2 step 2: the write needs the researcher's re-sign record; the runner stops after the dry run",
}


@dataclass(frozen=True)
class Case:
    replacement: bool
    topup: bool
    kernel: bool
    eligible: bool


def sheet_mac_lines(text: str | None = None) -> list[tuple[str, str]]:
    """``(section, line)`` of every Mac analysis line of the sheet, in execution order, each distinct line once."""
    from tests.test_operator_sheet_file_writers import sheet_commands

    text = SHEET.read_text(encoding="utf-8") if text is None else text
    seen: set[str] = set()
    out = []
    for _key, section, line in sorted(sheet_commands(text), key=lambda c: c[0]):
        if line.startswith("python -m analysis.") and line not in seen:
            seen.add(line)
            out.append((section, line))
    return out


def _drop(argv: list[str], flags: Sequence[str]) -> list[str]:
    out, skip = [], False
    for k, a in enumerate(argv):
        if skip:
            skip = False
            continue
        if a in flags:
            skip = k + 1 < len(argv) and not argv[k + 1].startswith("--")
            continue
        out.append(a)
    return out


def _out_name(argv: Sequence[str]) -> str:
    return Path(argv[argv.index("--out") + 1]).name if "--out" in argv else ""


def step_name(argv: Sequence[str]) -> str:
    """A short step id from a sheet line's argv (module, subcommand or gate, output name)."""
    module = argv[2].rsplit(".", 1)[-1]
    sub = argv[3] if len(argv) > 3 and not argv[3].startswith("--") else ""
    gate = argv[argv.index("--gate") + 1] if "--gate" in argv else ""
    model = argv[argv.index("--model-id") + 1] if "--model-id" in argv else ""
    extra = "-unsupported" if "--unsupported" in argv else ("-dry-run" if "--dry-run" in argv else "")
    parts = [module, sub, gate, model, _out_name(argv) if module == "coverage_gates_v4" else ""]
    return "-".join(p for p in parts if p) + extra


def plan(case: Case, text: str | None = None) -> list[tuple[str, str, list[str], list[str]]]:
    """``(section, step, argv template, rules applied)`` of every line the runner runs for ``case``; the argv is the
    sheet line split as the shell would (``${MR_X}`` still unsubstituted), changed only by ``RULES``."""
    out = []
    for section, line in sheet_mac_lines(text):
        argv = shlex.split(line)
        applied: list[str] = []
        if not case.replacement and any(f in argv for f in REPLACEMENT_FLAGS):
            argv, _ = _drop(argv, REPLACEMENT_FLAGS), applied.append("NO_REPLACEMENT")
        if not case.topup:
            if _out_name(argv) == "coverage-gates-main7b-with-topup.json":
                continue
            if any(f in argv for f in TOPUP_FLAGS):
                argv, _ = _drop(argv, TOPUP_FLAGS), applied.append("NO_TOPUP")
        if section == "C.4" and not case.kernel:
            continue
        if not case.kernel and "--winning-family" in argv:
            argv, _ = _drop(argv, ("--winning-family",)), applied.append("NO_KERNEL")
        if not case.kernel and len(argv) > 3 and argv[3] == "evaluate":
            argv = [*_drop(argv, THREE_B_EVALUATE_FLAGS), "--external3b-not-frozen"]
            applied.append("NO_KERNEL")
        if len(argv) > 3 and argv[3] == "wp5-contract":
            if case.eligible == ("--unsupported" in argv):
                continue
            applied.append("ELIGIBLE" if case.eligible else "NOT_ELIGIBLE")
            if case.eligible and "--dry-run" not in argv:
                out.append((section, "STOP-before-" + step_name(argv), argv, applied))
                break
        out.append((section, step_name(argv), argv, applied))
    return out


def substitute(argv: Sequence[str], values: Mapping[str, str]) -> list[str]:
    def one(m: re.Match[str]) -> str:
        if m.group(1) not in values:
            raise KeyError(f"no value for ${{{m.group(1)}}}")
        return str(values[m.group(1)])

    return [re.sub(r"\$\{([A-Z0-9_]+)\}", one, a) for a in argv]


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --- the "Mac-side values" table -----------------------------------------------------------------------------------


FINAL_WORKLOAD_MANIFEST = "workload/manifest.json"
WORKLOAD_MANIFEST_NOT_IN_INVENTORY = "FINAL_WORKLOAD_MANIFEST_NOT_IN_INVENTORY"


def final_workload_manifest_sha256(final_copy: Path) -> str:
    """``MR_FINAL_WORKLOAD_MANIFEST_SHA256`` (reviewer round-20 ruling B.1): the SHA-256 that the FINAL copy's
    ``manifest/export-inventory.json`` records for ``workload/manifest.json`` (checked by ``verify-copy``). Never the
    release descriptor's ``workload_assets_v2`` digest and never a re-hash of the file. A missing or malformed entry
    refuses (``FINAL_WORKLOAD_MANIFEST_NOT_IN_INVENTORY``): the schedule hashes are then not computed."""
    inv_path = Path(final_copy) / "manifest" / "export-inventory.json"
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    files = inv.get("files") if isinstance(inv, dict) else None
    entry = files.get(FINAL_WORKLOAD_MANIFEST) if isinstance(files, dict) else None
    sha = entry.get("sha256") if isinstance(entry, dict) else None
    if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)):
        raise ValueError(f"{WORKLOAD_MANIFEST_NOT_IN_INVENTORY}: {inv_path} has no sha256 entry for "
                         f"{FINAL_WORKLOAD_MANIFEST}")
    return sha


def derive_initial(copies: Path, results: Path, scratch: Path, release_commit: str) -> dict[str, str]:
    from analysis.preregistered import sealed_final as sf

    final = copies / FINAL
    workload_manifest_sha256 = final_workload_manifest_sha256(final)  # ruling B.1: before any other value
    return {
        "MR_COPIES": str(copies), "MR_RESULTS": str(results),
        "MR_ASSET_ROOT": str(copies / DEV / "workload"), "MR_ASSET_ROOT_3B": str(copies / DEV3 / "workload"),
        "MR_FINAL_ASSET_ROOT": str(final / "workload"),
        "MR_FINAL_ARCHIVE": str(min((scratch / "copies" / FINAL).glob("*.tar"))),
        "MR_FINAL_COPY_RECEIPT": str(scratch / "receipts" / FINAL / "copy-receipt.json"),
        "MR_FINAL_OPENING_LOG": str(sf.opening_log_path(final, FINAL)),
        "MR_FINAL_WORKLOAD_MANIFEST_SHA256": workload_manifest_sha256,
        "MR_ANALYSIS_CHECKOUT": str(REPO), "MR_RELEASE_CHECKOUT": str(REPO), "MR_RELEASE_COMMIT": release_commit,
        "MR_RELEASE_PYTHON": sys.executable,
        "MR_PRE_FINAL_GATE": str(results / "h1b-scv1.json"), "MR_WP5_DECISION": str(results / "wp5-decision.json"),
        "MR_WP5_CONTRACT": str(results / "wp5-contract" / "wp5-contract.json"),
        "MR_FINAL_SCHEDULE_HASHES": str(results / "final-schedule-hashes" / "final-schedule-hashes.json"),
        "MR_FREEZE_7B_MANIFEST": str(results / "freeze-main7b" / "model-freeze" / "manifest.json"),
        "MR_FREEZE_7B_RECEIPT": str(results / "freeze-main7b" / "model-freeze" / "freeze-receipt.json"),
        "MR_FREEZE_3B_MANIFEST": str(results / "freeze-external3b" / "model-freeze" / "manifest.json"),
        "MR_FREEZE_3B_RECEIPT": str(results / "freeze-external3b" / "model-freeze" / "freeze-receipt.json"),
    }


def derive_after(step: str, values: dict[str, str], results: Path, stdout: str) -> None:
    """The values a step's output gives (Mac-side values table)."""
    if step == "pipeline_v4-fit-dev-main7b":
        fit = results / "fit-dev-main7b" / "dev-fit.json"
        values["MR_DEV_FIT_SHA256"] = sha(fit)
        winner = (json.loads(fit.read_text(encoding="utf-8")).get("selection_report") or {}).get("winning_family")
        if winner:
            values["MR_WINNING_FAMILY"] = str(winner)
    elif step == "pipeline_v4-fit-dev-external3b":
        values["MR_DEV3B_FIT_SHA256"] = sha(results / "fit-dev-external3b" / "dev-fit.json")
    elif step == "wp5_gates":
        values["MR_WP5_DECISION_SHA256"] = sha(Path(values["MR_WP5_DECISION"]))
    elif step == "wp5_attest-G1-3B":
        values["MR_G1_3B_SHA256"] = sha(results / "wp5-attest" / "g1-3b.json")
    elif step == "sealed_final-digest":
        values["MR_SEALED_FINAL_INVENTORY_SHA256"] = stdout.strip()
    elif step == "pipeline_v4-freeze":
        run = json.loads((results / "freeze-main7b" / "pipeline-v4-run.json").read_text(encoding="utf-8"))
        values["MR_FREEZE_7B_RECEIPT_SHA256"] = run["model_freeze"]["receipt_sha256"]
    elif step == "pipeline_v4-freeze-3b":
        run = json.loads((results / "freeze-external3b" / "pipeline-v4-run.json").read_text(encoding="utf-8"))
        values["MR_FREEZE_3B_RECEIPT_SHA256"] = run["model_freeze"]["receipt_sha256"]


# --- the run ------------------------------------------------------------------------------------------------------


class Runner:
    def __init__(self, scratch: Path, label: str) -> None:
        self.scratch = scratch
        self.res = Path(os.environ["HOME"]) / "paper1-results" / "rehearsal" / label
        self.res.mkdir(parents=True, exist_ok=True)
        self.copies = self.res / "copies"
        self.log = self.res / "mac-outcomes.jsonl"
        self.logs = self.res / "logs"
        self.logs.mkdir(exist_ok=True)

    def record(self, step: str, rc: int | None, wall: float, status: str, reason: str = "", **extra: object) -> None:
        row = {"step": step, "rc": rc, "status": status, "wall_s": round(wall, 1), "reason": reason[:1500], **extra}
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True, default=str) + "\n")
        print(f"[mac] {step}: {status} rc={rc} {wall:.0f}s {reason[:300]}", flush=True)

    def extract(self, cid: str) -> bool:
        tars = sorted((self.scratch / "copies" / cid).glob("*.tar"))
        receipt = self.scratch / "receipts" / cid / "copy-receipt.json"
        if not tars or not receipt.is_file():
            self.record(f"extract-{cid}", None, 0.0, "NOT_RUN", "no verified copy")
            return False
        dest = self.copies / cid
        if not dest.exists():
            dest.mkdir(parents=True)
            with tarfile.open(tars[0]) as tf:
                tf.extractall(dest, filter="data")
        self.record(f"extract-{cid}", 0, 0.0, "PASS", archive_sha256=sha(tars[0]), receipt_sha256=sha(receipt))
        return True

    def run(self, step: str, argv: list[str], *, ok_codes: tuple[int, ...] = (0,), **extra: object
            ) -> subprocess.CompletedProcess:
        t0 = time.monotonic()
        proc = subprocess.run(argv, cwd=REPO, capture_output=True, text=True, check=False)
        (self.logs / f"{step}.log").write_text(f"$ {shlex.join(argv)}\nrc={proc.returncode}\n--- stdout\n{proc.stdout}\n"
                                              f"--- stderr\n{proc.stderr}\n", encoding="utf-8")
        refused = " | ".join(ln.strip() for ln in (proc.stderr + "\n" + proc.stdout).splitlines()
                             if "refused" in ln or "REFUSED" in ln or "rror" in ln or "WARNING" in ln)[-1500:]
        status = "PASS" if proc.returncode in ok_codes else "REFUSED"
        if proc.returncode in ok_codes and proc.returncode != 0:
            status = f"RC{proc.returncode}"
        self.record(step, proc.returncode, time.monotonic() - t0, status, refused, argv=argv, **extra)
        return proc


def _python(argv: list[str]) -> list[str]:
    assert argv[:2] == ["python", "-m"], argv[:3]
    return [sys.executable, *argv[1:]]


def model_states(report: object) -> dict[str, dict[str, int]]:
    states: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, dict) and isinstance(v.get("status"), str) and (
                        k.startswith(("M", "L", "B", "H")) and len(k) <= 16):
                    states[k][v["status"]] += 1
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(report)
    return {k: dict(v) for k, v in sorted(states.items())}


DISPLAY = r"""
import hashlib, json, sys
from pathlib import Path
from analysis.main import pipeline_v4 as pv4
from analysis.rehearsal import display_v4 as dv
ev, f7, f3, out = (Path(a) for a in sys.argv[1:])
report = json.loads((ev / pv4.FINAL_REPORT_FILE).read_text(encoding="utf-8"))
report_e5 = json.loads((ev / pv4.E5_REPORT_FILE).read_text(encoding="utf-8"))
fit7 = pv4.load_dev_fit(f7, expected_sha256=hashlib.sha256(f7.read_bytes()).hexdigest())
fit3 = pv4.load_dev_fit(f3, expected_sha256=hashlib.sha256(f3.read_bytes()).hexdigest())
labels = {**dv.ENGLISH_LABELS, "data_label": "fake-engine rehearsal (not NVIDIA evidence)"}
out.mkdir()
for name, text in dv.render_all(report, report_e5, fit7, fit3, labels=labels).items():
    (out / name).write_text(text, encoding="utf-8")
print(len(list(out.iterdir())))
"""


def main(argv: list[str]) -> int:
    scratch, label, release_commit = Path(argv[0]), argv[1], argv[2]
    r = Runner(scratch, label)
    have = {cid: r.extract(cid) for cid in (DEV, DEV3, FINAL, REPL, TOPUP)}
    if not (have[DEV] and have[FINAL]):
        return 2
    try:
        values = derive_initial(r.copies, r.res, scratch, release_commit)
    except ValueError as exc:  # ruling B.1: no inventory entry for the FINAL workload manifest -> refuse
        r.record("MR_FINAL_WORKLOAD_MANIFEST_SHA256", None, 0.0, "REFUSED", str(exc))
        return 2
    case = Case(replacement=have[REPL], topup=have[TOPUP], kernel=True, eligible=False)
    r.record("case", 0, 0.0, "INFO", "", case=case.__dict__, sheet_sha256=sha(SHEET))
    train_proc = None
    done: set[str] = set()
    while True:
        steps = [s for s in plan(case) if s[1] not in done]
        if not steps:
            break
        section, step, template, applied = steps[0]
        done.add(step)
        if step.startswith("STOP-before-"):
            r.record(step, None, 0.0, "STOP", RULES["ELIGIBLE"])
            return 2
        cmd = _python(substitute(template, values))
        meta = {"section": section, "rules": applied}
        if step == "train_only_report_v4":
            log = (r.logs / "train-only-report.log").open("w", encoding="utf-8")
            train_proc = (subprocess.Popen(cmd, cwd=REPO, stdout=log, stderr=subprocess.STDOUT), log, time.monotonic())
            r.record("train-only-report.started", 0, 0.0, "INFO", "", pid=train_proc[0].pid, argv=cmd, **meta)
            continue
        if step.startswith("pipeline_v4-evaluate"):
            rc = train_proc[0].wait() if train_proc else None
            if train_proc:
                train_proc[1].close()
            report = Path(values["MR_RESULTS"]) / "gap1-6b-train-report.json"
            written = report.is_file() and report.stat().st_size > 0  # E.4: test -s
            r.record("train-only-report", rc, time.monotonic() - train_proc[2] if train_proc else 0.0,
                     "PASS" if rc == 0 and written else "REFUSED", "", written=written,
                     sha256=sha(report) if written else None)
            if not written:
                r.record(step, None, 0.0, "NOT_RUN", "E.4: evaluate follows the TRAIN-only report (not written)")
                return 2
        ok = (0, 1) if step.startswith(("coverage_gates_v4", "wp5_gates")) else (0,)
        proc = r.run(step, cmd, ok_codes=ok, **meta)
        if proc.returncode not in ok:
            return 2
        derive_after(step, values, Path(values["MR_RESULTS"]), proc.stdout)
        if step == "pipeline_v4-fit-dev-main7b":
            fit = json.loads((Path(values["MR_RESULTS"]) / "fit-dev-main7b" / "dev-fit.json").read_text())
            case = Case(case.replacement, case.topup, kernel=fit.get("selection_report") is not None,
                        eligible=case.eligible)
            r.record("case", 0, 0.0, "INFO", "kernel read from the 7B DEV fit", case=case.__dict__)
        if step == "wp5_gates":
            dec = json.loads(Path(values["MR_WP5_DECISION"]).read_text(encoding="utf-8"))
            case = Case(case.replacement, case.topup, case.kernel, eligible=str(dec.get("decision")) == "ELIGIBLE")
            g2 = (dec.get("gates") or {}).get("G2") or {}
            lost = g2.get("lost_run_traces_descriptive") or {}
            rows = list((lost.get("runs") or {}).values())
            g2_ok = bool(rows) and lost.get("gate") is False and all(
                isinstance(v, dict) and (all(k in v for k in ("decisions", "blocked_decisions", "max_running",
                                                              "preempted_attempts"))
                                         if v.get("read") else bool(v.get("reason"))) for v in rows)
            (r.res / "g2-excerpt.json").write_text(json.dumps(g2, indent=2, sort_keys=True, default=str) + "\n")
            r.record("wp5-decision.summary", 0, 0.0, "INFO", "", decision=dec.get("decision"), case=case.__dict__,
                     gate_outcomes={k: (v.get("outcome") if isinstance(v, dict) else v)
                                    for k, v in (dec.get("gates") or {}).items()})
            r.record("g2-lost-run.pass-criterion", 0, 0.0, "PASS" if g2_ok else "FAIL", "", lost_run_traces=lost)
        if step == "h1b_scv1":
            hb = json.loads(Path(values["MR_PRE_FINAL_GATE"]).read_text(encoding="utf-8"))
            r.record("h1b-scv1.summary", 0, 0.0, "INFO", "", sha256=sha(Path(values["MR_PRE_FINAL_GATE"])),
                     **{f"h1b_{k}": hb.get(k) for k in ("schema_version", "status", "reason", "direction", "ci95")})
        if step == "adapter-schedule-hashes":
            r.record("schedule-hashes.summary", 0, 0.0, "INFO", "", production_command=True,
                     sha256=sha(Path(values["MR_FINAL_SCHEDULE_HASHES"])),
                     runs=len(json.loads(Path(values["MR_FINAL_SCHEDULE_HASHES"]).read_text())
                              ["final_schedule_sha256_by_run"]))
        if step == "pipeline_v4-freeze":
            run = json.loads((Path(values["MR_RESULTS"]) / "freeze-main7b" / "pipeline-v4-run.json").read_text())
            r.record("freeze-main7b.summary", 0, 0.0, "INFO", "", wp5_contract_dev_check=run.get("wp5_contract_dev_check"),
                     receipt_sha256=run["model_freeze"].get("receipt_sha256"),
                     h1b_report_file_sha256=run.get("h1b_report_file_sha256"), mu_hat_check=run.get("mu_hat_check"))
    # evaluate pass criteria (as in the round-17 rerun)
    from analysis.main import pipeline_v4 as pv4

    ev = Path(values["MR_RESULTS"]) / "evaluate"
    log = Path(values["MR_FINAL_OPENING_LOG"])
    lines = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()] if log.is_file() else []
    opened = [ln for ln in lines if ln.get("event") == "OPENED"]
    rep7 = json.loads((ev / pv4.FINAL_REPORT_FILE).read_text(encoding="utf-8"))
    e5 = ev / pv4.E5_REPORT_FILE
    rep5 = json.loads(e5.read_text(encoding="utf-8")) if e5.is_file() else {}
    comp7 = (rep7.get("final_run_completeness") or {}).get("status")
    comp5 = (rep5.get("final_run_completeness") or {}).get("status")
    st7, st5 = model_states(rep7), model_states(rep5)
    ok = (len(opened) == 1 and len(lines) == 1 and comp7 == "CONSISTENT" and bool(st7)
          and (not case.kernel or (comp5 == "CONSISTENT" and bool(st5))))
    r.record("evaluate.pass-criteria", 0, 0.0, "PASS" if ok else "FAIL", "", opening_log_lines=len(lines),
             opened_lines=len(opened), run_completeness_7b=comp7, run_completeness_e5=comp5,
             h1b=(rep7.get("comparisons") or {}).get("H1b", {}).get("status"),
             h1b_reason=(rep7.get("comparisons") or {}).get("H1b", {}).get("reason"),
             model_states_7b=st7, model_states_e5=st5)
    if case.kernel:
        res = Path(values["MR_RESULTS"])
        r.run("display-NOT-A-SHEET-LINE", [sys.executable, "-c", DISPLAY, str(ev), str(res / "fit-dev-main7b" / "dev-fit.json"),
                                           str(res / "fit-dev-external3b" / "dev-fit.json"), str(res / "display")],
              note="rendering has no production command; the R2 inline renderer")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
