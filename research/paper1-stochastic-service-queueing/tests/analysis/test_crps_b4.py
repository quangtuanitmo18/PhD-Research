"""b4 online CRPS routine (signed record docs/decisions/2026-12-04-paper1-crps-b4-record.md, §2).

The production port in analysis.main.probability_scores must be bit-identical to the signed
prototype of record (docs/evidence/sample-size-planning-2026-12-04/crps-b4/crps_b4_r5.py), which is
loaded by path and pinned by its SHA-256 (VALIDATION-R5.md:314). Synthetic mixtures only.
"""
from __future__ import annotations

import dataclasses
import functools
import hashlib
import importlib.util
import math
import re
import sys
from pathlib import Path

import pytest

import analysis.main.probability_scores as ps
from analysis.main.probability_scores import DistributionSpec

PAPER1 = Path(__file__).resolve().parents[2]
PROTO = PAPER1 / "docs/evidence/sample-size-planning-2026-12-04/crps-b4/crps_b4_r5.py"
PROTO_SHA = "cde8c66c4a5b46da2e4b12de19fb0ff2227f1bbec399970e51c5b791bc4b8274"  # VALIDATION-R5.md:314


@functools.cache
def _load_proto():
    spec = importlib.util.spec_from_file_location("crps_b4_r5_proto", PROTO)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    # dataclasses resolves string annotations through sys.modules[cls.__module__]
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _scale_mix(kind, shape, n=16, centre=0.0, spread=1.2, seed=7):
    """n components, common shape, log-locations centre + spread*(j/(n-1) - 0.5),
    weights proportional to exp(-0.15 j). lognormal: (mu_j, shape); gamma/weibull: (shape, exp(mu_j)).
    `seed` is kept for the call shape of the plan; the mixture is deterministic."""
    del seed
    mus = [centre + spread * (j / (n - 1) - 0.5) for j in range(n)]
    raw = [math.exp(-0.15 * j) for j in range(n)]
    tot = math.fsum(raw)
    probs = [w / tot for w in raw]
    if kind == "lognormal":
        comps = [DistributionSpec("lognormal", (mu, shape)) for mu in mus]
    else:
        comps = [DistributionSpec(kind, (shape, math.exp(mu))) for mu in mus]
    return comps, probs


SHAPES = [("lognormal", s) for s in (0.05, 0.15, 0.5, 2.0)] + \
         [("gamma", k) for k in (0.25, 1.0, 72.2, 400.0)] + \
         [("weibull", k) for k in (0.6413, 1.2, 8.3, 25.65)]
YS = (0.0, 1e-3, 0.7, 30.0, 1e6)


def test_prototype_file_is_the_signed_one():
    assert hashlib.sha256(PROTO.read_bytes()).hexdigest() == PROTO_SHA


# b4 record amendment A1.2 (signed 2026-12-05): the round-off term is 256 * ulp(max(|value|, y, 1)),
# replacing the prototype's 16 * ulp. Every other field stays bit-identical to the prototype; the
# round-off term is exactly 16 times the prototype's (a power-of-two scaling), the error estimate is
# the prototype's budget sum with that term, and from y = 2^18 s the port raises (fallback point).
A1_ROUNDOFF_MULT = 256.0
A1_FALLBACK_Y = 2.0 ** 18


def _a1_expected_estimate(p) -> float:
    """The prototype's error budget, re-summed in production order with the A1.2 round-off term."""
    fixed = p.tail_bound_s + p.trunc_bound_s + p.table_bound_s + 16.0 * p.roundoff_s
    return p.quad_err_s + fixed


def _assert_a1_parity(r, p, ctx) -> None:
    for f in ("value_s", "quad_err_s", "tail_bound_s", "trunc_bound_s", "table_bound_s", "h"):
        assert getattr(r, f).hex() == getattr(p, f).hex(), (*ctx, f)
    assert r.roundoff_s.hex() == (16.0 * p.roundoff_s).hex(), ctx  # 256 / 16, amendment A1.2
    assert r.error_estimate_s.hex() == _a1_expected_estimate(p).hex(), ctx  # amendment A1.2
    assert r.error_estimate_s > p.error_estimate_s, ctx
    assert (r.panels, r.component_evals, r.refinements) == (p.panels, p.component_evals, p.refinements)
    assert r.nodes == p.nodes


@pytest.mark.parametrize("kind,shape", SHAPES)
def test_port_is_bit_identical_to_prototype(kind, shape):
    proto = _load_proto()
    comps, probs = _scale_mix(kind, shape)
    for y in YS:
        if y >= A1_FALLBACK_Y:  # b4 record amendment A1.2 (signed 2026-12-05): fallback point 2^18 s
            with pytest.raises(ps.B4BudgetExceeded):
                ps.crps_b4(comps, probs, y)
            continue
        try:
            p = proto.crps_b4(comps, probs, y)
        except RuntimeError:
            with pytest.raises(ps.B4BudgetExceeded):
                ps.crps_b4(comps, probs, y)
            continue
        _assert_a1_parity(ps.crps_b4(comps, probs, y), p, (kind, shape, y))


@pytest.mark.parametrize("kind,shape", SHAPES)
def test_port_parity_on_refinement_and_raise_paths(kind, shape):
    """The default grid never refines on SHAPES x YS; wide panels force the halving loop, and a
    1e-11 target forces the non-quadrature raise on some shapes. Both must match the prototype."""
    proto = _load_proto()
    comps, probs = _scale_mix(kind, shape)
    for kw in ({"panel_c": 8.0}, {"target_abs_s": 1e-11}):
        try:
            p = proto.crps_b4(comps, probs, 0.7, **kw)
        except RuntimeError as exc:
            # b4 record amendment A1.2 (signed 2026-12-05): the message prints the budget, which now
            # carries the 256-ulp round-off term, so only the raise and its kind of budget are compared.
            with pytest.raises(ps.B4BudgetExceeded) as got:
                ps.crps_b4(comps, probs, 0.7, **kw)
            assert str(got.value).split(" budget ")[0] == str(exc).split(" budget ")[0]
            continue
        r = ps.crps_b4(comps, probs, 0.7, **kw)
        _assert_a1_parity(r, p, (kind, shape, kw))
        if "panel_c" in kw:
            assert r.refinements >= 1


def test_gk15_selfcheck():
    assert ps.b4_gk15_selfcheck() <= 1e-15


def test_budget_terms_follow_record_section_2():
    comps, probs = _scale_mix("gamma", 2.0)
    r_in = ps.crps_b4(comps, probs, 0.7)
    e_b = r_in.upper_s
    assert r_in.trunc_bound_s == 4.0 * 1e-17 * e_b
    assert r_in.table_bound_s > 0.0 and r_in.table_bound_s <= 2.0 * 4.0 * 1e-13 * e_b
    # b4 record amendment A1.2 (signed 2026-12-05): 256 * ulp, replacing 16 * ulp
    assert r_in.roundoff_s == 256.0 * math.ulp(max(abs(r_in.value_s), 0.7, 1.0))
    r_big = ps.crps_b4(comps, probs, 2.0 * e_b)  # y >= e^B: tail term doubled
    assert r_big.tail_bound_s == 2.0 * r_in.tail_bound_s
    ln_c, ln_p = _scale_mix("lognormal", 0.5)
    assert ps.crps_b4(ln_c, ln_p, 0.7).table_bound_s == 0.0


def test_unreachable_target_raises_budget_exceeded():
    comps, probs = _scale_mix("weibull", 2.0)
    with pytest.raises(ps.B4BudgetExceeded):
        ps.crps_b4(comps, probs, 0.7, target_abs_s=1e-20)


def test_budget_exceeded_is_a_crps_numerical_error():
    assert issubclass(ps.B4BudgetExceeded, ps.CrpsNumericalError)


def _ln(mu, sigma):
    return DistributionSpec("lognormal", (mu, sigma))


def _g(k, theta):
    return DistributionSpec("gamma", (k, theta))


def _w(k, lam):
    return DistributionSpec("weibull", (k, lam))


_COVERS_CASES = [
    pytest.param(([_ln(0.0, 0.5), _ln(1.0, 0.5)], [0.4, 0.6]), True, id="lognormal-two"),
    pytest.param(([_g(2.0, 1.0), _g(2.0, 3.0)], [0.5, 0.5]), True, id="gamma-two"),
    pytest.param(([_w(1.2, 1.0), _w(1.2, 2.0), _w(1.2, 4.0)], [0.2, 0.3, 0.5]), True,
                 id="weibull-three"),
    pytest.param(([_g(2.0, 1.0), _g(2.0, 3.0), _w(1.2, 1.0)], [0.5, 0.5, 0.0]), True,
                 id="zero-weight-other-kind-ignored"),
    pytest.param(([_g(2.0, 1.0), _g(2.0, 3.0)], [1.0, 0.0]), False, id="single-positive"),
    pytest.param(([_g(2.0, 1.0)], [1.0]), False, id="single-component"),
    pytest.param(([_g(2.0, 1.0), _w(2.0, 3.0)], [0.5, 0.5]), False, id="mixed-kind"),
    pytest.param(([_g(2.0, 1.0), _g(2.5, 3.0)], [0.5, 0.5]), False, id="mixed-shape"),
    pytest.param(([_ln(0.0, 0.0), _ln(1.0, 0.0)], [0.5, 0.5]), False, id="lognormal-sigma-0"),
    pytest.param(([DistributionSpec("point", (1.0,)), DistributionSpec("point", (2.0,))],
                  [0.5, 0.5]), False, id="point"),
    pytest.param(([DistributionSpec("empirical", (), (1.0, 2.0), (0.5, 0.5)),
                   DistributionSpec("empirical", (), (3.0,), (1.0,))], [0.5, 0.5]), False,
                 id="empirical"),
]


@pytest.mark.parametrize("comps_probs,expected", _COVERS_CASES)
def test_b4_covers(comps_probs, expected):
    comps, probs = comps_probs
    assert ps.b4_covers(comps, probs) is expected


def test_b4_covers_agrees_with_crps_b4_on_covered_cases():
    comps, probs = _scale_mix("weibull", 1.2)
    assert ps.b4_covers(comps, probs) is True
    assert math.isfinite(ps.crps_b4(comps, probs, 0.7).value_s)


# --- accuracy against an independent brute force and the exact closed form (record sections 7, 8.3) ---
from tests.analysis.crps_b4_reference import brute2

ALL_SHAPES = [("lognormal", s) for s in (0.05, 0.15, 0.5, 2.0)] + \
    [("gamma", k) for k in (0.25, 0.4, 0.6, 0.8, 1.0, 1.2, 2.0, 4.0, 72.2, 400.0)] + \
    [("weibull", k) for k in (0.6413, 0.8, 1.0, 1.2, 2.0, 4.0, 8.3, 25.65)]
EDGE_YS = (0.0, 1e-9, 1e-3, 2.0, 30.0, 1000.0, 1e4, 3.6e4, 1e5, 1e6)


def _scale(comp):
    if comp.kind == "gamma":
        return comp.parameters[0] * comp.parameters[1]
    if comp.kind == "weibull":
        return comp.parameters[1]
    return math.exp(comp.parameters[0])


@pytest.mark.parametrize("kind,shape", ALL_SHAPES)
def test_b4_matches_brute_force(kind, shape):
    comps, probs = _scale_mix(kind, shape)
    for y in (0.3, 0.7, 2.5):
        ref = brute2(comps, probs, y)
        assert ref["res_diff"] <= 1e-12  # reference converged
        r = ps.crps_b4(comps, probs, y)
        assert abs(r.value_s - ref["value"]) <= 1e-8  # record section 7 tolerance
        assert abs(r.value_s - ref["value"]) <= r.error_estimate_s + ref["res_diff"] + ref["outer_bound"]


@pytest.mark.parametrize("kind,shape", ALL_SHAPES)
def test_b4_matches_exact_closed_form(kind, shape):
    comp = _scale_mix(kind, shape, n=2)[0][0]
    for y in (0.5 * _scale(comp), _scale(comp), 2.0 * _scale(comp)):
        exact = ps.crps_distribution(comp, y).value_s  # closed form, no quadrature
        r = ps.crps_b4((comp, comp), (0.5, 0.5), y)
        assert abs(r.value_s - exact) <= 1e-8
        assert r.error_estimate_s <= 1e-8


# b4 record amendment A1.2 (signed 2026-12-05): the two former strict expected-failure combinations
# (lognormal 0.5 at y = 30, weibull 0.6413 at y = 1000) are ordinary cases; y = 1e6 lies above the
# fallback point 2^18 s, where crps_b4 raises and the dispatch falls back to the current routine.
_EDGE_CASES = [
    (kind, shape, y)
    for kind, shape in [("lognormal", 0.15), ("lognormal", 0.5), ("gamma", 72.2),
                        ("gamma", 0.25), ("weibull", 8.3), ("weibull", 0.6413)]
    for y in EDGE_YS
]
_EDGE_IDS = [f"{y}-{kind}-{shape}" for kind, shape, y in _EDGE_CASES]


@pytest.mark.parametrize("kind,shape,y", _EDGE_CASES, ids=_EDGE_IDS)
def test_estimate_within_selection_cap_on_edge_cases(kind, shape, y):
    """The estimate stays within the 1e-8 selection cap on every edge combination below 2^18 s."""
    comps, probs = _scale_mix(kind, shape)
    if y >= A1_FALLBACK_Y:  # b4 record amendment A1.2 (signed 2026-12-05)
        with pytest.raises(ps.B4BudgetExceeded):
            ps.crps_b4(comps, probs, y)
        return
    r = ps.crps_b4(comps, probs, y)
    assert r.error_estimate_s <= 1e-8


@pytest.mark.parametrize("kind,shape,y", _EDGE_CASES, ids=_EDGE_IDS)
def test_estimate_bounds_actual_error_on_edge_cases(kind, shape, y):
    comps, probs = _scale_mix(kind, shape)
    if y >= A1_FALLBACK_Y:  # b4 record amendment A1.2 (signed 2026-12-05)
        with pytest.raises(ps.B4BudgetExceeded):
            ps.crps_b4(comps, probs, y)
        return
    ref = brute2(comps, probs, y)
    r = ps.crps_b4(comps, probs, y)
    assert abs(r.value_s - ref["value"]) <= r.error_estimate_s + ref["res_diff"]


# --- amendment A1 (signed 2026-12-05): values unchanged, estimate grows, fallback at 2^18 s ---
_A1_YS = tuple(sorted({*YS, *EDGE_YS, 0.3, 2.5, 1e-6, 0.1, 10.0, 100.0, 300.0, 3000.0}))


@pytest.mark.parametrize("kind,shape", ALL_SHAPES)
def test_a1_values_bitwise_unchanged_only_estimate_grows(kind, shape):
    """Against the signed prototype (the pre-A1 production, bit-identical to it before A1): on the
    existing grids every value_s, every other budget term, the grid and the refinement count are
    bitwise unchanged; only roundoff_s (x16) and error_estimate_s grow. y >= 2^18 s raises."""
    proto = _load_proto()
    comps, probs = _scale_mix(kind, shape)
    checked = 0
    for y in _A1_YS:
        if y >= A1_FALLBACK_Y:
            with pytest.raises(ps.B4BudgetExceeded):
                ps.crps_b4(comps, probs, y)
            continue
        try:
            p = proto.crps_b4(comps, probs, y)
        except RuntimeError:
            with pytest.raises(ps.B4BudgetExceeded):
                ps.crps_b4(comps, probs, y)
            continue
        _assert_a1_parity(ps.crps_b4(comps, probs, y), p, (kind, shape, y))
        checked += 1
    assert checked >= len([y for y in _A1_YS if y < A1_FALLBACK_Y]) - 1


@pytest.mark.parametrize("kind,shape", SHAPES)
def test_a1_fallback_point_is_2_pow_18(kind, shape):
    """Amendment A1.2: from y = 2^18 s the non-quadrature part alone exceeds 1e-8 s, crps_b4 raises."""
    comps, probs = _scale_mix(kind, shape)
    for y in (A1_FALLBACK_Y, 1e6):
        with pytest.raises(ps.B4BudgetExceeded, match="non-quadrature budget"):
            ps.crps_b4(comps, probs, y)
    assert ps.crps_b4(comps, probs, 1e5).error_estimate_s <= 1e-8  # study grid point below 2^18


def test_a1_fallback_dispatches_to_current_at_2_pow_18():
    c, p = _scale_mix("gamma", 2.0)
    res = ps.crps_mixture_dispatch(c, p, A1_FALLBACK_Y, for_selection=True,
                                   implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    assert res.routine_id == "current_after_b4_fallback"
    cur = ps.crps_mixture(c, p, A1_FALLBACK_Y, for_selection=True)
    assert dataclasses.replace(res, routine_id="current") == cur


def test_a1_old_scorer_id_is_refused():
    old = "paper1-crps-scorer-v3-b4"
    assert old not in ps.CRPS_IMPLEMENTATIONS
    for call in (
        lambda: ps.crps_mixture_dispatch(*_scale_mix("gamma", 2.0), 0.7, implementation=old),
        lambda: ps.crps_mixture_many(_b4_tasks()[:1], implementation=old),
        lambda: ps._crps_task_key(*_V2_KEY_TASK, ps.CrpsPolicy(), False, old),
    ):
        with pytest.raises(ValueError, match="unknown CRPS implementation.*amendment A1"):
            call()


# --- routine id and the dispatch rule (record sections 2 "Dispatch rule", 3) ---
# captured at 63302b6 before the b4 dispatch refactor
# (value_s.hex(), error_estimate_s.hex()) of crps_mixture(_scale_mix(kind, shape), y=0.7, for_selection)
CURRENT_PIN_63302B6 = {
    ("lognormal", 0.15, True): ("0x1.245231144c11bp-4", "0x1.00446fdc81b4ep-32"),
    ("lognormal", 0.15, False): ("0x1.245231144c11bp-4", "0x1.00446fdc81b4ep-32"),
    ("lognormal", 0.5, True): ("0x1.f033d9647e8a2p-4", "0x1.7829b0c37344bp-33"),
    ("lognormal", 0.5, False): ("0x1.f033d9647e8a2p-4", "0x1.7829b0c37344bp-33"),
    ("gamma", 2.0, True): ("0x1.a4d540d9dc787p-2", "0x1.a94bed5af197cp-32"),
    ("gamma", 2.0, False): ("0x1.a4d540d9dc787p-2", "0x1.a94bed5af197cp-32"),
    ("gamma", 72.2, True): ("0x1.7c453af732288p+5", "0x1.686231e8819eap-30"),
    ("gamma", 72.2, False): ("0x1.7c453af732288p+5", "0x1.686231e8819eap-30"),
    ("weibull", 1.2, True): ("0x1.34871a9166ffep-3", "0x1.a614be69aab54p-32"),
    ("weibull", 1.2, False): ("0x1.34871a9166ffep-3", "0x1.a614be69aab54p-32"),
    ("weibull", 8.3, True): ("0x1.01af435ffba28p-4", "0x1.6a4a23b85d62dp-32"),
    ("weibull", 8.3, False): ("0x1.01af435ffba28p-4", "0x1.6a4a23b85d62dp-32"),
}


@pytest.mark.parametrize("kind,shape,for_selection", sorted(CURRENT_PIN_63302B6))
def test_current_routine_unchanged_by_refactor(kind, shape, for_selection):
    c, p = _scale_mix(kind, shape)
    r = ps.crps_mixture(c, p, 0.7, for_selection=for_selection)
    assert (r.value_s.hex(), r.error_estimate_s.hex()) == CURRENT_PIN_63302B6[(kind, shape, for_selection)]


def test_v2_implementation_is_exactly_crps_mixture():
    for kind, shape in SHAPES[:6]:
        c, p = _scale_mix(kind, shape)
        assert ps.crps_mixture_dispatch(c, p, 0.7) == ps.crps_mixture(c, p, 0.7)


def test_implementation_and_routine_constants():
    assert ps.CRPS_IMPLEMENTATION_VERSION == "paper1-crps-scorer-v2"
    # b4 record amendment A1.2 (signed 2026-12-05): scorer id -r1, oracle rows get their own label
    assert ps.CRPS_IMPLEMENTATION_VERSION_B4 == "paper1-crps-scorer-v3-b4-r1"
    assert ps.CRPS_IMPLEMENTATIONS == ("paper1-crps-scorer-v2", "paper1-crps-scorer-v3-b4-r1")
    assert (ps.CRPS_ROUTINE_CURRENT, ps.CRPS_ROUTINE_B4, ps.CRPS_ROUTINE_FALLBACK) == (
        "current", "b4", "current_after_b4_fallback")
    assert ps.CRPS_ROUTINE_ORACLE == "oracle_closed_form"
    names = [f.name for f in dataclasses.fields(ps.CrpsResult)]
    assert names[-1] == "routine_id"
    assert ps.crps_mixture(*_scale_mix("gamma", 2.0), 0.7).routine_id == "current"


@pytest.mark.parametrize("for_selection", [True, False])
def test_covered_mixture_uses_b4(for_selection):
    c, p = _scale_mix("gamma", 2.0)
    res = ps.crps_mixture_dispatch(c, p, 0.7, for_selection=for_selection,
                                   implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    b4 = ps.crps_b4(c, p, 0.7)
    assert (res.routine_id, res.method) == ("b4", ps.B4_METHOD)
    assert res.value_s.hex() == b4.value_s.hex() and res.error_estimate_s == b4.error_estimate_s
    assert res.error_estimate_s <= 1e-8 and res.upper_s == b4.upper_s


UNCOVERED = {
    "single_component": ([_g(2.0, 1.0)], [1.0]),
    "mixed_kind": ([_g(2.0, 1.0), _w(2.0, 3.0)], [0.5, 0.5]),
    "mixed_shape": ([_g(2.0, 1.0), _g(2.5, 3.0)], [0.5, 0.5]),
    "lognormal_sigma0": ([_ln(0.0, 0.0), _ln(1.0, 0.0)], [0.5, 0.5]),
    "point_empirical": ([DistributionSpec("point", (1.0,)),
                         DistributionSpec("empirical", (), (0.5, 2.0), (0.5, 0.5))], [0.5, 0.5]),
}


@pytest.mark.parametrize("case", ["single_component", "mixed_kind", "mixed_shape", "lognormal_sigma0",
                                  "point_empirical"])
def test_uncovered_paths_use_current_routine(case):  # record section 3 table
    c, p = UNCOVERED[case]
    res = ps.crps_mixture_dispatch(c, p, 0.7, implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    assert res == ps.crps_mixture(c, p, 0.7) and res.routine_id == "current"


def test_b4_failure_falls_back_and_is_marked(monkeypatch):
    def _fail(*a, **k):
        raise ps.B4BudgetExceeded("forced")
    monkeypatch.setattr(ps, "crps_b4", _fail)
    c, p = _scale_mix("weibull", 8.3)
    res = ps.crps_mixture_dispatch(c, p, 0.7, for_selection=True,
                                   implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    assert res.routine_id == "current_after_b4_fallback"
    assert dataclasses.replace(res, routine_id="current") == ps.crps_mixture(c, p, 0.7, for_selection=True)


@pytest.mark.parametrize("exc", [OverflowError, ZeroDivisionError, ValueError])
def test_numerical_exceptions_inside_b4_fall_back(monkeypatch, exc):
    def _fail(*a, **k):
        raise exc("forced")
    monkeypatch.setattr(ps, "crps_b4", _fail)
    c, p = _scale_mix("weibull", 8.3)
    res = ps.crps_mixture_dispatch(c, p, 0.7, for_selection=True,
                                   implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    assert res.routine_id == "current_after_b4_fallback"
    assert dataclasses.replace(res, routine_id="current") == ps.crps_mixture(c, p, 0.7, for_selection=True)


def test_estimate_above_target_falls_back(monkeypatch):
    real = ps.crps_b4

    def _loose(*a, **k):
        return dataclasses.replace(real(*a, **k), error_estimate_s=2e-8)
    monkeypatch.setattr(ps, "crps_b4", _loose)
    c, p = _scale_mix("gamma", 2.0)
    res = ps.crps_mixture_dispatch(c, p, 0.7, implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    assert res.routine_id == "current_after_b4_fallback"
    assert dataclasses.replace(res, routine_id="current") == ps.crps_mixture(c, p, 0.7)


@pytest.mark.parametrize("abs_tol,cap,expected", [(1e-10, 1e-8, 1e-10), (1e-8, 1e-9, 1e-9)])
@pytest.mark.parametrize("for_selection", [True, False])
def test_b4_target_is_min_of_abs_tol_and_selection_cap(monkeypatch, abs_tol, cap, expected, for_selection):
    real = ps.crps_b4
    seen: list[float] = []

    def _spy(*a, **k):
        seen.append(k["target_abs_s"])
        return real(*a, **k)
    monkeypatch.setattr(ps, "crps_b4", _spy)
    policy = ps.CrpsPolicy(abs_tol_s=abs_tol, selection_abs_cap_s=cap)
    c, p = _scale_mix("gamma", 2.0)
    res = ps.crps_mixture_dispatch(c, p, 0.7, policy=policy, for_selection=for_selection,
                                   implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    assert seen == [expected]
    assert res.routine_id == "b4"
    assert res.error_estimate_s <= expected


_VALID_C, _VALID_P = _scale_mix("gamma", 2.0, n=3)
INVALID_INPUTS = [
    pytest.param((_VALID_C, _VALID_P, float("nan")), id="y-nan"),
    pytest.param((_VALID_C, _VALID_P, -0.1), id="y-negative"),
    pytest.param((_VALID_C, [0.3, 0.3, 0.3], 0.7), id="probs-not-summing-to-1"),
    pytest.param((_VALID_C, [1.2, -0.1, -0.1], 0.7), id="negative-prob"),
    pytest.param((_VALID_C, [0.5, 0.5], 0.7), id="length-mismatch"),
    pytest.param(([], [], 0.7), id="empty"),
    pytest.param(([_g(2.0, 1.0), (2.0, 3.0)], [0.5, 0.5], 0.7), id="non-DistributionSpec"),
]


@pytest.mark.parametrize("bad", INVALID_INPUTS)
def test_invalid_inputs_raise_like_crps_mixture(bad):
    with pytest.raises(Exception) as cur:  # the exception type is taken from crps_mixture
        ps.crps_mixture(*bad)
    with pytest.raises(type(cur.value), match=re.escape(str(cur.value))):
        ps.crps_mixture_dispatch(*bad, implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)


def test_unknown_implementation_is_refused():
    with pytest.raises(ValueError, match="unknown CRPS implementation"):
        ps.crps_mixture_dispatch(*_scale_mix("gamma", 2.0), 0.7, implementation="x")


# Record section 7: comparison with the current routine ONLY where it meets its cap
# (token_linear = lognormal sigma 0.15, lognormal, gamma at fitted shapes; section 5 excludes weibull
#  and small gamma shapes).
@pytest.mark.parametrize("kind,shape", [("lognormal", 0.15), ("lognormal", 0.5), ("gamma", 72.2)])
def test_b4_agrees_with_current_where_current_meets_its_cap(kind, shape):
    c, p = _scale_mix(kind, shape)
    for y in (0.3, 0.7, 2.5):
        cur = ps.crps_mixture(c, p, y, for_selection=True)
        assert abs(ps.crps_b4(c, p, y).value_s - cur.value_s) <= 1e-8


# --- b4 in the parallel / persisted path (record section 2; section 7 "determinism") ---
B4 = ps.CRPS_IMPLEMENTATION_VERSION_B4

# One source for the task list, run in this process and in the two-process determinism test.
_B4_TASKS_SRC = '''
import math
from analysis.main.probability_scores import DistributionSpec


def b4_tasks():
    """6 gamma k=2.0, 3 weibull k=8.3, 3 lognormal sigma=0.5 scale mixtures, distinct y."""
    spec = [("gamma", 2.0)] * 6 + [("weibull", 8.3)] * 3 + [("lognormal", 0.5)] * 3
    out = []
    for i, (kind, shape) in enumerate(spec):
        centre = -0.3 + 0.1 * i
        mus = [centre + 1.2 * (j / 15 - 0.5) for j in range(16)]
        raw = [math.exp(-0.15 * j) for j in range(16)]
        tot = math.fsum(raw)
        probs = tuple(w / tot for w in raw)
        if kind == "lognormal":
            comps = tuple(DistributionSpec(kind, (mu, shape)) for mu in mus)
        else:
            comps = tuple(DistributionSpec(kind, (shape, math.exp(mu))) for mu in mus)
        out.append((comps, probs, 0.4 + 0.13 * i))
    return out
'''
_b4_ns: dict = {}
exec(_B4_TASKS_SRC, _b4_ns)  # noqa: S102 - fixed source above, shared with the subprocess test
_b4_tasks = _b4_ns["b4_tasks"]


@pytest.fixture
def _no_crps_env(monkeypatch):
    monkeypatch.delenv(ps.CRPS_WORKERS_ENV, raising=False)
    monkeypatch.delenv(ps.CRPS_CACHE_DIR_ENV, raising=False)


def _hexes(results):
    return [(r.value_s.hex(), r.error_estimate_s.hex(), r.routine_id) for r in results]


def test_b4_tasks_are_scored_by_b4():
    assert [ps.crps_mixture_dispatch(c, p, y, implementation=B4).routine_id
            for c, p, y in _b4_tasks()] == ["b4"] * 12


def test_many_b4_serial_equals_dispatch(_no_crps_env):
    tasks = _b4_tasks()
    assert ps.crps_mixture_many(tasks, implementation=B4) == [
        ps.crps_mixture_dispatch(c, p, y, implementation=B4) for c, p, y in tasks]


def test_many_b4_pool_is_bit_identical(_no_crps_env):
    par = ps.crps_mixture_many(_b4_tasks(), workers=3, implementation=B4)
    ser = ps.crps_mixture_many(_b4_tasks(), workers=1, implementation=B4)
    assert _hexes(par) == _hexes(ser)
    assert par == ser


_TWO_PROCESS_CODE = (
    "import os, sys\n"
    "sys.path[:0] = [os.path.join(os.getcwd(), 'src'), os.getcwd()]  # -I drops PYTHONPATH and cwd\n"
    + _B4_TASKS_SRC
    + '''
import json
import analysis.main.probability_scores as ps

tasks = b4_tasks()
order = list(range(len(tasks)))
if sys.argv[1] == "reversed":
    order.reverse()
res = ps.crps_mixture_many([tasks[i] for i in order], workers=1, implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
out = dict(zip(order, ([r.value_s.hex(), r.error_estimate_s.hex(), r.routine_id] for r in res)))
print(json.dumps([out[i] for i in range(len(tasks))]))
'''
)


def test_b4_bit_identical_across_two_processes(_no_crps_env):
    import json
    import os
    import subprocess

    env = {k: v for k, v in os.environ.items() if not k.startswith("PAPER1_")}
    env.update(PYTHONPATH="src:.", PYTHONDONTWRITEBYTECODE="1")
    outs = []
    for order in ("forward", "reversed"):
        proc = subprocess.run([sys.executable, "-I", "-B", "-c", _TWO_PROCESS_CODE, order], cwd=PAPER1,
                              env=env, capture_output=True, text=True, check=True, timeout=600)
        outs.append([tuple(row) for row in json.loads(proc.stdout)])
    in_process = _hexes(ps.crps_mixture_many(_b4_tasks(), implementation=B4))
    assert outs[0] == in_process
    assert outs[1] == in_process
    assert [h[2] for h in in_process] == ["b4"] * 12


def test_store_never_mixes_implementations(tmp_path, _no_crps_env):
    import json

    t = _b4_tasks()[:3]
    v2 = ps.crps_mixture_many(t, cache_dir=str(tmp_path))
    b4 = ps.crps_mixture_many(t, cache_dir=str(tmp_path), implementation=B4)
    assert [r.routine_id for r in b4] == ["b4"] * 3 and [r.routine_id for r in v2] == ["current"] * 3
    keys = [json.loads(line)["key"] for line in (tmp_path / "crps-results.jsonl").read_text().splitlines()]
    assert len(set(keys)) == 6
    assert ps.crps_mixture_many(t, cache_dir=str(tmp_path)) == v2
    assert ps.crps_mixture_many(t, cache_dir=str(tmp_path), implementation=B4) == b4
    assert len((tmp_path / "crps-results.jsonl").read_text().splitlines()) == 6  # nothing recomputed


def test_store_reverse_order_is_also_clean(tmp_path, _no_crps_env):
    t = _b4_tasks()[:3]
    b4 = ps.crps_mixture_many(t, cache_dir=str(tmp_path), implementation=B4)
    v2 = ps.crps_mixture_many(t, cache_dir=str(tmp_path))
    assert [r.routine_id for r in b4] == ["b4"] * 3 and [r.routine_id for r in v2] == ["current"] * 3
    assert v2 == [ps.crps_mixture(c, p, y) for c, p, y in t]


# Captured at 8161fa5 (whose _crps_task_key and CrpsPolicy are textually identical to 63302b6) by
# calling _crps_task_key on this task with the default policy, and cross-checked by loading the
# 63302b6 probability_scores.py from `git show` and calling its _crps_task_key: same digest.
_V2_KEY_TASK = ((DistributionSpec("gamma", (2.0, 1.0)), DistributionSpec("gamma", (2.0, 1.5)),
                 DistributionSpec("gamma", (2.0, 2.25))), (0.5, 0.3, 0.2), 0.7)
V2_KEY_PIN_63302B6 = {
    False: "6865988bcb0b0894b0449814d27a2dd4d893e6ed1ac4cb21d128abe80a5ac890",
    True: "03bcce3d2a74d2d91599761015727d1f37930ee1d2922c8b23ae196e4c88b052",
}


@pytest.mark.parametrize("for_selection", [False, True])
def test_v2_task_key_unchanged(for_selection):
    c, p, y = _V2_KEY_TASK
    pol = ps.CrpsPolicy()
    assert ps._crps_task_key(c, p, y, pol, for_selection) == V2_KEY_PIN_63302B6[for_selection]
    assert ps._crps_task_key(c, p, y, pol, for_selection, ps.CRPS_IMPLEMENTATION_VERSION) == \
        V2_KEY_PIN_63302B6[for_selection]
    assert ps._crps_task_key(c, p, y, pol, for_selection, B4) != V2_KEY_PIN_63302B6[for_selection]


def test_b4_task_key_payload():
    import hashlib
    import json
    from dataclasses import asdict

    c, p, y = _V2_KEY_TASK
    pol = ps.CrpsPolicy()
    payload = {"schema": "paper1-crps-task-v2", "components": [asdict(x) for x in c],
               "probabilities": list(p), "y_obs": y, "policy": asdict(pol), "for_selection": False,
               "implementation": B4}
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    assert ps._CRPS_TASK_SCHEMA_B4 == "paper1-crps-task-v2"
    assert ps._crps_task_key(c, p, y, pol, False, B4) == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_unknown_implementation_is_refused_by_many(_no_crps_env):
    with pytest.raises(ValueError, match="unknown CRPS implementation"):
        ps.crps_mixture_many(_b4_tasks()[:1], implementation="x")


def test_old_store_line_loads_as_current(tmp_path, monkeypatch, _no_crps_env):
    import json

    c, p, y = _V2_KEY_TASK
    res = dataclasses.asdict(ps.crps_mixture(c, p, y))
    del res["routine_id"]  # a line written before routine_id existed
    line = {"key": V2_KEY_PIN_63302B6[False], "result": res}
    (tmp_path / "crps-results.jsonl").write_text(json.dumps(line, sort_keys=True, allow_nan=False) + "\n")

    def _boom(*_a, **_k):
        raise AssertionError("recomputed a stored row")

    monkeypatch.setattr(ps, "crps_mixture", _boom)
    out = ps.crps_mixture_many([_V2_KEY_TASK], cache_dir=str(tmp_path))
    assert out[0].routine_id == "current"
    assert dataclasses.asdict(out[0]) == {**res, "routine_id": "current"}


def test_b4_resume_does_not_recompute(tmp_path, monkeypatch, _no_crps_env):
    tasks = _b4_tasks()
    first = ps.crps_mixture_many(tasks, cache_dir=str(tmp_path), implementation=B4)
    assert len((tmp_path / "crps-results.jsonl").read_text().splitlines()) == 12

    def _boom(*_a, **_k):
        raise AssertionError("recomputed a stored row")

    monkeypatch.setattr(ps, "crps_b4", _boom)
    monkeypatch.setattr(ps, "crps_mixture", _boom)
    assert ps.crps_mixture_many(tasks, cache_dir=str(tmp_path), implementation=B4) == first
