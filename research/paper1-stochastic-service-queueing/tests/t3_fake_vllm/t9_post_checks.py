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

    out["checks"] = checks
    args.out.write_text(json.dumps(out, indent=2, default=str) + "\n", encoding="utf-8")
    for name, passed in checks.items():
        print(("PASS " if passed else "FAIL ") + name)
    if out["warmup_missing_share_above_0_10"]:
        print("LISTED (W-1 2a, not a failure): missing share > 0.10 in", out["warmup_missing_share_above_0_10"])
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
