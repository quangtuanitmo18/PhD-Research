"""B1: CAP-CAL pass-rule simulation in the item-5 truth world (scratch, not repository code).

The pass rule, the ladder and the bisection are the repository's own functions
(paper1.nvidia_calibration.evaluate_probe_pass / capacity_search / _probe_observation_from_raw_evidence),
driven by a fake CapacityProbeRunner whose server is the item-5 world (K = 16 slots).
"""
from __future__ import annotations

import bisect
import json
import math
import os
import random
import sys

ITEM5 = '/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad/item5'
sys.path.insert(0, ITEM5)
from world import WorldParams, simulate  # noqa: E402
from paper1.nvidia_calibration import (  # noqa: E402
    CalibrationConfig,
    PilotRunEvidence,
    _probe_observation_from_raw_evidence,
    capacity_search,
    evaluate_probe_pass,
)

D = json.load(open(os.path.join(ITEM5, 'pilot_numeric.json')))
TRAIN_RUNS = sorted(k for k, v in D.items() if v['split'] == 'TRAIN' and 'FIXED' not in k)
POOL = [(x['L'], x['M'], x['N']) for k in TRAIN_RUNS for x in D[k]['reqs']]
CAPCAL_SOURCE = sorted(D['nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11']['reqs'],
                       key=lambda x: x['idx'])
CAPCAL_SEQ = [(x['L'], x['M'], x['N']) for x in CAPCAL_SOURCE]

# regime (ii): natural N at max_tokens 2048 (step-2 probe, phase a), capped at M* = 1024
M_TO_LBIN = {32: 64, 128: 256, 256: 1024, 512: 4096}
PROBE_ROWS = [json.loads(l) for l in open(os.path.expanduser(
    '~/paper1-results/step2-probe-2026-11-25/results/results-main7b.jsonl'))]
N2 = {lb: [min(int(r['n']), 1024) for r in PROBE_ROWS if r['phase'] == 'a' and int(r['mark']) == lb]
      for lb in (64, 256, 1024, 4096)}

WINDOW_S = 120.0  # nvidia_calibration.py:20, nvidia_commands.py:2856-2861
SUBWINDOW_S = 30.0  # nvidia_calibration.py:21, nvidia_commands.py:2863
TIMEOUT_S = 300.0  # nvidia_calibration.py:1281, configs/nvidia-campaign-v4-pilot.toml:53
OUTSTANDING_CAP = 512  # nvidia_calibration.py:1282, pilot toml:59
R0_WARMUP_S, R0_WINDOW_S, R0_K = 30.0, 120.0, 16  # nvidia_calibration.py:1277-1279


def world_params(scale=1.0, phi=1.0):
    c = json.load(open(os.path.join(ITEM5, f'calib_3.265_{phi}.json')))['params']
    return WorldParams(c['a_p'] * scale, c['b_p'] * scale, c['s1'] * scale, c['theta'], phi=c['phi'])


WORLDS = {'A': 1.0, 'B': 1.03, 'C': 1.0873}


def regime_marks(rows, regime, rng):
    """rows: list of (L, M, N). regime 'i' keeps N; 'ii' replaces N by a draw of min(N_2048, 1024) of
    the same L mark."""
    if regime == 'i':
        return [r[0] for r in rows], [r[2] for r in rows]
    return [r[0] for r in rows], [rng.choice(N2[M_TO_LBIN[r[1]]]) for r in rows]


def draw_seq(rng, n, regime):
    rows = [POOL[rng.randrange(len(POOL))] for _ in range(n)]
    return regime_marks(rows, regime, rng)


def mu16(par, regime, n=40000, seed=0):
    rng = random.Random(f'mu16|{regime}|{seed}')
    L, N = draw_seq(rng, n, regime)
    o = simulate(None, L, N, par, closed_k=16, record=True)
    d, t = o['counts'][16]
    return d / t


class WorldProbe:
    """CapacityProbeRunner on the world with common random numbers across probes, as coded:
    every probe re-seeds Random(101) (nvidia_commands.py:2864-2865) so arrival k is E_k / rate with the
    same E sequence, and request idx uses pool[idx] (nvidia_commands.py:2740-2742) for R0 and all probes."""

    def __init__(self, par, L, N, expo, window=WINDOW_S, subwindow=SUBWINDOW_S, prewarm=0.0):
        self.par, self.L, self.N, self.expo = par, L, N, expo
        self.window, self.subwindow, self.prewarm = window, subwindow, prewarm
        self.r0 = None
        self.trace = []

    def measure_closed_loop_r0(self):
        n = len(self.L)
        o = simulate(None, self.L, self.N, self.par, closed_k=R0_K, record=True)
        comp = o['completion']
        # clients stop issuing at warm-up + window (nvidia_calibration.py:2150, 2160)
        # issued requests are those whose issue time (arrival) < stop_at
        stop = R0_WARMUP_S + R0_WINDOW_S
        issued = [i for i in range(n) if o['arrival'][i] < stop or i < R0_K]
        assert len(issued) < n, 'R0 sequence too short'
        done = [comp[i] for i in issued]
        last = max(done)
        end = min(stop, last)
        in_win = sum(1 for t in done if R0_WARMUP_S < t <= end)
        self.r0 = in_win / (end - R0_WARMUP_S)
        return self.r0

    def observe(self, rate):
        # prewarm > 0 is a NON-coded diagnostic variant: arrivals start prewarm seconds before the window
        arr = []
        acc = -self.prewarm
        for e in self.expo:
            acc += e / rate
            if acc >= self.window:
                break
            arr.append(acc)
        else:
            raise RuntimeError('expo sequence too short')
        if self.prewarm:
            arr = [a + self.prewarm for a in arr]
        m = len(arr)
        assert m <= len(self.L)
        o = simulate(arr, self.L[:m], self.N[:m], self.par, record=True)
        adm = [arr[i] + o['W'][i] for i in range(m)]
        comp = sorted(o['completion'])
        # generator safety cap (nvidia_calibration.py:2096-2099)
        cap_at = None
        for i, a in enumerate(arr):
            inflight = i - bisect.bisect_left(comp, a)
            if inflight >= OUTSTANDING_CAP:
                cap_at = i
                break
        reqs = []
        for i in range(m):
            if arr[i] < self.prewarm:
                continue  # prewarm traffic is not part of the probe accounting
            if cap_at is not None and i >= cap_at:
                reqs.append({'completed': False, 'http_error': False, 'status': 'unsent_generator_cap',
                             'scheduled_offset_s': arr[i]})
                continue
            ok = o['T'][i] <= TIMEOUT_S
            reqs.append({'completed': ok, 'http_error': False, 'status': 'ok' if ok else 'error',
                         'scheduled_offset_s': arr[i], 'send_start_s': arr[i]})
        # waiting count sampled at (s + 0.5) s, s = 0..119 (nvidia_commands.py:2875-2890)
        arr_sorted = arr  # already sorted
        adm_sorted = sorted(adm)
        tels = []
        for s in range(int(self.window)):
            t = s + 0.5 + self.prewarm
            q = bisect.bisect_right(arr_sorted, t) - bisect.bisect_right(adm_sorted, t)
            tels.append({'elapsed_s': t - self.prewarm, 'waiting': float(q), 'queue_depth': float(q)})
        ev = PilotRunEvidence(stage='CAP-CAL', model_id='world', requests=reqs, telemetry_samples=tels,
                              elapsed_seconds=self.window, rate_rps=rate, seed=101,
                              safety_cap_reached=cap_at is not None)
        return _probe_observation_from_raw_evidence(rate_rps=rate, raw=ev, window_seconds=self.window,
                                                    subwindow_seconds=self.subwindow)

    def run_poisson_probe(self, rate_rps):
        obs = self.observe(rate_rps)
        self.trace.append(obs)
        return obs


def make_probe(par, regime, rng, n_seq, **kw):
    L, N = draw_seq(rng, n_seq, regime)
    expo = [rng.expovariate(1.0) for _ in range(n_seq)]
    return WorldProbe(par, L, N, expo, **kw)


CFG = CalibrationConfig(model_id='world', operator_cost_approved=True)


def single_probe_pass(par, regime, rate, rng, n_seq, **kw):
    p = make_probe(par, regime, rng, n_seq, **kw)
    obs = p.observe(rate)
    return evaluate_probe_pass(obs, window_seconds=p.window, subwindow_seconds=p.subwindow)
