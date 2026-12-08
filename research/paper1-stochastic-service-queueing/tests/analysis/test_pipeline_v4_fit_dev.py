"""Plan D Task 4, H3 part (``DevFit.h3``), and the H3 §5 diagnostics of Plan D Task 12.

Signed H3 amendment 2026-12-07: §2 (predicted window, joint admissions, interior filter, centring,
NO_QUALIFIED_KERNEL), §3 (R-bar over loads, t interval with 2 df), §5 (diagnostics), §6 (the
kernel's dispersion beside the verdict). Batch plan A1, reviewer ruling 2026-12-08. Synthetic
rows only; no FINAL data.
"""

from __future__ import annotations

import math
import random
from types import SimpleNamespace

import pytest

import analysis.main.service_model as sm
from analysis.main import evaluation_v4 as ev
from analysis.main import pipeline_v4 as pv4
from analysis.main.length_model import v4_contract

S = 1_000_000_000  # ns per second


# ---------------------------------------------------------------- hand case (§2.4-§2.6, §5)

# FIRST_SCHEDULED admissions of the run (s, decision_id). i1 and its partner at 0.5 s share d0.
ADMISSIONS = [(0.0, "d0"), (0.5, "d0"), (1.0, "d1"), (1.5, "d3"), (2.0, "d2"), (5.0, "d4")]
T0 = 7_000 * S


def _adm() -> list[tuple[int, str]]:
    return [(T0 + round(t * S), d) for t, d in ADMISSIONS]


def _req(t: float, dec: str, s_hat: float, r: float, c: int = 16, q: int = 0) -> dict:
    return {"native_scheduled_ns": T0 + round(t * S), "decision_id": dec, "s_hat_s": s_hat, "e_log_s": 0.0,
            "service_s": math.exp(r), "c_adm": c, "q_adm": q}


HAND = [
    _req(0.0, "d0", 2.0, 0.3, c=4),   # (0, 2]: 0.5 is a joint admission (d0); A = {1.0, 1.5, 2.0} = 3
    _req(1.0, "d1", 0.5, 0.1),        # (1, 1.5]: A = 1
    _req(2.0, "d2", 4.0, 0.9),        # end 6 s > last admission 5 s: excluded (interior filter)
    _req(1.5, "d3", 3.5, -0.2, q=2),  # end 5 s = last admission: kept; (1.5, 5]: A = 2
    _req(0.5, "d0", 1.0, 0.5),        # (0.5, 1.5]: A = 2
]


def test_h3_run_series_joint_admissions_interior_filter_and_centring_by_hand():
    out = ev.h3_run_series(HAND, _adm(), lambda_r_rps=0.5, run_id="hand")
    assert out["n_kept"] == 4 and out["n_excluded_interior"] == 1
    # A_pred: i1 counts 1.0, 1.5, 2.0 (0.5 shares i1's decision d0, so it is excluded) -> 3
    # centring Delta A = A - lambda_r * S-hat with lambda_r = 0.5 rps
    assert out["delta_a"] == pytest.approx([3 - 1.0, 1 - 0.25, 2 - 1.75, 2 - 0.5])
    assert out["residuals"] == pytest.approx([0.3, 0.1, -0.2, 0.5])
    # ranks of r (0.3, 0.1, -0.2, 0.5) = (3, 2, 1, 4); of Delta A (2.0, 0.75, 0.25, 1.5) = (4, 2, 1, 3)
    assert out["R"] == pytest.approx(0.8)
    assert out["uncentred_spearman_r_a_pred"] == pytest.approx(ev.spearman_rho([0.3, 0.1, -0.2, 0.5], [3, 1, 2, 2]))
    assert out["spearman_r_s_hat"] == pytest.approx(ev.spearman_rho([0.3, 0.1, -0.2, 0.5], [2.0, 0.5, 3.5, 1.0]))
    # slope b of r on Delta A (OLS), and 100 (e^b - 1) %
    x, y = [2.0, 0.75, 0.25, 1.5], [0.3, 0.1, -0.2, 0.5]
    mx, my = sum(x) / 4, sum(y) / 4
    b = sum((a - mx) * (c - my) for a, c in zip(x, y, strict=True)) / sum((a - mx) ** 2 for a in x)
    assert out["slope_b"] == pytest.approx(b) and out["slope_pct_per_admission"] == pytest.approx(100 * (math.exp(b) - 1))
    # realised window (t, t + S], S = e^r: i1 (0, 1.35] -> {1.0}; i2 (1, 2.105] -> {1.5, 2.0};
    # i4 (1.5, 2.319] -> {2.0}; i5 (0.5, 2.149] -> {1.0, 1.5, 2.0}
    rw = out["realised_window"]
    assert rw["spearman_r_a_realised"] == pytest.approx(ev.spearman_rho(y, [1, 2, 1, 3]))
    assert rw["permutation_reference"]["seed"] == ev.H3_PERMUTATION_SEED
    assert out["admission_state_strata"] == {"C_adm<K": {"n": 1, "R": None}, "C_adm=K,Q_adm=0": {"n": 2, "R": None},
                                             "C_adm=K,Q_adm>0": {"n": 1, "R": None}}
    # deterministic permutation reference: same run id, same reference
    again = ev.h3_run_series(HAND, _adm(), lambda_r_rps=0.5, run_id="hand")
    assert again["realised_window"] == rw


def test_h3_run_series_refusals():
    with pytest.raises(ValueError, match="lambda_r"):
        ev.h3_run_series(HAND, _adm(), lambda_r_rps=0.0, run_id="hand")
    with pytest.raises(ValueError, match="R is undefined"):
        ev.h3_run_series(HAND[:2], _adm(), lambda_r_rps=0.5, run_id="hand")


# ---------------------------------------------------------------- DevFit.h3 on synthetic DEV rows

LAM_CAP = 8.0


def _service(lin: int, n: int, c: int, rho: float, rng: random.Random, rho_effect: float) -> float:
    eta = -3.0 + 0.1 * math.log1p(lin) + 0.9 * math.log1p(n) + 0.2 * math.log(c) + rho_effect * math.log(rho)
    return math.exp(eta + 0.1 * rng.gauss(0.0, 1.0))


def _run_rows(stage, cell, split, seed, rho, n_req, rng, *, rho_effect=0.0, mode="NATURAL_EOS"):
    run = f"nvidia-campaign-v4-dev-main7b-{stage}-{cell}-{mode}-seed{seed}"
    rows, admissions, t = [], [], 0
    for i in range(n_req):
        t += round(rng.expovariate(LAM_CAP * (rho or 0.5)) * S) + 1
        lin, n, c = rng.choice((64, 256, 1024)), rng.randint(4, 200), rng.choice((1, 4, 8, 16))
        dec = f"{run}-dec-{i // 2 if i % 5 == 0 else i}"
        s_val = _service(lin, n, c, rho or 0.5, rng, rho_effect)
        sch = 10**12 + t
        admissions.append({"engine_request_id": f"e{i}", "native_scheduled_ns": sch, "decision_id": dec})
        rows.append({"run_id": run, "request_id": f"{run}-measurement-{i:05d}", "attempt_index": i, "split": split,
                     "stage": stage, "cell_id": cell, "seed": seed, "model_id": "main7b", "generation_mode": mode,
                     "rho_target": rho, "input_tokens": lin, "output_max_tokens": 256, "output_tokens": n,
                     "c_adm": c, "q_adm": 0 if c < 16 else rng.choice((0, 0, 3)), "service_s": s_val,
                     "completed": True, "state_qualified": i % 17 != 0, "task_class": "SYNTHETIC_RETRIEVAL",
                     "native_scheduled_ns": sch, "native_output_envelope_ns": sch + round(s_val * S),
                     "decision_id": dec})
    return rows, {run: admissions}


def _dev(rho_effect=0.0, n_req=80):
    rng = random.Random(11)
    rows, adm = [], {}
    specs = [("E1", "P02", "TRAIN", 11, None, "FIXED_LENGTH"), ("CL-MIX1", "K01", "TRAIN", 11, None, "NATURAL_EOS")]
    specs += [("OPEN-DEV", f"RHO{int(r * 100):03d}", "TRAIN", s, r, "NATURAL_EOS") for s in (11, 29)
              for r in (0.20, 0.40, 0.75, 0.92)]
    specs += [("OPEN-DEV", f"RHO{int(r * 100):03d}", "SELECTION", s, r, "NATURAL_EOS") for s in (47, 61, 79)
              for r in (0.40, 0.75, 0.92)]
    for stage, cell, split, seed, rho, mode in specs:
        r, a = _run_rows(stage, cell, split, seed, rho, n_req, rng, rho_effect=rho_effect, mode=mode)
        rows += r
        adm.update(a)
    return pv4.dev_row_sets(rows, model_id="main7b"), adm


def _report(model):
    return SimpleNamespace(winning_model=model, winning_family=model.family)


@pytest.mark.parametrize("family", ["lognormal", "lognormal_rho"])
def test_dev_fit_h3_on_open_dev_selection(family):
    dev, adm = _dev(rho_effect=0.4)
    model = sm.fit_service(list(dev.train_rho if family.endswith("_rho") else dev.train_kernel), family, v4_contract())
    out = pv4.h3_dev_v4(dev, adm, selection_report=_report(model), lambda_cap_rps=LAM_CAP)
    assert out["status"] in {"HOLDS", "UNDECIDED", "REJECTED"}
    assert set(out["R_bar_by_seed"]) == {"47", "61", "79"}
    assert out["kernel"] == {"family": family, "dispersion": model.dispersion,
                             "reading": "a HOLDS reads as no detectable association at this residual width (H3 §6, §4 sweep)"}
    assert out["winning_family"] == family and out["lambda_cap_rps"] == LAM_CAP
    per_run = out["diagnostics"]["per_run"]
    assert len(per_run) == 9 and {v["rho_nom"] for v in per_run.values()} == {0.40, 0.75, 0.92}
    for run_id, v in per_run.items():
        rows = [r for r in dev.selection_family if r["run_id"] == run_id and r["state_qualified"]]
        assert v["n_kept"] + v["n_excluded_interior"] == len(rows)  # non-qualified rows never enter
        assert v["realised_window"]["permutation_reference"]["n_permutations"] == ev.H3_PERMUTATIONS
    assert set(out["diagnostics"]["per_load"]) == {"0.40", "0.75", "0.92"}
    assert all(isinstance(v, float) for v in out["diagnostics"]["pooled_across_loads_spearman_by_seed"].values())
    for load_block in out["diagnostics"]["per_load"].values():
        assert load_block["degrees_of_freedom"] == 2 and load_block["slope"]["degrees_of_freedom"] == 2
    assert out["used_to_change_final"] is False


def test_dev_fit_h3_s_hat_is_the_oracle_mean_and_lambda_r_is_rho_times_cap():
    dev, adm = _dev()
    model = sm.fit_service(list(dev.train_rho), "lognormal_rho", v4_contract())
    run_id = min(r["run_id"] for r in dev.selection_family)
    rows = [r for r in dev.selection_family if r["run_id"] == run_id and r["state_qualified"]]
    x, z = pv4._kernel_x_z(model, rows[0])
    assert x["rho_target"] == rows[0]["rho_target"]
    spec = sm.service_distribution_spec(model, x, z, rows[0]["output_tokens"])
    assert sm.distribution_moments(spec)[0] == pytest.approx(sm._oracle_mean_s(model, rows[0]), rel=1e-15)
    out = pv4.h3_dev_v4(dev, adm, selection_report=_report(model), lambda_cap_rps=LAM_CAP)
    by_hand = ev.h3_run_series(
        [{"native_scheduled_ns": r["native_scheduled_ns"], "decision_id": r["decision_id"],
          "s_hat_s": sm._oracle_mean_s(model, r),
          "e_log_s": sm.expected_log_s(sm.service_distribution_spec(model, *pv4._kernel_x_z(model, r), r["output_tokens"])),
          "service_s": r["service_s"], "c_adm": r["c_adm"], "q_adm": r["q_adm"]} for r in rows],
        [(a["native_scheduled_ns"], a["decision_id"]) for a in adm[run_id]],
        lambda_r_rps=rows[0]["rho_target"] * LAM_CAP, run_id=run_id)
    assert out["diagnostics"]["per_run"][run_id]["R"] == pytest.approx(by_hand["R"], abs=1e-12)


def test_dev_fit_h3_no_qualified_kernel_and_refusals():
    dev, adm = _dev()
    assert pv4.h3_dev_v4(dev, adm, selection_report=None, lambda_cap_rps=LAM_CAP) == {
        "hypothesis": "H3", "split": "SELECTION", "status": "NOT_EVALUATED", "reason": "NO_QUALIFIED_KERNEL",
        "used_to_change_final": False}
    model = sm.fit_service(list(dev.train_kernel), "lognormal", v4_contract())
    with pytest.raises(ValueError, match="lambda_cap"):
        pv4.h3_dev_v4(dev, adm, selection_report=_report(model), lambda_cap_rps=float("nan"))
    missing = dict(adm)
    missing.pop(dev.selection_family[0]["run_id"])
    with pytest.raises(ValueError, match="no admission list"):
        pv4.h3_dev_v4(dev, missing, selection_report=_report(model), lambda_cap_rps=LAM_CAP)
    no_time = pv4.DevRows(**{**dev.__dict__, "selection_family": tuple(
        {**r, "native_scheduled_ns": None} if i == 3 else r for i, r in enumerate(dev.selection_family))})
    with pytest.raises(ValueError, match="no FIRST_SCHEDULED time"):
        pv4.h3_dev_v4(no_time, adm, selection_report=_report(model), lambda_cap_rps=LAM_CAP)
    other = pv4.DevRows(**{**dev.__dict__, "model_id": "external3b"})
    with pytest.raises(ValueError, match="main7b only"):
        pv4.h3_dev_v4(other, adm, selection_report=_report(model), lambda_cap_rps=LAM_CAP)
