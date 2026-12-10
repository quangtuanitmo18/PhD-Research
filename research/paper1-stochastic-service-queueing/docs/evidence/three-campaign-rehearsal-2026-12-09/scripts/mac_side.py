"""R2 Mac side (batch plan (iii) R2, 2026-12-09): the analysis chain on the fake-engine exports of one rehearsal run.

Usage (from P, with the main .venv python):
    HOME=<fake home> python mac_side.py <scratch of the driver run> <label> [--contingent]

Every step is the production CLI in its own process; outcomes go to <results>/mac-outcomes.jsonl (one row per step,
refusals included). Outputs live under $HOME/paper1-results/rehearsal/<label>/ (the CLI's rehearsal rule), with
HOME pointed at a scratch directory so the real ~/paper1-results is never touched.

Stand-ins (rehearsal only, never signatures or attestations): the G1, G3 dry-run, G4, G6 and G7 files are written
as PASS with the evidence line "REHEARSAL stand-in"; the WP5 re-sign record uses REHEARSAL_NOT_A_SIGNATURE.
FINAL is opened only by `pipeline_v4 evaluate` (its sealed gate); this script never reads sealed-final/ content.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

P = Path.cwd()
PY = sys.executable
DEV, DEV3, FINAL = "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final"
REPL, TOPUP = "nvidia-campaign-v4-dev-replacement", "nvidia-campaign-v4-dev-topup"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Mac:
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
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        print(f"[mac] {step}: {status} rc={rc} {wall:.0f}s {reason[:300]}", flush=True)

    def run(self, step: str, argv: list[object], *, ok_codes: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
        argv = [str(a) for a in argv]
        done = self.logs / f"{step}.done"
        if done.is_file():  # second pass (after FINAL export): a step that passed is not rerun (outputs are write-once)
            saved = json.loads(done.read_text(encoding="utf-8"))
            return subprocess.CompletedProcess(argv, saved["rc"], saved["stdout"], "")
        t0 = time.monotonic()
        proc = subprocess.run(argv, cwd=P, capture_output=True, text=True, check=False)
        (self.logs / f"{step}.log").write_text(f"$ {' '.join(argv)}\nrc={proc.returncode}\n--- stdout\n{proc.stdout}\n"
                                              f"--- stderr\n{proc.stderr}\n", encoding="utf-8")
        refused = " | ".join(ln.strip() for ln in (proc.stderr + "\n" + proc.stdout).splitlines()
                             if "refused" in ln or "REFUSED" in ln or "Error" in ln or "WARNING" in ln)[-1500:]
        status = "PASS" if proc.returncode in ok_codes else "REFUSED"
        if proc.returncode in ok_codes and proc.returncode != 0:
            status = f"RC{proc.returncode}"
        self.record(step, proc.returncode, time.monotonic() - t0, status, refused, argv=argv)
        if proc.returncode in ok_codes:
            done.write_text(json.dumps({"rc": proc.returncode, "stdout": proc.stdout}), encoding="utf-8")
        return proc

    # ---- copies
    def extract(self, cid: str) -> Path | None:
        tars = sorted((self.scratch / "copies" / cid).glob("*.tar"))
        receipt = self.scratch / "receipts" / cid / "copy-receipt.json"
        if not tars or not receipt.is_file():
            self.record(f"extract-{cid}", None, 0.0, "NOT_RUN", "no verified copy")
            return None
        dest = self.copies / cid
        if not dest.exists():
            dest.mkdir(parents=True)
            with tarfile.open(tars[0]) as tf:
                tf.extractall(dest, filter="data")  # noqa: S202 - our own export, verified by verify-copy
        self.record(f"extract-{cid}", 0, 0.0, "PASS", archive_sha256=sha(tars[0]), receipt_sha256=sha(receipt))
        return dest

    def run_file(self, out: Path) -> dict:
        return json.loads((out / "pipeline-v4-run.json").read_text(encoding="utf-8"))


def attest(path: Path, gate: str) -> Path:
    path.write_text(json.dumps({"gate": gate, "outcome": "PASS", "evidence": [
        "REHEARSAL stand-in on fake-engine data (batch plan (iii) R2); not an attestation"],
        "note": "REHEARSAL_NOT_AN_ATTESTATION"}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def main(argv: list[str]) -> int:
    scratch, label = Path(argv[0]), argv[1]
    contingent = "--contingent" in argv
    m = Mac(scratch, label)
    dev, dev3, final = m.extract(DEV), m.extract(DEV3), m.extract(FINAL)
    repl = m.extract(REPL) if contingent else None
    top = m.extract(TOPUP) if contingent else None
    if dev is None:
        return 2
    assets = dev / "workload"
    dev_cfg = dev / "manifest" / f"{DEV}.toml"
    repl_cov = [] if repl is None else ["--replacement-campaign-dir", repl, "--replacement-campaign-config",
                                        repl / "manifest" / f"{REPL}.toml"]
    repl_pv = [] if repl is None else ["--replacement-campaign-dir", repl, "--replacement-config",
                                       repl / "manifest" / f"{REPL}.toml"]
    top_dir = [] if top is None else ["--topup-campaign-dir", top]
    top_pv = [] if top is None else ["--topup-campaign-dir", top, "--topup-config", top / "manifest" / f"{TOPUP}.toml"]
    R = m.res

    # pre-FINAL gate (coverage; the WP5 decision follows the 7B fit-dev)
    m.run("coverage-dev", [PY, "-m", "analysis.preregistered.coverage_gates_v4", "--campaign-dir", dev,
                           "--asset-root", assets, "--out", R / "coverage-dev.json"], ok_codes=(0, 1))
    if top is not None:
        m.run("coverage-dev-with-topup", [PY, "-m", "analysis.preregistered.coverage_gates_v4",
                                          "--campaign-dir", dev, "--asset-root", assets, *top_dir,
                                          "--out", R / "coverage-dev-with-topup.json"], ok_codes=(0, 1))
    if dev3 is not None:
        m.run("coverage-dev-3b", [PY, "-m", "analysis.preregistered.coverage_gates_v4", "--model-id",
                                  "external3b", "--campaign-dir", dev3, "--asset-root", dev3 / "workload",
                                  "--out", R / "coverage-dev-3b.json"], ok_codes=(0, 1))

    # C.1: 7B fit-dev (the driver's mac-fit-dev argv: replacement and top-up beside the DEV copy)
    sys.path.insert(0, str(P))
    from tests.t3_fake_vllm.rehearsal_three_campaigns import fit_dev_argv

    fit_out = R / "fit-dev-main7b"
    if m.run("fit-dev-main7b", fit_dev_argv(PY, dev, assets, fit_out, replacement_campaign_dir=repl,
                                             topup_campaign_dir=top, rehearsal=False)).returncode != 0:
        return 2
    fit_run = m.run_file(fit_out)
    fit_path = fit_out / "dev-fit.json"
    fit_sha = sha(fit_path)
    winner = json.loads(fit_path.read_text(encoding="utf-8")).get("selection_report", {}) or {}
    winning_family = winner.get("winning_family")
    m.record("fit-dev-main7b.summary", 0, 0.0, "INFO", "", dev_fit_sha256=fit_sha, winning_family=winning_family,
             mu_hat_check=fit_run.get("mu_hat_check"))

    # WP5 decision (stand-in attestations), contract dry run, rehearsal re-sign, write
    att = R / "attest"
    att.mkdir(exist_ok=True)
    gfiles = {"--g1": attest(att / "g1.json", "G1"), "--g3-dry-run": attest(att / "g3-dry-run.json", "G3"),
              "--g4": attest(att / "g4.json", "G4"), "--g6": attest(att / "g6.json", "G6"),
              "--g7": attest(att / "g7.json", "G7")}
    decision = R / "wp5-decision.json"
    wf = ["--winning-family", winning_family] if winning_family else []
    m.run("wp5-gates", [PY, "-m", "analysis.preregistered.wp5_gates", "--campaign-dir", dev,
                        "--asset-root", assets, *wf, "--dev-fit", fit_path, "--expected-dev-fit-sha256", fit_sha,
                        *[x for kv in gfiles.items() for x in kv], *repl_cov, *top_dir, "--out", decision],
          ok_codes=(0, 1))
    contract_path = None
    if decision.is_file():
        dsha = sha(decision)
        wcommon = ["--campaign-dir", dev, *repl_pv, *top_dir, "--wp5-decision", decision,
                   "--wp5-decision-sha256", dsha, "--dev-fit", fit_path, "--dev-fit-sha256", fit_sha]
        dry = m.run("wp5-contract-dry-run", [PY, "-m", "analysis.main.pipeline_v4", "wp5-contract", *wcommon,
                                             "--out", R / "wp5-contract-dry", "--dry-run"])
        if dry.returncode == 0:
            record = make_resign_record(R / "wp5-resign-values.md", dry.stdout)
            w = m.run("wp5-contract", [PY, "-m", "analysis.main.pipeline_v4", "wp5-contract", *wcommon,
                                       "--resign-record", record, "--out", R / "wp5-contract"])
            if w.returncode == 0:
                contract_path = R / "wp5-contract" / "wp5-contract.json"
    if contract_path is None:
        m.record("wp5-contract.result", None, 0.0, "INFO", "no FROZEN_WP5 contract; the freeze takes an UNSUPPORTED one")
        contract_path = unsupported_contract(R, decision)

    if final is None:
        return 2
    # FINAL digests (Mac, from the verified copy)
    final_tar = sorted((scratch / "copies" / FINAL).glob("*.tar"))[0]
    final_receipt = scratch / "receipts" / FINAL / "copy-receipt.json"
    d = m.run("sealed-final-digest", [PY, "-m", "analysis.preregistered.sealed_final", "digest", "--archive",
                                      final_tar, "--copy-receipt", final_receipt])
    sealed = d.stdout.strip()
    hashes = R / "final-schedule-hashes.json"
    m.run("final-schedule-hashes", [PY, "-c", SCHEDULE_HASHES, final / "manifest" / f"{FINAL}.toml",
                                    final / "workload", final, hashes])
    frz_common = ["--wp5-contract", contract_path, "--final-config", final / "manifest" / f"{FINAL}.toml",
                  "--final-schedule-hashes", hashes, "--sealed-final-inventory-sha256", sealed]
    frz7 = R / "freeze-main7b"
    if m.run("freeze-main7b", [PY, "-m", "analysis.main.pipeline_v4", "freeze", "--dev-fit", fit_path,
                               "--dev-fit-sha256", fit_sha, "--campaign-dir", dev, "--asset-root", assets, "--config",
                               dev_cfg, *repl_pv, *top_pv, *frz_common, "--out", frz7]).returncode != 0:
        return 2
    f7 = m.run_file(frz7)
    m.record("freeze-main7b.summary", 0, 0.0, "INFO", "", wp5_contract_dev_check=f7.get("wp5_contract_dev_check"),
             wp5_status=(f7.get("model_freeze") or {}).get("wp5_status"))
    mf = f7["model_freeze"]
    parent = ["--parent-manifest", mf["manifest_path"], "--parent-receipt", mf["receipt_path"],
              "--parent-receipt-sha256", mf["receipt_sha256"]]
    top3_pv = [] if top is None else top_pv
    fit3 = R / "fit-dev-external3b"
    if dev3 is None or m.run("fit-dev-external3b", [PY, "-m", "analysis.main.pipeline_v4", "fit-dev", "--campaign-dir",
                                                     dev3, "--asset-root", dev3 / "workload", "--config",
                                                     dev3 / "manifest" / f"{DEV3}.toml", "--model-id", "external3b",
                                                     *parent, *top3_pv, "--out", fit3]).returncode != 0:
        return 2
    fit3_path = fit3 / "dev-fit.json"
    frz3 = R / "freeze-external3b"
    if m.run("freeze-3b", [PY, "-m", "analysis.main.pipeline_v4", "freeze-3b", "--dev-fit", fit3_path,
                           "--dev-fit-sha256", sha(fit3_path), *parent, "--campaign-dir", dev3, "--asset-root",
                           dev3 / "workload", "--config", dev3 / "manifest" / f"{DEV3}.toml", *top3_pv, *frz_common,
                           "--out", frz3]).returncode != 0:
        return 2
    m3 = m.run_file(frz3)["model_freeze"]
    from analysis.preregistered import sealed_final as sf

    opening_log = sf.opening_log_path(final, FINAL)
    ev = R / "evaluate"
    r = m.run("evaluate", [PY, "-m", "analysis.main.pipeline_v4", "evaluate", "--manifest", mf["manifest_path"],
                           "--receipt", mf["receipt_path"], "--receipt-sha256", mf["receipt_sha256"],
                           "--manifest-3b", m3["manifest_path"], "--receipt-3b", m3["receipt_path"],
                           "--receipt-3b-sha256", m3["receipt_sha256"], "--campaign-dir", final, "--copy-receipt",
                           final_receipt, "--asset-root", final / "workload", "--final-config",
                           final / "manifest" / f"{FINAL}.toml", "--opening-log", opening_log, "--dev-campaign-dir",
                           dev, "--dev-config", dev_cfg, "--dev-asset-root", assets, *repl_pv, *top_pv,
                           "--out", ev])
    if r.returncode == 0 and opening_log.is_file():
        lines = [json.loads(x) for x in opening_log.read_text(encoding="utf-8").splitlines() if x.strip()]
        m.record("opening-log", 0, 0.0, "INFO", "", opening_log_lines=len(lines),
                 opened_stages=sorted({str(s) for ln in lines for s in (ln.get("stages") or [])}))
        m.run("display", [PY, "-c", DISPLAY, ev, fit_path, fit3_path, R / "display"])
    return 0 if r.returncode == 0 else 2


SCHEDULE_HASHES = r"""
import sys
from pathlib import Path
from analysis.adapter.common import canonical_bytes, load_scenario_freeze, plan_field, run_plans
from analysis.adapter.schedule import final_schedule_hashes
from analysis.preregistered.campaign_rows import inventory_rows
config, asset_root, campaign, out = (Path(a) for a in sys.argv[1:])
plans = run_plans(config)
ids = [rid for rid, p in plans.items() if plan_field(p, "split") == "FINAL"]
by_run, _ = inventory_rows(asset_root, ids)
hashes = final_schedule_hashes(plans, by_run, load_scenario_freeze(campaign), splits=("FINAL",))
out.write_bytes(canonical_bytes({"final_schedule_sha256_by_run": hashes, "splits": ["FINAL"]}))
print(len(hashes))
"""

DISPLAY = r"""
import json, sys
from pathlib import Path
from analysis.main import pipeline_v4 as pv4
from analysis.rehearsal import display_v4 as dv
ev, f7, f3, out = (Path(a) for a in sys.argv[1:])
report = json.loads((ev / pv4.FINAL_REPORT_FILE).read_text(encoding="utf-8"))
report_e5 = json.loads((ev / pv4.E5_REPORT_FILE).read_text(encoding="utf-8"))
fit7 = pv4.load_dev_fit(f7, expected_sha256=__import__("hashlib").sha256(f7.read_bytes()).hexdigest())
fit3 = pv4.load_dev_fit(f3, expected_sha256=__import__("hashlib").sha256(f3.read_bytes()).hexdigest())
labels = {**dv.ENGLISH_LABELS, "data_label": "fake-engine rehearsal (not NVIDIA evidence)"}
out.mkdir()
for name, text in dv.render_all(report, report_e5, fit7, fit3, labels=labels).items():
    (out / name).write_text(text, encoding="utf-8")
print(len(list(out.iterdir())))
"""


def make_resign_record(path: Path, dry_stdout: str) -> Path:
    """The template with the dry run's printed rows, code_commit and the rehearsal stand-in signer (outside
    docs/decisions; accepted only with --rehearsal)."""
    template = (P / "docs" / "plans" / "2026-12-09-paper1-wp5-resign-template-plan.md").read_text(encoding="utf-8")
    printed = {}
    for ln in dry_stdout.splitlines():
        if ln.startswith("|") and ln.count("|") >= 4:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if len(cells) >= 3 and cells[1].startswith("`"):
                printed[cells[1]] = ln.rstrip()
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=P, capture_output=True, text=True, check=True).stdout.strip()
    out_lines = []
    for ln in template.splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")] if ln.startswith("|") else []
        if len(cells) >= 3 and cells[1] == "`code_commit`":
            out_lines.append(f'| code | `code_commit` | `"{commit}"` |')
        elif len(cells) >= 3 and cells[1] in printed:
            out_lines.append(printed[cells[1]])
        elif ln.startswith("| Researcher | | | |"):
            out_lines.append(f'| Researcher | REHEARSAL_NOT_A_SIGNATURE | {time.strftime("%Y-%m-%d")} | '
                             '"rehearsal, not a signature" |')
        else:
            out_lines.append(ln)
    path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return path


def unsupported_contract(res: Path, decision: Path) -> Path:
    """Section C.2: a decision that is not eligible, or no signed re-sign, gives the freeze an UNSUPPORTED contract
    with the reason (the P1 file)."""
    outcome = "no decision report"
    if decision.is_file():
        outcome = str(json.loads(decision.read_text(encoding="utf-8")).get("decision"))
    path = res / "wp5-contract-unsupported.json"
    if not path.exists():
        path.write_text(json.dumps({"status": "UNSUPPORTED", "reason": (
            f"rehearsal (fake engine): WP5 decision {outcome}; no FROZEN_WP5 contract was written "
            "(see mac-outcomes.jsonl)")}, sort_keys=True) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
