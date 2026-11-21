"""Scratch (not a test): N fresh chains; qualify runs in-process with an observation-only wrapper
on _paired_log_ratio_bounds so the C/B and B/A bounds are visible even when qualify fails
(a failed qualify persists no rows). Run with the harness venv python, cwd = project, under chain_env.
Usage: python t3_measure_qualify.py <scratch_base> <runs> <out.jsonl>
"""

import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())
import paper1.nvidia_qualification as q
from paper1 import nvidia_commands as cmds
from tests.t3_fake_vllm import chain

base, runs, out = Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
calls = []
orig = q._paired_log_ratio_bounds


def spy(x, y):
    lo, hi = orig(x, y)
    calls.append((lo, hi))
    return lo, hi


q._paired_log_ratio_bounds = spy
OFFSET = int(os.environ.get("RUN_OFFSET", "0"))
labels = ["main7b/burst4", "main7b/burst32", "external3b/burst4", "external3b/burst32"]
for i in range(runs):
    scratch = base / ("run" + str(i + OFFSET))
    shutil.rmtree(scratch, ignore_errors=True)
    root = chain.prepare_scratch(scratch, build_tree=False)
    env = chain.chain_env(scratch, installed_tree=base / "installed-vllm")
    logs = scratch / "logs"
    assert chain.run_init(root, env, logs).returncode == 0, "init"
    assert chain.run_preflight(root, env, logs).returncode == 0, "preflight"
    auth = chain.stage_install_sign(root, env, logs)
    os.environ.update(env)
    calls.clear()
    t0 = time.time()
    rc = cmds.campaign_main(["qualify", "--campaign", chain.CAMPAIGN_ID, "--root", str(root), "--authorization", str(auth)])
    secs = time.time() - t0
    row = {"run": i + OFFSET, "rc": rc, "seconds": round(secs, 1), "service": chain.SERVICE_TIME_ENV,
           "launches": len(list((scratch / "record").glob("launch-*.json"))), "bounds": {}}
    for label, k in zip(labels, range(0, len(calls), 4), strict=False):
        g = calls[k:k + 4]
        if len(g) == 4:
            row["bounds"][label] = {"cb_lat_upper": round(g[0][1], 4), "cb_mk_upper": round(g[1][1], 4),
                                    "ba_lat": [round(g[2][0], 4), round(g[2][1], 4)],
                                    "ba_mk": [round(g[3][0], 4), round(g[3][1], 4)]}
    fail = root / chain.CAMPAIGN_ID / "qualification" / "qualification-failure.json"
    row["reasons"] = json.loads(fail.read_text())["reasons"] if fail.is_file() else []
    with out.open("a") as fh:
        fh.write(json.dumps(row) + "\n")
    print(json.dumps(row), flush=True)
