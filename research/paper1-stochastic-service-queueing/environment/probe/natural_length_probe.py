"""Pod-side client of the natural-length probe (plan 2026-11-25). Pure stdlib.

Run (one invocation per served model)::

    natural_length_probe.py run --transfer T.jsonl --base-url http://127.0.0.1:8000/v1 \\
        --model <served-name> --out results-<model>.jsonl --summary-out summary-<model>.json
    natural_length_probe.py --summarize results-*.jsonl --out summary.json     (offline)

Phases: ``warmup`` (20 units, concurrency 16, discarded from the summary), ``a`` (all 480 main
units, concurrency 16, seeded shuffled order), ``b`` (the 100 repeat units, concurrency 1,
seeded shuffled order). Orders use ``random.Random("paper1-step2-natural-length-order-<phase>")``
over units sorted by unit_id.

Request body mirrors the v4 generation contract (``src/paper1/backends/openai_stream.py:434-470``
with ``from_generation_contract`` at lines 185-222; vLLM extra-body fields are merged at top
level, as ``_http_sse_stream_factory`` does at lines 384-387): ``messages`` =
``[{"role": "user", "content": text}]``, ``max_tokens`` 2048, ``temperature`` 0, ``top_p`` 1.0,
``top_k`` -1, ``repetition_penalty`` 1.0, ``presence_penalty`` 0.0, ``frequency_penalty`` 0.0,
``n`` 1, ``ignore_eos`` false, no ``min_tokens``. Deviations: ``stream`` is false (usage is read
from the response; the v4 harness streams with ``include_usage``).

Per-request seed: the v4 collect backend sends NO per-request ``seed`` (see
``docs/decisions/2026-11-15-paper1-dr4-e6-request-reuse-note.md`` section 3 and
``docs/plans/2026-11-15-paper1-v4-s7-label-free-slice-plan.md`` Q3), although the config flag
``request_seed_enabled`` is true; the probe therefore sends none either.

Outputs contain no prompt or output text: the response ``content`` is never read, and an HTTP
error row keeps only the status code or exception class name, never the body.

Resume: rows without ``http_error`` are done keys ``(model, phase, unit_id)``; a rerun skips
them and retries failed keys. The summary uses the last row per key.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MARKS = (64, 256, 1024, 4096)
MAX_TOKENS = 2048
QUANTILES = (10, 25, 50, 75, 90, 95, 99)
PHASE_CONCURRENCY = {"warmup": 16, "a": 16, "b": 1}
TIMEOUT_S = 900.0
ORDER_SEED = "paper1-step2-natural-length-order-{phase}"


def build_payload(model: str, text: str) -> dict:
    return {
        "model": model,
        "messages": [{"role": "user", "content": text}],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.0,
        "n": 1,
        "stream": False,
        "top_p": 1.0,
        "top_k": -1,
        "repetition_penalty": 1.0,
        "presence_penalty": 0.0,
        "frequency_penalty": 0.0,
        "ignore_eos": False,
    }


def load_transfer(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    ids = [r["unit_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("transfer file has duplicate units")
    return rows


def plan_phases(rows: list[dict]) -> list[tuple[str, list[dict]]]:
    by_id = sorted(rows, key=lambda r: r["unit_id"])
    out = []
    for phase, pick in (
        ("warmup", lambda r: r["role"] == "warmup"),
        ("a", lambda r: r["role"] == "main"),
        ("b", lambda r: r["role"] == "main" and r["repeat"]),
    ):
        sel = [r for r in by_id if pick(r)]
        random.Random(ORDER_SEED.format(phase=phase)).shuffle(sel)
        out.append((phase, sel))
    return out


def read_results(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # a torn last line after an interruption
    return rows


def _post(base_url: str, payload: dict, api_key: str) -> tuple[dict | None, str | None]:
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return json.loads(resp.read()), None
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 - class name only, never the message
        return None, type(exc).__name__


def run_one(row: dict, phase: str, model: str, base_url: str, api_key: str) -> dict:
    conc = PHASE_CONCURRENCY[phase]
    rec = {
        "unit_id": row["unit_id"],
        "mark": row["mark"],
        "role": row["role"],
        "phase": phase,
        "model": model,
        "concurrency": conc,
        "l_tokens": row["l_tokens"],
        "n": None,
        "prompt_tokens": None,
        "finish_reason": None,
        "t_send": time.monotonic(),
        "t_finish": None,
        "http_error": None,
    }
    body, err = _post(base_url, build_payload(model, row["text"]), api_key)
    rec["t_finish"] = time.monotonic()
    if err is not None:
        rec["http_error"] = err
        return rec
    try:
        rec["n"] = int(body["usage"]["completion_tokens"])
        rec["prompt_tokens"] = int(body["usage"]["prompt_tokens"])
        rec["finish_reason"] = body["choices"][0]["finish_reason"]
    except (KeyError, IndexError, TypeError, ValueError):
        rec["http_error"] = "MalformedResponse"
    return rec


def run_probe(
    rows: list[dict],
    base_url: str,
    model: str,
    out_path: Path,
    *,
    api_key: str = "EMPTY",
    stop_after: int | None = None,
) -> int:
    """Run all phases, appending to out_path. Returns the number of requests issued now."""
    done = {
        (r["model"], r["phase"], r["unit_id"])
        for r in read_results(out_path)
        if r.get("http_error") is None
    }
    lock = threading.Lock()
    issued = 0
    budget = stop_after
    with out_path.open("a", encoding="utf-8") as fh:

        def work(item: tuple[dict, str]) -> None:
            rec = run_one(item[0], item[1], model, base_url, api_key)
            with lock:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
                fh.flush()

        for phase, units in plan_phases(rows):
            pending = [(u, phase) for u in units if (model, phase, u["unit_id"]) not in done]
            if budget is not None:
                pending = pending[: max(budget - issued, 0)]
            if not pending:
                continue
            with ThreadPoolExecutor(max_workers=PHASE_CONCURRENCY[phase]) as ex:
                list(ex.map(work, pending))
            issued += len(pending)
            print(f"phase {phase}: {len(pending)} requests", flush=True)
            if budget is not None and issued >= budget:
                break
    return issued


# ---------------------------------------------------------------- statistics


def quantile(sorted_vals: list[float], q: float) -> float:
    """Linear interpolation between order statistics (numpy default), q in [0, 100]."""
    if not sorted_vals:
        return math.nan
    pos = (len(sorted_vals) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _avg_ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    rx, ry = _avg_ranks(xs), _avg_ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True)) / math.sqrt(sxx * syy)


def _n_stats(recs: list[dict]) -> dict:
    ok = [r for r in recs if r.get("http_error") is None and r.get("n") is not None]
    ns = sorted(float(r["n"]) for r in ok)
    out: dict = {"n_requests": len(recs), "n_ok": len(ok), "n_error": len(recs) - len(ok)}
    if not ns:
        return out
    mean = sum(ns) / len(ns)
    var = statistics.variance(ns) if len(ns) > 1 else 0.0
    out.update(
        {
            "quantiles": {f"q{q}": quantile(ns, q) for q in QUANTILES},
            "mean": mean,
            "scv": var / (mean * mean) if mean > 0 else None,
            "share_gt_512": sum(v > 512 for v in ns) / len(ns),
            "share_gt_1024": sum(v > 1024 for v in ns) / len(ns),
            "share_ge_2048": sum(v >= MAX_TOKENS for v in ns) / len(ns),
            "share_finish_length": sum(r["finish_reason"] == "length" for r in ok) / len(ok),
            "spearman_l_n": spearman([float(r["l_tokens"]) for r in ok], [r["n"] for r in ok]),
        }
    )
    return out


def _dedupe(rows: list[dict]) -> list[dict]:
    last: dict[tuple, dict] = {}
    for r in rows:
        key = (r["model"], r["phase"], r["unit_id"])
        if key not in last or r.get("http_error") is None or last[key].get("http_error") is not None:
            last[key] = r
    return list(last.values())


def _b_vs_a(a_rows: list[dict], b_rows: list[dict]) -> dict:
    a_by = {r["unit_id"]: r for r in a_rows if r.get("http_error") is None}
    pairs = [(a_by[r["unit_id"]], r) for r in b_rows if r.get("http_error") is None and r["unit_id"] in a_by]
    if not pairs:
        return {"n_pairs": 0}
    d = sorted(abs(b["n"] - a["n"]) for a, b in pairs)
    changed = [x for x in d if x > 0]
    return {
        "n_pairs": len(pairs),
        "share_n_changed": len(changed) / len(pairs),
        "share_finish_flip": sum(a["finish_reason"] != b["finish_reason"] for a, b in pairs) / len(pairs),
        "abs_delta_n": {f"q{q}": quantile([float(x) for x in d], q) for q in (50, 75, 90, 95, 99)},
        "abs_delta_n_mean": sum(d) / len(d),
        "abs_delta_n_max": d[-1],
        "abs_delta_n_median_among_changed": quantile([float(x) for x in changed], 50) if changed else None,
    }


def summarize(rows: list[dict]) -> dict:
    rows = _dedupe(rows)
    models = sorted({r["model"] for r in rows})
    out: dict = {"label": "PROBE", "max_tokens": MAX_TOKENS, "models": {}}
    for model in models:
        mr = [r for r in rows if r["model"] == model]
        a = [r for r in mr if r["phase"] == "a"]
        b = [r for r in mr if r["phase"] == "b"]
        per_mark = {}
        for mark in MARKS:
            ra = [r for r in a if r["mark"] == mark]
            per_mark[str(mark)] = {
                **_n_stats(ra),
                "b_vs_a": _b_vs_a(ra, [r for r in b if r["mark"] == mark]),
            }
        per_mark["all"] = {**_n_stats(a), "b_vs_a": _b_vs_a(a, b)}
        out["models"][model] = per_mark
    return out


def write_summary(rows: list[dict], path: Path) -> str:
    data = (json.dumps(summarize(rows), indent=1, sort_keys=True) + "\n").encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--summarize", nargs="+", type=Path, metavar="JSONL", help="offline mode")
    ap.add_argument("--out", type=Path, help="summary path in --summarize mode")
    sub = ap.add_subparsers(dest="mode")
    r = sub.add_parser("run")
    r.add_argument("--transfer", type=Path, required=True)
    r.add_argument("--base-url", required=True)
    r.add_argument("--model", required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--summary-out", type=Path)
    r.add_argument("--api-key", default="EMPTY")
    r.add_argument("--stop-after", type=int, default=None, help="debug: stop after N requests")
    args = ap.parse_args(argv)
    if args.summarize:
        rows = [row for p in args.summarize for row in read_results(p)]
        if args.out is None:
            print(json.dumps(summarize(rows), indent=1, sort_keys=True))
        else:
            print(f"summary sha256 {write_summary(rows, args.out)}")
        return 0
    if args.mode != "run":
        ap.error("use 'run' or --summarize")
    n = run_probe(
        load_transfer(args.transfer),
        args.base_url,
        args.model,
        args.out,
        api_key=args.api_key,
        stop_after=args.stop_after,
    )
    print(f"issued {n} requests")
    if args.summary_out is not None:
        print(f"summary sha256 {write_summary(read_results(args.out), args.summary_out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
