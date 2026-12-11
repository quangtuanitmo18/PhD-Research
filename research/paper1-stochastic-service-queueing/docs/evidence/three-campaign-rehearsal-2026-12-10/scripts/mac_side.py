"""R2 run 2 Mac side (batch plan (iii) R2 run 2; reviewer ruling 2026-12-10 Q47 (1)/(3)): the analysis chain on the
fake-engine exports of one driver run with the contingent path (lost OPEN-DEV SELECTION run, replacement, top-up).

Usage (from P, with the main .venv python):
    HOME=<fake home> PYTHONPATH=src:. python mac_side.py <scratch of the driver run> <label>

Differences from run 1's script (docs/evidence/three-campaign-rehearsal-2026-12-09/scripts/mac_side.py):
- the replacement and top-up exports are always extracted and passed to every step the reports name
  (coverage_gates_v4 --topup-campaign-dir; wp5_gates --replacement-campaign-dir/--replacement-campaign-config/
  --topup-campaign-dir; fit-dev/freeze/evaluate --replacement-*/--topup-*);
- coverage is run before and after the top-up (gate before/after);
- the UNSUPPORTED contract is written by the tool, ``pipeline_v4 wp5-contract --unsupported`` (dry run, then
  write), never by hand (Q47 (1));
- after ``evaluate`` the pass criteria of Q47 (1) are checked: every model in a set state, exactly one OPENED line
  in the opening log, run completeness CONSISTENT with the ledger (7B and E5 reports).

No step runs with ``--rehearsal``: the driver's campaigns carry no rehearsal marker (run 1 finding F2;
REHEARSAL_FLAG_ON_REAL_DATA), so the stand-in attestations (G1, G3 dry run, G4, G6, G7) carry the label
REHEARSAL_NOT_AN_ATTESTATION in their files instead. Outputs live under $HOME/paper1-results/rehearsal/<label>/
with HOME pointed at a scratch directory, so the real ~/paper1-results is never touched. FINAL is opened only by
``pipeline_v4 evaluate`` (its sealed gate); this script never reads sealed-final/ content.
"""

from __future__ import annotations

import collections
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
            fh.write(json.dumps(row, sort_keys=True, default=str) + "\n")
        print(f"[mac] {step}: {status} rc={rc} {wall:.0f}s {reason[:300]}", flush=True)

    def run(self, step: str, argv: list[object], *, ok_codes: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
        argv = [str(a) for a in argv]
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
        return proc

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
        "REHEARSAL stand-in on fake-engine data (batch plan (iii) R2 run 2); not an attestation"],
        "note": "REHEARSAL_NOT_AN_ATTESTATION"}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def gate_summary(path: Path) -> dict:
    if not path.is_file():
        return {"missing": True}
    rep = json.loads(path.read_text(encoding="utf-8"))
    gates = rep.get("gates")
    out: dict = {"all_passed": rep.get("all_passed")}
    if isinstance(gates, dict):
        out["gates"] = {k: (v.get("passed") if isinstance(v, dict) else v) for k, v in gates.items()}
    elif isinstance(gates, list):
        out["gates"] = {str(g.get("gate") or g.get("name")): g.get("passed") for g in gates if isinstance(g, dict)}
        out["c_adm_counts"] = next((g.get("counts") for g in gates if isinstance(g, dict)
                                    and g.get("gate") == "C_ADM_LEVELS"), None)
    if isinstance(rep.get("topup"), dict):
        t = rep["topup"]
        out["topup"] = {"gate_changes": t.get("gate_changes"), "rows_used_topup": t.get("rows_used_topup"),
                        "before_topup": {k: v for k, v in (t.get("before_topup") or {}).items() if k != "gates"}}
    return out


def model_states(report: object) -> dict[str, dict[str, int]]:
    """Every ``{<name>: {"status": ...}}`` entry of a report, counted by name and status (states only)."""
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


def main(argv: list[str]) -> int:
    scratch, label = Path(argv[0]), argv[1]
    m = Mac(scratch, label)
    dev, dev3, final = m.extract(DEV), m.extract(DEV3), m.extract(FINAL)
    repl, top = m.extract(REPL), m.extract(TOPUP)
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

    # pre-FINAL gate: coverage before and after the top-up (7B), and 3B
    m.run("coverage-dev", [PY, "-m", "analysis.preregistered.coverage_gates_v4", "--campaign-dir", dev,
                           "--asset-root", assets, "--out", R / "coverage-dev.json"], ok_codes=(0, 1))
    m.record("coverage-dev.summary", 0, 0.0, "INFO", "", **gate_summary(R / "coverage-dev.json"))
    if top is not None:
        m.run("coverage-dev-with-topup", [PY, "-m", "analysis.preregistered.coverage_gates_v4",
                                          "--campaign-dir", dev, "--asset-root", assets, *top_dir,
                                          "--out", R / "coverage-dev-with-topup.json"], ok_codes=(0, 1))
        m.record("coverage-dev-with-topup.summary", 0, 0.0, "INFO", "",
                 **gate_summary(R / "coverage-dev-with-topup.json"))
    if dev3 is not None:
        m.run("coverage-dev-3b", [PY, "-m", "analysis.preregistered.coverage_gates_v4", "--model-id",
                                  "external3b", "--campaign-dir", dev3, "--asset-root", dev3 / "workload",
                                  "--out", R / "coverage-dev-3b.json"], ok_codes=(0, 1))

    # C.1: 7B fit-dev (the driver's argv: replacement and top-up beside the DEV copy)
    sys.path.insert(0, str(P))
    from tests.t3_fake_vllm.rehearsal_three_campaigns import fit_dev_argv

    fit_out = R / "fit-dev-main7b"
    if m.run("fit-dev-main7b", fit_dev_argv(PY, dev, assets, fit_out, replacement_campaign_dir=repl,
                                             topup_campaign_dir=top, rehearsal=False)).returncode != 0:
        return 2
    fit_run = m.run_file(fit_out)
    fit_path = fit_out / "dev-fit.json"
    fit_sha = sha(fit_path)
    fit = json.loads(fit_path.read_text(encoding="utf-8"))
    winning_family = (fit.get("selection_report") or {}).get("winning_family")
    prov = fit.get("provenance") or {}
    m.record("fit-dev-main7b.summary", 0, 0.0, "INFO", "", dev_fit_sha256=fit_sha, winning_family=winning_family,
             mu_hat_check=fit_run.get("mu_hat_check"),
             replacement_in_provenance=bool(prov.get("replacement")),
             topup_ledger_sha256=(prov.get("topup") or {}).get("ledger_sha256"))

    # WP5 decision (stand-in attestations; G2 with the replacement in the lost slot)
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
    if not decision.is_file():
        m.record("wp5-decision.result", None, 0.0, "STOP", "no decision report")
        return 2
    dec = json.loads(decision.read_text(encoding="utf-8"))
    g2 = (dec.get("gates") or {}).get("G2") or {}
    m.record("wp5-decision.summary", 0, 0.0, "INFO", "", decision=dec.get("decision"),
             gate_outcomes={k: (v.get("outcome") if isinstance(v, dict) else v)
                            for k, v in (dec.get("gates") or {}).items()},
             g2_stand_ins=g2.get("stand_ins"), g2_missing=g2.get("missing_cells_or_seeds"),
             g2_lost_run_traces=g2.get("lost_run_traces_descriptive"))
    dsha = sha(decision)

    # UNSUPPORTED branch (Q47 (1)): the tool writes the contract from the decision report
    ucommon = ["--unsupported", "--campaign-dir", dev, *repl_pv, *top_dir, "--wp5-decision", decision,
               "--wp5-decision-sha256", dsha, "--dev-fit", fit_path, "--dev-fit-sha256", fit_sha]
    dry = m.run("wp5-contract-unsupported-dry-run", [PY, "-m", "analysis.main.pipeline_v4", "wp5-contract", *ucommon,
                                                      "--out", R / "wp5-contract", "--dry-run"])
    if dry.returncode != 0:
        return 2
    w = m.run("wp5-contract-unsupported", [PY, "-m", "analysis.main.pipeline_v4", "wp5-contract", *ucommon,
                                           "--out", R / "wp5-contract"])
    if w.returncode != 0:
        return 2
    contract_path = R / "wp5-contract" / "wp5-contract.json"
    wrun = json.loads((R / "wp5-contract" / "pipeline-v4-run.json").read_text(encoding="utf-8"))
    m.record("wp5-contract-unsupported.summary", 0, 0.0, "INFO", "", contract=json.loads(
        contract_path.read_text(encoding="utf-8")), contract_sha256=sha(contract_path), bindings=wrun.get("bindings"),
        release_json_check=wrun.get("release_json_check"))

    if final is None:
        return 2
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
    mf = f7["model_freeze"]
    m.record("freeze-main7b.summary", 0, 0.0, "INFO", "", wp5_contract_dev_check=f7.get("wp5_contract_dev_check"),
             wp5_status=mf.get("wp5_status"), receipt_sha256=mf.get("receipt_sha256"),
             manifest_has_service_model=mf.get("service_model") is not None if "service_model" in mf else None,
             g5=f7.get("g5_outcome") or f7.get("g5"), mu_hat_check=f7.get("mu_hat_check"))
    parent = ["--parent-manifest", mf["manifest_path"], "--parent-receipt", mf["receipt_path"],
              "--parent-receipt-sha256", mf["receipt_sha256"]]
    fit3 = R / "fit-dev-external3b"
    if dev3 is None or m.run("fit-dev-external3b", [PY, "-m", "analysis.main.pipeline_v4", "fit-dev", "--campaign-dir",
                                                     dev3, "--asset-root", dev3 / "workload", "--config",
                                                     dev3 / "manifest" / f"{DEV3}.toml", "--model-id", "external3b",
                                                     *parent, *top_pv, "--out", fit3]).returncode != 0:
        return 2
    fit3_path = fit3 / "dev-fit.json"
    frz3 = R / "freeze-external3b"
    if m.run("freeze-3b", [PY, "-m", "analysis.main.pipeline_v4", "freeze-3b", "--dev-fit", fit3_path,
                           "--dev-fit-sha256", sha(fit3_path), *parent, "--campaign-dir", dev3, "--asset-root",
                           dev3 / "workload", "--config", dev3 / "manifest" / f"{DEV3}.toml", *top_pv, *frz_common,
                           "--out", frz3]).returncode != 0:
        return 2
    m3 = m.run_file(frz3)["model_freeze"]
    m.record("freeze-3b.summary", 0, 0.0, "INFO", "", receipt_sha256=m3.get("receipt_sha256"),
             wp5_status=m3.get("wp5_status"))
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
    if r.returncode != 0:
        return 2
    lines = [json.loads(x) for x in opening_log.read_text(encoding="utf-8").splitlines() if x.strip()] \
        if opening_log.is_file() else []
    opened = [ln for ln in lines if ln.get("event") == "OPENED"]
    from analysis.main import pipeline_v4 as pv4

    rep7 = json.loads((ev / pv4.FINAL_REPORT_FILE).read_text(encoding="utf-8"))
    rep5 = json.loads((ev / pv4.E5_REPORT_FILE).read_text(encoding="utf-8"))
    st7, st5 = model_states(rep7), model_states(rep5)
    comp7 = (rep7.get("final_run_completeness") or {}).get("status")
    comp5 = (rep5.get("final_run_completeness") or {}).get("status")
    ok = (len(opened) == 1 and len(lines) == 1 and comp7 == "CONSISTENT" and comp5 == "CONSISTENT"
          and bool(st7) and bool(st5))
    m.record("evaluate.pass-criteria", 0, 0.0, "PASS" if ok else "FAIL", "",
             opening_log_lines=len(lines), opened_lines=len(opened),
             opened_stages=sorted({str(s) for ln in lines for s in (ln.get("stages") or [])}),
             run_completeness_7b=comp7, run_completeness_e5=comp5,
             runs_not_given_7b=(rep7.get("final_run_completeness") or {}).get("runs_not_given"),
             runs_not_given_e5=(rep5.get("final_run_completeness") or {}).get("runs_not_given"),
             model_states_7b=st7, model_states_e5=st5)
    m.run("display", [PY, "-c", DISPLAY, ev, fit_path, fit3_path, R / "display"])
    return 0 if ok else 1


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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
