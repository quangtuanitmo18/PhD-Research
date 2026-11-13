"""Re-time, single-process, the exact rows the 8-process run timed (lognormal truth, lognormal family)."""
import sys, time, json
sys.path.insert(0, sys.argv[1])
from analysis.rehearsal import pipeline as pl
import analysis.main.service_model as sm
from analysis.main.length_model import AnalysisContract, fit_length
cfg = pl.Config()
train = pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS); sel = pl.e1_rows(cfg, "SELECTION", pl.SELECTION_SEEDS)
c = AnalysisContract(); lm = fit_length(train, c); m = sm.fit_service(train, "lognormal", c)
d = json.load(open(sys.argv[2]))
idx = [i for i, r in enumerate(d["rows"]) if r["mode"] == "NATURAL_EOS" and r["cap"] in (256, 512)][::12][:8]
for i in idx:
    t0 = time.perf_counter(); res = sm.score_service_observation(m, sel[i], length_model=lm, for_selection=True)
    t = time.perf_counter() - t0
    r = d["rows"][i]
    assert abs(res.value_s - r["crps"]["lognormal"]) == 0.0, "not bit-identical"
    print(f"M={r['cap']}: single {t:6.2f}s  in 8-proc run {r['sec']['lognormal']:6.2f}s  ratio {r['sec']['lognormal']/t:4.2f}", flush=True)
