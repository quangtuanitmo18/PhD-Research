"""Single-process timing of online CRPS per row by cap (rehearsal truth, lognormal family)."""
import sys, time, random
sys.path.insert(0, sys.argv[1])
from analysis.rehearsal import pipeline as pl
import analysis.main.service_model as sm
from analysis.main.length_model import AnalysisContract, fit_length
cfg = pl.Config()
train = pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS)
c = AnalysisContract(); lm = fit_length(train, c); m = sm.fit_service(train, "lognormal", c)
rng = random.Random(7)
for L, cap in ((256, 128), (1024, 256), (4096, 512), (64, 1024)):
    ts = []
    for fam in ("F1", "F3", "F5"):
        n = cfg.truth.sample_length(fam, cap, rng)
        row = {"service_s": cfg.truth.sample_service(L, n, rng), "input_tokens": L, "task_class": pl.TASK_CLASS,
               "generation_mode": "NATURAL_EOS", "c_adm": 1, "q_adm": 0, "output_max_tokens": cap, "output_tokens": n}
        t0 = time.perf_counter(); sm.score_service_observation(m, row, length_model=lm, for_selection=True)
        ts.append(time.perf_counter() - t0)
    print(f"M={cap:5d}: " + "  ".join(f"{t:6.2f}s" for t in ts) + f"   mean {sum(ts)/len(ts):.2f}s", flush=True)
