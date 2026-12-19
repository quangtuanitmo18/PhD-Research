"""Reviewer round 38 item 2(a): W1 (BIRTH_DEATH, wp5="gates") at the SIGNED design for one world seed.

Evidence tool, not repo code. It calls existing functions only: worlds_v4.make_reference_worlds, s11_v4.run_world,
worlds_v4.true_mu. The one intervention: ``s11_v4.design_seeds`` is replaced, for this process only, by a function
that returns ``seeds_override`` = {stage: (1000 s + 1, ..., 1000 s + 20)} for every stage of the three v4 configs
(DEV: CL-MIX1, E1, OPEN-DEV; DEV-3B: CL-MIX1-3B, OPEN-DEV-3B; FINAL: E3, E5, E6). ``v4_tree._world_seed`` maps them
position by position onto the config's ascending seeds, so the run ids, the number of runs per cell, the seeds per
load (6 at E3 0.20-0.75, 8 at 0.85/0.92) and the completion counts stay the signed config's; only the world's random
stream changes (``derive_seed(world, "v4-tree", stage, cell_id, 1000 s + j)``). Sizes: design "signed" ({"*": None}).

Writes <out_dir>/w1-signed-<s>.json (numbers only) and deletes the world trees afterwards.
Usage: HOME=<scratch home> python -I -B w1_signed_run.py <repo_dir> <s> <out_dir>
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

repo = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(repo), str(repo / "src")]
from analysis.rehearsal import s11_v4 as s11
from analysis.rehearsal import worlds_v4 as wv

s = int(sys.argv[2])
out_dir = Path(sys.argv[3])
home = Path(os.environ["HOME"]).resolve()
if "scratchpad" not in str(home):
    raise SystemExit("HOME must be a scratch home")
if s < 1:
    raise SystemExit("world seed must be >= 1")
os.chdir(repo)
STAGES = ("CL-MIX1", "E1", "OPEN-DEV", "CL-MIX1-3B", "OPEN-DEV-3B", "E3", "E5", "E6")
SEEDS = {st: tuple(1000 * s + j for j in range(1, 21)) for st in STAGES}
_orig = s11.design_seeds


def _design_seeds(design: str):
    if design != "signed":
        raise SystemExit("this tool runs the signed design only")
    _orig(design)  # keep the original's validation
    return SEEDS


s11.design_seeds = _design_seeds
world = wv.make_reference_worlds()["W1"]
label = f"w1-signed-{s}"
root = home / "paper1-results" / "rehearsal" / label
t0 = time.time()
status, err, run = "OK", None, None
try:
    run = s11.run_world(world, root, design="signed", wp5="gates")
except Exception as exc:  # noqa: BLE001 - report, do not hide
    status, err = "ERROR", f"{type(exc).__name__}: {exc}"[-3000:]
    run = getattr(exc, "partial", None)
wall = time.time() - t0
res = {"world": "W1", "design": "signed", "wp5": "gates", "world_seed": s, "seeds_override": SEEDS,
       "status": status, "error": err, "wall_s": round(wall, 1)}
if run:
    res["steps"] = [(st["cmd"], round(st["seconds"], 1), st["exit_code"]) for st in run.get("steps", [])]
    res["eligible_kernel"] = run.get("eligible_kernel")
    fit_path = (run.get("fit_7b") or {}).get("dev_fit_path")
    if fit_path is None:
        cand = root / "chain" / "fit-7b" / "dev-fit.json"
        fit_path = str(cand) if cand.exists() else None
    if fit_path:
        fit = json.loads(Path(fit_path).read_text())
        mu = wv.true_mu(world)
        res["mu_hat"] = [{"c": int(lv["c"]), "used": lv["used"], "rel_se": lv["rel_se"],
                          "completions": lv["completions"], "true": float(mu[int(lv["c"]) - 1])}
                         for lv in fit["mu_hat"]["estimate"]["levels"]]
        mp = fit.get("mean_preservation") or {}
        res["mean_preservation"] = {f: {"ratio": c.get("ratio"), "ci95": c.get("ci95"), "eligible": c.get("eligible")}
                                    for f, c in (mp.get("checks_after_smearing") or mp.get("checks") or {}).items()}
    if run.get("final_report_path"):
        rep = json.loads(Path(run["final_report_path"]).read_text())
        cells = {}
        for load in ("0.20", "0.40", "0.60", "0.75", "0.85", "0.92"):
            for model in ("L1", "L1-const"):
                for met in ("mean", "p95", "p99", "deadline"):
                    row = (((rep["rq2_cells"].get(f"E3:{load}") or {}).get(model) or {}).get("metrics") or {}).get(met)
                    if row is None:
                        continue
                    cells[f"{model}|{load}|{met}"] = {
                        "e_bar": row.get("mean_error"), "ci95": row.get("ci95"), "verdict": row.get("verdict"),
                        "flags": row.get("flags"), "n_runs": row.get("n_runs"),
                        "tolerance": row.get("tolerance"), "mc_se": row.get("mc_se_mean_error")}
        res["cells"] = cells
        res["H1"] = rep.get("comparisons", {}).get("H1")
        res["H4"] = rep.get("comparisons", {}).get("H4")
out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / f"{label}.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=str))
if root.exists():
    shutil.rmtree(root)
print(label, status, f"wall {wall:.0f}s", flush=True)
