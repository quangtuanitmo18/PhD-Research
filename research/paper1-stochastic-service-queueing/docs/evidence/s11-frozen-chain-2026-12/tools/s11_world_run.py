"""S11 world driver (Plan D Task 16 evidence tool; reviewer round 36/37 ruling 3). Not repo code.

Calls only existing functions: ``worlds_v4.make_reference_worlds`` / ``worlds_v4.make_wp`` and
``s11_v4.run_world`` (which drives ``pipeline_v4.main`` with ``--rehearsal``). Adds progress logging only:
named functions are wrapped (same arguments, same return value) to time each call; nothing else changes.

Usage: python -I -B s11_world_run.py <repo_dir> <W1|W2|W3|WP> <reference|signed> <label> <progress_log>
Env: HOME must be a scratch home (run_world writes under $HOME/paper1-results/rehearsal/); WP5_MODE (default
synthetic; "gates" for W1, reviewer round 37 item 2(a)).
"""
import functools, json, os, sys, threading, time
from pathlib import Path

repo = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(repo), str(repo / "src")]
world_name, design, label, log_path = sys.argv[2], sys.argv[3], sys.argv[4], Path(sys.argv[5])
os.chdir(repo)
from analysis.rehearsal import s11_v4 as s11, worlds_v4 as wv  # noqa: E402
from analysis.main import pipeline_v4 as pv4, evaluate as ev  # noqa: E402

T0 = time.time()
LOCK = threading.Lock()
STATS: dict[str, list[float]] = {}  # name -> [calls, seconds, active]
LOG = log_path.open("a", buffering=1)


def log(msg: str) -> None:
    with LOCK:
        LOG.write(f"{time.strftime('%F %T')} +{time.time() - T0:9.1f}s {msg}\n")


COARSE = {  # one line per call (start and end)
    pv4: ("fit_dev_v4", "_dev_rows_of_provenance", "freeze_v4", "g5_report_from_campaign_v4", "_g5_inputs_from_campaign",
          "g5_selection_report_v4", "write_v4_freeze_bundle", "score_final_v4", "score_e5_v4"),
    ev: ("evaluate_selection_adequacy", "_partition_selection_cells"),
}
FINE = {ev: ("simulate_scenario_serial", "simulate_scenario_state", "build_queue_scenario", "_online_coverage_quantiles")}


def wrap(name: str, fn, coarse: bool):
    @functools.wraps(fn)
    def inner(*a, **k):
        t = time.perf_counter()
        if coarse:
            log(f"BEGIN {name}")
        with LOCK:
            st = STATS.setdefault(name, [0, 0.0, 0]); st[2] += 1
        try:
            return fn(*a, **k)
        finally:
            dt = time.perf_counter() - t
            with LOCK:
                st[0] += 1; st[1] += dt; st[2] -= 1
            if coarse:
                log(f"END   {name} {dt:.1f}s")
    inner.__s11_wrapped__ = True
    return inner


def install() -> None:
    """Replace every reference (in loaded analysis.* / paper1.* modules) to the target function objects."""
    targets = {}
    for mod, names in list(COARSE.items()) + list(FINE.items()):
        for n in names:
            fn = getattr(mod, n)
            targets[id(fn)] = (fn, wrap(n, fn, mod in COARSE and n in COARSE[mod]))
    for mname, mod in list(sys.modules.items()):
        if not (mname.startswith("analysis") or mname.startswith("paper1")) or mod is None:
            continue
        for attr, val in list(vars(mod).items()):
            if id(val) in targets and targets[id(val)][0] is val:
                setattr(mod, attr, targets[id(val)][1])


def heartbeat() -> None:
    while True:
        time.sleep(300)
        with LOCK:
            s = {k: (int(v[0]), round(v[1]), int(v[2])) for k, v in STATS.items()}
        log(f"PROGRESS (calls, seconds, active) {json.dumps(s, sort_keys=True)}")


# import every analysis module the chain uses before patching, so module-level imports are covered
import analysis.main.service_model, analysis.main.queue_models, analysis.main.evaluation_v4  # noqa: E401,F401,E402
install()
threading.Thread(target=heartbeat, daemon=True).start()
world = wv.make_wp(repo) if world_name == "WP" else wv.make_reference_worlds()[world_name]
mode = os.environ.get("WP5_MODE", "synthetic")
root = Path(os.environ["HOME"]) / "paper1-results" / "rehearsal" / label
log(f"START world={world_name} design={design} wp5={mode} root={root} sizes={s11.design_sizes(design)} "
    f"seeds_override={s11.design_seeds(design)}")
try:
    out = s11.run_world(world, root, design=design, wp5=mode)
    status = "OK"
except s11.WorldRunRefused as exc:
    out, status = exc.partial, f"REFUSED: {exc}"
out["driver_status"] = status
out["driver_wall_s"] = time.time() - T0
out["driver_stats"] = {k: {"calls": int(v[0]), "seconds": v[1]} for k, v in STATS.items()}
(root.parent / f"{label}.run.json").write_text(json.dumps(out, indent=1, sort_keys=True, default=str))
log(f"DONE {status} wall {time.time() - T0:.0f}s")
print(status, flush=True)
