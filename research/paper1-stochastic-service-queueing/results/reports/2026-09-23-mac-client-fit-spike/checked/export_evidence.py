"""Read-only raw audit and derived export for a throwaway client-latency spike."""

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(
    "/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing"
)
RUNS = {
    11: ("20260921T032250Z", "wp2a-11e860f67b734afe878322061e60183e"),
    29: ("20260921T070648Z", "wp2a-00c9f7e068af47b19409cde63b1558f3"),
    47: ("20260922T071045Z", "wp2a-9a5ecdbad00c43c39b3b07958d1fce81"),
}
rows, provenance = [], {}
for seed, (tag, run_id) in RUNS.items():
    raw = ROOT / f"data/interim/wp2a-full-seed{seed}-{tag}/raw/{run_id}"
    checks = {}
    for line in (raw / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        name = name.lstrip("*")
        actual = hashlib.sha256((raw / name).read_bytes()).hexdigest()
        assert actual == digest, name
        checks[name] = actual
    assert len(checks) == 10
    records = pq.read_table(raw / "requests.parquet").to_pylist()
    records_by_id = {r["request_id"]: r for r in records}
    assert len(records_by_id) == len(records)
    bank = {p["prompt_id"]: p for p in json.loads((raw / "evidence/prompt-bank.json").read_text())}
    plan = json.loads((raw / "evidence/planned-workload.json").read_text())
    assert len(plan) == 240
    for item in plan:
        r = records_by_id[item["request_id"]]
        p = bank[item["prompt_id"]]
        assert r["request_status"] == "COMPLETED" and not r["censored"]
        assert r["seed"] == seed
        assert r["input_tokens"] == r["expected_input_tokens"] == item["input_tokens"]
        assert 0 < r["output_tokens_actual"] <= r["output_tokens_max"] == item["output_tokens_max"]
        assert all(
            r[k] is None
            for k in [
                "server_service_ms",
                "server_queue_ms",
                "admitted_concurrency",
                "admitted_queue_length",
            ]
        )
        rows.append(
            {
                "seed": seed,
                "request_id": r["request_id"],
                "prompt_hash": p["prompt_sha256"],
                "family": p["family"],
                "variant": p["variant_index"],
                "order": item["sequence_index"],
                "lin": r["input_tokens"],
                "n": r["output_tokens_actual"],
                "cap": r["output_tokens_max"],
                "y_s": r["client_total_ms"] / 1000,
                "ttft_s": r["client_ttft_ms"] / 1000,
            }
        )
    provenance[str(seed)] = {
        "raw": str(raw),
        "checksums": checks,
        "warmup": len(records) - len(plan),
        "measurement": len(plan),
    }
assert len(rows) == 720
out = Path(__file__).parent / "evidence.json"
with out.open("x") as f:
    json.dump({"rows": rows, "provenance": provenance}, f, indent=2)
print(
    json.dumps(
        {
            s: {
                "measurement": p["measurement"],
                "warmup": p["warmup"],
                "hashes": len(p["checksums"]),
            }
            for s, p in provenance.items()
        }
    )
)
