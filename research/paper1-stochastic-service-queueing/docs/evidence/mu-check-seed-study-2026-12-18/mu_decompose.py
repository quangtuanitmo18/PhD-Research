"""Round 38 item 3(a): per-run decomposition of mu-hat(c) for one W1 DEV tree (evidence tool; existing functions only).

Builds the same 7B DEV tree as mu_seed_run.py (``config`` or study seed ``s``; reference design) and, without fit-dev,
reproduces the pooled mu-hat input of ``pipeline_v4._mu_hat_of_model``: ``load_rows`` (TRAIN), ``read_raw_fields``,
then per TRAIN run of CL-MIX1 / OPEN-DEV ``diagnostics_v4.run_window`` + ``service_rate.occupancy_counts``. Also calls
``pipeline_v4._mu_hat_of_model`` itself (inside ``allow_rehearsal_data``, as ``pipeline_v4.main --rehearsal``), so the pooled value can be checked against the per-run sums.

Writes ``<out_dir>/decomp-W1-<seed>.json``: per run (run id, stage, cell, replicate seed, world seed used, attempts,
D_c and tau_c at the CL levels) and the pooled used / raw / rel_se. Numbers and run ids only. Tree deleted after.
Usage: python -B mu_decompose.py <repo_dir> <config|int> <out_dir>
"""
import json
import os
import shutil
import sys
from pathlib import Path

repo = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(repo), str(repo / "src")]
from analysis.adapter.common import run_plans
from analysis.main import pipeline_v4 as pv4
from analysis.main.service_rate import occupancy_counts
from analysis.preregistered.campaign_rows import allow_rehearsal_data, load_rows
from analysis.preregistered.diagnostics_v4 import MU_STAGES, run_window
from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields
from analysis.rehearsal import s11_v4 as s11
from analysis.rehearsal import v4_tree as vt
from analysis.rehearsal import worlds_v4 as wv

CL = (1, 2, 4, 8, 12, 16)
study_seed, out_dir = sys.argv[2], Path(sys.argv[3])
home = Path(os.environ["HOME"]).resolve()
if "scratchpad" not in str(home):
    raise SystemExit("HOME must be a scratch home")
os.chdir(repo)
world = wv.make_reference_worlds()["W1"]
if study_seed == "config":
    seeds = None
else:
    s = int(study_seed)
    seeds = {"CL-MIX1": tuple(1000 * s + j for j in range(1, 5)), "E1": (1000 * s + 1,),
             "OPEN-DEV": tuple(1000 * s + j for j in range(1, 6))}
root = home / "paper1-results" / "rehearsal" / f"mu-decomp-W1-{study_seed}"
if root.exists():
    shutil.rmtree(root)
root.mkdir(parents=True)
sizes = s11.design_sizes("reference")
dev = vt.write_world_tree(root / "trees", world, config=vt.WORLD_CONFIGS["dev"], sizes=sizes, seeds_override=seeds,
                          worlds={"main7b": world, "external3b": world})
plans = run_plans(vt.WORLD_CONFIGS["dev"])
campaign_id = dev.campaign_id
_ctx = allow_rehearsal_data()  # as pipeline_v4.main does under --rehearsal
_ctx.__enter__()
loaded = load_rows(Path(dev.campaign_dir), Path(dev.asset_root), splits=["TRAIN"])
raws = read_raw_fields(Path(dev.campaign_dir), loaded)
runs = []
for run_id, meta in sorted(loaded.run_meta.items()):
    if run_id not in raws or meta.get("stage") not in MU_STAGES or meta.get("model_id") != "main7b":
        continue
    raw = raws[run_id]
    counts = occupancy_counts(raw.trace_events, run_window(raw), pv4.MU_HAT_K, initial_running_ids=raw.initial_running_ids)
    plan = plans[run_id]
    runs.append({"run_id": run_id, "stage": meta.get("stage"), "cell_id": meta.get("cell_id"),
                 "replicate_seed": plan.replicate_seed,
                 "world_seed": vt._world_seed(world, plan, campaign_id, seeds, plans),
                 "attempts": vt._size(plan, sizes), "request_sequence_from": plan.request_sequence_from,
                 "D": {c: counts[c][0] for c in CL}, "tau": {c: counts[c][1] for c in CL}})
mu = pv4._mu_hat_of_model(Path(dev.campaign_dir), Path(dev.asset_root), "main7b")
levels = {lv["c"]: lv for lv in mu["estimate"]["levels"]}
out = {"world": "W1", "design": "reference", "study_seed": study_seed, "seeds_override": seeds,
       "campaign_id": campaign_id, "pooled_runs": mu.get("runs"), "runs": runs,
       "pooled": {c: {k: levels[c][k] for k in ("used", "raw", "rel_se", "completions", "time_s")} for c in CL},
       "true": {c: float(wv.true_mu(world)[c - 1]) for c in CL}}
out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / f"decomp-W1-{study_seed}.json").write_text(json.dumps(out, indent=1, sort_keys=True, default=str))
shutil.rmtree(root)
print("decomp", study_seed, "runs", len(runs), "c16 raw", levels[16]["raw"], flush=True)
