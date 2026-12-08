"""Plan D Task 4 (``fit_dev_v4``, ``DevFit``, H3 part ``DevFit.h3``) and the H3 §5 diagnostics of Plan D Task 12.

Signed H3 amendment 2026-12-07: §2 (predicted window, joint admissions, interior filter, centring,
NO_QUALIFIED_KERNEL), §3 (R-bar over loads, t interval with 2 df), §5 (diagnostics), §6 (the
kernel's dispersion beside the verdict). Batch plan A1, reviewer ruling 2026-12-08. Synthetic
rows only; no FINAL data.
"""

from __future__ import annotations

import hashlib
import math
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

import analysis.main.service_model as sm
from analysis.main import evaluation_v4 as ev
from analysis.main import pipeline_v4 as pv4
from analysis.main.length_model import v4_contract
from analysis.preregistered import campaign_rows
from tests.analysis.v4_dev_tree_fixture import GRID_MS, LAMBDA_CAP, QUANTILES_MS, build_dev_tree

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


# ---------------------------------------------------------------- Plan D Task 4: fit_dev_v4 / DevFit
# Record 2 of 2026-12-07 §2.2 (six kernels), §3.2 (train_rho); record 1 of 2026-12-07 §5e / §12 item 2
# (mu-hat pools every OPEN-DEV TRAIN cell, 0.20 included); reviewer ruling 2026-12-05 C (non-rho
# kernels and the hazard on CL-MIX1 + OPEN-DEV NATURAL_EOS TRAIN, no E1); b4 record §8 points 1, 2, 4.
# The tree is tests/analysis/v4_dev_tree_fixture.py (a fixture, not the Plan D Task 14 writer).


@pytest.fixture(scope="module")
def dev_tree(tmp_path_factory):
    return build_dev_tree(tmp_path_factory.mktemp("dev7b"))


@pytest.fixture(scope="module")
def dev_fit(dev_tree):
    return pv4.fit_dev_v4(dev_tree.campaign, dev_tree.assets, dev_tree.config)


def _sel_runs(tree):
    return sorted(r for r in tree.run_ids if "OPEN-DEV" in r and any(f"seed{s}" in r for s in (47, 61, 79)))


def test_fit_dev_scores_the_six_kernels_on_open_dev_selection(dev_tree, dev_fit):
    fit = dev_fit
    mp = fit.mean_preservation
    assert mp["candidate_order"] == list(pv4.FAMILIES_V4)
    assert set(mp["kernel_status"]) == set(pv4.FAMILIES_V4) and mp["candidate_failures"] == {}
    rep = fit.selection_report
    assert rep is not None and rep.scoring_mode == "ONLINE"
    assert set(rep.candidate_order) <= set(pv4.FAMILIES_V4)
    assert "token_linear" not in rep.mean_crps_by_family  # B0 is never a candidate
    sel_runs = _sel_runs(dev_tree)
    assert len(sel_runs) == 9
    for per_run in rep.per_run_crps_by_family.values():
        assert sorted(per_run) == sel_runs  # OPEN-DEV SELECTION only (b4 §8 point 2)
    assert fit.provenance["selection_run_ids"] == sel_runs
    assert fit.baseline.family == "token_linear"
    assert fit.deadlines_s == tuple(g / 1000.0 for g in GRID_MS)
    assert fit.d0_s == QUANTILES_MS["q0.90"] / 1000.0
    assert fit.deadline_source["deadline_quantiles_ms"] == QUANTILES_MS
    assert fit.b4_fallback_rows_by_family == {f: 0 for f in rep.candidate_order}
    assert fit.s0_status == "FROZEN_S0" and fit.s0_identity["base_family"] == sm.base_family_of(rep.winning_family)
    assert set(fit.timing_s) >= {"rows", "length_model", "selection", "baseline", "s0", "mu_hat", "h3"}


def test_fit_dev_row_sets_follow_r4_4_and_record_1(dev_tree, dev_fit):
    fit = dev_fit
    prov = fit.provenance
    # *_rho rows: every OPEN-DEV TRAIN cell, 0.20 included (record 2 §3.2, record 1 §5)
    assert all("OPEN-DEV" in r for r in prov["train_rho_run_ids"])
    assert any("RHO020" in r for r in prov["train_rho_run_ids"]) and len(prov["train_rho_run_ids"]) == 8
    # non-rho kernels and the hazard: CL-MIX1 + OPEN-DEV NATURAL_EOS TRAIN, never E1
    assert not any("-E1-" in r for r in prov["train_run_ids"])
    assert any("CL-MIX1" in r for r in prov["train_run_ids"])
    # mu-hat pools every CL-MIX1 and OPEN-DEV TRAIN run, 0.20 included (record 1 §5e / §12 item 2)
    mu_runs = fit.mu_hat["runs"]
    assert sorted(mu_runs) == sorted(prov["train_run_ids"])
    assert fit.lambda_cap_rps == LAMBDA_CAP == fit.mu_hat["lambda_cap_hat_rps"]
    if fit.selection_report.winning_family.endswith("_rho"):
        assert fit.selection_report.winning_model.rho_nom_clamp == sm.RHO_NOM_CLAMP_BY_MODEL["main7b"]
    # H3 on the 9 OPEN-DEV SELECTION runs with the winning kernel (H3 amendment §2-§3)
    assert fit.h3["winning_family"] == fit.selection_report.winning_family
    assert sorted(fit.h3["diagnostics"]["per_run"]) == _sel_runs(dev_tree)
    assert fit.hazard_side_check["used_for_freeze"] is False
    assert sorted(fit.hazard_side_check["n_rows_by_run"]) == _sel_runs(dev_tree)


def test_fit_dev_never_opens_sealed_final(tmp_path, monkeypatch):
    tree = build_dev_tree(tmp_path / "t", sealed_final=True)
    assert any((tree.campaign / "sealed-final").iterdir())
    opened: list[str] = []
    real_json, real_bytes, real_text = campaign_rows._read_json, Path.read_bytes, Path.read_text
    monkeypatch.setattr(campaign_rows, "_read_json", lambda p: (opened.append(str(p)), real_json(p))[1])
    monkeypatch.setattr(Path, "read_bytes", lambda self: (opened.append(str(self)), real_bytes(self))[1])
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (opened.append(str(self)), real_text(self, *a, **k))[1])
    monkeypatch.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 1.0})
    fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    assert opened and not any("sealed-final" in p for p in opened)
    assert fit.selection_report is None


def test_fit_dev_no_qualified_kernel(dev_tree, monkeypatch):
    monkeypatch.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 0.5})
    fit = pv4.fit_dev_v4(dev_tree.campaign, dev_tree.assets, dev_tree.config)
    assert fit.selection_report is None and fit.mean_preservation["status"] == sm.MEAN_NOT_QUALIFIED
    assert set(fit.mean_preservation["kernel_status"].values()) == {"NOT_MEAN_PRESERVING_AFTER_SMEARING"}
    assert fit.h3["status"] == "NOT_EVALUATED" and fit.h3["reason"] == "NO_QUALIFIED_KERNEL"
    assert fit.s0_identity is None and fit.s0_status == pv4.S0_NOT_FITTED_NO_KERNEL
    assert fit.b4_fallback_rows_by_family == {} and fit.provenance["fitted_model_sha256"] is None
    assert fit.baseline.family == "token_linear"


def test_fit_dev_refuses_3b_and_a_missing_capacity(dev_tree, monkeypatch):
    with pytest.raises(ValueError, match="fit_3b_v4"):
        pv4.fit_dev_v4(dev_tree.campaign, dev_tree.assets, dev_tree.config, model_id="external3b")
    monkeypatch.setattr(pv4, "_mu_hat_of_model", lambda *a: {"status": "NOT_COMPUTED", "reason": "no capacity",
                                                             "lambda_cap_hat_rps": None})
    with pytest.raises(ValueError, match="lambda-hat_cap"):
        pv4.fit_dev_v4(dev_tree.campaign, dev_tree.assets, dev_tree.config)


def test_dev_fit_round_trip_and_tamper(dev_fit, tmp_path):
    info = pv4.write_dev_fit(dev_fit, tmp_path / "d")
    assert pv4.load_dev_fit(Path(info["path"]), expected_sha256=info["sha256"]) == dev_fit
    with pytest.raises(FileExistsError):
        pv4.write_dev_fit(dev_fit, tmp_path / "d")
    path = Path(info["path"])
    data = path.read_bytes()
    path.write_bytes(data.replace(b'"d0_s":1.5', b'"d0_s":1.6'))
    with pytest.raises(sm.ManifestIntegrityError, match="SHA-256"):
        pv4.load_dev_fit(path, expected_sha256=info["sha256"])
    # bytes that hash to the expected value but are not the canonical form of the payload
    loose = data.replace(b'"d0_s":1.5', b'"d0_s": 1.5')
    path.write_bytes(loose)
    with pytest.raises(sm.ManifestIntegrityError, match="canonical"):
        pv4.load_dev_fit(path, expected_sha256=hashlib.sha256(loose).hexdigest())


def test_b4_fallback_rows_read_one_place():
    diag = {"crps_routine_counts": {"b4": 9, "current": 2, "current_after_b4_fallback": 3, "oracle_closed_form": 0},
            "crps_fallback_rows": 3}
    assert pv4.b4_fallback_rows(diag) == 3
    with pytest.raises(ValueError, match="inconsistent"):
        pv4.b4_fallback_rows({**diag, "crps_fallback_rows": 2})
    with pytest.raises(ValueError, match="not a b4 scoring"):
        pv4.b4_fallback_rows({"methods": []})


# ---------------------------------------------------------------- batch plan A3: Q_adm residual diagnostic
# Record 2 of 2026-12-07 §2.4 (Category A, reviewer ruling 2026-12-08 Q2): on SELECTION, the residual of
# ln S under the frozen kernel against ln(1+Q_adm): mean residual per Q_adm level with n >= 100 and a
# descriptive slope. It gates nothing and is never a kernel covariate.


def _q_rows(model, rows, plan):
    """Rows whose ln S sits exactly ``shift`` above E[ln S] of the frozen kernel at Q_adm level q."""
    out, i = [], 0
    for q, count, shift in plan:
        for row in rows[i:i + count]:
            x, z = pv4._kernel_x_z(model, row)
            e_log = sm.expected_log_s(sm.service_distribution_spec(model, x, z, row["output_tokens"]))
            out.append({**row, "q_adm": q, "service_s": math.exp(e_log + shift)})
        i += count
    return out


def _h3_rows(rows):
    """The completed, state-qualified NATURAL_EOS rows (H3 amendment §2), selected by hand."""
    return [r for r in rows if r.get("completed") is True and r.get("state_qualified") is True
            and r.get("generation_mode") == "NATURAL_EOS"]


def test_q_adm_residual_diagnostic_by_hand():
    dev, _adm = _dev()
    model = sm.fit_service(list(dev.train_kernel), "lognormal", v4_contract())
    plan = [(0, 150, 0.0), (2, 120, 0.1), (5, 30, 0.4)]
    rows = _q_rows(model, _h3_rows(dev.selection_family), plan)
    out = pv4.q_adm_residual_diagnostic(model, rows)
    assert out["gate"] is False and out["kernel_covariate"] is False and out["split"] == "SELECTION"
    assert out["n_min"] == 100 and out["n_rows"] == 300 and out["kernel_family"] == "lognormal"
    lv = out["by_q_adm"]
    assert list(lv) == ["0", "2", "5"]
    assert lv["0"]["n"] == 150 and lv["0"]["mean_residual"] == pytest.approx(0.0, abs=1e-12)
    assert lv["2"]["n"] == 120 and lv["2"]["mean_residual"] == pytest.approx(0.1, abs=1e-12)
    # n = 30 < 100: counted, no mean reported
    assert lv["5"] == {"n": 30, "mean_residual": None, "reported": False}
    # descriptive OLS slope of the residual on ln(1 + Q_adm) over every row
    xs = [math.log1p(q) for q, c, _s in plan for _ in range(c)]
    ys = [s for _q, c, s in plan for _ in range(c)]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sum((x - mx) ** 2 for x in xs)
    assert out["slope_on_ln1p_q_adm"]["slope"] == pytest.approx(b, abs=1e-12)
    assert out["slope_on_ln1p_q_adm"]["intercept"] == pytest.approx(my - b * mx, abs=1e-12)
    assert out["slope_on_ln1p_q_adm"]["n"] == 300


def test_q_adm_residual_diagnostic_rho_kernel_and_refusals():
    dev, _adm = _dev(rho_effect=0.4)
    model = sm.fit_service(list(dev.train_rho), "lognormal_rho", v4_contract())
    rows = _q_rows(model, _h3_rows(dev.selection_family), [(0, 100, 0.05), (1, 100, 0.05)])
    out = pv4.q_adm_residual_diagnostic(model, rows)  # rho_target enters E[ln S] of a *_rho kernel
    assert out["by_q_adm"]["1"]["mean_residual"] == pytest.approx(0.05, abs=1e-12)
    assert out["slope_on_ln1p_q_adm"]["slope"] == pytest.approx(0.0, abs=1e-12)
    single = pv4.q_adm_residual_diagnostic(model, rows[:100])  # one level: no slope
    assert single["slope_on_ln1p_q_adm"] == {"slope": None, "intercept": None, "n": 100,
                                             "reason": "fewer than two distinct Q_adm levels"}
    with pytest.raises(ValueError, match="q_adm"):
        pv4.q_adm_residual_diagnostic(model, [{**rows[0], "q_adm": None}])
    with pytest.raises(ValueError, match="service_s"):
        pv4.q_adm_residual_diagnostic(model, [{**rows[0], "service_s": 0.0}])
    with pytest.raises(ValueError, match="no rows"):
        pv4.q_adm_residual_diagnostic(model, [])
    with pytest.raises(ValueError, match="SELECTION"):
        pv4.q_adm_residual_diagnostic(model, [{**rows[0], "split": "TRAIN"}])


def test_q_adm_residual_diagnostic_uses_the_h3_row_filter():
    """Reviewer ruling 2026-12-08 (second) Q26 (c): the diagnostic reads the rows of H3 §2 (completed,
    state-qualified, NATURAL_EOS) through the same filter as H3; a row failing any part is excluded."""
    dev, _adm = _dev()
    model = sm.fit_service(list(dev.train_kernel), "lognormal", v4_contract())
    rows = _q_rows(model, _h3_rows(dev.selection_family), [(0, 150, 0.0), (2, 120, 0.1)])
    base = pv4.q_adm_residual_diagnostic(model, rows)
    assert base["n_rows"] == 270 and base["n_rows_excluded"] == 0
    assert pv4.h3_request_row is not None and all(pv4.h3_request_row(r) for r in rows)
    # rows failing each filter, with a shift that would move the level-2 mean if they were counted
    failing = {
        "not completed": {"completed": False},
        "completed missing": {"completed": None},
        "not state-qualified": {"state_qualified": False},
        "state_qualified missing": {"state_qualified": None},
        "FIXED_LENGTH": {"generation_mode": "FIXED_LENGTH"},
    }
    for label, change in failing.items():
        bad = [{**r, **change, "service_s": 50.0 * r["service_s"]} for r in rows[150:160]]
        assert not any(pv4.h3_request_row(r) for r in bad), label
        out = pv4.q_adm_residual_diagnostic(model, [*rows, *bad])
        assert out["n_rows"] == 270 and out["n_rows_excluded"] == 10, label
        assert out["by_q_adm"] == base["by_q_adm"], label
        assert out["slope_on_ln1p_q_adm"] == base["slope_on_ln1p_q_adm"], label
    with pytest.raises(ValueError, match="no row passes the H3"):
        pv4.q_adm_residual_diagnostic(model, [{**rows[0], "state_qualified": False}])


def test_h3_and_the_q_adm_diagnostic_share_one_row_filter(monkeypatch):
    """Q26 (c): reuse, not a copy: both callers go through pv4.h3_request_row."""
    dev, adm = _dev()
    model = sm.fit_service(list(dev.train_kernel), "lognormal", v4_contract())
    seen: list[str] = []
    real = pv4.h3_request_row

    def spy(row):
        seen.append(str(row["request_id"]))
        return real(row)

    monkeypatch.setattr(pv4, "h3_request_row", spy)
    pv4.h3_dev_v4(dev, adm, selection_report=_report(model), lambda_cap_rps=LAM_CAP)
    assert sorted(seen) == sorted(r["request_id"] for r in dev.selection_family)
    seen.clear()
    pv4.q_adm_residual_diagnostic(model, list(dev.selection_family))
    assert sorted(seen) == sorted(r["request_id"] for r in dev.selection_family)


def test_dev_fit_carries_the_q_adm_diagnostic(dev_fit, dev_tree):
    diag = dev_fit.q_adm_residual
    assert diag["gate"] is False and diag["kernel_family"] == dev_fit.selection_report.winning_family
    # every OPEN-DEV SELECTION row of the fixture passes the H3 §2 filter (Q26 (c))
    assert diag["n_rows"] == len([r for r in _sel_runs(dev_tree)]) * 30 and diag["n_rows_excluded"] == 0


def test_dev_fit_no_kernel_has_no_q_adm_diagnostic(dev_tree, monkeypatch):
    monkeypatch.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 0.5})
    fit = pv4.fit_dev_v4(dev_tree.campaign, dev_tree.assets, dev_tree.config)
    assert fit.q_adm_residual == {"status": "NOT_EVALUATED", "reason": "NO_QUALIFIED_KERNEL", "gate": False}


# Reviewer ruling 2026-12-08 (second) Q25: with no eligible kernel (S0 = NOT_FITTED) the L1 and
# L1-const conclusions are still computed in full. The FINAL producer of those conclusions
# (evaluate_final_v4, Plan D Task 10) is not built yet, so this test runs at the deepest existing
# level: the DEV fit's L1 inputs (mu-hat, lambda-hat_cap, deadline grid, d0) and the L1 / L1-const
# prediction and verdict functions (queue_models.simulate_scenario_lps, evaluation_v4.evaluate_cell),
# none of which takes the kernel or S0.


def _l1_scenario(qm, run_id: str, rate_rps: float, n: int, seed: int):
    rng = random.Random(seed)
    t, attempts = 0.0, []
    for i in range(n):
        t += rng.expovariate(rate_rps)
        attempts.append(qm.PlannedAttempt(
            attempt_index=i, request_id=f"{run_id}-measurement-{i:06d}", phase="MEASUREMENT",
            planned_offset_s=t, input_tokens=256, output_max_tokens=128, task_class="MIX1",
            generation_mode="NATURAL_EOS"))
    return qm.QueueScenario(
        run_id=run_id, model_id="main7b", stage="E3", arrival_mode="POISSON_RHO",
        generation_mode="NATURAL_EOS", rho_target=0.5, planned_rate_rps=rate_rps,
        schedule_sha256="a" * 64, arrival_source="FROZEN_CONCRETE_SCHEDULE",
        initial_condition="FINITE_WINDOW_EMPTY_START", warmup_attempts=(),
        measurement_attempts=tuple(attempts), initial_condition_evidence="DRAIN_VERIFIED")


def test_no_eligible_kernel_still_computes_l1_and_l1_const_in_full(dev_tree, dev_fit, monkeypatch):
    from analysis.main import queue_models as qm

    assert dev_fit.selection_report is not None  # the kernel-qualified reference fit
    monkeypatch.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 0.5})
    fit = pv4.fit_dev_v4(dev_tree.campaign, dev_tree.assets, dev_tree.config)
    assert fit.selection_report is None and fit.s0_status == pv4.S0_NOT_FITTED_NO_KERNEL
    # every L1 / L1-const input is computed in full and is the same as with a qualified kernel
    assert fit.mu_hat["status"] == "COMPUTED" and fit.mu_hat == dev_fit.mu_hat
    assert len(fit.mu_hat["estimate"]["levels"]) == pv4.MU_HAT_K
    assert fit.lambda_cap_rps == dev_fit.lambda_cap_rps == LAMBDA_CAP
    assert fit.deadlines_s == dev_fit.deadlines_s and fit.d0_s == dev_fit.d0_s
    assert fit.deadline_source == dev_fit.deadline_source
    # the L1 / L1-const predictions and verdicts read only those inputs. The fixture's mu-hat does
    # not pass the precision gate (``used`` is null at every level), so synthetic rates anchored at
    # mu(K) = lambda-hat_cap of the fit stand in for mu-hat(c).
    rates = tuple(fit.lambda_cap_rps * min(c, 8) / 8 for c in range(1, pv4.MU_HAT_K + 1))
    rate_rps = 0.5 * fit.lambda_cap_rps
    predicted: dict[str, dict[str, dict]] = {"L1": {}, "L1-const": {}}
    measured: dict[str, dict] = {}
    for seed in (47, 61, 79):
        run_id = f"E3-RHO050-seed{seed}"
        scenario = _l1_scenario(qm, run_id, rate_rps, 300, seed)
        policy = sm.QueuePolicy(mc_replications=20, base_seed=20261013,
                                final_schedule_sha256_by_run={run_id: "a" * 64})
        for model, by_run in predicted.items():
            pred = qm.simulate_scenario_lps(scenario, rates, policy=policy, deadlines_s=fit.deadlines_s,
                                            queue_model=model)
            assert pred.status == "SIMULATED", (model, pred.reason)
            by_run[run_id] = ev.prediction_summary(pred, fit.d0_s)
        l1 = predicted["L1"][run_id]
        measured[run_id] = {"mean_total_s": 1.02 * l1["mean_total_s"], "p95_total_s": 1.02 * l1["p95_total_s"],
                            "p99_total_s": 1.02 * l1["p99_total_s"], "deadline_prob": l1["deadline_prob"],
                            "n_completed": 300, "unresolved_share": 0.0}
    cell = ev.evaluate_cell(measured, predicted, final_cell=False)
    assert set(cell) == {"L1", "L1-const"}
    for model in ("L1", "L1-const"):
        metrics = cell[model]["metrics"]
        assert set(metrics) == set(ev.METRICS)
        for row in metrics.values():
            assert row["verdict"] in ("PASS", "FAIL", "INCONCLUSIVE") and row["n_runs"] == 3
