"""Truth world W* for the paired sample-size simulation (scratch, not repository code).

K-slot continuous-batching server:
- admission FCFS into K slots (a slot is held from admission to completion);
- each admitted request first needs a prefill of p(L) = a_p + b_p * L seconds; prefills are served
  one at a time, FIFO, with priority over decode (decode of everybody pauses during a prefill;
  this is the fluid version of chunked prefill adding its cost to the shared step);
- then N - 1 decode tokens; all requests in decode advance one token per step, the step time
  s(c) = s1 * c**theta depends on c = number of requests in decode.
The world is deterministic given the schedule (arrival times and marks L, M, N).
"""
from __future__ import annotations

import heapq
import math
from collections import deque


class WorldParams:
    def __init__(self, a_p: float, b_p: float, s1: float, theta: float, K: int = 16, phi: float = 1.0):
        self.a_p, self.b_p, self.s1, self.theta, self.K, self.phi = a_p, b_p, s1, theta, K, phi
        self.step = [0.0] + [s1 * c ** theta for c in range(1, K + 1)]

    def as_dict(self):
        return dict(a_p=self.a_p, b_p=self.b_p, s1=self.s1, theta=self.theta, K=self.K, phi=self.phi)


def simulate(arr, L, N, par: WorldParams, *, closed_k: int | None = None, record: bool = False):
    """Return dict with T (and W, S, C_adm, occupancy counts if record).

    arr: arrival times (sorted) for open loop; ignored when closed_k is given (closed loop with
    closed_k clients and zero think time; request i is issued when a client becomes free).
    """
    n = len(L)
    K = par.K
    step = par.step
    a_p, b_p = par.a_p, par.b_p
    keep = 1.0 - par.phi
    T = [0.0] * n
    adm_t = [0.0] * n if record else None
    c_adm = [0] * n if record else None
    arrival = list(arr) if closed_k is None else [0.0] * n
    deaths = [0] * (K + 1)
    tau = [0.0] * (K + 1)

    waiting = deque()
    pre_q = deque()
    pf_end = math.inf
    dec = []  # heap (V_finish, idx)
    V = 0.0
    now = 0.0
    next_arr = 0
    issued = 0
    done = 0
    if closed_k is not None:
        for _ in range(min(closed_k, n)):
            waiting.append(issued)
            issued += 1
        next_arr = n  # no external arrivals

    def admit():
        nonlocal pf_end
        while waiting and len(pre_q) + len(dec) < K:
            i = waiting.popleft()
            if not pre_q:
                pf_end = now + a_p + b_p * L[i]
            pre_q.append(i)
            if record:
                adm_t[i] = now
                c_adm[i] = len(pre_q) + len(dec)

    admit()
    while done < n:
        t_arr = arrival[next_arr] if next_arr < n else math.inf
        if dec:
            rate = (keep if pre_q else 1.0) / step[len(dec)]
            t_dec = now + (dec[0][0] - V) / rate if rate > 0 else math.inf
        else:
            rate = 0.0
            t_dec = math.inf
        t_ev = pf_end if pf_end < t_dec else t_dec
        nxt = t_arr if t_arr < t_ev else t_ev
        occ = len(pre_q) + len(dec)
        if record and occ:
            tau[occ] += nxt - now
        if rate > 0.0:
            V += (nxt - now) * rate
        now = nxt
        if t_arr <= t_ev:
            waiting.append(next_arr)
            next_arr += 1
            admit()
            continue
        if pre_q and pf_end <= t_dec:
            i = pre_q.popleft()
            work = N[i] - 1
            if work <= 0:
                T[i] = now - arrival[i]
                done += 1
                if record:
                    deaths[occ] += 1
                if closed_k is not None and issued < n:
                    arrival[issued] = now
                    waiting.append(issued)
                    issued += 1
            else:
                heapq.heappush(dec, (V + work, i))
            if pre_q:
                pf_end = now + a_p + b_p * L[pre_q[0]]
            else:
                pf_end = math.inf
            admit()
            continue
        # decode completion
        _, i = heapq.heappop(dec)
        T[i] = now - arrival[i]
        done += 1
        if record:
            deaths[occ] += 1
        if closed_k is not None and issued < n:
            arrival[issued] = now
            waiting.append(issued)
            issued += 1
        admit()
    out = {"T": T}
    if record:
        out["W"] = [adm_t[i] - arrival[i] for i in range(n)]
        out["S"] = [T[i] - out["W"][i] for i in range(n)]
        out["C_adm"] = c_adm
        out["counts"] = {c: (deaths[c], tau[c]) for c in range(1, K + 1)}
        out["arrival"] = arrival
        out["completion"] = [arrival[i] + T[i] for i in range(n)]
    return out
