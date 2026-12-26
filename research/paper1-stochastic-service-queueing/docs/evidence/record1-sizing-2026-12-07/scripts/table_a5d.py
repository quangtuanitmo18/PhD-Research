"""A.5d per-level table from the planning-world outputs (cadm_base.json, cadm_shape3b.json) + assumed closed-loop shares."""
import json
B = json.load(open("cadm_base.json")); T = json.load(open("cadm_shape3b.json"))
SH = {1: 1.0, 2: 0.99, 4: 0.99, 8: 0.95, 12: 0.93, 16: 0.92}   # assumed share of a Kk run's rows admitted at c = k
CL = {"7b": {1: 2 * 1000, 2: 2 * 1000, 4: 2 * 1000, 8: 2 * 1000, 12: 2 * 1000, 16: 2 * 10000},          # TRAIN seeds 11, 29
      "3b": {1: 2 * 1000, 2: 2 * 1000, 4: 2 * 1000, 8: 2 * 1000, 12: 2 * 1000, 16: 2 * 1000}}            # K12-3B new
def cl_rows(model):
    out = {L: 0.0 for L in range(1, 17)}
    for k, n in CL[model].items():
        runs = 2
        out[k] += SH[k] * (n - runs) + (runs if k == 1 else 0)
        if k != 1: out[1] += runs   # first request of each closed-loop run admitted at c = 1
    return out
def sup(v):
    L = 1
    while L <= 16 and v[L] >= 100: L += 1
    return L - 1
for model, world, n in (("7b", B, "1000"), ("7b", B, "1500"), ("3b", B, "1000"), ("3b", B, "1500"), ("3b", T, "1000"), ("3b", T, "1500")):
    lv = world["models"][model]["by_size_020"][n]["levels"]
    mean = {L: lv[str(L)]["mean"] for L in range(1, 17)}; q05 = {L: lv[str(L)]["q05"] for L in range(1, 17)}
    cl = cl_rows(model)
    print(f"\n== {model}  world={world['variant']}  0.20 cells 2 x {n} ==")
    print("lvl | rho-kernel mean | rho-kernel q05 | non-rho mean | non-rho q05(open q05 + CL)")
    for L in range(1, 17):
        print(f"{L:3d} | {mean[L]:8.0f} | {q05[L]:6d} | {mean[L] + cl[L]:8.0f} | {q05[L] + cl[L]:8.0f}")
    print("max_supported_c_adm: rho mean", sup(mean), "rho q05", sup(q05), "| non-rho mean", sup({L: mean[L] + cl[L] for L in mean}),
          "non-rho q05", sup({L: q05[L] + cl[L] for L in q05}))
