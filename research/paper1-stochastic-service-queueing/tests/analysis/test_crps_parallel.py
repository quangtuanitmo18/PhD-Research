"""D-R5 option b1 (crps-runtime record, signed 2026-11-13): parallel, persisted, resumable CRPS
must be bit-identical to the serial per-row loop. Synthetic data only."""

from __future__ import annotations

import dataclasses
import json
import math

import pytest

import analysis.main.probability_scores as ps
from analysis.main.probability_scores import (
    CrpsPolicy,
    DistributionSpec,
    crps_mixture,
    crps_mixture_many,
)


def _tasks(n=12, k=24):
    out = []
    for i in range(n):
        comps = tuple(DistributionSpec(kind="lognormal", parameters=(-1.0 + 0.05 * j + 0.01 * i, 0.12)) for j in range(k))
        w = [math.exp(-0.1 * j) for j in range(k)]
        probs = tuple(x / sum(w) for x in w)
        out.append((comps, probs, 0.3 + 0.07 * i))
    return out


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv(ps.CRPS_WORKERS_ENV, raising=False)
    monkeypatch.delenv(ps.CRPS_CACHE_DIR_ENV, raising=False)


def _serial(tasks, for_selection=False):
    return [crps_mixture(c, p, y, policy=CrpsPolicy(), for_selection=for_selection) for c, p, y in tasks]


def test_default_is_serial_and_identical():
    tasks = _tasks()
    assert ps.crps_parallel_enabled() is False
    assert crps_mixture_many(tasks) == _serial(tasks)


def test_parallel_is_bit_identical_and_ordered():
    tasks = _tasks(16)
    par = crps_mixture_many(tasks, workers=3)
    ser = _serial(tasks)
    assert par == ser
    assert [r.value_s.hex() for r in par] == [r.value_s.hex() for r in ser]


def test_persisted_results_resume_without_recomputing(tmp_path, monkeypatch):
    tasks = _tasks(8)
    first = crps_mixture_many(tasks, cache_dir=str(tmp_path))
    store = tmp_path / "crps-results.jsonl"
    assert len(store.read_text().splitlines()) == 8

    def _boom(*_a, **_k):
        raise AssertionError("recomputed a stored row")

    monkeypatch.setattr(ps, "crps_mixture", _boom)
    assert crps_mixture_many(tasks, cache_dir=str(tmp_path)) == first


def test_interrupted_store_recomputes_only_missing_rows(tmp_path, monkeypatch):
    tasks = _tasks(6)
    full = crps_mixture_many(tasks, cache_dir=str(tmp_path))
    store = tmp_path / "crps-results.jsonl"
    lines = store.read_text().splitlines()
    store.write_text("\n".join(lines[:4]) + "\n" + lines[4][: len(lines[4]) // 2])  # cut mid-line
    calls = []
    real = ps.crps_mixture

    def _count(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(ps, "crps_mixture", _count)
    assert crps_mixture_many(tasks, cache_dir=str(tmp_path)) == full
    assert len(calls) == 2


def test_policy_and_mode_are_part_of_the_resume_key(tmp_path):
    tasks = _tasks(3)
    crps_mixture_many(tasks, cache_dir=str(tmp_path))
    tight = CrpsPolicy(abs_tol_s=1e-9, rel_tol=1e-8, selection_abs_cap_s=1e-9)
    assert crps_mixture_many(tasks, policy=tight, cache_dir=str(tmp_path)) == [
        crps_mixture(c, p, y, policy=tight) for c, p, y in tasks
    ]
    keys = {json.loads(line)["key"] for line in (tmp_path / "crps-results.jsonl").read_text().splitlines()}
    assert len(keys) == 6


@pytest.mark.parametrize("workers", [1, 3])
def test_first_failure_in_input_order_is_raised(workers):
    tasks = _tasks(6)
    bad = list(tasks)
    bad[1] = ((), (), 1.0)  # ValueError: empty mixture
    bad[4] = (tasks[4][0], tasks[4][1][:-1], 1.0)  # ValueError: length mismatch
    with pytest.raises(ValueError, match="non-empty components"):
        crps_mixture_many(bad, workers=workers)


def test_env_settings(monkeypatch, tmp_path):
    monkeypatch.setenv(ps.CRPS_WORKERS_ENV, "4")
    monkeypatch.setenv(ps.CRPS_CACHE_DIR_ENV, str(tmp_path))
    assert ps.crps_parallel_settings() == (4, str(tmp_path))
    monkeypatch.setenv(ps.CRPS_WORKERS_ENV, "0")
    with pytest.raises(ValueError):
        ps.crps_parallel_settings()


def _chain_report(monkeypatch, tmp_path, enabled: bool):
    from analysis.rehearsal import pipeline as pl

    if enabled:
        monkeypatch.setenv(ps.CRPS_WORKERS_ENV, "3")
        monkeypatch.setenv(ps.CRPS_CACHE_DIR_ENV, str(tmp_path / "crps"))
    else:
        monkeypatch.delenv(ps.CRPS_WORKERS_ENV, raising=False)
        monkeypatch.delenv(ps.CRPS_CACHE_DIR_ENV, raising=False)
    cfg = dataclasses.replace(pl.TINY, rows=(("MIX1", 0.75),), final_records=30, final_marks=((64, 32), (256, 128)))
    chain = pl.run_chain(cfg)
    return chain.selection_report, chain.report


def test_selection_and_final_report_identical_with_b1(monkeypatch, tmp_path):
    sel_off, rep_off = _chain_report(monkeypatch, tmp_path, enabled=False)
    sel_on, rep_on = _chain_report(monkeypatch, tmp_path, enabled=True)
    assert dict(sel_on.mean_crps_by_family) == dict(sel_off.mean_crps_by_family)
    assert dict(sel_on.per_run_crps_by_family) == dict(sel_off.per_run_crps_by_family)
    assert sel_on.winning_family == sel_off.winning_family
    dump = lambda r: json.dumps(r.strata, sort_keys=True, default=str)
    assert dump(rep_on) == dump(rep_off)
    assert (tmp_path / "crps" / "crps-results.jsonl").is_file()
