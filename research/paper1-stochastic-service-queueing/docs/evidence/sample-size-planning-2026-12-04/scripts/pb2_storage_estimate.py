"""PB2 storage estimate for per-chunk token timing (reviewer addition to revision 3, 2026-12-04).

Reads the pilot-2 analysis extract (TRAIN + SELECTION only; read-only) for the number of output tokens
per completion and the server's mean inter-token latency per request (raw_metrics.mean_itl_ms). Prints
no prompt or output text. Then simulates 2 000 requests with one SSE chunk per token, inter-chunk gaps
= a sampled mean_itl_ms x lognormal(0, 0.3) jitter, and measures the bytes per chunk of the proposed
encoding (int64 delta-encoded receive times + int64 cumulative counts, zlib level 6).

Usage: python -I -B pb2_storage_estimate.py <pilot2_analysis_extract_dir>
"""
from __future__ import annotations

import glob
import json
import os
import random
import sys
import zlib
from array import array

root = sys.argv[1]
tot = n = 0
itls: list[float] = []
for f in glob.glob(os.path.join(root, "raw", "*", "observations.json")):
    d = json.load(open(f, encoding="utf-8"))  # noqa: SIM115
    for o in d.get("observations") or []:
        t = o.get("output_tokens_actual")
        if t is not None:
            tot += t
            n += 1
        m = (o.get("raw_metrics") or {}).get("mean_itl_ms")
        if m:
            itls.append(float(m))
itls.sort()
print(f"pilot-2 completions {n}, output tokens {tot}, mean {tot / n:.1f} per completion")
print(f"mean_itl_ms median {itls[len(itls) // 2]:.2f} over {len(itls)} requests")
rng = random.Random(1)
raw = comp = ch = 0
for _ in range(2000):
    length = rng.choice([64, 200, 300, 500, 1024])
    itl_ns = rng.choice(itls) * 1e6
    t = [rng.randint(10**12, 10**13)]
    c = [1]
    for i in range(1, length):
        t.append(int(itl_ns * rng.lognormvariate(0, 0.3)))
        c.append(i + 1)
    b = array("q", t).tobytes() + array("q", c).tobytes()
    raw += len(b)
    comp += len(zlib.compress(b, 6)) + 4
    ch += length
print(f"simulated bytes per chunk: raw {raw / ch:.2f}, zlib {comp / ch:.2f}")
mean = tot / n
for label, comps in (("DEV", 86_550), ("FINAL", 255_872), ("campaign", 342_422)):
    chunks = comps * mean
    print(f"{label}: {comps} completions x {mean:.0f} tokens = {chunks / 1e6:.0f} M chunks; "
          f"raw {chunks * raw / ch / 1e9:.2f} GB, zlib {chunks * comp / ch / 1e9:.2f} GB")
big = 10_333 * mean
print(f"largest run (10 333 completions): {big / 1e6:.1f} M chunks; in memory as int64 pairs "
      f"{big * 16 / 1e6:.0f} MB; sidecar zlib {big * comp / ch / 1e6:.0f} MB")
