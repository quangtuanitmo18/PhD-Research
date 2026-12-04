"""G3 test S5: compare the pilot-2 session receipts with the receipts the S3 reproduction left behind.

Read-only on the pilot data: receipt fields, marker sizes, file mtimes, and per-line trace fields
event_seq / external_request_id (counts only; nothing is printed from the trace lines).
Usage: python -I -B s5_pilot_vs_repro.py <pilot_admission_dir> <s3_out_root>
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

IGNORE = {"log_path", "receipt_path"}


def fields(p: Path) -> dict:
    return {k: v for k, v in json.loads(p.read_bytes()).items() if k not in IGNORE}


def main(pilot_dir: str, s3_root: str) -> int:
    pdir = Path(pilot_dir).expanduser()
    receipts = sorted(pdir.glob("*.jsonl.receipt.json"))
    pilot_variants = Counter(json.dumps(fields(r), sort_keys=True) for r in receipts)
    print(f"pilot receipts: {len(receipts)}; distinct field sets (paths ignored): {len(pilot_variants)}")
    for k, v in pilot_variants.items():
        print(f"  x{v}: {k}")
    repro = {}
    for sc in ("A_single_default", "C_split_t0", "B_single_handler", "E_split_t10"):
        rp = Path(s3_root) / f"{sc}-rep00" / "logs" / "admission" / "admission-g3test-c.jsonl.receipt.json"
        repro[sc] = fields(rp)
    pilot_one = json.loads(next(iter(pilot_variants)))
    for sc, f in repro.items():
        print(f"repro {sc}: identical to pilot receipt fields = {f == pilot_one}")

    # mtimes and trace integrity (counts only)
    n_ok = 0
    gaps = []
    per_req_counts: Counter[int] = Counter()
    for r in receipts:
        trace = r.with_name(r.name[: -len(".receipt.json")])
        conf = trace.with_name(trace.name + ".confirmed.json")
        lines = [json.loads(x) for x in trace.read_bytes().splitlines() if x.strip()]
        seqs = [d["event_seq"] for d in lines]
        contiguous = seqs == list(range(len(seqs)))
        reqs = Counter(d.get("external_request_id") for d in lines)
        per_req_counts.update(reqs.values())
        rm, tm, cm = r.stat().st_mtime, trace.stat().st_mtime, conf.stat().st_mtime
        gaps.append(tm - rm)
        n_ok += contiguous and conf.stat().st_size == 0 and abs(cm - rm) < 1.0 and rm <= tm
    print(f"pilot traces: {len(receipts)}; contiguous event_seq AND 0-byte confirm marker AND "
          f"confirm mtime==receipt mtime (+-1 s) AND receipt mtime <= trace mtime: {n_ok}/{len(receipts)}")
    print(f"events per external_request_id across all traces: {dict(sorted(per_req_counts.items()))}")
    print(f"trace mtime - receipt mtime (s): min {min(gaps):.0f}, median {sorted(gaps)[len(gaps)//2]:.0f}, max {max(gaps):.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
