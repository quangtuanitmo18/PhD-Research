"""A.7: price record-1 additions with the SIGNED cost model (sample-size evidence scripts/cost_model.py, OV = 0 as in §6A.6),
2.19 USD/h. Functions are taken from cost_model.py itself (runpy), not re-implemented."""
import runpy, sys, io, contextlib, json
REC = sys.argv[1]; OUTJ = sys.argv[2]; RATE = 2.19
sys.argv = ["cost_model.py", "0", "/dev/null"]
with contextlib.redirect_stdout(io.StringIO()):
    g = runpy.run_path(REC + "/docs/evidence/sample-size-planning-2026-12-04/scripts/cost_model.py", run_name="cm")
open_run, closed_run, S7, S3, LCAP, ATT, WARM = g["open_run"], g["closed_run"], g["S7"], g["S3"], g["LCAP"], g["ATT"], g["WARM_N"]
OV = 0.0
S3_12 = 6.72 / 12      # ASSUMPTION: 3B K12 not in pilot 2; per-request time c*spr linear between K08 (6.40 s) and K16 (7.04 s)
def h(s): return s / 3600
items = []
def add(stage, label, secs, note=""):
    items.append((stage, label, h(secs), note))
for n in (1000, 1500):
    add(f"DEV collect (0.20 @ {n})", f"OPEN-DEV RHO020 7B 2 x {n}", 2 * open_run("7b", 0.20, n, OV))
    add(f"DEV collect (0.20 @ {n})", f"OPEN-DEV-3B RHO020 2 x {n}", 2 * open_run("3b", 0.20, n, OV))
add("DEV collect", "OPEN-DEV-3B RHO040 2 x 2000", 2 * open_run("3b", 0.40, 2000, OV))
add("DEV collect", "OPEN-DEV-3B RHO085 2 x 2000", 2 * open_run("3b", 0.85, 2000, OV))
add("DEV collect", "CL-MIX1-3B K12 2 x 1000", 2 * closed_run(S3_12, 1000, OV), "S3[12] assumed 0.56 s")
capq7 = closed_run(S7[16], 1636, OV); capq3 = closed_run(S3[16], 1636, OV)   # same form as the signed S6 rows
add("estimate (DEV opening CAP-QUAL)", "+1 replicate 7B (1 -> 2)", capq7, "vs configs; signed 2.65 h estimate is the pilot-2 actual, which ran 2 replicates")
add("estimate (DEV opening CAP-QUAL)", "+1 replicate 3B (1 -> 2)", capq3)
add("FINAL start (assumption)", "CAP-QUAL 2 replicates 7B, seeds 1101/1102", 2 * capq7, "pending the FINAL-qualify ruling")
add("FINAL start (assumption)", "CAP-QUAL 2 replicates 3B, seeds 1101/1102", 2 * capq3)
g5 = sum(3 * open_run("7b", r, 2000, OV) for r in (0.40, 0.75, 0.92))
for st, lab, hh, note in items:
    print(f"{st:34s} | {lab:44s} | {hh:6.2f} h | {hh*RATE:6.2f} USD | {note}")
print(f"G5 extra-seed branch (127/131/137 x RHO040/075/092 x 2000, 9 runs): {h(g5):.2f} h, {h(g5)*RATE:.2f} USD expected (contingent; not in the 120.2 h)")
print("per-run open minutes (n=2000, OV 0): 7B", {r: round(open_run('7b', r, 2000, 0)/60, 1) for r in (0.2, 0.4, 0.75, 0.85, 0.92)},
      " 3B", {r: round(open_run('3b', r, 2000, 0)/60, 1) for r in (0.2, 0.4, 0.75, 0.85)})
print("CAP-QUAL replicate h: 7B", round(h(capq7), 3), "3B", round(h(capq3), 3))
json.dump([dict(stage=a, item=b, hours=c, usd=c*RATE, note=d) for a, b, c, d in items] + [dict(stage="G5 branch lapse", item="saving", hours=h(g5), usd=h(g5)*RATE)], open(OUTJ, "w"), indent=1)
