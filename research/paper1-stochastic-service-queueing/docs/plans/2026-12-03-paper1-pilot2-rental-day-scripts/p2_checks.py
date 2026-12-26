"""Pilot-2 rental day: the arithmetic and the read-only acceptance checks of the sheet (standard library only).

Runs on the pod (the image's Python) and on the Mac (the project venv). It never writes into a campaign
directory and never prints prompt text. Every subcommand prints its values and a last line
``OK <what>: ...`` or ``STOP: <what>: ...``; rc 0 = OK, rc 3 = STOP, rc 2 = bad input.

Values: run table revision 3 (docs/decisions/2026-12-02-paper1-pilot2-run-table-draft.md) §1, §7.2, §7.3, with the
balance and spend rules scaled by the tier addendum (docs/decisions/2026-12-03-paper1-pilot2-community-tier-addendum.md).

    caps <rate>                                  the stage caps at this rate (§7.2), shell-sourceable lines
    spend <rate> <c1_epoch> [<now_epoch>]        whole-rental guard (§7.3): elapsed, spend, 27.4 h x rate, 1.3 x plan
    l1 <ceiling.json> <lag.jsonl>                L1-c and L1-d acceptance (§1)
    kv <file> [...]                              the vLLM "GPU KV cache size" line, >= 104 000 tokens (§2)
    balance <c0|sign4|any> <usd> <rate>          the balance the researcher read on RunPod and typed (ruling A2)
    eta <estimate.json> <rate>                   C7 check: collect ETA <= min(39 200 s, 24.5 USD / rate x 3 600 s)
    pre-c9 <estimate.json> <rate> <campaign_dir> pre-C9 check: ETA <= 0.7 x the remaining collect authorization
    gonogo <extract> <results_dir>               C8R8 table on the Mac (rehearsal export), reading only
"""

from __future__ import annotations

import glob
import json
import os
import sys
import time
from decimal import ROUND_CEILING, Decimal

# §7.2 caps (revision 2)
QUALIFY_S = 19800
ESTIMATE_S, ESTIMATE_USD = 21600, Decimal("14")
COLLECT_S, COLLECT_USD = 56000, Decimal("35")
ETA_SHARE = Decimal("0.7")
# §7.3 whole-rental rule, scaled with the rate (tier addendum, ruling 2026-12-03 "tier", item 3b): at 2.19 USD/h the
# hour counts below give 41.6 (C0, 19 h: 32 h in the first draft, 30 h, then 19 h by the researcher 2026-12-03), 60,
# 10 and 41.6 USD
STOP_SPENT_HOURS = Decimal("27.4")
PLAN_TO_C8_S = 4526 + 1200 + 9780 + 9150  # setup + L1 + qualify + estimate = 24 656 s
PLAN_FACTOR = Decimal("1.3")
ELAPSED_LIMIT_S = 32053  # 1.3 x 24 656 = 32 052.8, the limit written in §7.3 rule 3
# §1 L1 acceptance
L1_MIN_RPS = 10.0
L1_LAG_P99_LIMIT_MS = 5.0
L1_LAG_P99_REPORT_MS = 1.0
# §2 KV cache
KV_MIN_TOKENS = 104000
# reviewer ruling 2026-12-03 (second), A2: balance read on RunPod by the researcher and typed in; scaled with the
# rate by the tier addendum (no fixed USD floor)
BALANCE_C0_HOURS = Decimal("19")  # 32 h first draft -> 30 h (reviewer) -> 19 h (researcher, 2026-12-03): C0 = Sign 4
BALANCE_SIGN4_HOURS = Decimal("19")  # 56 000 s collect + 4 800 s export/copy + 2 h, rounded
BALANCE_STOP_HOURS = Decimal("4.6")


def stop_spent_usd(rate: Decimal) -> Decimal:
    """Whole-rental stop: 27.4 h x rate spent (60.006 USD at 2.19)."""
    return STOP_SPENT_HOURS * rate


def balance_stop_usd(rate: Decimal) -> Decimal:
    """Whole-rental stop on a typed balance: <= 4.6 h x rate (10.074 USD at 2.19)."""
    return BALANCE_STOP_HOURS * rate


def _rate(text: str) -> Decimal:
    rate = Decimal(text)
    if not rate.is_finite() or rate <= 0:
        raise SystemExit(f"bad rate {text!r}")
    return rate


def qualify_usd(rate: Decimal) -> Decimal:
    """ceil(19 800 / 3 600 x rate, 0.1) (§7.2, open point 1)."""
    return (Decimal(QUALIFY_S) / Decimal(3600) * rate * 10).to_integral_value(rounding=ROUND_CEILING) / 10


def eta_limit_s(rate: Decimal) -> Decimal:
    return min(ETA_SHARE * COLLECT_S, ETA_SHARE * COLLECT_USD / rate * 3600)


def done(ok: bool, what: str, text: str) -> int:
    print(f"OK {what}: {text}" if ok else f"STOP: {what}: {text}")
    return 0 if ok else 3


def cmd_caps(rate_s: str) -> int:
    rate = _rate(rate_s)
    print(f"P2_RATE={rate}")
    print(f"P2_QUALIFY_S={QUALIFY_S}")
    print(f"P2_QUALIFY_USD={qualify_usd(rate)}")
    print(f"P2_ESTIMATE_S={ESTIMATE_S}")
    print(f"P2_ESTIMATE_USD={ESTIMATE_USD}")
    print(f"P2_COLLECT_S={COLLECT_S}")
    print(f"P2_COLLECT_USD={COLLECT_USD}")
    print(f"P2_ETA_LIMIT_S={eta_limit_s(rate).quantize(Decimal('1'))}")
    print(f"P2_ELAPSED_LIMIT_S={ELAPSED_LIMIT_S}")
    return 0


def cmd_spend(rate_s: str, c1_s: str, now_s: str | None = None) -> int:
    rate = _rate(rate_s)
    c1 = int(c1_s)
    now = int(now_s) if now_s else int(time.time())
    elapsed = now - c1
    spend = rate * Decimal(elapsed) / 3600
    stop_usd = stop_spent_usd(rate)
    t60 = c1 + int(stop_usd / rate * 3600)
    print(f"rate {rate} USD/h; C1 {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(c1))}; "
          f"now {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now))}")
    print(f"elapsed since C1: {elapsed} s ({elapsed / 3600:.2f} h); spend = rate x hours = {spend:.3f} USD")
    print(f"whole-rental stop ({STOP_SPENT_HOURS} h x rate = {stop_usd} USD) at "
          f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t60))} "
          f"({(t60 - now) / 3600:.2f} h from now)")
    print(f"1.3 x plan to C8: elapsed {elapsed} s against {ELAPSED_LIMIT_S} s "
          f"({'within' if elapsed <= ELAPSED_LIMIT_S else 'OVER'}; binds only at Sign 3)")
    if spend >= stop_usd:
        return done(False, "spend", f"{spend:.3f} USD >= {stop_usd} USD ({STOP_SPENT_HOURS} h x rate): stop the "
                                     "running stage, then C10-C12, terminate after COPY_VERIFIED (§7.3 rule 2; stop rule 12)")
    return done(True, "spend", f"{spend:.3f} USD spent, below the whole-rental stop at {stop_usd} USD")


def cmd_elapsed(c1_s: str, now_s: str | None = None) -> int:
    now = int(now_s) if now_s else int(time.time())
    elapsed = now - int(c1_s)
    return done(elapsed <= ELAPSED_LIMIT_S, "1.3x-plan",
                f"elapsed since C1 {elapsed} s, limit {ELAPSED_LIMIT_S} s (1.3 x {PLAN_TO_C8_S} s)"
                + ("" if elapsed <= ELAPSED_LIMIT_S else ": do not authorize collect; report (§7.3 rule 3)"))


def cmd_l1(ceiling_path: str, lag_path: str) -> int:
    problems: list[str] = []
    try:
        ceiling = json.load(open(ceiling_path, encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return done(False, "L1", f"cannot read {ceiling_path}: {exc}")
    persist = ceiling.get("persist") or {}
    print(f"L1-b persist (reported only): median {persist.get('persist_ms_median')} ms, "
          f"p99 {persist.get('persist_ms_p99')} ms, max {persist.get('persist_ms_max')} ms, "
          f"{persist.get('calls')} calls on {persist.get('campaign_dir')}")
    closed = {c.get("tokens"): c for c in ceiling.get("client") or [] if c.get("mode") == "closed_loop"}
    opened = {c.get("tokens"): c for c in ceiling.get("client") or [] if c.get("mode") == "open_loop"}
    for tokens in sorted(set(closed) | set(opened)):
        print(f"L1-c client at {tokens} tokens: closed loop {closed.get(tokens, {}).get('requests_per_s')} req/s, "
              f"{closed.get(tokens, {}).get('sse_chunks_per_s')} chunks/s; highest OK open-loop rate "
              f"{opened.get(tokens, {}).get('highest_rate_ok')} req/s")
    for h in ceiling.get("harness") or []:
        print(f"L1-c harness_ceiling_requests_per_s (reported only) {h.get('mode')} {h.get('tokens')} tokens: "
              f"{h.get('harness_ceiling_requests_per_s')}")
    cl = (closed.get(1024) or {}).get("requests_per_s")
    ol = (opened.get(1024) or {}).get("highest_rate_ok")
    if not (isinstance(cl, (int, float)) and cl >= L1_MIN_RPS):
        problems.append(f"L1-c closed loop at 1 024 tokens {cl} req/s < {L1_MIN_RPS}")
    if not (isinstance(ol, (int, float)) and ol >= L1_MIN_RPS):
        problems.append(f"L1-c highest OK open-loop rate at 1 024 tokens {ol} req/s < {L1_MIN_RPS}")
    rows = []
    try:
        rows = [json.loads(line) for line in open(lag_path, encoding="utf-8") if line.strip()]
    except (OSError, ValueError) as exc:
        problems.append(f"L1-d cannot read {lag_path}: {exc}")
    if len(rows) != 3:
        problems.append(f"L1-d expects 3 runs, found {len(rows)}")
    for r in rows:
        p99 = (r.get("dispatch_lag_ms") or {}).get("p99")
        late = r.get("late_at_gate")
        print(f"L1-d {str(r.get('run_id'))[-40:]}: rate {r.get('mean_rate_req_s')} req/s, collect_rc "
              f"{r.get('collect_rc')}, late_at_gate {late}, lag p99 {p99} ms, record_age_max_ms "
              f"{r.get('record_age_max_ms')}, persist p99 {r.get('persist_ms_p99')} ms")
        if late != 0:
            problems.append(f"L1-d late_at_gate {late} != 0 ({r.get('run_id')})")
        if not (isinstance(p99, (int, float)) and p99 < L1_LAG_P99_LIMIT_MS):
            problems.append(f"L1-d lag p99 {p99} ms not < {L1_LAG_P99_LIMIT_MS} ms ({r.get('run_id')})")
        elif p99 > L1_LAG_P99_REPORT_MS:
            print(f"REPORT: L1-d lag p99 {p99} ms > {L1_LAG_P99_REPORT_MS} ms (reported, not a stop)")
        if r.get("collect_rc") != 0:
            problems.append(f"L1-d collect_rc {r.get('collect_rc')} ({r.get('run_id')})")
    if problems:
        return done(False, "L1", "; ".join(problems) + ". No qualify (stop rule 1). Paste /workspace/p2-logs/l1.log "
                    "and /workspace/l1/")
    return done(True, "L1", f"closed loop {cl} req/s and open loop {ol} req/s at 1 024 tokens (>= 10); "
                            "late_at_gate 0 and lag p99 < 5 ms in all 3 runs")


def kv_tokens(paths: list[str]) -> list[tuple[str, int]]:
    found = []
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if "GPU KV cache size:" in line:
                        digits = line.split("GPU KV cache size:", 1)[1].split("tokens")[0]
                        found.append((os.path.basename(p), int(digits.replace(",", "").strip())))
                        break
        except OSError:
            continue
    return found


def cmd_kv(*paths: str) -> int:
    found = kv_tokens(list(paths))
    if not found:
        return done(False, "KV", f"no 'GPU KV cache size' line in {len(paths)} vLLM log(s) yet")
    for name, tokens in found:
        print(f"{name}: GPU KV cache size {tokens} tokens")
    low = [f"{n} {t}" for n, t in found if t < KV_MIN_TOKENS]
    if low:
        return done(False, "KV", f"below {KV_MIN_TOKENS} tokens: {', '.join(low)}; stop and ask (stop rule 2)")
    return done(True, "KV", f"every logged start has >= {KV_MIN_TOKENS} tokens")


def cmd_balance(rule: str, usd_s: str, rate_s: str) -> int:
    """A2, scaled by the tier addendum: C0 needs balance >= 19 h x rate; Sign 4 needs >= 19 h x rate; any read
    <= 4.6 h x rate is the whole-rental stop (the actions of the spend stop). The balance is typed by the researcher,
    never read by a tool."""
    rate = _rate(rate_s)
    try:
        usd = Decimal(usd_s)
    except ArithmeticError:
        return done(False, "balance", f"not a number: {usd_s!r}")
    if not usd.is_finite():
        return done(False, "balance", f"not a number: {usd_s!r}")
    print(f"balance typed {usd} USD; rate {rate} USD/h; rule {rule}")
    low = balance_stop_usd(rate)
    if usd <= low:
        return done(False, "balance", f"{usd} USD <= {BALANCE_STOP_HOURS} x {rate} = {low} USD: whole-rental stop "
                                      "(same actions as the spend stop): stop the running stage, then c10, c12, c13 "
                                      "after COPY_VERIFIED")
    if rule == "c0":
        need = BALANCE_C0_HOURS * rate
        return done(usd >= need, "balance", f"C0 needs >= {BALANCE_C0_HOURS} x {rate} = {need:.2f} USD; typed {usd}"
                    + ("" if usd >= need else ": no rental"))
    if rule == "sign4":
        need = BALANCE_SIGN4_HOURS * rate
        return done(usd >= need, "balance", f"Sign 4 needs >= 19 x {rate} = {need:.2f} USD; typed {usd}"
                    + ("" if usd >= need else ": no C9: run c10 (export what exists), c12, c13"))
    if rule == "any":
        return done(True, "balance", f"{usd} USD above the whole-rental stop at {low} USD")
    return done(False, "balance", f"unknown rule {rule!r}")


def _eta(estimate_path: str) -> dict:
    est = json.load(open(estimate_path, encoding="utf-8"))
    eta = est.get("eta_estimate")
    if not isinstance(eta, dict) or not isinstance(eta.get("upper_planning_seconds"), (int, float)):
        raise SystemExit(f"STOP: eta: no eta_estimate.upper_planning_seconds in {estimate_path}")
    return eta


def cmd_eta(estimate_path: str, rate_s: str) -> int:
    rate = _rate(rate_s)
    eta = _eta(estimate_path)
    secs = Decimal(str(eta["upper_planning_seconds"]))
    usd = secs / 3600 * rate
    limit = eta_limit_s(rate)
    print(f"collect ETA (estimate.json eta_estimate.upper_planning_seconds) {secs:.0f} s = {secs / 3600:.2f} h; "
          f"expected cost at {rate} USD/h {usd:.2f} USD")
    print(f"limits: ETA <= min(39 200 s, 24.5 USD / {rate} x 3 600 s) = {limit:.0f} s; cost <= 24.5 USD")
    ok = secs <= limit and usd <= ETA_SHARE * COLLECT_USD
    return done(ok, "eta", "within 0.7 x the collect authorization (56 000 s / 35 USD)" if ok else
                "over 0.7 x the collect authorization: stop and ask before freeze (GUIDE C7)")


def cmd_pre_c9(estimate_path: str, rate_s: str, campaign_dir: str) -> int:
    rate = _rate(rate_s)
    secs = Decimal(str(_eta(estimate_path)["upper_planning_seconds"]))
    usage_path = os.path.join(campaign_dir, "manifest", "budget-usage.json")
    ledger_path = os.path.join(campaign_dir, "manifest", "campaign-ledger.json")
    used_s, used_usd, cum_usd = Decimal(0), Decimal(0), None
    if os.path.isfile(usage_path):
        usage = json.load(open(usage_path, encoding="utf-8"))
        cum_usd = usage.get("cumulative_estimated_usd")
        # the collect authorization's key is the ledger's authorization_sha256, set by the first collect
        auth_sha = (_load(ledger_path) or {}).get("authorization_sha256") or ""
        for sha, entry in (usage.get("by_authorization") or {}).items():
            if sha == auth_sha:
                used_s = Decimal(str(entry.get("elapsed_seconds") or 0))
                used_usd = Decimal(str(entry.get("estimated_usd") or 0))
    rem_s = COLLECT_S - used_s
    rem_usd = COLLECT_USD - used_usd
    usd = secs / 3600 * rate
    print(f"collect authorization used so far: {used_s:.0f} s, {used_usd:.2f} USD; remaining {rem_s:.0f} s, "
          f"{rem_usd:.2f} USD; campaign cumulative {cum_usd} USD")
    print(f"collect ETA {secs:.0f} s, expected {usd:.2f} USD; limits 0.7 x remaining = {ETA_SHARE * rem_s:.0f} s, "
          f"{ETA_SHARE * rem_usd:.2f} USD")
    ok = secs <= ETA_SHARE * rem_s and usd <= ETA_SHARE * rem_usd
    return done(ok, "pre-C9", "ETA and cost within 0.7 x the remaining collect authorization" if ok else
                "over 0.7 x the remaining collect authorization: stop and ask; do not run C9")


# ---- C8R8 go/no-go reader (Mac) ------------------------------------------------------------------------

def _load(path: str):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _find_key(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            hit = _find_key(v, key)
            if hit is not None:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = _find_key(v, key)
            if hit is not None:
                return hit
    return None


def cmd_gonogo(extract: str, results: str) -> int:
    """Print every row of the C8R8 table with the value read. Never compares a rehearsal number with a
    threshold (reading rule): only presence, "computable" and the code-path facts the guide lists."""
    bad: list[str] = []

    def row(name: str, value: str, ok: bool | None) -> None:
        mark = {True: "OK", False: "NO", None: "--"}[ok]
        print(f"[{mark}] {name}: {value}")
        if ok is False:
            bad.append(name)

    ev = os.path.join(extract, "logs", "vllm", "startup-events.jsonl")
    starts = [json.loads(x) for x in open(ev, encoding="utf-8") if x.strip()] if os.path.isfile(ev) else []
    row("startup-events: starts", f"{len(starts)} ({', '.join(s.get('server', '?') for s in starts)})", bool(starts))
    row("startup-events: healthy and startup_s < 600",
        ", ".join(f"{s.get('server')} {s.get('healthy')} {s.get('startup_s')}" for s in starts),
        bool(starts) and all(s.get("healthy") is True and (s.get("startup_s") or 1e9) < 600 for s in starts))
    row("startup-events: open_files_soft >= 2304, open_files_hard present",
        ", ".join(f"{s.get('open_files_soft')}/{s.get('open_files_hard')}" for s in starts),
        bool(starts) and all((s.get("open_files_soft") or 0) >= 2304 and s.get("open_files_hard") is not None
                             for s in starts))
    logs = sorted(glob.glob(os.path.join(extract, "logs", "vllm", "*.log")))
    sizes = [os.path.getsize(p) for p in logs]
    req_lines = 0
    for p in logs:
        with open(p, encoding="utf-8", errors="replace") as fh:
            req_lines += sum(1 for line in fh if "Received request" in line or "prompt:" in line)
    row("logs/vllm/*.log: present, each <= 20 MiB, no request/prompt lines",
        f"{len(logs)} files, max {max(sizes) if sizes else None} bytes, request/prompt lines {req_lines}",
        bool(logs) and max(sizes) <= 20 * 1024 * 1024 and req_lines == 0)
    ledger = _load(os.path.join(extract, "manifest", "campaign-ledger.json")) or {}
    runs = ledger.get("runs") or {}
    sel = ledger.get("rehearsal_selection") or {}
    row("ledger: rehearsal_selection.l7_applied", str(sel.get("l7_applied")), sel.get("l7_applied") is False)
    for rid, r in sorted(runs.items()):
        row(f"ledger {rid[-48:]}", f"status {r.get('status')} reason {r.get('reason')} attempts {r.get('attempts')} "
            f"rerun_order {r.get('rerun_order')}", None)
    kv_dir = os.path.join(extract, "logs", "kv-sampler")
    rho = [rid for rid in runs if "OPEN-DEV-RHO092" in rid]
    for rid in rho:
        p = os.path.join(kv_dir, rid + ".jsonl")
        samples = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()] if os.path.isfile(p) else []
        names = sorted({s.get("kv_metric_name") for s in samples})
        nonnull = sum(1 for s in samples if s.get("kv_cache_usage_perc") is not None)
        row(f"kv-sampler {rid[-40:]}", f"{len(samples)} samples, metric {names}, non-null {nonnull}",
            bool(samples) and names == ["vllm:kv_cache_usage_perc"] and nonnull > len(samples) / 2)
    for rid in [r for r in runs if "NOSAMPLER" in r]:
        p = os.path.join(kv_dir, rid + ".jsonl")
        row(f"kv-sampler absent for {rid[-40:]}", "absent" if not os.path.exists(p) else "PRESENT", not os.path.exists(p))
    for d in sorted(glob.glob(os.path.join(extract, "raw", "*", ""))):
        rid = os.path.basename(os.path.dirname(d))
        b = _load(os.path.join(d, "bundle.json")) or {}
        o = b.get("outcome") or {}
        open_loop = "OPEN-DEV" in rid or "PILOT-E6" in rid
        sched = o.get("measurement_schedule") if isinstance(o.get("measurement_schedule"), dict) else {}
        row(f"bundle {rid[-44:]} (cell {b.get('cell_id')})",
            f"rehearsal {b.get('rehearsal')}, origin {'present' if o.get('measurement_origin_ns') is not None else 'absent'}"
            f", schedule {sched.get('source')}, timed_out_count {o.get('timed_out_count')}",
            b.get("rehearsal") is True and "timed_out_count" in o
            and (not open_loop or (o.get("measurement_origin_ns") is not None and sched.get("source") == "CONCRETE_SCHEDULE")))
        if o.get("timed_out_count"):
            print(f"  NOTE: timed_out_count {o.get('timed_out_count')} in {rid}: record and tell the researcher (not a no-go by itself)")
        w = _load(os.path.join(d, "warmup-evidence.json")) or {}
        we = w.get("warmup_evidence") or {}
        wc = we.get("engine_warmth_window_counts") or {}
        rule = json.dumps(_find_key(w, "warmup_rule"))
        row(f"warmup {rid[-44:]}", f"gate {we.get('engine_warmth_gate')}, first {wc.get('first_window')}, last "
            f"{wc.get('last_window')}, missing_share {wc.get('missing_share')}, warmup_rule W-e {'W-e' in rule} W-1 {'W-1' in rule}",
            we.get("engine_warmth_gate") == "PASSED" and "first_window" in wc and "last_window" in wc
            and "W-e" in rule and "W-1" in rule)
        bi = _load(os.path.join(d, "boot-id.json")) or {}
        row(f"boot-id {rid[-44:]}", f"same_boot {bi.get('same_boot')}",
            bi.get("same_boot") is True and bi.get("boot_id_start") == bi.get("boot_id_end"))
        ca = _load(os.path.join(d, "cpu-accounting.json")) or {}
        row(f"cpu-accounting {rid[-44:]}", f"cgroup_version {(ca.get('start') or {}).get('cgroup_version')}, "
            f"nr_throttled {(ca.get('delta') or {}).get('nr_throttled')}",
            (ca.get("start") or {}).get("cgroup_version") in (1, 2))
    rep = _load(os.path.join(results, "report.json"))
    row("report.json written", "yes" if rep else "NO", rep is not None)
    if rep:
        for rid, r in sorted((rep.get("runs") or {}).items()):
            checks = {c.get("check"): c.get("outcome") for c in r.get("checks") or []}
            row(f"report {rid[-44:]}", ", ".join(f"{k} {v}" for k, v in sorted(checks.items())), None)
        e6 = [rid for rid in (rep.get("runs") or {}) if "PILOT-E6" in rid]
        row("report has the PILOT-E6 run", str(len(e6)), bool(e6))
    noflag = os.path.join(results, "report-noflag.json")
    row("report-noflag.json not created", "absent" if not os.path.exists(noflag) else "PRESENT", not os.path.exists(noflag))
    tars = glob.glob(os.path.join(results, "rehearsal-001", "*-REHEARSAL.tar"))
    row("export name ...-REHEARSAL.tar", ", ".join(os.path.basename(t) for t in tars), bool(tars))
    vc = os.path.join(results, "verify-copy.log")
    vtext = open(vc, encoding="utf-8").read() if os.path.isfile(vc) else ""
    row("verify-copy printed REHEARSAL and COPY_VERIFIED",
        f"REHEARSAL {'REHEARSAL' in vtext}, COPY_VERIFIED {'COPY_VERIFIED' in vtext}",
        "REHEARSAL" in vtext and "COPY_VERIFIED" in vtext)
    print("Reading rule (GUIDE C8R8): no rehearsal number is compared with any threshold; rows marked -- are "
          "values to read, not checks.")
    return done(not bad, "C8R8", "every code-path row as required" if not bad else "rows not as required: " + "; ".join(bad))


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    table = {"caps": cmd_caps, "spend": cmd_spend, "elapsed": cmd_elapsed, "l1": cmd_l1, "kv": cmd_kv,
             "eta": cmd_eta, "pre-c9": cmd_pre_c9, "gonogo": cmd_gonogo, "balance": cmd_balance}
    if cmd not in table:
        print(f"unknown subcommand {cmd}", file=sys.stderr)
        return 2
    return table[cmd](*args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
