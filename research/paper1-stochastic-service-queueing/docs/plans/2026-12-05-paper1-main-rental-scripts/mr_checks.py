"""Main-rental checks (plan A2 Task 16; sample-size record 6D.2 b, 6D.9, 6D.12 items 1, 2, 5).

Pure functions plus a small CLI used by mr-error.sh (pod) and mr-mac.sh (Mac). Nothing here reads a prompt,
an output text, a unit's contents or anything under the sealed-final directory of a campaign. Spool units are
only hashed; their member names and sizes are never read or printed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

RATE_USD_PER_H = Decimal("2.19")  # 6D.9: Secure A100 SXM rate used by the missed-read floor
CREATION_MIN_USD = 79  # 6D.9: balance at pod creation must be at least 79 USD
ALERT_BELOW_USD = 60  # 6D.9: alert below 60 USD
FLOOR_AT_OR_BELOW_USD = 33  # 6D.9: floor action at or below 33 USD
MISSED_READ_GAP_H = 3  # 6D.12 item 2: a gap above 3 h between reads raises the floor
MISSED_READ_BASE_USD = 26  # 6D.12 item 2: floor = 26 + rate x hours since the previous read
SPOOL_FLOOR_H = 12  # 6D.12 item 1 a: no pulled unit for 12 h of collection -> floor action
FREE_SPACE_FACTOR = 5  # 6D.7 / 6D.11 item 18: free space at least 5 x the export size

_KEEP = re.compile(r"ERROR|CRITICAL|Traceback|Exception|Error|OOM|out of memory|CUDA|shutdown|Shutting down|killed")
_DROP = re.compile(r"throughput|KV cache usage|Prefix cache hit rate")  # final-stat-leak-check.md section 4 S1
_SEALED_PREFIXES = ("nvidia-campaign-v4-final", "nvidia-campaign-v4-main")
_FLOOR_ALARM = (
    "FLOOR ACTION: write STOP_AFTER_RUN (token line + reason) on the spool path, or stop per section 6C; "
    "then export and copy. Do not wait for the next pull."
)


def error_tail(lines: Iterable[str], limit: int = 80) -> list[str]:
    kept = [ln.rstrip("\n") for ln in lines if _KEEP.search(ln) and not _DROP.search(ln)]
    return kept[-limit:]


def is_sealed_campaign(campaign_id: str) -> bool:
    return campaign_id.startswith(_SEALED_PREFIXES)


_FAILED_STATUSES = ("PARTIAL", "FAILED")


def failure_keys(campaign_dir: Path) -> list[dict]:
    """Per PARTIAL or FAILED run: run_id, status, reason, post_failure_checks (name -> passed). Never the detail.

    Status and reason come from the ledger. The failure artifact is where the harness writes it
    (src/paper1/nvidia_campaign.py): ``<raw|sealed-final>/<run_id>/failure-artifact.json`` by the run's split, or
    the last ``attempts[]`` entry's ``failure_artifact`` after an L5 rerun; the ledger has no top-level
    ``failure_artifact`` key. A failure artifact under the sealed-final directory is not opened (6D.12 item 5):
    its checks are reported as empty."""
    campaign_dir = Path(campaign_dir)
    ledger = json.loads((campaign_dir / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
    out: list[dict] = []
    for run_id, entry in sorted(ledger.get("runs", {}).items()):
        if not isinstance(entry, dict) or entry.get("status") not in _FAILED_STATUSES:
            continue
        root = "sealed-final" if entry.get("split") == "FINAL" else "raw"
        attempts = entry.get("attempts")
        last = attempts[-1] if isinstance(attempts, list) and attempts and isinstance(attempts[-1], dict) else {}
        rel = str(last.get("failure_artifact") or f"{root}/{run_id}/failure-artifact.json")
        checks: dict = {}
        if root != "sealed-final" and not rel.startswith("sealed-final/"):
            path = campaign_dir / rel
            if path.is_file() and not path.is_symlink():
                art = json.loads(path.read_text(encoding="utf-8"))
                raw = art.get("post_failure_checks") or {}
                checks = {k: (v.get("passed") if isinstance(v, dict) else v) for k, v in raw.items()}
        out.append({"run_id": run_id, "status": entry.get("status"), "reason": entry.get("reason"),
                    "post_failure_checks": checks})
    return out


def balance_verdict(usd: Decimal, read_utc: datetime, prev_read_utc: datetime | None) -> tuple[str, Decimal]:
    level = Decimal(FLOOR_AT_OR_BELOW_USD)
    if prev_read_utc is not None:
        gap_h = Decimal(str((read_utc - prev_read_utc).total_seconds())) / Decimal(3600)
        if gap_h > MISSED_READ_GAP_H:
            level = Decimal(MISSED_READ_BASE_USD) + RATE_USD_PER_H * gap_h
    if usd <= level:
        return "FLOOR", level
    if usd < ALERT_BELOW_USD:
        return "ALERT", level
    return "OK", level


def creation_ok(usd: Decimal) -> bool:
    return usd >= CREATION_MIN_USD


def spool_verdict(last_unit_utc: datetime | None, collect_start_utc: datetime, now: datetime) -> str:
    ref = collect_start_utc if last_unit_utc is None else max(last_unit_utc, collect_start_utc)
    return "FLOOR" if now - ref >= timedelta(hours=SPOOL_FLOOR_H) else "OK"


def free_space_ok(free_bytes: int, export_bytes: int) -> bool:
    return free_bytes >= FREE_SPACE_FACTOR * export_bytes


def _read_jsonl(path: Path) -> list[dict]:
    if not Path(path).is_file():
        return []
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _utc_iso(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def _read_only(paths: Iterable[Path]) -> None:
    for p in paths:
        mode = p.stat().st_mode
        if mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
            p.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def ingest_spool(spool_dir: Path, receipts: Path, now: datetime) -> dict:
    """Check each complete unit's SHA, make its three files read-only, record it. Never extracts a tar and
    never reads a size or a member name; only the one key ``sealed`` of the sidecar is used."""
    spool_dir, receipts = Path(spool_dir), Path(receipts)
    known = {r["name"] for r in _read_jsonl(receipts)}
    new, bad = 0, []
    for tar in sorted(spool_dir.glob("*.tar")):
        name = tar.name[: -len(".tar")]
        sha_f, inv_f = spool_dir / f"{name}.sha256", spool_dir / f"{name}.inventory.json"
        if name in known:
            # A2 final review m5: a later pull must not leave an ingested unit writable.
            _read_only(p for p in (tar, sha_f, inv_f) if p.is_file() and not p.is_symlink())
            continue
        if not sha_f.is_file() or not inv_f.is_file():
            continue
        want = sha_f.read_text(encoding="utf-8").split()[0]
        got = _sha(tar)
        if got != want:
            bad.append(name)
            continue
        _read_only((tar, sha_f, inv_f))
        sealed = bool(json.loads(inv_f.read_text(encoding="utf-8")).get("sealed"))
        with open(receipts, "a", encoding="utf-8") as f:
            f.write(json.dumps({"name": name, "sha256": got, "received_utc": _utc_iso(now), "sealed": sealed},
                               sort_keys=True) + "\n")
        new += 1
    return {"new_units": new, "bad_units": bad}


def spool_error_count(path: Path | None) -> int:
    """Lines of the pulled spool-errors.jsonl (A2 final review I5). Lines are counted, never parsed or printed."""
    if path is None or not Path(path).is_file():
        return 0
    with open(path, "rb") as f:
        return sum(1 for ln in f if ln.strip())


def progress_line(campaign: str, receipts: Path, balance_log: Path, collect_start_utc: datetime, now: datetime,
                  *, spool_errors: Path | None = None) -> str:
    units = _read_jsonl(receipts)
    reads = _read_jsonl(balance_log)
    last_unit = max((_parse(u["received_utc"]) for u in units), default=None)
    elapsed_h = (now - collect_start_utc).total_seconds() / 3600
    if reads:
        last = reads[-1]
        usd = Decimal(str(last["usd"]))
        # the newest read is judged against its own age (missed-read rule)
        bal, _ = balance_verdict(usd, now, _parse(last["utc"]))
        bal_usd, bal_age = str(last["usd"]), f"{(now - _parse(last['utc'])).total_seconds() / 3600:.1f}"
    else:
        bal, bal_usd, bal_age = "ALERT", "none", "none"
    unit_age = "none" if last_unit is None else f"{(now - last_unit).total_seconds() / 3600:.1f}"
    return (
        f"PROGRESS {_utc_iso(now)} campaign={campaign} units={len(units)} elapsed_h={elapsed_h:.1f} "
        f"balance_usd={bal_usd} balance_read_age_h={bal_age} last_unit_age_h={unit_age} balance={bal} "
        f"spool={spool_verdict(last_unit, collect_start_utc, now)} spool_errors={spool_error_count(spool_errors)}"
    )


BASE_CAMPAIGNS = ("nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final")
_VC_LINE = re.compile(r"^verify-copy (\S+)\b.*\brc=(\S+)\s*$")


def delete_check(campaign_ids_with_ledger: list[str], verify_copy_results: dict[str, int],
                 duplicates: Iterable[str] = ()) -> tuple[bool, dict]:
    """P1 R21 pod delete check. The expected set is the campaigns that have a ledger (the three base campaigns are
    required; replacement and top-up count only when their ledger exists). Passes only if each expected campaign
    has exactly one verify-copy result with rc 0 and no result names a campaign without a ledger."""
    expected = sorted(set(campaign_ids_with_ledger))
    reasons = [f"MISSING_BASE_CAMPAIGN: {c} has no ledger" for c in BASE_CAMPAIGNS if c not in expected]
    unexpected = sorted(c for c in verify_copy_results if c not in expected)
    reasons += [f"UNEXPECTED_CAMPAIGN: verify-copy for {c}, which has no ledger" for c in unexpected]
    reasons += [f"DUPLICATE_VERIFY_COPY: {c}" for c in sorted(set(duplicates))]
    missing = [c for c in expected if c not in verify_copy_results]
    failed = [c for c in expected if c in verify_copy_results and verify_copy_results[c] != 0]
    passed = [c for c in expected if c in verify_copy_results and verify_copy_results[c] == 0]
    ok = not (reasons or missing or failed)
    return ok, {"expected": expected, "passed": passed, "missing": missing, "failed": failed, "reasons": reasons}


def parse_verify_copy_log(lines: Iterable[str]) -> tuple[dict[str, int], list[str]]:
    """``verify-copy <campaign> ... rc=<n>`` lines (t9-mac.sh format). A non-numeric rc (for example MISSING) is -1."""
    results: dict[str, int] = {}
    dups: list[str] = []
    for ln in lines:
        m = _VC_LINE.match(ln)
        if not m:
            continue
        cid, rc = m.group(1), m.group(2)
        if cid in results:
            dups.append(cid)
        results[cid] = int(rc) if rc.isdigit() else -1
    return results, dups


def campaigns_with_ledger(root: Path) -> list[str]:
    """Names of the directories under ``root`` that hold ``manifest/campaign-ledger.json`` (the campaign ledger path,
    ``src/paper1/nvidia_campaign.py:898``; stat only, nothing is read)."""
    return sorted(p.parents[1].name for p in Path(root).glob("*/manifest/campaign-ledger.json") if p.is_file())


def _now() -> datetime:
    return datetime.now(UTC)


# Hand-over note (P1 02c6961 §10b; round-20 ruling C.2 (1)(ii)): ``$MR_DIR/HANDOVER.md``, rewritten by the operator
# session after every step (``mr-mac.sh handover key=value ...``), so that a new session can continue from it and P1.
# Key -> the field label of P1 §10b, in P1's order. ``updated`` is set by the tool.
HANDOVER_FIELDS: dict[str, str] = {
    "updated": "updated (UTC)",
    "pod": "pod: id, host, port, price of the day, created (UTC)",
    "step": "current step (§10 R-number) and campaign; `current-campaign` file content",
    "last_command": "last command run, its rc and log path",
    "next_command": "**next command** (verbatim)",
    "balance": "last balance read (USD, UTC) and the §5.2 formula line",
    "topups": "top-ups done (UTC, USD; researcher's console action)",
    "spool": "last spool pull (UTC, new units) and the loop's PID",
    "self_resolves": "self-resolves used per campaign (§6 items 3–4)",
    "signed": "files signed under §6 item 16 (path, SHA-256, reported in chat at UTC)",
    "open": "open stops / questions waiting for the researcher",
    "cost_checkpoint": "cost checkpoint (§5.4) result, when done",
}
HANDOVER_MD = "HANDOVER.md"
HANDOVER_JSON = "handover.json"  # the same fields as data; HANDOVER.md is rendered from it


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def render_handover(fields: dict[str, str]) -> str:
    def cell(v: str) -> str:
        return v.replace("|", "\\|").replace("\n", " ")

    rows = [f"| {label} | {cell(fields.get(key, '—') or '—')} |" for key, label in HANDOVER_FIELDS.items()]
    return ("# Main rental hand-over note (P1 §10b)\n\n"
            "Read P1 first, then this note; continue from the next command. Rewritten after every step.\n\n"
            "| Field | Value |\n|---|---|\n" + "\n".join(rows) + "\n")


def update_handover(mr_dir: Path, pairs: Iterable[str], now: datetime) -> dict[str, str]:
    """Merge ``key=value`` pairs into the note (keys of ``HANDOVER_FIELDS`` except ``updated``) and rewrite both
    files atomically (write a temp file, then rename). An unknown key or a pair without ``=`` refuses (nothing written)."""
    updates: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = str(pair).partition("=")
        if not sep or key not in HANDOVER_FIELDS or key == "updated":
            raise ValueError(f"HANDOVER_FIELD_UNKNOWN: {key!r} (fields: {', '.join(list(HANDOVER_FIELDS)[1:])})")
        updates[key] = value
    if not updates:
        raise ValueError("HANDOVER_NOTHING_TO_UPDATE: give at least one key=value")
    data_path = Path(mr_dir) / HANDOVER_JSON
    fields = json.loads(data_path.read_text(encoding="utf-8")) if data_path.is_file() else {}
    fields.update(updates)
    fields["updated"] = _utc_iso(now)
    _atomic_write(data_path, json.dumps(fields, indent=2, sort_keys=True) + "\n")
    _atomic_write(Path(mr_dir) / HANDOVER_MD, render_handover(fields))
    return fields


def main(argv: list[str]) -> int:
    cmd, args = (argv[0] if argv else ""), argv[1:]
    if cmd == "error-tail":
        with open(args[0], encoding="utf-8", errors="replace") as f:
            for ln in error_tail(f):
                print(ln)
        return 0
    if cmd == "failure-keys":
        print(json.dumps(failure_keys(Path(args[0])), indent=2, sort_keys=True))
        return 0
    if cmd == "balance":
        usd, log = Decimal(args[0]), Path(args[1])
        reads = _read_jsonl(log)
        now = _now()
        verdict, level = balance_verdict(usd, now, _parse(reads[-1]["utc"]) if reads else None)
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"utc": _utc_iso(now), "usd": str(usd), "source": "operator"}) + "\n")
        print(f"BALANCE {verdict} usd={usd} floor_level={level.quantize(Decimal('0.01'))}")
        if verdict == "FLOOR":
            print(_FLOOR_ALARM)
            return 3
        return 4 if verdict == "ALERT" else 0
    if cmd == "creation":
        ok = creation_ok(Decimal(args[0]))
        print(f"CREATION {'OK' if ok else 'STOP'}: balance {args[0]} USD, minimum {CREATION_MIN_USD}")
        return 0 if ok else 3
    if cmd == "ingest":
        res = ingest_spool(Path(args[0]), Path(args[1]), _now())
        print(json.dumps(res, sort_keys=True))
        return 5 if res["bad_units"] else 0
    if cmd == "progress":
        errs = Path(args[4]) if len(args) > 4 else None
        print(progress_line(args[0], Path(args[1]), Path(args[2]), _parse(args[3]), _now(), spool_errors=errs))
        return 0
    if cmd == "pull-log":
        log, start, end, rc, new = args[:5]
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"start_utc": start, "end_utc": end, "rc": int(rc), "new_units": int(new)}) + "\n")
        return 0
    if cmd == "pull-age":  # <pull_log> <collect_start_utc>: floor alarm when no successful pull for 12 h
        log, start = Path(args[0]), _parse(args[1])
        ok = [_parse(r["end_utc"]) for r in _read_jsonl(log) if r.get("rc") == 0]
        ref = max([start, *ok])
        if _now() - ref >= timedelta(hours=SPOOL_FLOOR_H):
            print("NO SUCCESSFUL PULL FOR 12 H. " + _FLOOR_ALARM)
            return 3
        return 0
    if cmd == "handover":  # <mr_dir> key=value ...
        try:
            update_handover(Path(args[0]), args[1:], _now())
        except ValueError as exc:
            print(f"STOP: {exc}")
            return 3
        print(f"HANDOVER updated: {Path(args[0]) / HANDOVER_MD}")
        return 0
    if cmd == "delete-check":  # <campaigns_root> <verify_copy_log>: exit 0 pass, 3 fail
        with open(args[1], encoding="utf-8", errors="replace") as f:
            results, dups = parse_verify_copy_log(f)
        ok, rec = delete_check(campaigns_with_ledger(Path(args[0])), results, dups)
        print(json.dumps(rec, indent=2, sort_keys=True))
        return 0 if ok else 3
    if cmd == "free-space":
        st = os.statvfs(args[0])
        free, need = st.f_bavail * st.f_frsize, int(args[1])
        ok = free_space_ok(free, need)
        print(f"FREE-SPACE {'OK' if ok else 'STOP'}: free {free} bytes, need {FREE_SPACE_FACTOR} x {need}")
        return 0 if ok else 3
    print("usage: mr_checks.py error-tail|failure-keys|balance|creation|ingest|progress|pull-log|pull-age|handover|delete-check|free-space ...",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
