"""R2 run 4 Mac-side RERUN (reviewer round-17 ruling, brief step 7): run 4's script with the round-17 fixes, on
fresh copies of run 4's pod-side trees. Changes from run 4's script (docs/evidence/three-campaign-rehearsal-2026-12-15/
scripts/mac_side.py), nothing else:
- item 64: the 7B freeze is the sheet line as now written: ``h1b_scv1`` writes ``$MR_PRE_FINAL_GATE`` =
  ``<results>/h1b-scv1.json`` and ``freeze --pre-final-gate`` reads it (run 4's coverage-report probe is dropped: the
  sheet no longer binds the coverage report to MR_PRE_FINAL_GATE);
- item 63: the G2 summary records ``lost_run_traces_descriptive`` and a pass criterion checks that the lost run has
  read counts from the sealed session log, or NOT_AVAILABLE with a reason;
- item 60: the fit-dev summary also records the FEWER block's not-recorded note.

R2 run 4 Mac side (R2 run 4 brief 2026-12-15 = run 3 brief + "Run 4 changes"; reviewer pass rule Round 11;
items 49-58): the analysis chain on the fake-engine exports of one driver run (forced SELECTION loss ending in the D6
unconfirmed stop, NOT replaced: FEWER_SELECTION_RUNS through the signed second addendum, D10; one top-up whose rows
are read through the top-up export's own asset root, D9).

Usage (from P, with the main .venv python):
    HOME=<fake home> PYTHONPATH=src:. python mac_side.py <scratch of the driver run> <label> <release commit>

Differences from run 3's script (docs/evidence/three-campaign-rehearsal-2026-12-14/scripts/mac_side.py):
- no ``--without-topup`` pass (D9 fixed in 0d3571b): every top-up-reading tool gets the top-up flags as in the sheet;
- the fit-dev summary records the FEWER_SELECTION_RUNS block (addendum 2: run id, ledger status, stop reason,
  unconfirmed-stop reason) wherever it sits in the DevFit;
- the coverage summary records the top-up before/after block;
- the 3B fit, G1-3B and freeze-3b take no top-up (the only top-up is main7b; sheet E.2 "[--topup-...]" is the 3B
  top-up's, none ran);
- the 7B freeze is first tried exactly as the sheet line (``--pre-final-gate`` = the coverage report, E.1 item 3),
  recorded; then with the H1b report of ``analysis.preregistered.h1b_scv1`` (the schema ``freeze`` reads).

Differences from run 2's script (docs/evidence/three-campaign-rehearsal-2026-12-10/scripts/mac_side.py):
- every WP5 gate file is computed by ``analysis.preregistered.wp5_attest`` (G1, G3, G6 on DEV + top-up with the DEV
  fit; G4 and G7 on this checkout at <release commit> with the main .venv Python); no hand-written stand-in;
- the Gap 1/6B TRAIN-only report (production command, B = 2000 as coded, ``--workers 8``) starts in the background
  right after the 7B DEV fit (the 7B TRAIN set is final: pre-FINAL gate and top-up export done) and ``evaluate`` runs
  only after it is written (sheet E.1 item 5, E.4); its wall time is measured;
- G1-3B is attested and passed to ``freeze-3b --g1-3b``;
- the no-eligible-kernel branch (item 52) is handled: G3/G6 NOT_EVALUATED, freeze without M3, no 3B fit/freeze,
  ``evaluate --external3b-not-frozen``; an ELIGIBLE decision writes the FROZEN contract (no ``--unsupported``).

No step runs with ``--rehearsal`` (run 1 finding F2: the driver's campaigns are production-initialised). Outputs live
under $HOME/paper1-results/rehearsal/<label>/ with HOME pointed at a scratch directory. FINAL is opened only by
``pipeline_v4 evaluate``; this script never reads sealed-final/ content.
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


def find_key(node: object, key: str) -> object:
    """The first value stored under ``key`` anywhere in a JSON tree (None when absent)."""
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for v in node.values():
            hit = find_key(v, key)
            if hit is not None:
                return hit
    elif isinstance(node, list):
        for v in node:
            hit = find_key(v, key)
            if hit is not None:
                return hit
    return None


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


def attested(m: "Mac", step: str, argv: list[object], out: Path) -> dict:
    """Run one wp5_attest gate; returns a summary of the written file (outcome, reason) or the refusal."""
    proc = m.run(step, argv)
    if proc.returncode != 0 or not out.is_file():
        return {"written": False, "rc": proc.returncode}
    body = json.loads(out.read_text(encoding="utf-8"))
    summ = {"written": True, "outcome": body.get("outcome"), "attest_reason": body.get("reason"), "sha256": sha(out),
            "evidence": body.get("evidence")}
    m.record(f"{step}.summary", 0, 0.0, "INFO", "", **summ)
    return summ


def main(argv: list[str]) -> int:
    scratch, label, release_commit = Path(argv[0]), argv[1], argv[2]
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
        m.record("coverage-dev-3b.summary", 0, 0.0, "INFO", "", **gate_summary(R / "coverage-dev-3b.json"))

    # C.1: 7B fit-dev with the top-up (FEWER path: the lost run is not replaced)
    sys.path.insert(0, str(P))
    from tests.t3_fake_vllm.rehearsal_three_campaigns import fit_dev_argv

    fit_out = R / "fit-dev-main7b"
    if m.run("fit-dev-main7b", fit_dev_argv(PY, dev, assets, fit_out, replacement_campaign_dir=repl,
                                             topup_campaign_dir=top, rehearsal=False)).returncode != 0:
        return 2
    fit_run = m.run_file(fit_out)
    fit_path = fit_out / "dev-fit.json"
    fit_sha = sha(fit_path)
    fit_text = fit_path.read_text(encoding="utf-8")
    fit = json.loads(fit_text)
    winning_family = (fit.get("selection_report") or {}).get("winning_family")
    no_kernel = fit.get("selection_report") is None
    prov = fit.get("provenance") or {}
    m.record("fit-dev-main7b.summary", 0, 0.0, "INFO", "", dev_fit_sha256=fit_sha, winning_family=winning_family,
             no_eligible_kernel=no_kernel, mu_hat_check=fit_run.get("mu_hat_check"),
             fewer_selection_runs_in_fit="FEWER_SELECTION_RUNS" in fit_text,
             fewer_selection_runs=find_key(fit, "fewer_selection_runs"),
             replacement_in_provenance=bool(prov.get("replacement")),
             topup_ledger_sha256=(prov.get("topup") or {}).get("ledger_sha256"))

    # E.1 item 5: the TRAIN-only report, production command, in the background (does not block freeze)
    train_report = R / "gap1-6b-train-report.json"
    tr_cmd = [PY, "-m", "analysis.preregistered.train_only_report_v4", "--workers", "8", "--out", train_report,
              "--campaign-dir", dev, "--asset-root", assets, "--config", dev_cfg, *top_pv,
              "--dev-fit", fit_path, "--expected-dev-fit-sha256", fit_sha]
    tr_log = (m.logs / "train-only-report.log").open("w", encoding="utf-8")
    tr_t0 = time.monotonic()
    tr_proc = subprocess.Popen([str(a) for a in tr_cmd], cwd=P, stdout=tr_log, stderr=subprocess.STDOUT)
    m.record("train-only-report.started", 0, 0.0, "INFO", "", pid=tr_proc.pid, argv=[str(a) for a in tr_cmd])

    # wp5-attest: every gate computed (group (ii), after the pod part)
    att = R / "attest"
    att.mkdir(exist_ok=True)
    dev_in = ["--campaign-dir", dev, "--asset-root", assets, "--config", dev_cfg, "--dev-fit", fit_path,
              "--expected-dev-fit-sha256", fit_sha, *repl_pv, *top_pv]
    A = [PY, "-m", "analysis.preregistered.wp5_attest"]
    summ = {}
    for gate, name in (("G1", "g1"), ("G3", "g3-dry-run"), ("G6", "g6")):
        summ[gate] = attested(m, f"wp5-attest-{gate}", [*A, "--gate", gate, "--out", att / f"{name}.json", *dev_in],
                              att / f"{name}.json")
    summ["G4"] = attested(m, "wp5-attest-G4", [*A, "--gate", "G4", "--out", att / "g4.json", "--repo", P,
                                               "--release-commit", release_commit, "--python", PY], att / "g4.json")
    summ["G7"] = attested(m, "wp5-attest-G7", [*A, "--gate", "G7", "--out", att / "g7.json", "--repo", P,
                                               "--release-commit", release_commit], att / "g7.json")
    gfiles = {"--g1": att / "g1.json", "--g3-dry-run": att / "g3-dry-run.json", "--g4": att / "g4.json",
              "--g6": att / "g6.json", "--g7": att / "g7.json"}
    stand_ins = sorted(k for k, v in gfiles.items() if not v.is_file())
    m.record("wp5-attest.stand-ins", 0, 0.0, "INFO", "", missing_gate_files=stand_ins,
             outcomes={g: s.get("outcome") for g, s in summ.items()})
    decision = R / "wp5-decision.json"
    wf = ["--winning-family", winning_family] if winning_family else []
    m.run("wp5-gates", [PY, "-m", "analysis.preregistered.wp5_gates", "--campaign-dir", dev,
                        "--asset-root", assets, *wf, "--dev-fit", fit_path, "--expected-dev-fit-sha256", fit_sha,
                        *[x for kv in gfiles.items() for x in kv if Path(gfiles[kv[0]]).is_file()],
                        *repl_cov, *top_dir, "--out", decision], ok_codes=(0, 1))
    if not decision.is_file():
        m.record("wp5-decision.result", None, 0.0, "STOP", "no decision report")
        return 2
    dec = json.loads(decision.read_text(encoding="utf-8"))
    g2 = (dec.get("gates") or {}).get("G2") or {}
    (R / "g2-excerpt.json").write_text(json.dumps(g2, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    m.record("wp5-decision.summary", 0, 0.0, "INFO", "", decision=dec.get("decision"),
             gate_outcomes={k: (v.get("outcome") if isinstance(v, dict) else v)
                            for k, v in (dec.get("gates") or {}).items()},
             g2_stand_ins=g2.get("stand_ins"), g2_missing=g2.get("missing_cells_or_seeds"),
             g2_lost_run_traces=g2.get("lost_run_traces_descriptive"),
             fewer_selection_runs="FEWER_SELECTION_RUNS" in json.dumps(dec, default=str))
    lost = g2.get("lost_run_traces_descriptive") or {}
    lost_rows = list((lost.get("runs") or {}).values())

    def _lost_ok(tr: object) -> bool:  # read counts, or NOT_AVAILABLE with a reason (round-17 rerun criterion)
        if not isinstance(tr, dict):
            return False
        if tr.get("read") is True:
            return all(k in tr for k in ("decisions", "blocked_decisions", "max_running"))
        return bool(tr.get("reason"))
    g2_ok = bool(lost_rows) and lost.get("gate") is False and all(_lost_ok(v) for v in lost_rows)
    m.record("g2-lost-run.pass-criterion", 0, 0.0, "PASS" if g2_ok else "FAIL", "", lost_run_traces=lost)
    dsha = sha(decision)
    eligible = str(dec.get("decision")) == "ELIGIBLE"

    # the contract: written by the tool (UNSUPPORTED branch expected at tiny size)
    ucommon = [*([] if eligible else ["--unsupported"]), "--campaign-dir", dev, *repl_pv, *top_dir,
               "--wp5-decision", decision, "--wp5-decision-sha256", dsha, "--dev-fit", fit_path,
               "--dev-fit-sha256", fit_sha]
    tag = "wp5-contract" if eligible else "wp5-contract-unsupported"
    if m.run(f"{tag}-dry-run", [PY, "-m", "analysis.main.pipeline_v4", "wp5-contract", *ucommon,
                                "--out", R / "wp5-contract", "--dry-run"]).returncode != 0:
        return 2
    if m.run(tag, [PY, "-m", "analysis.main.pipeline_v4", "wp5-contract", *ucommon,
                   "--out", R / "wp5-contract"]).returncode != 0:
        return 2
    contract_path = R / "wp5-contract" / "wp5-contract.json"
    wrun = json.loads((R / "wp5-contract" / "pipeline-v4-run.json").read_text(encoding="utf-8"))
    m.record(f"{tag}.summary", 0, 0.0, "INFO", "", contract=json.loads(contract_path.read_text(encoding="utf-8")),
             contract_sha256=sha(contract_path), bindings=wrun.get("bindings"),
             release_json_check=wrun.get("release_json_check"))

    def wait_train_report() -> bool:
        t_wait = time.monotonic()
        rc_tr = tr_proc.wait()
        tr_log.close()
        tr_wall = time.monotonic() - tr_t0
        m.record("train-only-report", rc_tr, tr_wall, "PASS" if rc_tr == 0 and train_report.is_file() else "REFUSED",
                 "", waited_for_s=round(time.monotonic() - t_wait, 1),
                 written=train_report.is_file() and train_report.stat().st_size > 0,
                 sha256=sha(train_report) if train_report.is_file() else None)
        if train_report.is_file():
            trb = json.loads(train_report.read_text(encoding="utf-8"))
            m.record("train-only-report.summary", 0, 0.0, "INFO", "",
                     **{k: trb.get(k) for k in ("role", "train_split_sha256", "wall_s", "analysis_code_hash")},
                     sections={k: (v.get("status") or v.get("outcome")) if isinstance(v, dict) else None
                               for k, v in trb.items() if isinstance(v, dict)})
        return train_report.is_file() and train_report.stat().st_size > 0

    if final is None:
        wait_train_report()
        for step in ("sealed-final-digest", "final-schedule-hashes", "freeze-main7b", "fit-dev-external3b",
                     "wp5-attest-G1-3B", "freeze-3b", "evaluate", "display"):
            m.record(step, None, 0.0, "NOT_RUN", "no verified FINAL copy")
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
    frz7_args = [PY, "-m", "analysis.main.pipeline_v4", "freeze", "--dev-fit", fit_path, "--dev-fit-sha256", fit_sha,
                 "--campaign-dir", dev, "--asset-root", assets, "--config", dev_cfg, *repl_pv, *top_pv, *frz_common]
    h1b = R / "h1b-scv1.json"
    m.run("h1b-scv1", [PY, "-m", "analysis.preregistered.h1b_scv1", "--campaign-dir", dev, "--asset-root", assets,
                       "--out", h1b])
    h1b_args = ["--pre-final-gate", h1b] if h1b.is_file() else []  # sheet E.1 item 3 (b) / C.1 freeze line
    if h1b.is_file():
        hb = json.loads(h1b.read_text(encoding="utf-8"))
        m.record("h1b-scv1.summary", 0, 0.0, "INFO", "", sha256=sha(h1b),
                 **{f"h1b_{k}": hb.get(k) for k in ("schema_version", "direction", "ci95", "scv1", "status")})
    if m.run("freeze-main7b-sheet-line", [*frz7_args, *h1b_args, "--out", frz7]).returncode != 0:
        return 2
    f7 = m.run_file(frz7)
    mf = f7["model_freeze"]
    m.record("freeze-main7b.summary", 0, 0.0, "INFO", "", wp5_contract_dev_check=f7.get("wp5_contract_dev_check"),
             wp5_status=mf.get("wp5_status"), receipt_sha256=mf.get("receipt_sha256"),
             m3=mf.get("m3") or mf.get("M3") or mf.get("m3_status"),
             g5=f7.get("g5_outcome") or f7.get("g5"), mu_hat_check=f7.get("mu_hat_check"))
    parent = ["--parent-manifest", mf["manifest_path"], "--parent-receipt", mf["receipt_path"],
              "--parent-receipt-sha256", mf["receipt_sha256"]]
    three_b: list[object] = []
    fit3_path = None
    if no_kernel:
        m.record("fit-dev-external3b", None, 0.0, "NOT_RUN", "7B DEV fit has no eligible kernel (item 52)")
        three_b = ["--external3b-not-frozen"]
    else:
        fit3 = R / "fit-dev-external3b"
        if dev3 is None or m.run("fit-dev-external3b", [PY, "-m", "analysis.main.pipeline_v4", "fit-dev",
                                                         "--campaign-dir", dev3, "--asset-root", dev3 / "workload",
                                                         "--config", dev3 / "manifest" / f"{DEV3}.toml",
                                                         "--model-id", "external3b", *parent,
                                                         "--out", fit3]).returncode != 0:
            return 2
        fit3_path = fit3 / "dev-fit.json"
        fit3_sha = sha(fit3_path)
        g13 = att / "g1-3b.json"
        attested(m, "wp5-attest-G1-3B", [*A, "--gate", "G1-3B", "--out", g13, "--campaign-dir", dev3,
                                         "--asset-root", dev3 / "workload", "--config",
                                         dev3 / "manifest" / f"{DEV3}.toml", "--dev-fit", fit3_path,
                                         "--expected-dev-fit-sha256", fit3_sha], g13)
        g13_args = ["--g1-3b", g13, "--g1-3b-sha256", sha(g13)] if g13.is_file() else []
        frz3 = R / "freeze-external3b"
        if m.run("freeze-3b", [PY, "-m", "analysis.main.pipeline_v4", "freeze-3b", "--dev-fit", fit3_path,
                               "--dev-fit-sha256", fit3_sha, *parent, "--campaign-dir", dev3, "--asset-root",
                               dev3 / "workload", "--config", dev3 / "manifest" / f"{DEV3}.toml",
                               *frz_common, *g13_args, "--out", frz3]).returncode != 0:
            return 2
        m3 = m.run_file(frz3)["model_freeze"]
        m.record("freeze-3b.summary", 0, 0.0, "INFO", "", receipt_sha256=m3.get("receipt_sha256"),
                 wp5_status=m3.get("wp5_status"), m3=m3.get("m3") or m3.get("M3") or m3.get("m3_status"))
        three_b = ["--manifest-3b", m3["manifest_path"], "--receipt-3b", m3["receipt_path"],
                   "--receipt-3b-sha256", m3["receipt_sha256"]]

    # E.4: evaluate only after the TRAIN-only report is written
    if not wait_train_report():
        m.record("evaluate", None, 0.0, "NOT_RUN", "sheet E.4: evaluate follows the TRAIN-only report (not written)")
        return 2
    from analysis.preregistered import sealed_final as sf

    opening_log = sf.opening_log_path(final, FINAL)
    ev = R / "evaluate"
    r = m.run("evaluate", [PY, "-m", "analysis.main.pipeline_v4", "evaluate", "--manifest", mf["manifest_path"],
                           "--receipt", mf["receipt_path"], "--receipt-sha256", mf["receipt_sha256"], *three_b,
                           "--campaign-dir", final, "--copy-receipt", final_receipt, "--asset-root",
                           final / "workload", "--final-config", final / "manifest" / f"{FINAL}.toml",
                           "--opening-log", opening_log, "--dev-campaign-dir", dev, "--dev-config", dev_cfg,
                           "--dev-asset-root", assets, *repl_pv, *top_pv, "--out", ev])
    if r.returncode != 0:
        return 2
    lines = [json.loads(x) for x in opening_log.read_text(encoding="utf-8").splitlines() if x.strip()] \
        if opening_log.is_file() else []
    opened = [ln for ln in lines if ln.get("event") == "OPENED"]
    from analysis.main import pipeline_v4 as pv4

    rep7 = json.loads((ev / pv4.FINAL_REPORT_FILE).read_text(encoding="utf-8"))
    e5_path = ev / pv4.E5_REPORT_FILE
    rep5 = json.loads(e5_path.read_text(encoding="utf-8")) if e5_path.is_file() else {}
    st7, st5 = model_states(rep7), model_states(rep5)
    comp7 = (rep7.get("final_run_completeness") or {}).get("status")
    comp5 = (rep5.get("final_run_completeness") or {}).get("status")
    ok = (len(opened) == 1 and len(lines) == 1 and comp7 == "CONSISTENT" and bool(st7)
          and (no_kernel or (comp5 == "CONSISTENT" and bool(st5))))
    m.record("evaluate.pass-criteria", 0, 0.0, "PASS" if ok else "FAIL", "",
             opening_log_lines=len(lines), opened_lines=len(opened),
             opened_stages=sorted({str(s) for ln in lines for s in (ln.get("stages") or [])}),
             run_completeness_7b=comp7, run_completeness_e5=comp5,
             runs_not_given_7b=(rep7.get("final_run_completeness") or {}).get("runs_not_given"),
             runs_not_given_e5=(rep5.get("final_run_completeness") or {}).get("runs_not_given"),
             model_states_7b=st7, model_states_e5=st5)
    if fit3_path is not None:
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
