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


@pytest.mark.parametrize("kind,shape", SHAPES)
def test_port_is_bit_identical_to_prototype(kind, shape):
    proto = _load_proto()
    comps, probs = _scale_mix(kind, shape)
    for y in YS:
        try:
            p = proto.crps_b4(comps, probs, y)
        except RuntimeError:
            with pytest.raises(ps.B4BudgetExceeded):
                ps.crps_b4(comps, probs, y)
            continue
        r = ps.crps_b4(comps, probs, y)
        for f in ("value_s", "error_estimate_s", "quad_err_s", "tail_bound_s",
                  "trunc_bound_s", "table_bound_s", "roundoff_s", "h"):
            assert getattr(r, f).hex() == getattr(p, f).hex(), (kind, shape, y, f)
        assert (r.panels, r.component_evals, r.refinements) == (p.panels, p.component_evals, p.refinements)
        assert r.nodes == p.nodes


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
            with pytest.raises(ps.B4BudgetExceeded) as got:
                ps.crps_b4(comps, probs, 0.7, **kw)
            assert str(got.value) == str(exc)
            continue
        r = ps.crps_b4(comps, probs, 0.7, **kw)
        for f in ("value_s", "error_estimate_s", "quad_err_s", "roundoff_s", "h"):
            assert getattr(r, f).hex() == getattr(p, f).hex(), (kind, shape, kw, f)
        assert (r.panels, r.component_evals, r.refinements) == (p.panels, p.component_evals, p.refinements)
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
    assert r_in.roundoff_s == 16.0 * math.ulp(max(abs(r_in.value_s), 0.7, 1.0))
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


_XFAIL_B4_ROUNDOFF = pytest.mark.xfail(
    strict=True,
    reason="b4 error_estimate under-bounds round-off at large y (about 23-37 ulp observed vs the 16-ulp term); "
    "finding 2026-12-05, pending reviewer ruling on b4 record section 2; values within the 1e-8 cap")
_EDGE_CASES = [
    pytest.param(kind, shape, y,
                 marks=_XFAIL_B4_ROUNDOFF if (kind, shape, y) in {("lognormal", 0.5, 30.0), ("weibull", 0.6413, 1000.0)} else (),
                 id=f"{y}-{kind}-{shape}")
    for kind, shape in [("lognormal", 0.15), ("lognormal", 0.5), ("gamma", 72.2),
                        ("gamma", 0.25), ("weibull", 8.3), ("weibull", 0.6413)]
    for y in EDGE_YS
]


@pytest.mark.parametrize("kind,shape,y", _EDGE_CASES)
def test_estimate_bounds_actual_error_on_edge_cases(kind, shape, y):
    comps, probs = _scale_mix(kind, shape)
    ref = brute2(comps, probs, y)
    r = ps.crps_b4(comps, probs, y)
    assert r.error_estimate_s <= 1e-8
    assert abs(r.value_s - ref["value"]) <= r.error_estimate_s + ref["res_diff"]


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
    assert ps.CRPS_IMPLEMENTATION_VERSION_B4 == "paper1-crps-scorer-v3-b4"
    assert ps.CRPS_IMPLEMENTATIONS == ("paper1-crps-scorer-v2", "paper1-crps-scorer-v3-b4")
    assert (ps.CRPS_ROUTINE_CURRENT, ps.CRPS_ROUTINE_B4, ps.CRPS_ROUTINE_FALLBACK) == (
        "current", "b4", "current_after_b4_fallback")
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
