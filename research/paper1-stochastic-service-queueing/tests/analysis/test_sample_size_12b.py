"""Task 12b sample-size tool (signed amendment R1-R9). Synthetic data only."""

from __future__ import annotations

import hashlib
import math
import random
from pathlib import Path

import pytest

from analysis.main.uncertainty import hyndman_fan_type7_quantile
from analysis.preregistered import sample_size_12b as ss
from tests.analysis.campaign_fixture import RunSpec, build_campaign, write_receipt
from tests.analysis.workload import test_slice_pack as tsp

REPO = Path(__file__).resolve().parents[2]
RULES = REPO / ss.RULES_RECORD
PILOT_CFG = REPO / "configs" / "nvidia-campaign-v3-pilot.toml"


def _lognormal(rng, n, sigma, scale=1.0):
    return [scale * rng.lognormvariate(0.0, sigma) for _ in range(n)]


# ---------------------------------------------------------------- pin and helpers


def test_signed_record_pin_matches_committed_record():
    assert hashlib.sha256(RULES.read_bytes()).hexdigest() == ss.SIGNED_RECORD_SHA256


def test_record_mismatch_raises(tmp_path):
    p = tmp_path / "r.md"
    p.write_text("x")
    with pytest.raises(ss.RecordMismatchError):
        ss.check_rules_record(p)


def test_type7_matches_evaluation_helper():
    rng = random.Random(1)
    for n in (2, 7, 300, 401):
        xs = [rng.random() for _ in range(n)]
        for q in (0.025, 0.5, 0.99, 0.975):
            assert ss.type7(sorted(xs), q) == pytest.approx(hyndman_fan_type7_quantile(xs, q), abs=0)


# ---------------------------------------------------------------- R2, R4


def test_level_shift_between_runs_does_not_change_projection():
    rng = random.Random(2)
    a = _lognormal(rng, 200, 0.05)
    b = _lognormal(rng, 200, 0.05)
    base = ss.project_source({"r1": a, "r2": b}, k=50, candidates=(300,))
    shifted = ss.project_source({"r1": a, "r2": [3.7 * x for x in b]}, k=50, candidates=(300,))
    for method in ("nonparametric", "lognormal", "used"):
        assert shifted["projection"]["300"][method] == pytest.approx(base["projection"]["300"][method])


def _ar1(rng, n, rho):
    x, out = 0.0, []
    for _ in range(n):
        x = rho * x + rng.gauss(0, 1)
        out.append(100 + x)
    return out


def test_ar1_inflation_triggers_only_above_threshold():
    rng = random.Random(3)
    factor, rho = ss.ar1_factor([ss.lag1_autocorrelation(_ar1(rng, 2000, 0.5))])
    assert rho == pytest.approx(0.5, abs=0.08)
    assert factor == pytest.approx(math.sqrt((1 + rho) / (1 - rho)))
    factor0, rho0 = ss.ar1_factor([ss.lag1_autocorrelation(_ar1(rng, 2000, 0.0))])
    assert factor0 == 1.0 and rho0 is None


# ---------------------------------------------------------------- R3 behaviour


def test_half_width_decreases_with_n():
    rng = random.Random(4)
    src = ss.normalise_runs({"a": _lognormal(rng, 200, 0.2), "b": _lognormal(rng, 200, 0.2)})
    for method in ("nonparametric", "lognormal"):
        hw = [ss.projected_half_width(src, n, method=method, k=200) for n in (300, 2000)]
        assert hw[0] > hw[1]


def _true_half_width(draw, n, k, rng):
    est = sorted(ss.type7(sorted(draw(rng) for _ in range(n)), 0.99) for _ in range(k))
    ref = ss.type7(sorted(draw(rng) for _ in range(200_000)), 0.99)
    return (ss.type7(est, 0.975) - ss.type7(est, 0.025)) / 2 / ref


def test_projection_not_below_80pct_of_truth_for_lognormal_law():
    sigma, n = 0.3, 300
    truth = _true_half_width(lambda r: r.lognormvariate(0, sigma), n, 2000, random.Random(5))
    ok = 0
    fixtures = 30
    for i in range(fixtures):
        rng = random.Random(100 + i)
        proj = ss.project_source(
            {"a": _lognormal(rng, 200, sigma), "b": _lognormal(rng, 200, sigma)},
            k=300, stream=f"fx{i}", candidates=(n,),
        )
        ok += proj["projection"][str(n)]["used"] >= 0.8 * truth
    assert ok / fixtures >= 0.9


def test_heavy_tail_rate_is_recorded(record_property):
    n = 300

    def draw(r):
        x = r.lognormvariate(0, 0.1)
        return x * (1 + 3 * r.paretovariate(2.0)) if r.random() < 0.02 else x

    truth = _true_half_width(draw, n, 1000, random.Random(6))
    rates = {"nonparametric": 0, "used": 0}
    fixtures = 15
    for i in range(fixtures):
        rng = random.Random(200 + i)
        proj = ss.project_source(
            {"a": [draw(rng) for _ in range(200)], "b": [draw(rng) for _ in range(200)]},
            k=200, stream=f"ht{i}", candidates=(n,),
        )["projection"][str(n)]
        rates["nonparametric"] += proj["nonparametric"] >= 0.8 * truth
        rates["used"] += proj["used"] >= 0.8 * truth
        assert proj["used"] >= proj["nonparametric"]
    record_property("heavy_tail_rates", {k: v / fixtures for k, v in rates.items()})


# ---------------------------------------------------------------- R1, R5


def _proj(values):
    return {str(n): {"used": v} for n, v in zip(ss.CANDIDATE_N, values, strict=True)}


@pytest.mark.parametrize(
    ("values", "n", "fallback"),
    [((0.09, 0.07, 0.05, 0.03), 300, False), ((0.2, 0.15, 0.1, 0.07), 1000, False), ((0.4, 0.3, 0.2, 0.15), 2000, True)],
)
def test_choose_n(values, n, fallback):
    d = ss.choose_n(_proj(values))
    assert d["n"] == n and d["fallback"] is fallback
    if fallback:
        assert d["shortfall"] == pytest.approx(0.05)


# ---------------------------------------------------------------- R6


def test_between_run_cv_recovered_within_chi_square_interval():
    cv_b, cv_w, n, cells = 0.02, 0.03, 200, 8
    lo_q, hi_q = 2.180, 17.535  # chi-square(8) 2.5 % and 97.5 % quantiles
    covered = 0
    trials = 200
    for t in range(trials):
        rng = random.Random(1000 + t)
        rows = []
        for c in range(cells):
            runs = {}
            for r in range(2):
                level = 100 * (1 + rng.gauss(0, cv_b))
                runs[f"c{c}r{r}"] = [level * (1 + rng.gauss(0, cv_w)) for _ in range(n)]
            rows.append(ss.between_run(runs))
        est = ss.pooled_between(rows)
        assert est["df"] == cells
        s = est["cv_between_pooled"]
        covered += s * math.sqrt(cells / hi_q) <= cv_b <= s * math.sqrt(cells / lo_q)
    assert covered / trials >= 0.9


# ---------------------------------------------------------------- R7, R8


def test_mapping():
    sources = {"P02": (64, 32), "P03": (256, 128), "P04": (1024, 256), "P05": (4096, 512)}
    targets = {"P01": (32, 16), "P02": (64, 32), "P06": (64, 1024), "H01": (128, 64), "H02": (2048, 512)}
    assert ss.source_mapping(targets, sources) == {
        "P01": "P02", "P02": "P02", "P06": "P05", "H01": "P03", "H02": "P05",
    }


def test_repeat_subset_size_strata_and_determinism():
    ids = {"F1": [f"a{i}" for i in range(66)], "F2": [f"b{i}" for i in range(33)], "F3": [f"c{i}" for i in range(1)]}
    sub = ss.repeat_subset(ids, cell="P03", split="TRAIN")
    assert sum(len(v) for v in sub.values()) == 10
    assert len(sub["F1"]) == 7 and len(sub["F2"]) == 3 and len(sub["F3"]) == 0
    assert sub == ss.repeat_subset(ids, cell="P03", split="TRAIN")
    assert set(sub["F1"]) <= set(ids["F1"])
    assert sum(len(v) for v in ss.repeat_subset({"F1": ["x", "y"]}, cell="P", split="TRAIN").values()) == 1


# ---------------------------------------------------------------- end to end


MAIN_CFG_TEXT = """
[[cells]]
stage = "E1"
cell_id = "P02"
input_tokens = 64
output_max_tokens = 32
generation_modes = ["FIXED_LENGTH", "NATURAL_EOS"]
arrival_mode = "SEQUENTIAL"
seed_splits = { "11" = "TRAIN", "47" = "SELECTION" }

[[cells]]
stage = "E1"
cell_id = "P06"
input_tokens = 64
output_max_tokens = 1024
generation_modes = ["FIXED_LENGTH", "NATURAL_EOS"]
arrival_mode = "SEQUENTIAL"
seed_splits = { "11" = "TRAIN" }

[[cells]]
stage = "E5"
cell_id = "S02"
input_tokens = 4096
output_max_tokens = 512
generation_modes = ["NATURAL_EOS"]
arrival_mode = "SEQUENTIAL"
seed_splits = { "11" = "FINAL" }
"""

SOURCE_LM = {"P02": (64, 32), "P03": (256, 128), "P04": (1024, 256), "P05": (4096, 512)}


def _pilot_runs():
    runs = []
    for cell, (L, M) in SOURCE_LM.items():
        for seed, split in ((11, "TRAIN"), (47, "SELECTION")):
            rng = random.Random(f"{cell}{seed}")
            for mode in ("FIXED_LENGTH", "NATURAL_EOS"):
                att = [(f"{cell}-{i}", "F1", L, M, M, "length", 100 * rng.lognormvariate(0, 0.05)) for i in range(200)]
                runs.append(RunSpec(f"pilot-{cell}-{mode[0]}-{seed}", cell, split, seed, mode, att))
    return runs


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(tsp.sp, "code_state", tsp._state())
    monkeypatch.setattr(ss, "_code_state", lambda _r: {"commit": "c0ffee", "dirty": []})
    (tmp_path / "slicefx").mkdir()
    fx = tsp.Fixture(tmp_path / "slicefx", multi_family=True)
    slice_dir = tmp_path / "slices" / "p1a-v1"
    assert tsp._run(fx, slice_dir) == 0
    campaign, assets = build_campaign(tmp_path / "pilot", _pilot_runs())
    main_cfg = tmp_path / "main.toml"
    main_cfg.write_text(MAIN_CFG_TEXT)
    receipt = write_receipt(tmp_path / "receipt.json", campaign, "nvidia-campaign-v3-pilot")
    return {
        "pilot_campaign": campaign, "asset_root": assets, "slice_dir": slice_dir,
        "pilot_config": PILOT_CFG, "main_config": main_cfg, "receipt": receipt,
        "rules_record": RULES, "repo_root": REPO,
    }


def test_end_to_end_deterministic_and_complete(tmp_path, env):
    a = ss.run(**env, out_path=tmp_path / "a.json", k=40)
    b = ss.run(**env, out_path=tmp_path / "b.json", k=40)
    assert (tmp_path / "a.json").read_bytes() == (tmp_path / "b.json").read_bytes()
    assert a == b
    assert set(a["fixed_length_n"]) == {"P02", "P06"}
    assert a["fixed_length_n"]["P06"]["source"] == "P05"
    assert all(d["tail_anchor"] == {"seed": 11, "n": 2000} for d in a["fixed_length_n"].values())
    assert set(a["natural_eos_repeat_subsets"]) == {"P02|SELECTION", "P02|TRAIN", "P06|TRAIN", "S02|FINAL"}
    assert len(a["variance_components"]) == 8
    assert a["between_run_pooled"]["df"] == 8
    assert a["inputs"]["runs_used"] and not a["inputs"]["runs_excluded"]
    # within-run CV 5 %: the p99 target is met at the smallest n
    assert a["fixed_length_n"]["P02"]["n"] == 300
    assert "| P02 | P02 |" in ss.markdown(a)


def _argv(env, out):
    flags = []
    for key, value in env.items():
        flags += [f"--{key.replace('_', '-')}", str(value)]
    return [*flags, "--out", str(out)]


def test_cli_guards(tmp_path, env):
    bad = tmp_path / "bad.md"
    bad.write_text("x")
    assert ss.main(_argv({**env, "rules_record": bad}, tmp_path / "o1.json")) == 3
    unverified = write_receipt(tmp_path / "rc.json", env["pilot_campaign"], "nvidia-campaign-v3-pilot", state="COPYING")
    foreign = write_receipt(tmp_path / "rf.json", env["pilot_campaign"], "nvidia-campaign-v3-dev")
    assert ss.main(_argv({**env, "receipt": foreign}, tmp_path / "o5.json")) == 2
    assert ss.main(_argv({**env, "receipt": unverified}, tmp_path / "o2.json")) == 2
    assert ss.main(_argv({**env, "receipt": tmp_path / "missing.json"}, tmp_path / "o3.json")) == 2
    existing = tmp_path / "o4.json"
    existing.write_text("{}")
    assert ss.main(_argv(env, existing)) == 2


def test_source_runs_must_be_seeds_11_and_47():
    runs = {"a": [1.0] * 10, "b": [1.0] * 10}
    with pytest.raises(ValueError, match="seeds"):
        ss.compute(
            s_by_cell={("P02", "FIXED_LENGTH"): runs}, targets={}, sources={"P02": None},
            slice_cells={}, k=5, run_seeds={"a": 11, "b": 29},
        )
