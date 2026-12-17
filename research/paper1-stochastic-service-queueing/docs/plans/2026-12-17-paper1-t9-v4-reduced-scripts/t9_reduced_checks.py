"""Reduced T9 (reviewer round 35 A), checks of the pass conditions. Standard library only (pod and Mac).

  qualify <campaign_dir> <record_dir> <outcomes.jsonl> [--out f]   the DEV qualify: QUALIFIED, 144 rows (72 per model,
      36 per model x regime cell, blocks 0-11), 134 fake-engine server starts in the qualify window (launch-*.json
      mtimes in the driver's record dir), the qualify wall time and, derived from the launch-log names under
      logs/vllm (<model>-<condition>-<UTC start>-<id>.log, 1 s resolution), the time of each model's overhead blocks
  rehearsal <outcomes.jsonl> [--out f]   every S5r step PASS and rehearsal-check PASS with every fact as required
  export <extract_dir> <evidence_report> [--out f]   Mac, round 35 B.2: the qualify report inside the verified
      rehearsal export equals the pod's DEV report (SHA-256), has 144 rows, and wp5_attest's G1 (c) reader passes it
      for both models (needs PYTHONPATH with the repo's analysis and src)
Every subcommand prints its JSON; exit 0 pass, 3 fail. Names of FINAL or prompt files are never printed.
"""
from __future__ import annotations

import calendar
import hashlib
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

DEV = "nvidia-campaign-v4-dev"
ROWS, LAUNCHES, BLOCKS = 144, 134, 12
POSITIVE_FACTS = ("archive", "collect", "copy_verified", "dev_unchanged", "export", "init", "marker", "stop_owned",
                  "verify", "verify_copy")
NEGATIVE_FACTS = ("cap_stop", "unsafe_unconfirmed_stop")
REHEARSAL_STEPS = ("hash-before", "init", "collect", "stop-owned", "verify", "export", "verify-copy")
LOG_NAME = re.compile(r"^([a-z0-9]+)-([A-Za-z0-9]+)-(\d{8}T\d{6}Z)-[0-9a-f]+\.log$")


def _rows(outcomes: Path) -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in outcomes.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _utc(text: str, fmt: str) -> float:
    return float(calendar.timegm(time.strptime(text, fmt)))


def qualify_check(campaign_dir: Path, record_dir: Path, outcomes: Path) -> dict[str, Any]:
    rep_path = Path(campaign_dir) / "qualification" / "qualification-report.json"
    data = rep_path.read_bytes()
    rep = json.loads(data)
    meas = rep.get("measurements") or []
    cells: dict[str, list[int]] = {}
    for m in meas:
        cells.setdefault(f"{m.get('model_id')}/{m.get('regime_id')}", []).append(m.get("block_index"))
    blocks = {k: sorted(set(v)) for k, v in cells.items()}
    steps = {r["step"]: r for r in _rows(outcomes) if r.get("campaign") == DEV}
    q = steps[f"{DEV}.qualify"]
    end = _utc(q["ended_utc"], "%Y-%m-%dT%H:%M:%SZ")
    start = end - float(q["wall_s"])
    launches = sum(1 for p in Path(record_dir).glob("launch-*.json") if start - 1 <= p.stat().st_mtime <= end + 1)
    logs = []
    for p in (Path(campaign_dir) / "logs" / "vllm").iterdir():
        hit = LOG_NAME.match(p.name)
        if hit:
            t = _utc(hit.group(3), "%Y%m%dT%H%M%SZ")
            if start - 1 <= t <= end + 1:
                logs.append((t, hit.group(1)))
    logs.sort()
    runs: list[list[Any]] = []  # contiguous launches of one model: [model, first t, count]
    for t, model in logs:
        if runs and runs[-1][0] == model:
            runs[-1][2] += 1
        else:
            runs.append([model, t, 1])
    per_model: dict[str, float] = {}
    first_block = None
    for model in sorted({m for _, m in logs}):
        k = max((i for i, r in enumerate(runs) if r[0] == model), key=lambda i: runs[i][2])
        until = runs[k + 1][1] if k + 1 < len(runs) else end
        per_model[model] = round(until - runs[k][1], 1)
        first_block = runs[k][1] if first_block is None else min(first_block, runs[k][1])
    res = {
        "report_sha256": hashlib.sha256(data).hexdigest(), "status": rep.get("status"),
        "main_allowed": rep.get("main_allowed"), "reasons": rep.get("reasons"), "rows": len(meas),
        "rows_per_model": dict(sorted(Counter(str(m.get("model_id")) for m in meas).items())),
        "rows_per_cell": {k: len(v) for k, v in sorted(cells.items())}, "blocks_per_cell": dict(sorted(blocks.items())),
        "rows_per_condition": dict(sorted(Counter(str(m.get("condition")) for m in meas).items())),
        "event_integrity_ok_all": all(m.get("event_integrity_ok") is True for m in meas),
        "qualify_wall_s": round(float(q["wall_s"]), 1), "qualify_ended_utc": q["ended_utc"],
        "launches_in_qualify": launches, "launch_logs_in_qualify": len(logs),
        "probe_phase_s": round(first_block - start, 1) if first_block is not None else None,
        "per_model_s": per_model,
        "per_model_note": "from the launch-log names (UTC start, 1 s): the longest contiguous run of a model's launches "
                          "up to the next model's first launch (or the qualify end); E0/state probes before it",
        "step_wall_s": {k.removeprefix(f"{DEV}."): r.get("wall_s") for k, r in steps.items()},
    }
    res["pass"] = bool(res["status"] == "QUALIFIED" and res["rows"] == ROWS and launches == LAUNCHES
                       and len(cells) == 4 and all(len(v) == ROWS // 4 for v in cells.values())
                       and all(v == list(range(BLOCKS)) for v in blocks.values()) and res["event_integrity_ok_all"])
    return res


def rehearsal_check(outcomes: Path) -> dict[str, Any]:
    steps = {r["step"]: r for r in _rows(outcomes)}
    status = {s: steps.get(f"{DEV}.rehearsal-{s}", {}).get("status") for s in REHEARSAL_STEPS}
    wall = {s: steps.get(f"{DEV}.rehearsal-{s}", {}).get("wall_s") for s in REHEARSAL_STEPS}
    chk = steps.get(f"{DEV}.rehearsal-check", {})
    facts = chk.get("facts") or {}
    ok = (all(v == "PASS" for v in status.values()) and chk.get("status") == "PASS" and chk.get("verdict") == "PASS"
          and all(facts.get(k) is True for k in POSITIVE_FACTS) and all(facts.get(k) is False for k in NEGATIVE_FACTS))
    return {"steps": status, "wall_s": wall, "check_status": chk.get("status"), "verdict": chk.get("verdict"),
            "facts": facts, "pass": bool(ok)}


def export_check(extract: Path, evidence_report: Path) -> dict[str, Any]:
    from analysis.preregistered.wp5_attest import abc_check

    rep = Path(extract) / "qualification" / "qualification-report.json"
    a, b = rep.read_bytes(), Path(evidence_report).read_bytes()
    rows = len(json.loads(a).get("measurements") or [])
    abc = {m: abc_check(Path(extract), m) for m in ("main7b", "external3b")}
    res = {"export_report_sha256": hashlib.sha256(a).hexdigest(), "pod_report_sha256": hashlib.sha256(b).hexdigest(),
           "rows": rows, "wp5_attest_g1c": {m: {"passed": v["passed"], "status": v["status"],
                                                 "conditions_measured": v["conditions_measured"]} for m, v in abc.items()}}
    res["pass"] = bool(a == b and rows == ROWS and all(v["passed"] for v in abc.values()))
    return res


def main(argv: list[str]) -> int:
    out = None
    if "--out" in argv:
        k = argv.index("--out")
        out, argv = Path(argv[k + 1]), argv[:k] + argv[k + 2:]
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "qualify" and len(args) == 3:
        res = qualify_check(Path(args[0]), Path(args[1]), Path(args[2]))
    elif cmd == "rehearsal" and len(args) == 1:
        res = rehearsal_check(Path(args[0]))
    elif cmd == "export" and len(args) == 2:
        res = export_check(Path(args[0]), Path(args[1]))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    text = json.dumps(res, indent=2, sort_keys=True) + "\n"
    if out is not None:
        out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    print(f"{cmd} {'PASS' if res['pass'] else 'FAIL'}")
    return 0 if res["pass"] else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
