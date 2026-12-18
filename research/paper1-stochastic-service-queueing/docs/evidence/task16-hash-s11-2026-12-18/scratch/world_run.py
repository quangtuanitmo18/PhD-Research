"""Task 16 driver (scratchpad, not repo code): one s11_v4.run_world call; prints step times and output paths.
Usage: python -I -B world_run.py <repo_dir> <world W1|W2|W3|WP> <design reference|signed> <label> [E3_n]"""
import json, sys, time
from pathlib import Path
repo = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(repo), str(repo / "src")]
import os
from analysis.rehearsal import s11_v4 as s11, worlds_v4 as wv
world_name, design, label = sys.argv[2], sys.argv[3], sys.argv[4]
os.chdir(repo)
t0 = time.time()
world = wv.make_wp(repo) if world_name == "WP" else wv.make_reference_worlds()[world_name]
print(f"world built {time.time()-t0:.1f}s", flush=True)
sizes = None
if len(sys.argv) > 5:
    sizes = dict(s11.design_sizes(design)); sizes["E3"] = int(sys.argv[5]); sizes["E6"] = int(sys.argv[5])
root = Path(os.environ["HOME"]) / "paper1-results" / "rehearsal" / label
try:
    out = s11.run_world(world, root, design=design, sizes=sizes, wp5=os.environ.get("WP5_MODE", "synthetic"))
    status = "OK"
except s11.WorldRunRefused as exc:
    out, status = exc.partial, f"REFUSED: {exc}"
out["driver_status"] = status; out["driver_wall_s"] = time.time() - t0
(root.parent / f"{label}.run.json").write_text(json.dumps(out, indent=1, sort_keys=True, default=str))
print(status, json.dumps(out.get("seconds"), default=str), flush=True)
