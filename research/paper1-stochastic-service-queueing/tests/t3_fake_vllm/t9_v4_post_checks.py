"""T9 on the v4 image: post-checks on the R2 three-campaign chain of step S5 (sheet
``docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md``; reviewer round-19 ruling B, gaps G-d and G-f).

Three subcommands, each reading the driver's trees only (statuses, digests, hashes; no FINAL content):

``runtime-sha <campaigns root> --out <json>``  (S6, gap G-d, must-show item 3)
    For every R2 campaign present (DEV, DEV-3B, top-up, replacement, FINAL): the preflight report's
    ``evidence_sha256`` (recomputed and verified by the production ``nvidia_commands._verified_preflight_payload``),
    the qualification report's ``runtime_sha256``, each capacity report's ``runtime_sha256`` and each verified
    source-preflight copy. Pass: DEV, DEV-3B and FINAL present; the campaigns' ``evidence_sha256`` pairwise different;
    each qualification ``runtime_sha256`` equals its own preflight; each capacity report names the preflight of the
    campaign that calibrated its model (``V4_CALIBRATING_CAMPAIGNS``); each source copy equals its source; and the
    production ``compare_preflight_stable_fields`` over the campaigns' payloads returns ``differing == ()``.

``session-states <session-status.jsonl> --out <json>``  (S8, must-show item 4; ruling B item 9)
    The driver's last row per campaign: counts per session status. Pass: no run whose ledger status is COMPLETE has
    an ``UNSEALED`` session. The counts are compared with R2 run 4's and the result printed (not a pass condition).

``spool <driver scratch> --outcomes <driver out>/outcomes.jsonl --out <json>``  (G-f, must-show item 5, pod side)
    ``t9_post_checks.m1_spool`` (production ``verify_spool``, a unit per terminal run, no L4 scan failure) for every R2
    campaign with a spool directory. Every ``collect`` command writes one ``_close`` unit when it ends (also a refused
    one: R2 run 4 DEV had two, collect and collect-resume, and FINAL two, one per model block), so the pilot rule
    "one ``_close`` unit" of ``m1_spool`` is replaced here by "``_close`` units = the campaign's collect commands in
    outcomes.jsonl". Reviewer round-20 ruling B.3: the T9 sheet states the expected ``_close`` count per campaign
    beforehand (``EXPECTED_CLOSE_UNITS``, pinned to the sheet's item 5 by ``tests/test_t9_v4_scripts.py``) and the check
    compares it too: ``_close`` units = collect commands = the sheet's count. Pass: each required campaign present
    and every campaign passes. The DEV rehearsal (``--rehearse-dev``) has no spool and no ``<cid>.collect*`` row.

Fake-engine rehearsal data: engineering evidence only, never NVIDIA evidence (guardrail 8).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

DEV, DEV_3B, FINAL = "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final"
REPLACEMENT, TOPUP = "nvidia-campaign-v4-dev-replacement", "nvidia-campaign-v4-dev-topup"
CAMPAIGNS = (DEV, DEV_3B, TOPUP, REPLACEMENT, FINAL)
REQUIRED = (DEV, DEV_3B, FINAL)
# Reviewer round-20 ruling B.3: the expected ``_close`` units per campaign for the sheet's S5 command (one per collect
# command: DEV collect + collect-resume after the forced stop, DEV-3B one, top-up one (OPEN-DEV/RHO092, 7B only),
# FINAL one per model block). The T9 v4 sheet's must-show item 5 states the same numbers.
EXPECTED_CLOSE_UNITS: dict[str, int] = {DEV: 2, DEV_3B: 1, TOPUP: 1, FINAL: 2}
# R2 run 4 (docs/evidence/three-campaign-rehearsal-2026-12-15/README.md, pass point 6): the same driver settings
RUN4_SESSION_COUNTS: dict[str, dict[str, int]] = {
    DEV: {"SEALED": 43, "SESSION_NOT_RECORDED": 1},
    DEV_3B: {"SEALED": 20},
    TOPUP: {"SEALED": 1},
    FINAL: {"FINAL_NOT_OPENED": 58},
}


def _json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def runtime_sha_report(root: Path) -> dict[str, Any]:
    from paper1.nvidia_calibration import (
        SOURCE_PREFLIGHT_COPY_TEMPLATE,
        V4_CALIBRATING_CAMPAIGNS,
        compare_preflight_stable_fields,
    )
    from paper1.nvidia_commands import _verified_preflight_payload

    rows: dict[str, dict[str, Any]] = {}
    payloads: dict[str, dict[str, object]] = {}
    problems: list[str] = []
    for cid in CAMPAIGNS:
        qual = Path(root) / cid / "qualification"
        pre = qual / "preflight-report.json"
        if not pre.is_file():
            if cid in REQUIRED:
                problems.append(f"{cid}: no qualification/preflight-report.json")
            continue
        sha, payload = _verified_preflight_payload(_json(pre), label=f"{cid} preflight")
        payloads[cid] = payload
        q = qual / "qualification-report.json"
        q_sha = _json(q).get("runtime_sha256") if q.is_file() else None
        caps = {p.name: _json(p).get("runtime_sha256") for p in sorted(qual.glob("capacity-*.json"))
                if not p.name.startswith("capacity-workload-")}
        sources: dict[str, str] = {}
        for src in (DEV, DEV_3B):
            copy = qual / SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=src)
            if copy.is_file():
                sources[src] = _verified_preflight_payload(_json(copy), label=copy.name)[0]
        rows[cid] = {"evidence_sha256": sha, "qualification_runtime_sha256": q_sha, "capacity_runtime_sha256": caps,
                     "source_preflight_sha256": sources, "host_cpu": payload.get("host_cpu"),
                     "vcpu_count": payload.get("vcpu_count"), "ram_total_gb": payload.get("ram_total_gb")}
        if q_sha != sha:
            problems.append(f"{cid}: qualification runtime_sha256 {q_sha} != preflight evidence_sha256 {sha}")
    shas = {cid: r["evidence_sha256"] for cid, r in rows.items()}
    if len(set(shas.values())) != len(shas):
        problems.append(f"evidence_sha256 not pairwise different: {shas}")
    for cid, r in rows.items():
        for model_id, source in V4_CALIBRATING_CAMPAIGNS.items():
            got = r["capacity_runtime_sha256"].get(f"capacity-{model_id}.json")
            if got is not None and source in shas and got != shas[source]:
                problems.append(f"{cid}: capacity-{model_id}.json runtime_sha256 {got} is not {source}'s {shas[source]}")
        for source, got in r["source_preflight_sha256"].items():
            if source in shas and got != shas[source]:
                problems.append(f"{cid}: source-preflight copy of {source} {got} != {shas[source]}")
    comparison: dict[str, Any]
    try:
        cmp_ = compare_preflight_stable_fields(payloads)
        comparison = {"differing": list(cmp_.differing), "host_change": cmp_.host_change}
        if cmp_.differing:
            problems.append(f"stable fields differ: {list(cmp_.differing)}")
    except ValueError as exc:
        comparison = {"error": str(exc)}
        problems.append(f"compare_preflight_stable_fields refused: {exc}")
    return {"campaigns": rows, "stable_field_comparison": comparison, "problems": problems,
            "passed": not problems}


def session_states_report(path: Path) -> dict[str, Any]:
    last: dict[str, dict[str, Any]] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            last[str(row.get("campaign") or row.get("campaign_id"))] = row
    unsealed_complete: dict[str, list[str]] = {}
    counts: dict[str, dict[str, int]] = {}
    for cid, row in sorted(last.items()):
        runs = row.get("runs") if isinstance(row.get("runs"), dict) else {}
        counts[cid] = dict(Counter(str((r or {}).get("session_status")) for r in runs.values())) if runs else dict(
            row.get("counts") or {})
        bad = sorted(rid for rid, r in runs.items()
                     if (r or {}).get("ledger_status") == "COMPLETE" and (r or {}).get("session_status") == "UNSEALED")
        if bad:
            unsealed_complete[cid] = bad
    as_run4 = {cid: counts.get(cid) == want for cid, want in RUN4_SESSION_COUNTS.items()}
    return {"counts": counts, "after_step": {cid: r.get("after_step") for cid, r in last.items()},
            "unsealed_in_complete_runs": unsealed_complete, "counts_as_run4": as_run4,
            "passed": bool(last) and not unsealed_complete}


def collect_commands(outcomes: Path) -> Counter[str]:
    """Per campaign, the collect commands the driver ran (rows ``<cid>.collect*`` with an rc)."""
    n: Counter[str] = Counter()
    for line in Path(outcomes).read_text(encoding="utf-8").splitlines():
        row = json.loads(line) if line.strip() else {}
        step, cid = str(row.get("step") or ""), row.get("campaign")
        if cid and step.startswith(f"{cid}.collect") and row.get("rc") is not None:
            n[str(cid)] += 1
    return n


def spool_report(scratch: Path, outcomes: Path,
                 expected_close_units: dict[str, int] | None = None) -> dict[str, Any]:
    """``expected_close_units`` (round-20 ruling B.3; default ``EXPECTED_CLOSE_UNITS``): a campaign with a spool must
    have exactly that many ``_close`` units; a campaign the map does not name fails (no count stated beforehand)."""
    from tests.t3_fake_vllm.t9_post_checks import m1_spool

    expected = EXPECTED_CLOSE_UNITS if expected_close_units is None else dict(expected_close_units)

    collects = collect_commands(outcomes)
    out: dict[str, Any] = {}
    for cid in CAMPAIGNS:
        spool = Path(scratch) / "spool" / cid
        ledger_path = Path(scratch) / "campaigns" / cid / "manifest" / "campaign-ledger.json"
        if not spool.is_dir():
            continue
        if not ledger_path.is_file():
            out[cid] = {"passed": False, "problem": "spool without a campaign ledger"}
            continue
        _m1, rec = m1_spool(spool, _json(ledger_path))
        rec["collect_commands"] = collects.get(cid, 0)
        rec["expected_close_units"] = expected.get(cid)
        passed = (rec["verify_status"] == "SPOOL_VERIFIED" and not rec["runs_without_unit"]
                  and not rec["post_failure_checks_failed"] and rec["close_units"] == rec["collect_commands"] > 0
                  and rec["close_units"] == rec["expected_close_units"])
        out[cid] = {"passed": passed, **rec}
    missing = [cid for cid in REQUIRED if cid not in out]
    return {"campaigns": out, "missing_required": missing,
            "passed": bool(out) and not missing and all(v["passed"] for v in out.values())}


def _print(kind: str, rep: dict[str, Any]) -> None:
    if kind == "runtime-sha":
        for cid, r in rep["campaigns"].items():
            print(f"{cid}: evidence_sha256 {r['evidence_sha256']} qualification {r['qualification_runtime_sha256']}")
            for name, sha in r["capacity_runtime_sha256"].items():
                print(f"    {name}: runtime_sha256 {sha}")
            for src, sha in r["source_preflight_sha256"].items():
                print(f"    source-preflight copy of {src}: {sha}")
        print(f"stable-field comparison: {rep['stable_field_comparison']}")
    elif kind == "session-states":
        for cid, c in rep["counts"].items():
            print(f"{cid}: {c} (as run 4: {rep['counts_as_run4'].get(cid, 'n/a')})")
        print(f"UNSEALED sessions in COMPLETE runs: {rep['unsealed_in_complete_runs'] or 'none'}")
    else:
        for cid, r in rep["campaigns"].items():
            print(f"{cid}: {'PASS' if r['passed'] else 'FAIL'} verify={r.get('verify_status')} units={r.get('units')} "
                  f"close_units={r.get('close_units')} collect_commands={r.get('collect_commands')} "
                  f"expected_close_units={r.get('expected_close_units')} "
                  f"runs_without_unit={len(r.get('runs_without_unit') or [])}")
    for p in rep.get("problems", []):
        print(f"PROBLEM {p}")
    print(f"{kind}: {'PASS' if rep['passed'] else 'FAIL'}", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="t9_v4_post_checks")
    ap.add_argument("kind", choices=("runtime-sha", "session-states", "spool"))
    ap.add_argument("path", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--outcomes", type=Path, help="spool: the driver's outcomes.jsonl")
    args = ap.parse_args(argv)
    if args.kind == "spool" and args.outcomes is None:
        ap.error("spool needs --outcomes")
    try:
        if args.kind == "spool":
            rep = spool_report(args.path, args.outcomes)
        else:
            rep = {"runtime-sha": runtime_sha_report, "session-states": session_states_report}[args.kind](args.path)
    except Exception as exc:  # noqa: BLE001 - recorded as a failed check, never a traceback only
        rep = {"passed": False, "problems": [f"{type(exc).__name__}: {exc}"], "campaigns": {}}
        args.out.write_text(json.dumps(rep, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{args.kind}: FAIL {rep['problems'][0]}")
        return 1
    args.out.write_text(json.dumps(rep, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    _print(args.kind, rep)
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
