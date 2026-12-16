"""T9 post-checks (CPU-pod sheet section 12), run on the pod after the T3 chain test.

Reads the chain's artefacts only; changes nothing. Prints one PASS/FAIL line per check, then a JSON
record, and exits 1 if any check failed. Usage (image Python, PYTHONPATH=/workspace/t3):

    python -m tests.t3_fake_vllm.t9_post_checks --basetemp /workspace/t3-tmp \
        --rehearsal-root /workspace/rehearsal --out /workspace/t3-evidence/post-checks.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

CAMPAIGN_ID = "nvidia-campaign-v4-pilot"
WORKLOAD_MEMBERS = (
    "workload/manifest.json",
    "workload/workloads/measurement-closed-inventory.jsonl",
    "workload/workloads/measurement-open-skeleton.jsonl",
)
MISSING_SHARE_LISTED_ABOVE = 0.10  # W-1 section 2a: listed, not a failure


def _paper1ctl() -> str:
    """The image's paper1ctl: next to the running interpreter (/opt/paper1-harness-venv/bin), else on PATH.

    T9 on 2h (O5): a non-login SSH shell has no venv on PATH, so a bare "paper1ctl" crashed the script.
    """
    sibling = Path(sys.executable).with_name("paper1ctl")
    found = str(sibling) if sibling.is_file() else shutil.which("paper1ctl")
    if found is None:
        raise SystemExit(f"paper1ctl not found next to {sys.executable} or on PATH")
    return found


def _chain_campaign(basetemp: Path) -> Path:
    """The full-chain test's pilot campaign (the qualify test makes its own, without a ledger of runs)."""
    found = [p.parents[1] for p in basetemp.rglob(f"{CAMPAIGN_ID}/manifest/campaign-ledger.json")
             if "full_rental_day_chain" in str(p)]
    if len(found) != 1:
        raise SystemExit(f"expected one chain campaign under {basetemp}, found {found}")
    return found[0]


def _warmup(campaign: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in sorted((campaign / "runs").glob("*/warmup-evidence.json")):
        ev = json.loads(path.read_text(encoding="utf-8")).get("warmup_evidence", {})
        out[path.parent.name] = {k: ev.get(k) for k in (
            "warmup_rule", "engine_warmth_gate", "engine_warmth_ratio", "engine_warmth_window_counts")}
    for path in sorted(campaign.rglob("*failure*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        detail = doc.get("warmup_failure_detail") or doc.get("detail") or {}
        if isinstance(detail, dict) and "engine_warmth_window_counts" in detail:
            out[f"FAILURE:{path.relative_to(campaign)}"] = {
                "reason": doc.get("reason"),
                "engine_warmth_window_counts": detail["engine_warmth_window_counts"]}
    return out


def _export_members(tar_path: Path) -> tuple[bool, dict]:
    rec: dict = {"archive": str(tar_path)}
    if not tar_path.is_file():
        return False, {**rec, "error": "archive missing"}
    with tarfile.open(tar_path) as tf:
        names = set(tf.getnames())
        inventory = json.load(tf.extractfile("manifest/export-inventory.json"))  # type: ignore[arg-type]
        freeze = json.load(tf.extractfile("qualification/scenario-freeze.json"))  # type: ignore[arg-type]
        digests = {m: hashlib.sha256(tf.extractfile(m).read()).hexdigest()  # type: ignore[union-attr]
                   for m in WORKLOAD_MEMBERS if m in names}
    rec["present"] = sorted(digests)
    rec["other_workload_members"] = sorted(n for n in names if n.startswith("workload/") and n not in WORKLOAD_MEMBERS
                                           and not n.endswith("/"))
    rec["inventory_matches"] = {m: inventory["files"].get(m, {}).get("sha256") == d for m, d in digests.items()}
    rec["manifest_equals_freeze_pin"] = (digests.get(WORKLOAD_MEMBERS[0])
                                         == freeze.get("raw_file_inventory", {}).get(WORKLOAD_MEMBERS[0]))
    ok = (len(digests) == len(WORKLOAD_MEMBERS) and all(rec["inventory_matches"].values())
          and rec["manifest_equals_freeze_pin"])
    return ok, rec


# ---- evidence-integrity post-checks (plan A2 Task 15; sample-size record 6D.5-6D.7, 6D.11 item 12) ----

_TERMINAL = ("COMPLETE", "PARTIAL", "FAILED")
_LOG_CAP_MIN_BYTES = 200 * 1024 * 1024


def g3_sealed(camp: Path) -> tuple[bool, dict]:
    """G3: every Condition C session (logs/ and sealed-final/logs/) is SEALED or COLLECTOR_FINAL and at
    least one .seal.json exists. Counts and campaign-relative names only."""
    from paper1.nvidia_raw_evidence import (
        admission_session_label,
        admission_session_status,
        admission_session_traces,
    )

    traces = admission_session_traces(camp)
    bad = []
    for trace in traces:
        status = admission_session_status(trace)
        if status not in {"COLLECTOR_FINAL", "SEALED"}:
            bad.append(f"{admission_session_label(camp, trace)}:{status}")
    seal_files = sum(1 for _ in Path(camp).rglob("*.seal.json"))
    rec = {"sessions": len(traces), "not_sealed": bad, "seal_files": seal_files}
    return bool(traces) and not bad and seal_files >= 1, rec


# Reviewer ruling 2026-12-14 item 54 (3): every run's session status, counted per status (printed by T9 and by the
# R2 driver after each stop-owned). Labels besides nvidia_raw_evidence.ADMISSION_SESSION_STATUSES:
FINAL_NOT_OPENED = "FINAL_NOT_OPENED"  # a FINAL run's bundle is never opened here
NO_BUNDLE = "NO_BUNDLE"  # no raw/<run>/bundle.json (a run that never started, or a PARTIAL run without one)
SESSION_NOT_RECORDED = "SESSION_NOT_RECORDED"  # the bundle names no session trace
SESSION_MISSING = "SESSION_MISSING"  # the named session trace is not in the campaign


def run_session_statuses(camp: Path) -> dict:
    """Each ledger run -> the session trace its bundle records (``raw_evidence.admission_trace_source_path``) and
    that trace's ``nvidia_raw_evidence.admission_session_status``; counts per status. Statuses, run ids and
    campaign-relative paths only; FINAL bundles are not opened."""
    from collections import Counter

    from paper1 import nvidia_raw_evidence as nre

    camp = Path(camp)
    ledger_path = camp / "manifest" / "campaign-ledger.json"
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"campaign_id": camp.name, "runs": {}, "counts": {}, "problem": "NO_LEDGER"}
    cid = ledger.get("campaign_id") if isinstance(ledger.get("campaign_id"), str) else camp.name
    runs: dict = {}
    for rid, entry in sorted((ledger.get("runs") or {}).items()):
        entry = entry if isinstance(entry, dict) else {}
        session, status = None, NO_BUNDLE
        bundle_path = camp / "raw" / str(rid) / "bundle.json"
        if entry.get("split") == "FINAL":
            status = FINAL_NOT_OPENED
        elif bundle_path.is_file() and not bundle_path.is_symlink():
            try:
                raw = (json.loads(bundle_path.read_bytes()).get("outcome") or {}).get("raw_evidence")
            except (OSError, ValueError, AttributeError):
                raw = None
            src = nre._campaign_relative_source(camp, raw.get("admission_trace_source_path"), cid) \
                if isinstance(raw, dict) else None
            if src is None:
                status = SESSION_NOT_RECORDED
            elif not src.is_file():
                session, status = nre.admission_session_label(camp, src), SESSION_MISSING
            else:
                session, status = nre.admission_session_label(camp, src), nre.admission_session_status(src)
        runs[str(rid)] = {"ledger_status": entry.get("status"), "session": session, "session_status": status}
    counts = Counter(v["session_status"] for v in runs.values())
    return {"campaign_id": cid, "runs": runs, "counts": dict(sorted(counts.items()))}


def session_status_lines(rec: dict) -> list[str]:
    cid = rec["campaign_id"]
    lines = [f"SESSION_STATUS {cid} {rid} {v['session_status']}" + (f" {v['session']}" if v["session"] else "")
             for rid, v in rec["runs"].items()]
    if rec.get("problem"):
        lines.append(f"SESSION_STATUS {cid} {rec['problem']}")
    return [*lines, f"SESSION_STATUS_COUNTS {cid} {json.dumps(rec['counts'], sort_keys=True)}"]


def print_session_statuses(rec: dict) -> None:
    for line in session_status_lines(rec):
        print(line, flush=True)


def g5_mono(camp: Path) -> tuple[bool, dict]:
    """G5: every row of logs/kv-sampler/*.jsonl (error rows included) carries an integer t_mono_ns."""
    rows = missing = 0
    for path in sorted((Path(camp) / "logs" / "kv-sampler").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rows += 1
            try:
                value = json.loads(line).get("t_mono_ns")
            except (ValueError, AttributeError):
                value = None
            if type(value) is not int:
                missing += 1
    return rows > 0 and missing == 0, {"rows": rows, "rows_without_t_mono_ns": missing}


def g4_cap(camp: Path) -> tuple[bool, dict]:
    """G4: the vLLM log cap is at least 200 MiB and no log under logs/vllm carries the truncation marker."""
    from paper1.nvidia_runtime import VLLM_LOG_CAP_BYTES, VLLM_LOG_TRUNCATION_MARKER

    truncated = 0
    logs = 0
    keep = len(VLLM_LOG_TRUNCATION_MARKER) - 1
    for path in sorted((Path(camp) / "logs" / "vllm").glob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        logs += 1
        tail = b""
        with path.open("rb") as fh:
            while chunk := fh.read(1 << 20):
                if VLLM_LOG_TRUNCATION_MARKER in tail + chunk:
                    truncated += 1
                    break
                tail = (tail + chunk)[-keep:] if keep else b""
    rec = {"cap_bytes": VLLM_LOG_CAP_BYTES, "logs": logs, "truncated_logs": truncated}
    return VLLM_LOG_CAP_BYTES >= _LOG_CAP_MIN_BYTES and truncated == 0, rec


# The collect steps of the S9 chain on the pilot campaign; each writes logs/<name>.log whose first line is rc=<n>.
CHAIN_COLLECT_STEPS = ("pilot-collect-1", "pilot-collect-2", "pilot-sigkill", "pilot-sigkill-resume",
                       "pilot-e1", "pilot-fault")


def classify_collect_log(text: str) -> str:
    """'sigkill' (rc -9), 'failed' ("collect failed:" in the log), else 'normal' (incl. rc 143 / rc 2 refusals)."""
    first = text.splitlines()[0].strip() if text else ""
    if first == "rc=-9":
        return "sigkill"
    if "collect failed:" in text:
        return "failed"
    return "normal"


def attribute_units(units: list[tuple[int, object, float]], steps: list[tuple[str, str, float]]) -> dict:
    """Attribute spool units (seq, run_id, mtime) to steps (name, kind, log mtime = step end).

    A unit belongs to the first step, in end-time order, whose log was written at or after the unit. A unit
    newer than every log is unattributed. Returns {step: {"kind", "run_units", "close_units"}, "unattributed": [seq]}.
    """
    ordered = sorted(steps, key=lambda s: s[2])
    out: dict = {name: {"kind": kind, "run_units": [], "close_units": []} for name, kind, _ in ordered}
    unattributed: list[int] = []
    for seq, run_id, mtime in sorted(units):
        owner = next((name for name, _, end in ordered if end >= mtime), None)
        if owner is None:
            unattributed.append(seq)
        else:
            out[owner]["close_units" if run_id is None else "run_units"].append(seq)
    out["unattributed"] = unattributed
    return out


def m1_spool(spool_dir: Path, ledger: dict, logs_dir: Path | None = None,
             step_names: tuple[str, ...] = CHAIN_COLLECT_STEPS) -> tuple[bool, dict]:
    """M1: the spool verifies, every terminal run has a unit, no run was failed by the L4 scan, and the close
    units match the collect steps (round 28 B): expected = collect steps that ended normally (read from each
    step's own log; SIGKILL and "collect failed" steps do not count and wrote 0 close units); every run unit is
    followed by a later close unit."""
    from paper1.nvidia_spool import verify_spool

    spool_dir = Path(spool_dir)
    status = str(verify_spool(spool_dir).get("status"))
    units: list[tuple[int, object, float]] = []
    for inv in sorted(spool_dir.glob("*.inventory.json")):
        doc = json.loads(inv.read_text(encoding="utf-8"))
        units.append((int(doc.get("seq")), doc.get("run_id"), inv.stat().st_mtime))
    unit_runs = [u[1] for u in units]
    terminal = [rid for rid, r in ledger["runs"].items() if r.get("status") in _TERMINAL]
    without_unit = [rid for rid in terminal if rid not in unit_runs]
    close_units = sum(1 for r in unit_runs if r is None)
    l4 = [rid for rid, r in ledger["runs"].items()
          if str(r.get("reason") or "").startswith("POST_FAILURE_CHECKS_FAILED")]

    missing_logs: list[str] = []
    steps: list[tuple[str, str, float]] = []
    for name in step_names:
        path = Path(logs_dir) / f"{name}.log" if logs_dir is not None else None
        if path is None or not path.is_file():
            missing_logs.append(name)
            continue
        steps.append((name, classify_collect_log(path.read_text(encoding="utf-8", errors="replace")),
                      path.stat().st_mtime))
    expected = sum(1 for _, kind, _ in steps if kind == "normal")
    attribution = attribute_units(units, steps)
    unattributed = attribution.pop("unattributed")
    bad_steps = {n: v["close_units"] for n, v in attribution.items() if v["kind"] != "normal" and v["close_units"]}
    # every run unit must be followed by a later close unit (seq order)
    close_seqs = [s for s, r, _ in units if r is None]
    uncovered = [s for s, r, _ in units if r is not None and not any(c > s for c in close_seqs)]
    rec = {"verify_status": status, "units": len(unit_runs), "runs_without_unit": without_unit,
           "close_units": close_units, "expected_close_units": expected, "missing_logs": missing_logs,
           "step_kinds": {n: v["kind"] for n, v in attribution.items()},
           "units_per_step": {n: {"run_units": v["run_units"], "close_units": v["close_units"]}
                              for n, v in attribution.items()},
           "unattributed_units": unattributed, "close_units_in_failed_steps": bad_steps,
           "run_units_after_last_close": uncovered, "post_failure_checks_failed": l4}
    ok = (status == "SPOOL_VERIFIED" and not without_unit and not l4 and not missing_logs
          and close_units == expected and not unattributed and not bad_steps and not uncovered)
    return ok, rec


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--basetemp", type=Path, required=True)
    ap.add_argument("--rehearsal-root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    from paper1.nvidia_runtime import port_is_free

    camp = _chain_campaign(args.basetemp)
    record_dir = camp.parents[1] / "record"
    checks: dict[str, bool] = {}
    out: dict = {"pilot_campaign": str(camp)}

    pids = sorted(str(p) for p in record_dir.glob("server-*.pid"))
    procs = subprocess.run(["pgrep", "-af", "vllm"], capture_output=True, text=True, check=False).stdout
    procs = [line for line in procs.splitlines() if "t9_post_checks" not in line]
    stop = subprocess.run([_paper1ctl(), "stop-owned", "--campaign", CAMPAIGN_ID, "--root", str(camp.parent)],
                          capture_output=True, text=True, check=False)
    out["no_orphan"] = {"server_pid_files": pids, "vllm_processes": procs, "port_8000_free": port_is_free(8000),
                        "stop_owned_rc": stop.returncode, "stop_owned_stdout": stop.stdout[-2000:]}
    checks["no orphan, port free, stop-owned rc 0"] = (not pids and not procs and port_is_free(8000)
                                                       and stop.returncode == 0)

    ledger = json.loads((camp / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
    out["pilot_ledger"] = {rid: (r.get("status"), r.get("reason")) for rid, r in ledger["runs"].items()}

    warm = {"pilot": _warmup(camp)}
    reh_camp = args.rehearsal_root / CAMPAIGN_ID
    if reh_camp.is_dir():
        warm["rehearsal"] = _warmup(reh_camp)
    out["warmup"] = warm
    every = [(k, run, v) for k, runs in warm.items() for run, v in runs.items()]
    out["warmup_missing_share_above_0_10"] = [
        f"{k}:{run}" for k, run, v in every
        if (v.get("engine_warmth_window_counts") or {}).get("missing_share", 0) > MISSING_SHARE_LISTED_ABOVE]
    checks["W-1 window counts recorded for every run"] = bool(every) and all(
        v.get("engine_warmth_window_counts") for _, _, v in every)
    checks["warmup_rule names W-1"] = all("W-1" in (v.get("warmup_rule") or "") for _, run, v in every
                                          if not run.startswith("FAILURE:"))

    # Reviewer R3 (2026-11-25): the output cap on the wire, from generation-params.json of every run
    # and qualification replicate (MIX1 NATURAL_EOS 1024 / ignore_eos false / no min_tokens; E1 pairs).
    from tests.t3_fake_vllm import wire_cap

    wire_dirs = wire_cap.run_dirs_of(camp)
    complete = [rid for rid, r in ledger["runs"].items() if r.get("status") == "COMPLETE"]
    if reh_camp.is_dir():
        wire_dirs.update(wire_cap.run_dirs_of(reh_camp))
        reh_ledger = json.loads((reh_camp / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
        complete += [rid for rid, r in reh_ledger["runs"].items() if r.get("status") == "COMPLETE"]
    wire_checked, wire_problems = wire_cap.check_cap_on_the_wire(wire_dirs, required=complete)
    out["cap_on_the_wire"] = {"checked": wire_checked, "problems": wire_problems}
    checks["R3 cap on the wire (MIX1 NATURAL_EOS 1024 without min_tokens; E1 fixed pairs)"] = (
        not wire_problems and "E1" in wire_checked.values() and "MIX1" in wire_checked.values())

    ok, rec = _export_members(args.rehearsal_root / "exports" / "rehearsal-001" / f"{CAMPAIGN_ID}-REHEARSAL.tar")
    out["rehearsal_export"] = rec
    checks["rehearsal export holds the workload manifest and inventories, chained to the freeze pin"] = ok

    spool_dir = camp.parents[1] / "spool" / CAMPAIGN_ID
    for label, (passed, rec_) in (
        ("G3: every Condition C session is sealed", g3_sealed(camp)),
        ("G5: every KV row has t_mono_ns", g5_mono(camp)),
        ("G4: vLLM log cap >= 200 MiB and no truncation marker", g4_cap(camp)),
        ("M1: spool units verify and the L4 scan stayed clean", m1_spool(spool_dir, ledger, camp.parents[1] / "logs")),
    ):
        checks[label] = passed
        out.setdefault("evidence_integrity", {})[label] = rec_

    # reviewer ruling 2026-12-14 item 54 (3): every run's session status, counted per status (printed, recorded)
    statuses = [run_session_statuses(camp)]
    if reh_camp.is_dir():
        statuses.append(run_session_statuses(reh_camp))
    out["run_session_status"] = statuses
    for rec_s in statuses:
        print_session_statuses(rec_s)

    out["checks"] = checks
    args.out.write_text(json.dumps(out, indent=2, default=str) + "\n", encoding="utf-8")
    for name, passed in checks.items():
        print(("PASS " if passed else "FAIL ") + name)
    if out["warmup_missing_share_above_0_10"]:
        print("LISTED (W-1 2a, not a failure): missing share > 0.10 in", out["warmup_missing_share_above_0_10"])
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
