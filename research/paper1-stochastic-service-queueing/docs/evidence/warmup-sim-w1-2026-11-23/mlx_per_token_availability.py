"""Share of MLX WP2a requests without a per-token decode time, per mark (W-1 input).

A per-token time needs N >= 2 output tokens and a decode time. MLX records no engine decode time
(server_decode_ms is empty in every row), so the time is the client's first-token-to-last span, as the
harness's fallback. Source: data/interim/wp2a-full-seed{11,29,47}-*/raw/*/requests.parquet (MLX
Qwen2.5-7B, synthetic v2 filler prompts; not campaign data, no split).
"""
import collections
import glob
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

root = Path(sys.argv[1])
agg = collections.defaultdict(collections.Counter)
files = sorted(glob.glob(str(root / "data/interim/wp2a-full-seed*/raw/*/requests.parquet")))
cols = ["output_tokens_max", "output_tokens_actual", "client_first_token_ns", "client_received_ns",
        "server_decode_ms", "finish_reason"]
for f in files:
    for r in pq.read_table(f, columns=cols).to_pylist():
        c = agg[int(r["output_tokens_max"])]
        n, a, b = r["output_tokens_actual"], r["client_first_token_ns"], r["client_received_ns"]
        c["requests"] += 1
        c["n_below_2"] += int(n is None or n < 2)
        c["no_client_span"] += int(a is None or b is None or b <= a)
        c["no_engine_decode_time"] += int(r["server_decode_ms"] is None)
        c["no_per_token_time"] += int(n is None or n < 2 or a is None or b is None or b <= a)
        c[f"finish_{r['finish_reason']}"] += 1
out = {"files": [str(Path(f).relative_to(root)) for f in files], "marks": {}}
for m in sorted(agg):
    c = dict(agg[m])
    k, n = c["no_per_token_time"], c["requests"]
    c["upper_95_rule_of_three"] = round(3 / n, 5) if k == 0 else None
    out["marks"][str(m)] = c
print(json.dumps(out, indent=1))
