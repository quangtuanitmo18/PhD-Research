"""Reviewer round 37 item 2(b): mu-hat seed study (evidence tool, not repo code; calls existing functions only).

One call = one 7B DEV tree of a reference world (``v4_tree.write_world_tree`` with the reference design's sizes,
``s11_v4.design_sizes``) and one ``pipeline_v4 fit-dev --model-id main7b --rehearsal`` on it, exactly as
``s11_v4.run_world`` step 2 does. Only the DEV world seeds change:

- ``<study_seed> = config``: no override (the DEV runs draw from their run ids, as in Task 16's run_world);
- ``<study_seed> = s`` (int >= 1): ``seeds_override`` = {stage: (1000 s + 1, ..., 1000 s + m)} for every DEV stage
  (CL-MIX1 m = 4, E1 m = 1, OPEN-DEV m = 5), i.e. every DEV run gets a new world stream
  ``derive_seed(world, "v4-tree", stage, cell_id, 1000 s + j)``.

Writes ``<out_dir>/<world>-<study_seed>.json``: per c the fit's ``mu_hat.estimate.levels[c]`` fields ``used``,
``rel_se``, ``completions``, ``raw``, ``interpolated`` and the world's true mu(c). Numbers only. The tree is deleted
after the fit (it lies under $HOME/paper1-results/rehearsal/, so $HOME must be a scratch home).

Usage: python -B mu_seed_run.py <repo_dir> <W1|W3|WP> <config|int> <out_dir> [reference|signed]
(WP: worlds_v4.make_wp(repo), used only at the signed design for the expected SE of mu-hat(16).)
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

repo = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(repo), str(repo / "src")]
from analysis.main import pipeline_v4 as pv4  # noqa: E402
from analysis.rehearsal import s11_v4 as s11  # noqa: E402
from analysis.rehearsal import v4_tree as vt  # noqa: E402
from analysis.rehearsal import worlds_v4 as wv  # noqa: E402

world_name, study_seed, out_dir = sys.argv[2], sys.argv[3], Path(sys.argv[4])
design = sys.argv[5] if len(sys.argv) > 5 else "reference"
home = Path(os.environ["HOME"]).resolve()
if "scratchpad" not in str(home):
    raise SystemExit("HOME must be a scratch home")
os.chdir(repo)
t0 = time.time()
world = wv.make_wp(repo) if world_name == "WP" else wv.make_reference_worlds()[world_name]
if study_seed == "config":
    seeds = None
else:
    s = int(study_seed)
    if s < 1:
        raise SystemExit("study seed must be >= 1")
    seeds = {"CL-MIX1": tuple(1000 * s + j for j in range(1, 5)), "E1": (1000 * s + 1,),
             "OPEN-DEV": tuple(1000 * s + j for j in range(1, 6))}
label = f"mu-seed-{world_name}-{design}-{study_seed}"
root = home / "paper1-results" / "rehearsal" / label
if root.exists():
    shutil.rmtree(root)
root.mkdir(parents=True)
dev = vt.write_world_tree(root / "trees", world, config=vt.WORLD_CONFIGS["dev"], sizes=s11.design_sizes(design),
                          seeds_override=seeds, worlds={"main7b": world, "external3b": world})
t_tree = time.time() - t0
argv = ["fit-dev", "--campaign-dir", dev.campaign_dir, "--asset-root", dev.asset_root, "--config", dev.config,
        "--model-id", "main7b", "--rehearsal", "--out", root / "fit-7b"]
code, err = s11._pv4(argv)
t_fit = time.time() - t0 - t_tree
result = {"world": world_name, "design": design, "study_seed": study_seed, "seeds_override": seeds,
          "fit_exit_code": code, "seconds_tree": round(t_tree, 1), "seconds_fit": round(t_fit, 1)}
if code == 0:
    run = json.loads((root / "fit-7b" / pv4.CLI_RUN_FILE).read_text(encoding="utf-8"))
    fit = json.loads(Path(run["dev_fit_path"]).read_text(encoding="utf-8"))
    est = fit["mu_hat"]["estimate"]
    mu = wv.true_mu(world)
    result["mu_hat_status"] = est.get("status")
    result["isotonic_changed"] = est.get("isotonic_changed")
    result["levels"] = [{"c": int(lv["c"]), "used": lv["used"], "rel_se": lv["rel_se"],
                         "completions": lv["completions"], "raw": lv["raw"], "interpolated": lv["interpolated"],
                         "true": float(mu[int(lv["c"]) - 1])} for lv in est["levels"]]
else:
    result["stderr_tail"] = err.strip()[-1500:]
out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / f"{world_name}-{design}-{study_seed}.json").write_text(json.dumps(result, indent=1, sort_keys=True))
shutil.rmtree(root)
print(label, "exit", code, f"tree {t_tree:.0f}s fit {t_fit:.0f}s", flush=True)
