"""S7 capacity sensitivity (sample-size record §5 S5-S7, 6D.9): the Wald interval of mu_hat(16),
its descriptive batch-means SE, and the mu16 command. Synthetic fixtures only."""

from __future__ import annotations

import json
import math
import random

import pytest

from analysis.main.service_rate import Window, occupancy_counts
from analysis.preregistered import s7_capacity_sensitivity as s7
from tests.v4_pilot_collect_fixtures import PILOT, collect_selected


def test_wald_matches_the_record():
    w = s7.mu16_wald_interval(16000, 1.5)
    assert w["rel_half_width"] == pytest.approx(0.015495, abs=5e-7)          # record §5 S5: ±1.55 %
    assert w["factors"] == {"wald_lower": pytest.approx(1 - 1.96 / math.sqrt(16000)),
                            "wald_upper": pytest.approx(1 + 1.96 / math.sqrt(16000))}
    assert w["lower"] == pytest.approx(1.5 * (1 - 1.96 / math.sqrt(16000)))
    assert w["upper"] == pytest.approx(1.5 * (1 + 1.96 / math.sqrt(16000)))
    assert (w["mu_hat"], w["d16"]) == (1.5, 16000)
    assert w["note"] == "Wald; ignores serial dependence and server noise (sample-size record §5 S7)"


@pytest.mark.parametrize(("d16", "mu16"), [(0, 1.5), (-1, 1.5), (True, 1.5), (100, 0.0), (100, math.nan)])
def test_wald_refuses_bad_input(d16, mu16):
    with pytest.raises(ValueError):
        s7.mu16_wald_interval(d16, mu16)


def _sixteen_run(departures_s, end_s):
    ids = [f"r{i}" for i in range(16)]; running = list(ids); ev = []; nxt = 16
    for t in departures_s:
        out = running.pop(0); new = f"r{nxt}"; nxt += 1; running.append(new)
        ns = int(t * 1e9)
        ev += [{"monotonic_ns": ns, "event_kind": "COMPLETED", "engine_request_id": out,
                "clock_domain_id": "d", "running_ids": list(running[:-1])},
               {"monotonic_ns": ns, "event_kind": "FIRST_SCHEDULED", "engine_request_id": new,
                "clock_domain_id": "d", "running_ids": list(running)}]
    return ev, Window(start_ns=0, end_ns=int(end_s * 1e9)), ids


def test_batch_means_by_hand():
    deps = [b + x for b in range(10) for x in (0.25, 0.75)] + [b + 0.5 for b in range(10, 20)]
    ev, win, init = _sixteen_run(deps, 20.0)
    bm = s7.mu16_batch_means([(ev, win, init)])
    assert (bm["d16"], bm["tau16_s"]) == (30, pytest.approx(20.0))
    assert bm["batch_counts"] == [2] * 10 + [1] * 10
    assert bm["rel_se_batch_means"] == pytest.approx(math.sqrt(5 / 19) / math.sqrt(20) / 1.5, rel=1e-12)
    counts = occupancy_counts(ev, win, 16, initial_running_ids=init)
    assert counts[16] == (30, pytest.approx(20.0))
    assert bm["mu_hat_raw"] == pytest.approx(1.5) and bm["role"] == "DESCRIPTIVE"


def test_equal_spacing_gives_zero_batch_se():
    ev, win, init = _sixteen_run([b * 0.5 + 0.25 for b in range(40)], 20.0)
    bm = s7.mu16_batch_means([(ev, win, init)])
    assert bm["batch_counts"] == [2] * 20
    assert bm["rel_se_batch_means"] == 0.0


def test_batch_means_concatenates_runs_in_the_given_order():
    # run A: 10 s at c = 16 with 20 departures; run B: 10 s with 10 departures
    a = _sixteen_run([b * 0.5 + 0.25 for b in range(20)], 10.0)
    b = _sixteen_run([b + 0.5 for b in range(10)], 10.0)
    ab = s7.mu16_batch_means([a, b])
    assert (ab["d16"], ab["tau16_s"]) == (30, pytest.approx(20.0))
    assert ab["batch_counts"] == [2] * 10 + [1] * 10
    assert s7.mu16_batch_means([b, a])["batch_counts"] == [1] * 10 + [2] * 10


def test_batch_means_without_time_at_sixteen_is_not_computed():
    ev, win, _init = _sixteen_run([], 5.0)
    bm = s7.mu16_batch_means([(ev, win, ())])
    assert bm["d16"] == 0 and bm["rel_se_batch_means"] is None and bm["role"] == "DESCRIPTIVE"


def test_mu16_from_traces_uses_the_qualified_estimate():
    deps = [i * 0.01 + 0.005 for i in range(1600)]
    ev, win, init = _sixteen_run(deps, 16.0)
    out = s7.mu16_from_traces([("run-a", ev, win, init)])
    assert out["status"] == "COMPUTED" and out["runs"] == ["run-a"]
    assert out["wald"]["d16"] == 1600 and out["wald"]["mu_hat"] == pytest.approx(100.0)
    assert out["wald"]["rel_half_width"] == pytest.approx(1.96 / 40.0)
    assert out["batch_means"]["d16"] == 1600 and out["batch_means"]["rel_se_batch_means"] == 0.0


def test_mu16_from_traces_below_the_gate_has_no_wald_interval():
    ev, win, init = _sixteen_run([i + 0.5 for i in range(30)], 30.0)
    out = s7.mu16_from_traces([("run-a", ev, win, init)])
    assert out["wald"]["status"] == "NOT_COMPUTED" and "not qualified" in out["wald"]["reason"]
    assert out["batch_means"]["d16"] == 30


def test_mu16_from_traces_lists_a_run_that_fails_the_reconstruction_gate():
    ev, win, init = _sixteen_run([0.5, 1.5], 3.0)
    ev[1]["running_ids"] = []
    out = s7.mu16_from_traces([("bad", ev, win, init)])
    assert out["status"] == "NOT_COMPUTED" and out["rejected_runs"][0]["run_id"] == "bad"


# --- the command, on a rehearsal tree of the fake engine (one request at a time: D16 = 0) ---

P = f"{PILOT}-main7b-"
CL1 = f"{P}CL-MIX1-K01-NATURAL_EOS-seed11"
RHO040 = f"{P}OPEN-DEV-RHO040-NATURAL_EOS-seed11"
CL1_SELECTION = f"{P}CL-MIX1-K01-NATURAL_EOS-seed47"


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    chosen = (CL1, RHO040, CL1_SELECTION)
    rehearsal = collect_selected(tmp_path_factory.mktemp("s7-mu16"), lambda r: r.run_id in chosen, attempts=40)
    assert rehearsal.collect_rc == 0
    return rehearsal


def test_mu16_section_reads_train_runs_of_the_mu_stages_only(tree):
    section = s7.mu16_section(tree.campaign_dir, tree.asset_root)
    assert section["model_id"] == "main7b" and section["runs"] == [CL1, RHO040]
    assert section["batch_means"]["d16"] == 0 and section["wald"]["status"] == "NOT_COMPUTED"


def test_mu16_command_writes_once(tree, tmp_path, capsys):
    out = tmp_path / "mu16.json"
    argv = ["mu16", "--campaign-dir", str(tree.campaign_dir), "--asset-root", str(tree.asset_root), "--out", str(out)]
    assert s7.main(argv) == 0
    body = json.loads(out.read_text("utf-8"))
    assert body["runs"] == [CL1, RHO040]
    capsys.readouterr()
    assert s7.main(argv) == 2 and "refusing to overwrite" in capsys.readouterr().err


# --- Task 13: perturbation, verdict recomputation, labels, host-change marks (§5 S7, 6D.9) ---

OFFSETS = (0.002, -0.002, 0.001, -0.001, 0.002, -0.002, 0.0015, -0.0015)


def _m(mean: float, p95: float, p99: float, prob: float, *, n: int = 10000, unresolved: float = 0.0) -> dict:
    # the shape of tests/analysis/test_v4_evaluation.py::_m
    return {"mean_total_s": mean, "p95_total_s": p95, "p99_total_s": p99, "deadline_prob": prob,
            "n_completed": n, "unresolved_share": unresolved}


def _runs(cell):
    return [f"{cell}-seed{101 + i}" for i in range(8)]


MEAS = {cell: {r: _m(1.0 + o, 2.0 + o, 3.0 + o, 0.9 + o) for r, o in zip(_runs(cell), OFFSETS, strict=True)}
        for cell in s7.S7_CELLS}


def _pred(mean):
    return {"mean_total_s": mean, "p95_total_s": 2.0, "p99_total_s": 3.0, "deadline_prob": 0.9,
            "mc_se": dict.fromkeys(("mean", "p95", "p99", "deadline"), 0.0)}


def _fake_predictions(f):
    return {cell: {"L1": {r: _pred(1.095 / f) for r in _runs(cell)},
                   "M3-online": {r: _pred(1.0 / f ** 0.01) for r in _runs(cell)}}
            for cell in s7.S7_CELLS}


def _primary():
    return {cell: {model: dict.fromkeys(("mean", "p95", "p99", "deadline"), "PASS") for model in ("L1", "M3-online")}
            for cell in s7.S7_CELLS}


def test_labels_and_factors():
    calls = []
    def predict(f): calls.append(f); return _fake_predictions(f)  # noqa: E704
    rep = s7.s7_report(measured=MEAS, predict=predict, primary_verdicts=_primary(),
                       wald=s7.mu16_wald_interval(16000, 1.5), s6_ratio=0.97)
    assert calls == [1.0, pytest.approx(1 - 1.96 / math.sqrt(16000)), pytest.approx(1 + 1.96 / math.sqrt(16000)), 0.97]
    assert rep["labels"]["E3:0.92"]["L1"]["mean"] == "CAPACITY_SENSITIVE"
    assert rep["labels"]["E3:0.92"]["M3-online"]["mean"] == "ROBUST"
    assert rep["primary_verdicts_changed"] is False and rep["a1_unchanged"] is True
    # extra checks of the fixture design
    assert rep["factors"] == {"wald_lower": pytest.approx(1 - 1.96 / math.sqrt(16000)),
                              "wald_upper": pytest.approx(1 + 1.96 / math.sqrt(16000)), "s6_ratio": 0.97}
    assert "s6_ratio_status" not in rep
    assert rep["verdicts_by_factor"]["wald_lower"]["E3:0.92"]["L1"]["mean"] in ("FAIL", "INCONCLUSIVE")
    assert rep["verdicts_by_factor"]["wald_upper"]["E3:0.92"]["L1"]["mean"] == "PASS"
    assert all(rep["labels"][c]["L1"][m] == "ROBUST" for c in s7.S7_CELLS for m in ("p95", "p99", "deadline"))
    assert rep["primary_verdicts"] == _primary()
    assert rep["stationary_lambda_max_recomputed"] is False and rep["batch_means"] is None
    assert rep["wald"]["d16"] == 16000


def test_s7_refuses_when_f1_does_not_reproduce_the_primary_verdicts():
    bad = _primary(); bad["E3:0.92"]["L1"]["mean"] = "FAIL"
    with pytest.raises(ValueError, match="f = 1"):
        s7.s7_report(measured=MEAS, predict=_fake_predictions, primary_verdicts=bad,
                     wald=s7.mu16_wald_interval(16000, 1.5), s6_ratio=None)


def test_no_s6_ratio_and_host_change_marking():
    rep = s7.s7_report(measured=MEAS, predict=_fake_predictions, primary_verdicts=_primary(),
                       wald=s7.mu16_wald_interval(16000, 1.5), s6_ratio=None,
                       host_changed_run_ids={"E3:0.92-seed103"})
    assert rep["s6_ratio_status"] == "S6_RATIO_NOT_AVAILABLE" and "s6_ratio" not in rep["factors"]
    assert rep["host_change"]["E3:0.92"] == {"marked": True, "runs": ["E3:0.92-seed103"]}
    assert rep["host_change"]["E3:0.85"]["marked"] is False


def test_perturbation_helpers():
    assert s7.perturbed_rates((1.0, 2.0), 1.01) == (1.01, 2.02)
    assert s7.perturbed_kernel(lambda *a: 2.0, 1.25)(None, 1, 0, random.Random(0)) == 1.6
    assert s7.s6_capacity_ratio(10.0, 9.7) == pytest.approx(0.97)


def test_perturbed_kernel_keeps_the_rng_stream():
    base = lambda _i, _c, _q, rng: rng.expovariate(1.0)
    a, b = random.Random(7), random.Random(7)
    scaled = s7.perturbed_kernel(base, 2.0)
    assert [scaled(0, 1, 0, a) for _ in range(5)] == pytest.approx([base(0, 1, 0, b) / 2.0 for _ in range(5)])


def test_perturbed_l1_const_rates_scale_mu_k():
    from analysis.main.queue_models import l1_const_rates
    rates = (1.0, 1.8, 2.4, 3.0)
    assert l1_const_rates(s7.perturbed_rates(rates, 0.9)[-1], 4) == pytest.approx(
        s7.perturbed_rates(l1_const_rates(rates[-1], 4), 0.9))


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf, True])
def test_perturbation_refuses_bad_factors(bad):
    with pytest.raises(ValueError):
        s7.perturbed_rates((1.0,), bad)
    with pytest.raises(ValueError):
        s7.perturbed_kernel(lambda *a: 1.0, bad)


# --- fix round 1 (review batch-x2-review.md: I1, M1-M5) ---

WALD = s7.mu16_wald_interval(16000, 1.5)


def test_s7_report_is_not_computed_when_mu16_is_not_qualified():
    calls = []
    not_qualified = {"status": "NOT_COMPUTED", "d16": 30, "reason": "mu_hat(16) not qualified: level c=K=16 fails"}
    rep = s7.s7_report(measured=MEAS, predict=lambda f: calls.append(f), primary_verdicts=_primary(),
                       wald=not_qualified, s6_ratio=0.97)
    assert rep["status"] == "NOT_COMPUTED" and "not qualified" in rep["reason"]
    assert rep["labels"] is None and calls == []
    assert rep["primary_verdicts_changed"] is False and rep["a1_unchanged"] is True
    assert s7.s7_report(measured=MEAS, predict=_fake_predictions, primary_verdicts=_primary(),
                        wald=WALD, s6_ratio=None)["status"] == "COMPUTED"


def test_host_change_ids_without_an_s7_run_are_listed_not_marked():
    rep = s7.s7_report(measured=MEAS, predict=_fake_predictions, primary_verdicts=_primary(), wald=WALD,
                       s6_ratio=None, host_changed_run_ids={"E3:0.85-seed101", "E5:0.92-seed101", "seed103"})
    assert rep["host_change"]["E3:0.85"] == {"marked": True, "runs": ["E3:0.85-seed101"]}
    assert rep["host_change"]["E3:0.92"]["marked"] is False
    assert rep["unmatched_host_changed_run_ids"] == ["E5:0.92-seed101", "seed103"]


def test_a_verdict_blocked_by_a_data_flag_is_qualified_not_assessed():
    # p99 at E3:0.92 below the 10 000 floor: INCONCLUSIVE (INSUFFICIENT_COMPLETIONS) at every f
    meas = {**MEAS, "E3:0.92": {r: {**m, "n_completed": 5000} for r, m in MEAS["E3:0.92"].items()}}
    primary = _primary()
    for model in ("L1", "M3-online"):
        primary["E3:0.92"][model]["p99"] = "INCONCLUSIVE"
    rep = s7.s7_report(measured=meas, predict=_fake_predictions, primary_verdicts=primary, wald=WALD, s6_ratio=0.97)
    assert rep["labels"]["E3:0.92"]["L1"]["p99"] == "ROBUST"  # record §5 S7: same verdict at every perturbation
    assert rep["label_qualifiers"]["E3:0.92"]["L1"]["p99"] == {
        "qualifier": "NOT_ASSESSED", "f_independent_flags": ["INSUFFICIENT_COMPLETIONS"]}
    assert rep["label_qualifiers"]["E3:0.92"]["L1"]["mean"] is None
    assert rep["label_qualifiers"]["E3:0.85"]["L1"]["p99"] is None


@pytest.mark.parametrize("factors", [{"wald_lower": 1.01, "wald_upper": 1.02},
                                     {"wald_lower": 0.98, "wald_upper": 0.99},
                                     {"wald_lower": 1.0, "wald_upper": 1.02}])
def test_s7_refuses_wald_factors_that_do_not_bracket_one(factors):
    with pytest.raises(ValueError, match="wald_lower < 1 < wald_upper"):
        s7.s7_report(measured=MEAS, predict=_fake_predictions, primary_verdicts=_primary(),
                     wald={**WALD, "factors": factors}, s6_ratio=None)


def test_mu16_section_refuses_a_run_without_raw_fields(tree, monkeypatch):
    from analysis.preregistered import raw_bundle_fields_v4

    real = raw_bundle_fields_v4.read_raw_fields
    monkeypatch.setattr(raw_bundle_fields_v4, "read_raw_fields",
                        lambda cd, loaded: {k: v for k, v in real(cd, loaded).items() if k != RHO040})
    section = s7.mu16_section(tree.campaign_dir, tree.asset_root)
    assert section["runs"] == [CL1]
    assert {"run_id": RHO040, "reason": "no raw fields for this run"} in section["rejected_runs"]


def _run_of(steps, end_s):
    """16 running at t = 0; each step is (t_s, "swap") (completion plus admission) or (t_s, "drop")."""
    running = [f"r{i}" for i in range(16)]; init = list(running); ev = []; nxt = 16
    for t, kind in steps:
        ns = round(t * 1e9)
        out = running.pop(0)
        ev.append({"monotonic_ns": ns, "event_kind": "COMPLETED", "engine_request_id": out,
                   "clock_domain_id": "d", "running_ids": list(running)})
        if kind == "swap":
            new = f"r{nxt}"; nxt += 1; running.append(new)
            ev.append({"monotonic_ns": ns, "event_kind": "FIRST_SCHEDULED", "engine_request_id": new,
                       "clock_domain_id": "d", "running_ids": list(running)})
    return ev, Window(start_ns=0, end_ns=round(end_s * 1e9)), init


def test_wald_centre_is_the_pava_value_and_the_half_width_uses_raw_d16():
    # c = 16 at 100 rps for 1 600 swaps, one drop, then c = 15 at 200 rps: PAVA pools 15 and 16
    steps = [(0.005 + 0.01 * i, "swap") for i in range(1600)] + [(16.005, "drop")]
    steps += [(16.005 + 0.005 * (j + 1), "swap") for j in range(300)]
    ev, win, init = _run_of(steps, 17.505)
    out = s7.mu16_from_traces([("run-a", ev, win, init)])
    wald = out["wald"]
    assert wald["status"] == "COMPUTED" and wald["isotonic_changed"] is True
    assert wald["d16"] == 1601
    assert wald["mu_hat_raw"] == pytest.approx(1601 / 16.005)
    assert wald["mu_hat"] == pytest.approx(1901 / 17.505)  # isotonic (used) value, the record's mu_hat(16)
    assert wald["rel_half_width"] == pytest.approx(1.96 / math.sqrt(1601))  # raw D16 (record §5 S7)
    assert wald["half_width_basis"] == "D16 at c = 16 (sample-size record §5 S7)"
    assert out["batch_means"]["d16"] == wald["d16"]
