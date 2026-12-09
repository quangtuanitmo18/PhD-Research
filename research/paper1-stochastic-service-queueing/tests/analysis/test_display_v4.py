"""Plan D Task 12: display items of campaign v4 (Tables 3-4, Figs. 2-6) with label parameters.

Signed rules exercised: A-1 addendum (2026-11-14) §1-§2 (Table 3: 6 loads x {L1-const, L1, M3-online},
error of p99(T) and P(T <= d0) with 95 % per-run intervals and the verdict from all four quantities;
Table 4: 2 loads x {L1, M3-online} x {recalibrated, zero-shot}; Fig. 3 axis lambda with secondary rho_nom;
a column is never dropped, a model that cannot be evaluated prints "not evaluated" with the gate);
record 1 of 2026-12-07 §5b / §5e (no "clamped" note; FINAL loads that coincide with TRAIN loads);
record 2 of 2026-12-07 §1.3-§1.4 (G5 status beside the M3 rows and in the Fig. 5b / Fig. 6 captions;
the M3 adequacy claim only with G5 PASS); sample-size record §5 / A-1 Fig. 6 (pooled over the eight
FINAL runs at 0.92); Plan D Task 6 A6 (Table 4 footnote when gamma_rho is not identified). Reviewer
ruling 2026-12-08 Q7/Q26 (rulings Q27, Q31 c, Q33): no text implying "M3 is good enough" for 3B;
lambda_max at the upper end of the PASS range written "lambda_max >= value"; Fig. 3 axis from FINAL's
lambda-hat_cap (``stationary_curves.lambda_cap_source``); pooled CRPS over E3 only, E6 per cell;
not-completed attempts per cell; H4 UNDECIDED; FINAL run completeness with loss reasons.

Report fixtures come from ``test_pipeline_v4_evaluate`` (synthetic DEV trees and fixture FINAL bundles;
the sealed-final digest is a fixture string). No FINAL or sealed-final data is read.
"""

from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET

import pytest

import analysis.main.service_model as sm
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered.h1b_scv1 import OVER
from analysis.rehearsal import display_v4 as dv
from tests.analysis import test_pipeline_v4_evaluate as pe
from tests.analysis.test_pipeline_v4_evaluate import _hashes, _receipt, _with_mu

# the report fixtures of Plan D Task 10 (module scope, rebuilt for this module)
world, rep, rep_unsupported, e5_world = pe.world, pe.rep, pe.rep_unsupported, pe.e5_world

LOADS = ("0.20", "0.40", "0.60", "0.75", "0.85", "0.92")


@pytest.fixture(scope="module")
def rep_no_kernel(world):
    """The F6 path (reviewer ruling 2026-12-08 Q30): no eligible kernel, no M3 frozen."""
    tree, plans = world["tree"], world["plans"]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 0.5})
        nk = _with_mu(pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config))
    man = pv4.freeze_v4(nk, q1_state_contract={"status": "UNSUPPORTED", "reason": pv4.M3_NO_ELIGIBLE_KERNEL},
                        final_schedule_hashes=_hashes(plans, "main7b", world["bundles"]), final_plans=plans,
                        h1b={"status": "RECORDED", "direction": OVER, "ci95": [0.4, 0.8]})
    receipt = _receipt(man, world["root"] / "mf-nk-display", pv4.g5_not_evaluated_status(pv4.M3_NO_ELIGIBLE_KERNEL))
    return pv4.evaluate_final_v4(man, world["bundles"], expected_manifest_sha256=man.manifest_sha256,
                                 freeze_receipt=receipt, emp_pmf=world["emp"])


@pytest.fixture(scope="module")
def rep_e5(world, e5_world):
    man7, man3 = world["man"], e5_world["man3"]
    return pv4.evaluate_e5_v4(man7, man3, e5_world["bundles"], expected_sha256_7b=man7.manifest_sha256,
                              expected_sha256_3b=man3.manifest_sha256)


def _e5_unsupported(rep_e5):
    """The E5 report shape of a 3B freeze with no kernel (F7: UNSUPPORTED_3B_RHO_NOM_RANGE), as
    ``score_cell_v4`` writes an unavailable model."""
    out = copy.deepcopy(rep_e5)
    for cell in out["transfer_modes"]["CALIBRATED"]["cells"].values():
        cell["M3-online"] = {"status": pv4.M3_3B_RHO_NOM_RANGE, "reason": "3B rho_nom [0.4, 0.85] not (0.2, 0.85)",
                             "runs_without_prediction": {}, "metrics": None, "adequate": None}
    return out


def _with_runs_at_092(report, n: int):
    """The report with ``n`` runs at E3:0.92 (copies of the fixture's runs under new ids)."""
    out = copy.deepcopy(report)
    runs = sorted(r for r, b in out["per_run"].items() if b["cell"] == "E3:0.92")
    for i in range(n - len(runs)):
        out["per_run"][f"{runs[i % len(runs)]}-copy{i}"] = copy.deepcopy(out["per_run"][runs[i % len(runs)]])
    return out


def _marked_labels() -> dict:
    """Every label value prefixed with its key, so that each drawn label is traceable."""
    return {k: (v if k == "decimal_separator" else f"[{k}] {v}") for k, v in dv.ENGLISH_LABELS.items()}


# --------------------------------------------------------------------------- Table 3


def test_table3_six_loads_by_three_models_with_intervals_verdicts_and_g5(rep):
    rows = dv.table3(rep, labels=dv.ENGLISH_LABELS)
    assert [f"{r['rho_nom']:.2f}" for r in rows] == list(LOADS)
    g5 = rep["g5"]["table3_g5_status"]
    for row in rows:
        cell = rep["rq2_cells"][row["cell"]]
        assert list(row["groups"]) == ["L1-const", "L1", "M3-online"]
        for model, grp in row["groups"].items():
            met = cell[model]["metrics"]
            assert grp["status"] == "SIMULATED"
            assert grp["e_p99"]["point"] == met["p99"]["mean_error"] and grp["e_p99"]["ci95"] == met["p99"]["ci95"]
            assert grp["e_deadline"]["point"] == met["deadline"]["mean_error"]
            assert grp["verdicts"] == {m: met[m]["verdict"] for m in ("mean", "p95", "p99", "deadline")}
            vs = set(grp["verdicts"].values())
            want = "PASS" if vs == {"PASS"} else "FAIL" if "FAIL" in vs else "INCONCLUSIVE"
            assert grp["verdict"] == want  # three-valued AND of the four verdicts (DR-5 §4 adequacy)
            assert ("g5_label" in grp) == (model == "M3-online")
        assert row["groups"]["M3-online"]["g5_label"] == g5
        note = rep["load_notes"][row["cell"]]
        assert row["load_note"]["coincides_with_train_load"] is note["coincides_with_train_load"]
        sens = cell["L1"]["metrics"]["mean"]["sensitivity"]["not_completed_attempts"]["total"]
        assert row["not_completed_attempts"] == sens
    md = dv.table3_markdown(rows, labels=dv.ENGLISH_LABELS)
    assert g5 in md and md.count("\n") >= 8
    assert "clamped" not in md.lower()
    # 7B 0.20 is a TRAIN load (record 1 §5e): the note says so, no "outside the DEV load range"
    assert rows[0]["load_note"]["coincides_with_train_load"] is True


def test_table3_no_eligible_kernel_prints_labels_not_numbers(rep_no_kernel):
    rows = dv.table3(rep_no_kernel, labels=dv.ENGLISH_LABELS)
    label = dv.ENGLISH_LABELS[f"status.{pv4.M3_NO_ELIGIBLE_KERNEL}"]
    for row in rows:
        m3 = row["groups"]["M3-online"]
        assert m3["status"] == pv4.M3_NO_ELIGIBLE_KERNEL and m3["label"] == label
        assert m3["e_p99"] is None and m3["e_deadline"] is None and m3["verdict"] is None
        assert row["groups"]["L1"]["status"] == "SIMULATED"  # a column is never dropped (A-1)
    md = dv.table3_markdown(rows, labels=dv.ENGLISH_LABELS)
    for line in md.splitlines()[4:4 + len(rows)]:  # title, blank line, header, separator
        m3_cols = line.split("|")[8:11]
        assert all(c.strip() == label for c in m3_cols), line


# --------------------------------------------------------------------------- Table 4


def test_table4_two_loads_two_models_two_modes(rep_e5):
    rows = dv.table4(rep_e5, labels=dv.ENGLISH_LABELS)
    assert len(rows) == 8
    assert {(r["rho_nom"], r["model"], r["transfer_mode"]) for r in rows} == {
        (load, m, mode) for load in (0.40, 0.85) for m in ("L1", "M3-online") for mode in ("CALIBRATED", "ZERO_SHOT")}
    for r in rows:
        assert r["primary"] is (r["transfer_mode"] == "CALIBRATED")
        assert ("g5_label" in r) == (r["model"] == "M3-online")
        if r["model"] == "M3-online":
            assert r["g5_label"] == dv.ENGLISH_LABELS["g5_3b"]  # Q31 (c): 3B G5 is NOT_EVALUATED
        cell = rep_e5["transfer_modes"][r["transfer_mode"]]["cells"][f"E5:{r['rho_nom']:.2f}"][r["model"]]
        assert r["e_p99"]["point"] == cell["metrics"]["p99"]["mean_error"]
    md = dv.table4_markdown(rows, labels=dv.ENGLISH_LABELS)
    assert dv.ENGLISH_LABELS["mode.CALIBRATED"] in md and dv.ENGLISH_LABELS["mode.ZERO_SHOT"] in md


def test_table4_3b_rho_range_unsupported_is_a_label_and_not_evaluated_e5(rep_e5):
    rows = dv.table4(_e5_unsupported(rep_e5), labels=dv.ENGLISH_LABELS)
    label = dv.ENGLISH_LABELS[f"status.{pv4.M3_3B_RHO_NOM_RANGE}"]
    cal_m3 = [r for r in rows if r["model"] == "M3-online" and r["transfer_mode"] == "CALIBRATED"]
    assert len(cal_m3) == 2 and all(r["label"] == label and r["e_p99"] is None for r in cal_m3)
    assert all(r["status"] == "SIMULATED" for r in rows if r["model"] == "L1")
    none = dv.table4({"status": "NOT_EVALUATED", "reason": "3B MF not frozen"}, labels=dv.ENGLISH_LABELS)
    assert len(none) == 8 and all(r["status"] == "NOT_EVALUATED" and r["e_p99"] is None for r in none)
    assert all(r["reason"] == "3B MF not frozen" for r in none)


def test_table4_footnotes_gamma_rho_and_lost_runs(rep_e5):
    refit = {"family": "lognormal_rho", "loads": [0.75], "gamma_rho_identified": False, "gamma_rho": 0.31}
    lost = {**rep_e5, "final_run_completeness": {"runs_not_given": {
        "R-E5-085-seed11": {"ledger_status": "FAILED", "loss_reason": "CLIENT_TIMEOUT_CONFIRMED_STOP"}}}}
    notes = dv.table4_footnotes(lost, labels=dv.ENGLISH_LABELS, refit_3b=refit)
    text = "\n".join(notes)
    assert "0.75" in text and "0.31" in text  # A6: loads and the fitted gamma_rho
    assert "R-E5-085-seed11" in text and "CLIENT_TIMEOUT_CONFIRMED_STOP" in text and "FAILED" in text
    ok = dv.table4_footnotes(rep_e5, labels=dv.ENGLISH_LABELS,
                             refit_3b={**refit, "loads": [0.2, 0.85], "gamma_rho_identified": True})
    assert not any("0.31" in n for n in ok)


# --------------------------------------------------------------------------- figures


def _figures(rep, world, e5_world, labels):
    return {
        "fig2": dv.fig2_svg(world["fit"], e5_world["fit3"], labels=labels),
        "fig3": dv.fig3_svg(rep, labels=labels),
        "fig4": dv.fig4_svg(rep, labels=labels),
        "fig5": dv.fig5_svg(rep, labels=labels),
        "fig6": dv.fig6_svg(rep, labels=labels),
    }


def test_every_svg_parses_and_draws_its_labels_and_units(rep, world, e5_world):
    labels = {**_marked_labels(), "data_label": "synthetic rehearsal"}
    figs = _figures(rep, world, e5_world, labels)
    for name, svg in figs.items():
        root = ET.fromstring(svg)
        assert root.tag.endswith("svg"), name
        assert "synthetic rehearsal" in svg, name
        for key in dv.LABEL_KEYS_BY_ITEM[name]:
            assert f"[{key}]" in svg, (name, key)
        assert re.search(r"\(s\)", svg) and "rps" in svg, name


def test_fig6_states_the_number_of_final_runs_pooled_at_092(rep):
    svg = dv.fig6_svg(_with_runs_at_092(rep, 8), labels=dv.ENGLISH_LABELS)
    ET.fromstring(svg)
    assert "8 FINAL runs" in svg
    assert rep["g5"]["caption_g5_status"] in svg  # record 2 §1.4: Fig. 6 caption carries G5
    three = dv.fig6_svg(rep, labels=dv.ENGLISH_LABELS)
    n = sum(1 for b in rep["per_run"].values() if b["cell"] == "E3:0.92")
    assert f"{n} FINAL runs" in three


def test_fig6_draws_a_given_cdf_grid(rep):
    grid = {"L1": [[0.5, 0.2], [1.0, 0.6], [2.0, 0.95]], "measured": [[0.5, 0.25], [1.0, 0.55], [2.0, 0.97]]}
    svg = dv.fig6_svg(rep, labels=dv.ENGLISH_LABELS, cdf_grid=grid)
    ET.fromstring(svg)
    assert svg.count('data-series="cdf-grid"') == 2


def test_fig3_axis_takes_finals_lambda_cap(rep):
    src = rep["stationary_curves"]["lambda_cap_source"]
    svg = dv.fig3_svg(rep, labels=dv.ENGLISH_LABELS)
    assert f'data-lambda-cap-rps="{src["lambda_cap_rps"]!r}"' in svg
    other = copy.deepcopy(rep)
    other["stationary_curves"]["lambda_cap_source"] = {**src, "lambda_cap_rps": 2 * src["lambda_cap_rps"],
                                                       "equal_to_dev": False}
    svg2 = dv.fig3_svg(other, labels=dv.ENGLISH_LABELS)
    assert f'data-lambda-cap-rps="{2 * src["lambda_cap_rps"]!r}"' in svg2
    assert dv.ENGLISH_LABELS["no"] in svg2.split("data-role=\"axis-source\"")[1].split("</text>")[0]


def test_fig5b_not_evaluated_with_the_gate_when_wp5_is_not_frozen(rep_unsupported, rep_no_kernel):
    svg = dv.fig5_svg(rep_unsupported, labels=dv.ENGLISH_LABELS)
    ET.fromstring(svg)
    assert dv.ENGLISH_LABELS["fig5.panel_b_not_evaluated"].split("{")[0] in svg
    assert rep_unsupported["wp5_status"]["status"] in svg
    nk = dv.fig5_svg(rep_no_kernel, labels=dv.ENGLISH_LABELS)
    assert dv.ENGLISH_LABELS[f"status.{pv4.M3_NO_ELIGIBLE_KERNEL}"] in nk  # panel (a) and (b) labels
    assert 'data-series="crps-bar"' not in nk  # no numbers without a kernel


def test_fig5a_pools_e3_only_and_shows_e6_per_cell(rep):
    svg = dv.fig5_svg(rep, labels=dv.ENGLISH_LABELS)
    assert dv.ENGLISH_LABELS["fig5.pooled_e3"] in svg
    assert dv.ENGLISH_LABELS["fig5.e6_descriptive"] in svg
    assert svg.count('data-cell="E6:0.75"') >= 1 and svg.count('data-cell="pooled-E3"') == 3


def test_fig2_mu_hat_lines_and_gain(world, e5_world):
    svg = dv.fig2_svg(world["fit"], e5_world["fit3"], labels=dv.ENGLISH_LABELS,
                      batching_gain={"main7b": 9.88, "external3b": None},
                      mean_s_by_c_adm={"main7b": {1: 0.5, 2: 0.6}})
    ET.fromstring(svg)
    assert svg.count('data-series="mu-hat"') == 2 * 16
    assert "9.88" in svg and dv.ENGLISH_LABELS["fig2.gain_not_given"].split("{")[0] in svg
    none = dv.fig2_svg(world["fit"], None, labels=dv.ENGLISH_LABELS)
    assert dv.ENGLISH_LABELS["fig2.panel_b_not_given"] in none
    assert dv.ENGLISH_LABELS["status.NOT_EVALUATED"] in none


# --------------------------------------------------------------------------- notes


def test_notes_carry_the_report_fields(rep):
    r = copy.deepcopy(rep)
    r["comparisons"]["H4"].update(status="UNDECIDED", loads_a_smaller=2, loads_without_interval=1)
    r["comparisons"]["H2"]["oracle_fallback_note"] = {"runs": {"x": 2}, "text": "M3-oracle drew N as M3-online in 2"}
    r["final_run_completeness"] = {"runs_not_given": {"R-E3-092-seed83": {"ledger_status": "FAILED",
                                                                          "loss_reason": "POD_LOST"}}}
    r["lambda_max"]["L1"]["0.80"] = {"status": "AT_UPPER_END_OF_RANGE", "lambda_max_rps": 3.25, "p_star": 0.8}
    r["lambda_max"]["L1"]["0.90"] = {"status": "INTERIOR", "lambda_max_rps": 2.5, "p_star": 0.9}
    notes = dv.report_notes(r, labels=dv.ENGLISH_LABELS)
    text = "\n".join(notes)
    assert "UNDECIDED" in text and "H4" in text
    assert "M3-oracle drew N as M3-online in 2" in text
    assert pv4.ORACLE_ALIGNMENT_LIMITATION in text
    assert "R-E3-092-seed83" in text and "POD_LOST" in text
    assert "L1: λ_max(0.80) ≥ 3.25" in text and "L1: λ_max(0.80) = " not in text  # Q33: never an equals sign
    assert "L1: λ_max(0.90) = 2.5" in text
    assert dv.ENGLISH_LABELS["note.crps_pooled_e3"] in text
    assert rep["g5"]["table3_g5_status"] in text
    svg = dv.fig3_svg(r, labels=dv.ENGLISH_LABELS)
    assert "L1: λ_max(0.80) ≥ 3.25" in svg and "L1: λ_max(0.80) = " not in svg


# --------------------------------------------------------------------------- forbidden phrasings

FORBIDDEN = (
    re.compile(r"good enough", re.IGNORECASE),
    re.compile(r"\bM3(-online)? (is|are) adequate", re.IGNORECASE),
    re.compile(r"clamped", re.IGNORECASE),
    re.compile(r"outside the DEV load range", re.IGNORECASE),
    re.compile(r"Q1-serial|\bQ0\b"),
)


def test_rendered_outputs_have_no_forbidden_phrasings(rep, rep_unsupported, rep_no_kernel, rep_e5, world, e5_world):
    """Q31 (c): never "M3 is good enough" (3B); record 2 §1.3: no M3 adequacy wording; record 1 §5b: no
    "clamped" note; Q33: lambda_max at the upper end never with an equals sign; no v3 model names."""
    at_upper = copy.deepcopy(rep)
    at_upper["lambda_max"]["L1-const"]["0.90"] = {"status": "AT_UPPER_END_OF_RANGE", "lambda_max_rps": 1.75}
    outs = []
    for r in (rep, rep_unsupported, rep_no_kernel, at_upper):
        outs.append(dv.render_all(r, rep_e5, world["fit"], e5_world["fit3"], labels=dv.ENGLISH_LABELS))
    outs.append(dv.render_all(rep, _e5_unsupported(rep_e5), world["fit"], e5_world["fit3"], labels=dv.ENGLISH_LABELS))
    for out in outs:
        assert set(out) == {"table3.md", "table4.md", "notes.md", "fig2.svg", "fig3.svg", "fig4.svg", "fig5.svg",
                            "fig6.svg"}
        for name, text in out.items():
            for pat in FORBIDDEN:
                assert not pat.search(text), (name, pat.pattern)
            if name.endswith(".svg"):
                ET.fromstring(text)
        # 3B (Table 4): no adequacy word at all, only FINAL figures with the NOT_EVALUATED G5 label
        assert "adequa" not in out["table4.md"].lower()
    for out in outs[:4]:
        for line in (out["notes.md"] + out["fig3.svg"]).splitlines():
            if "1.75" in line and "λ_max" in line:
                assert "≥ 1.75" in line and "= 1.75" not in line
