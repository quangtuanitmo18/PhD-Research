"""S11 comparison script (Plan D Task 16 evidence tool; reviewer round 37 item 3). Calls only existing functions:
s11_v4.compare_reference / mu_check / a3_compare, worlds_v4.make_reference_worlds, pipeline_v4.analysis_code_hash.
Read one run_world output and apply the comparators.
Usage: python -I -B compare.py <repo_dir> <run.json> <world W1|W2|W3|WP> [planning.json]
- reference worlds: compare_reference with verdicts from final report rq2_cells (deadline -> P_d0),
  MC SE = the cell's mc_se_mean_error; mu_check on the 7B DEV fit's mu_hat (W1, W3).
- WP: a3_compare with report cells E3:<load> -> model -> metric -> ci95, H2 p99 = comparisons.H2.by_load ci95.
Also: every manifest/receipt with source_inventory_sha256 under the chain dir, and the code hash."""
import json, sys
from pathlib import Path
repo = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(repo), str(repo / "src")]
from analysis.rehearsal import s11_v4 as s11, worlds_v4 as wv
from analysis.main.pipeline_v4 import analysis_code_hash
run = json.loads(Path(sys.argv[2]).read_text()); world = sys.argv[3]
out = {"world": world, "driver_status": run.get("driver_status"), "eligible_kernel": run.get("eligible_kernel"),
       "steps": [(s["cmd"], round(s["seconds"], 1), s["exit_code"]) for s in run.get("steps", [])],
       "seconds": run.get("seconds")}
code_hash = analysis_code_hash(project_root=repo)
chain = Path(run["final_report_path"]).parents[1] if run.get("final_report_path") else None
root = Path(run["trees"]["dev"]["campaign_dir"]).parents[1] if run.get("trees") else None
inv = []
if root:
    for p in sorted(root.rglob("*.json")):
        if "sealed-final" in p.parts:
            continue
        try:
            txt = p.read_text()
        except Exception:
            continue
        if "source_inventory_sha256" not in txt:
            continue
        def walk(x, acc):
            if isinstance(x, dict):
                for k, v in x.items():
                    if k == "source_inventory_sha256" and isinstance(v, str):
                        acc.append(v)
                    walk(v, acc)
            elif isinstance(x, list):
                for v in x:
                    walk(v, acc)
        acc = []
        try:
            walk(json.loads(txt), acc)
        except Exception:
            continue
        for v in acc:
            inv.append({"file": str(p.relative_to(root)), "value": v, "equal": v == code_hash})
out["analysis_code_hash"] = code_hash
out["source_inventory_check"] = {"n": len(inv), "all_equal": bool(inv) and all(i["equal"] for i in inv), "rows": inv}
if run.get("final_report_path"):
    rep = json.loads(Path(run["final_report_path"]).read_text())
    cells = rep["rq2_cells"]
    if world in ("W1", "W2", "W3"):
        verdicts, mcse = {}, {}
        for ck, models in cells.items():
            stage, load = ck.split(":")
            if stage != "E3":
                continue
            for model, body in models.items():
                for met, row in (body.get("metrics") or {}).items():
                    key = (model, round(float(load), 6), "P_d0" if met == "deadline" else met)
                    verdicts[key] = row.get("verdict"); mcse[key] = row.get("mc_se_mean_error")
        cmp_ = s11.compare_reference(verdicts, world, mc_se_by_cell=mcse)
        if run.get("eligible_kernel") is False:
            # reviewer round 37 item 2(a): with no eligible 7B kernel the chain has no M3 prediction; the fixture's M3
            # cells are recorded NOT_COMPARABLE_NO_ELIGIBLE_KERNEL (relabelled here, the comparator is unchanged)
            nc = [c for c in cmp_["cells"] if c["model"].startswith("M3") and c["got"] is None]
            for c in nc:
                c["status"] = "NOT_COMPARABLE_NO_ELIGIBLE_KERNEL"
            cmp_["mismatches"] = [c for c in cmp_["cells"] if c["status"] == s11.MISMATCH]
            cmp_["not_comparable_no_eligible_kernel"] = len(nc)
            cmp_["accepted_on_comparable_cells"] = all(
                c["status"] in (s11.EQUAL, s11.NEAR_THRESHOLD_ACCEPTED) for c in cmp_["cells"]
                if c["status"] != "NOT_COMPARABLE_NO_ELIGIBLE_KERNEL")
        out["compare_reference"] = cmp_
        # attach the chain's own interval flags (e.g. INSUFFICIENT_COMPLETIONS) to every cell, read from the report
        for c in cmp_["cells"]:
            met = "deadline" if c["metric"] == "P_d0" else c["metric"]
            row = (cells.get(f"E3:{c['rho_nom']:.2f}", {}).get(c["model"], {}).get("metrics") or {}).get(met) or {}
            c["chain_flags"] = row.get("flags")
            c["chain_ci95"] = row.get("ci95")
        # descriptive only (the comparator's status is unchanged): the geometric label the chain's interval gives
        # before its blocking flags; a mismatch whose geometric label equals the fixture is "FLAG_ONLY"
        geo = {"INTERVAL_WITHIN_THRESHOLD": "PASS", "INTERVAL_OUTSIDE_THRESHOLD": "FAIL",
               "STRADDLES_THRESHOLD": "INCONCLUSIVE"}
        for c in cmp_["cells"]:
            g = [geo[f] for f in (c.get("chain_flags") or []) if f in geo]
            c["chain_geometric_label"] = g[0] if g else None
            if c["status"] == s11.MISMATCH:
                c["mismatch_kind"] = "FLAG_ONLY" if g and g[0] == c["reference"] else "GEOMETRIC"
        out["mismatch_kinds"] = {k: sum(1 for c in cmp_["cells"] if c.get("mismatch_kind") == k)
                                 for k in ("FLAG_ONLY", "GEOMETRIC")}
        out["key_cells"] = [c for c in cmp_["cells"] if c["key_cell"]]
        fit = json.loads((Path(run["fit_7b"]["dev_fit_path"])).read_text())
        if world in ("W1", "W3"):
            lv = fit["mu_hat"]["estimate"]["levels"]
            # SE = used x rel_se, fields mu_hat.estimate.levels[].used / .rel_se of the 7B DEV fit
            est = {int(l["c"]): (float(l["used"]), float(l["used"]) * float(l["rel_se"])) for l in lv}
            w = wv.make_reference_worlds()[world]
            out["mu_check"] = s11.mu_check(est, w.mu)
    else:
        rcells = {}
        for ck, models in cells.items():
            stage, load = ck.split(":")
            if stage != "E3":
                continue
            rcells[ck] = {m: {met: tuple(r["ci95"]) for met, r in (b.get("metrics") or {}).items() if r.get("ci95")}
                          for m, b in models.items()}
        for ck, body in ((rep.get("comparisons") or {}).get("H2") or {}).get("by_load", {}).items():
            if body.get("ci95"):
                rcells.setdefault(ck, {})["H2"] = {"p99": tuple(body["ci95"])}
        planning = json.loads(Path(sys.argv[4]).read_text())
        out["a3"] = s11.a3_compare({"cells": rcells}, planning)
    out["g5"] = {k: v for k, v in (rep.get("g5") or {}).items() if not isinstance(v, (dict, list))}
    out["b4_fallback_rows_by_family"] = rep.get("b4_fallback_rows_by_family")
print(json.dumps(out, indent=1, sort_keys=True, default=str))
