"""R4 item 4 (supporting run): which online mixtures does b4 cover?

Fits every service family in _COMPLEXITY_RANK on the rehearsal TRAIN rows, builds the online mixture
(M = 1024) for synthetic rows 0 and 3 (L = 64, 4096) with rho_target = 0.6 and q_adm = 2 added (needed
by the _rho / _q variants), plus a FIXED_LENGTH variant of row 0, and records: number of
components, kinds, distinct shape parameters, whether crps_b4_r4 accepts the mixture, and for accepted
NATURAL_EOS mixtures |b4_r4 - brute| (common_r4.brute2). The current routine is NOT run here.
TRAIN rows without rho_target get a synthetic one (see main) so that the *_rho families can be fitted.
Usage: python -I -B coverage_probe_r4.py <paper1_dir> <out_json> [workers=8] [v1|v4]
(v1 = AnalysisContract() as in bench_b4.py; v4 = length_model.v4_contract() for length AND service fits)
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys

REPO, OUT_JSON = sys.argv[1], sys.argv[2]
WORKERS = int(sys.argv[3]) if len(sys.argv) > 3 else 8
V4 = (sys.argv[4] if len(sys.argv) > 4 else "v1") == "v4"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common_r4 as cm  # noqa: E402

_S: dict = {}


def _row(i: int, mode: str, fam: str) -> tuple[dict, dict, float]:
    row = _S["rows"][i]
    x = {"input_tokens": row["input_tokens"], "task_class": row["task_class"], "generation_mode": mode}
    if _S["sm"].family_parts(fam)[1]:
        x["rho_target"] = 0.6
    z = {"c_adm": 1, "q_adm": 2}
    return x, z, row["service_s"]


def _work(task):
    import crps_b4_r4
    fam, i, mode = task
    rec = {"family": fam, "row": i, "mode": mode}
    model = _S["fitted"].get(fam)
    if model is None:
        rec["fit_error"] = _S["fit_errors"][fam]
        return rec
    x, z, y = _row(i, mode, fam)
    specs, probs = _S["sm"].online_mixture_components(model, _S["lm"], x, z, 1024)
    kinds = sorted({s.kind for s in specs})
    shapes = sorted({(s.parameters[1] if s.kind == "lognormal" else s.parameters[0]) for s in specs
                     if s.kind in ("lognormal", "gamma", "weibull")})
    rec.update(components=len(specs), kinds=kinds, distinct_shapes=len(shapes),
               shape=shapes[0] if shapes else None, dispersion=model.dispersion)
    try:
        r = crps_b4_r4.crps_b4(specs, probs, y)
        rec["b4_accepts"] = True
        rec["b4"] = r.value_s
        rec["b4_err"] = r.error_estimate_s
        if len(specs) > 1:
            b = cm.brute2(specs, probs, y)
            rec["brute"] = b["value"]
            rec["abs_diff"] = abs(r.value_s - b["value"])
    except Exception as exc:  # noqa: BLE001 - recorded
        rec["b4_accepts"] = False
        rec["b4_raises"] = f"{type(exc).__name__}: {exc}"
    return rec


def main() -> None:
    S = cm.build(REPO, 4, v4=V4)
    _S.update(S)
    fams = list(S["sm"]._COMPLEXITY_RANK)
    # E1 TRAIN rows carry no rho_target; for the structural probe of the *_rho families a synthetic
    # planned load is attached by row index (0.40/0.60/0.80/0.92). The fit is not meaningful as a model.
    rhos = (0.40, 0.60, 0.80, 0.92)
    train = [dict(r, q_adm=r.get("q_adm", 0),
                  rho_target=r["rho_target"] if r.get("rho_target") is not None else rhos[k % 4])
             for k, r in enumerate(S["train"])]
    fitted, errs = {}, {}
    for f in fams:
        try:
            fitted[f] = S["sm"].fit_service(train, f, S["contract"])
        except Exception as exc:  # noqa: BLE001 - recorded
            errs[f] = f"{type(exc).__name__}: {exc}"
    _S.update(fitted=fitted, fit_errors=errs)
    tasks = [(f, i, "NATURAL_EOS") for f in fams for i in (0, 3)] + [(f, 0, "FIXED_LENGTH") for f in fams]
    with mp.get_context("fork").Pool(WORKERS) as pool:
        res = pool.map(_work, tasks, chunksize=1)
    with open(OUT_JSON, "w") as fh:
        json.dump(res, fh, indent=1)
    for r in res:
        print({k: (f"{v:.3g}" if isinstance(v, float) else v) for k, v in r.items()}, flush=True)


if __name__ == "__main__":
    main()
