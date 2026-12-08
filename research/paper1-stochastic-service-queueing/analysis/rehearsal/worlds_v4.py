"""Synthetic worlds W1-W3 and the planning world WP for S11 (Plan D Task 13).

Not part of the analysis code hash. Pure Python (Plan D old-plan answer Q3), no fitting: every world is
a known truth that the analysis chain is later compared with.

**W1-W3** are re-implemented from the docstring of the reference archive
(``paper1_reference_numerics.zip`` ``queueref/worlds.py``, SHA-256 ``REFERENCE_ARCHIVE_SHA256``; read for
the definitions only, no code copied; Plan D old-plan answer Q2: statistical match, not bit match):

- decode iteration time tau(c) = 0.012 (1 + 0.5 (c-1)/15) s, so x1.5 at c = K = 16;
- prefill 10 000 prompt tokens/s as decode-token equivalents, kappa = (1/10 000)/0.012 per token;
- MIX1 marks (L, M) in {(64, 32), (256, 128), (1024, 256), (4096, 512)}, equal weight; L log-uniform on
  [0.75 L, 1.33 L] within a mark;
- N = min(M, max(1, round(M exp(m0 + Z)))), Z ~ N(0, 1), m0 solved by bisection so that E[N] = 0.75 M;
- closed loop: each of k clients sends its next request after an Exp(5 ms) think time;
- **W1** birth-death: total departure rate mu(c) = c / (tau(c) E[w]), E[w] = E[N] + kappa E[L], the
  departing request uniform among those in service (LPS);
- **W2** K slots, service fixed at admission: ln S = b0 + 0.08 ln(1+L) + 0.95 ln(1+N)
  + (ln 1.5 / ln 16) ln C_adm + 0.25 eps, b0 such that E[S | C_adm = 1] = tau(1) E[w];
- **W3** dynamic LPS: work w = N + kappa L, each request in service advances at 1/tau(c) work units/s.

**WP** is the signed planning world (``docs/evidence/sample-size-planning-2026-12-04/scripts/
s11_planning.py:1-21``, ``:84-123``): K = 16 dynamic sharing, tpot 11.34 / 11.80 / 15.34 ms at c = 1 / 4 / 16
(linear between), prefill token equivalents by input-length mark, (L, N) resampled from
``world-cal-pilot2.json`` (read by path, SHA-256 pinned: ``WP_CAL_SHA256``; PILOT_ONLY numbers; nothing
is fitted on them, they are the world's truth). The output cap of every WP request is 1 024 (campaign v4).

WP's DEV design (``WP_DEV_RUNS``) is the cell list of the v4 DEV configs after record 1 of 2026-12-07
(configs N1 ``80db754``: 7B adds OPEN-DEV RHO020; 3B adds OPEN-DEV-3B RHO020/040/085 and CL-MIX1-3B K12;
record 1 §1, §4, §5, §7, §8 last bullet). The 3B world is the 7B world at the 3B lambda_cap (record 1
§5a "signed, 3B" row): in units of rho and of c it is the same world.
"""

from __future__ import annotations

import hashlib
import heapq
import itertools
import json
import math
import random
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

K: Final = 16
REFERENCE_ARCHIVE_SHA256: Final = "bb716a1fd7f216e3e7fc1e64b23bf87dedbec20b524a1ee79c69f71edfd54c8d"

# --- reference worlds W1-W3 -----------------------------------------------------------------------
TAU1: Final = 0.012
SLOWDOWN_K: Final = 1.5
PREFILL_TPS: Final = 10_000.0
KAPPA: Final = (1.0 / PREFILL_TPS) / TAU1
MIX1_MARKS: Final = ((64, 32), (256, 128), (1024, 256), (4096, 512))
N_SIGMA: Final = 1.0
N_MEAN_FRAC: Final = 0.75
THINK_MEAN_S: Final = 0.005
W2_B1: Final = 0.08
W2_B2: Final = 0.95
W2_B3: Final = math.log(SLOWDOWN_K) / math.log(K)
W2_SIGMA: Final = 0.25

# --- planning world WP (signed s11_planning.py) -----------------------------------------------------
WP_CAL_PATH: Final = Path("docs/evidence/sample-size-planning-2026-12-04/outputs/world-cal-pilot2.json")
WP_CAL_SHA256: Final = "330696804a50fea8a544df330abd4580fd3d531bd3c58ecbe6a54e916a7d3930"  # evidence README §6
WP_PLANNING_FULL_PATH: Final = Path("docs/evidence/sample-size-planning-2026-12-04/outputs/s11-planning-full.json")
WP_TPOT_S: Final = {1: 11.34e-3, 4: 11.80e-3, 16: 15.34e-3}
WP_PREFILL_TOK: Final = {64: 16.1 / 11.34, 256: 20.5 / 11.34, 1024: 64.6 / 11.34, 4096: 252.5 / 11.34}
WP_OUTPUT_CAP: Final = 1024

QUEUED, FIRST_SCHEDULED, COMPLETED = "QUEUED", "FIRST_SCHEDULED", "COMPLETED"


def derive_seed(*parts: Any) -> int:
    """A 64-bit seed from any parts (SHA-256 of their repr)."""
    return int.from_bytes(hashlib.sha256(repr(parts).encode()).digest()[:8], "big")


def tau(c: int) -> float:
    """Decode iteration time of W1-W3 at c requests in service (c >= 1, capped at K)."""
    c = max(1, min(int(c), K))
    return TAU1 * (1.0 + (SLOWDOWN_K - 1.0) * (c - 1) / (K - 1))


def wp_tpot(n: int) -> float:
    """WP time per output token at n requests in service (s11_planning.tpot, unchanged)."""
    if n <= 1:
        return WP_TPOT_S[1]
    if n <= 4:
        return WP_TPOT_S[1] + (WP_TPOT_S[4] - WP_TPOT_S[1]) * (n - 1) / 3
    return WP_TPOT_S[4] + (WP_TPOT_S[16] - WP_TPOT_S[4]) * (min(n, 16) - 4) / 12


def wp_mark(input_tokens: int) -> int:
    """Input-length mark of WP (s11_planning.mark, unchanged)."""
    return 64 if input_tokens <= 128 else 256 if input_tokens <= 512 else 1024 if input_tokens <= 2048 else 4096


def _phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def expected_capped_fraction(m0: float, s: float = N_SIGMA) -> float:
    """E[min(X, 1)] for X = exp(m0 + s Z), the continuous form of E[N] / M."""
    z1 = -m0 / s
    return math.exp(m0 + s * s / 2.0) * _phi(z1 - s) + (1.0 - _phi(z1))


def solve_m0(frac: float = N_MEAN_FRAC, s: float = N_SIGMA) -> float:
    """m0 such that E[min(exp(m0 + s Z), 1)] = frac, by bisection (the function increases in m0)."""
    lo, hi = -10.0, 10.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if expected_capped_fraction(mid, s) < frac:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


M0: Final = solve_m0()


@dataclass(frozen=True)
class Request:
    input_tokens: int
    max_tokens: int
    output_tokens: int


def draw_mix1(rng: random.Random) -> Request:
    """One MIX1 request of W1-W3."""
    lnom, m = MIX1_MARKS[rng.randrange(len(MIX1_MARKS))]
    length = round(lnom * math.exp(rng.uniform(math.log(0.75), math.log(4.0 / 3.0))))
    n = min(m, max(1, round(m * math.exp(M0 + N_SIGMA * rng.gauss(0.0, 1.0)))))
    return Request(input_tokens=int(length), max_tokens=m, output_tokens=int(n))


# --- the simulator ------------------------------------------------------------------------------------
@dataclass
class WorldRun:
    """Per request (index i = send order): arrival, admission and finish times (s), the marks and the
    admission state (C_adm counts the admitted request; Q_adm is the queue left behind), plus the
    admission event list (QUEUED / FIRST_SCHEDULED / COMPLETED, ns, request index)."""

    arrival: list[float]
    admit: list[float]
    finish: list[float]
    requests: list[Request]
    c_adm: list[int]
    q_adm: list[int]
    events: list[tuple[int, str, int]] = field(default_factory=list)

    @property
    def waits(self) -> list[float]:
        return [a - t for a, t in zip(self.admit, self.arrival, strict=True)]

    @property
    def services(self) -> list[float]:
        return [f - a for f, a in zip(self.finish, self.admit, strict=True)]

    @property
    def totals(self) -> list[float]:
        return [f - t for f, t in zip(self.finish, self.arrival, strict=True)]


class _Dynamic:
    """Dynamic sharing: every request in service advances at 1/step(n) work units per second."""

    def __init__(self, step: Callable[[int], float]) -> None:
        self.step = step
        self.heap: list[tuple[float, int]] = []
        self.v = 0.0  # virtual work level

    def n(self) -> int:
        return len(self.heap)

    def next_departure(self, now: float, rng: random.Random) -> float:
        if not self.heap:
            return math.inf
        return now + (self.heap[0][0] - self.v) * self.step(len(self.heap))

    def advance(self, now: float, to: float) -> None:
        if self.heap:
            self.v += (to - now) / self.step(len(self.heap))

    def admit(self, i: int, work: float, now: float, rng: random.Random) -> None:
        heapq.heappush(self.heap, (self.v + work, i))

    def depart(self, rng: random.Random) -> int:
        level, i = heapq.heappop(self.heap)
        self.v = level
        return i


class _BirthDeath:
    """W1: departures at total rate mu(n), the departing request uniform among those in service."""

    def __init__(self, mu: Sequence[float]) -> None:
        self.mu = tuple(mu)
        self.in_service: list[int] = []

    def n(self) -> int:
        return len(self.in_service)

    def next_departure(self, now: float, rng: random.Random) -> float:
        if not self.in_service:
            return math.inf
        return now + rng.expovariate(self.mu[min(len(self.in_service), len(self.mu)) - 1])

    def advance(self, now: float, to: float) -> None:
        return None

    def admit(self, i: int, work: float, now: float, rng: random.Random) -> None:
        self.in_service.append(i)

    def depart(self, rng: random.Random) -> int:
        slot = rng.randrange(len(self.in_service))
        i = self.in_service[slot]
        self.in_service[slot] = self.in_service[-1]
        self.in_service.pop()
        return i


class _Frozen:
    """W2: the service time is drawn at admission from the C_adm it sees and never changes."""

    def __init__(self, draw_s: Callable[[Request, int, random.Random], float], requests: Sequence[Request]) -> None:
        self.draw_s = draw_s
        self.requests = requests
        self.heap: list[tuple[float, int]] = []

    def n(self) -> int:
        return len(self.heap)

    def next_departure(self, now: float, rng: random.Random) -> float:
        return self.heap[0][0] if self.heap else math.inf

    def advance(self, now: float, to: float) -> None:
        return None

    def admit(self, i: int, work: float, now: float, rng: random.Random) -> None:
        c = len(self.heap) + 1
        heapq.heappush(self.heap, (now + self.draw_s(self.requests[i], c, rng), i))

    def depart(self, rng: random.Random) -> int:
        return heapq.heappop(self.heap)[1]


def simulate_k_slots(
    discipline: Any,
    requests: Sequence[Request],
    works: Sequence[float],
    rng: random.Random,
    *,
    arrivals: Sequence[float] | None = None,
    closed_k: int = 0,
    think_mean_s: float = THINK_MEAN_S,
    k: int = K,
    record_events: bool = False,
) -> WorldRun:
    """K slots, FCFS queue, empty start. Open loop on ``arrivals`` (non-decreasing, one per request) or a
    closed loop of ``closed_k`` clients (all send at t = 0, then after an Exp(``think_mean_s``) think time
    once their previous request finished), until every request finished."""
    n_tot = len(requests)
    if len(works) != n_tot:
        raise ValueError("one work value per request")
    if (arrivals is None) == (closed_k <= 0):
        raise ValueError("give either arrivals (open loop) or closed_k > 0 (closed loop)")
    pending: list[tuple[float, int]] = []
    next_index = 0
    if arrivals is not None:
        if len(arrivals) != n_tot:
            raise ValueError("one arrival per request")
        if any(b < a for a, b in itertools.pairwise(arrivals)):
            raise ValueError("arrivals must be non-decreasing")
        pending = [(float(t), i) for i, t in enumerate(arrivals)]
        next_index = n_tot
    else:
        while next_index < min(closed_k, n_tot):
            pending.append((0.0, next_index))
            next_index += 1
    heapq.heapify(pending)
    arrival = [math.nan] * n_tot
    admit = [math.nan] * n_tot
    finish = [math.nan] * n_tot
    c_adm = [0] * n_tot
    q_adm = [0] * n_tot
    events: list[tuple[int, str, int]] = []
    queue: list[int] = []
    qh = 0
    now = 0.0
    done = 0

    def admit_one(i: int, t: float) -> None:
        discipline.admit(i, works[i], t, rng)
        admit[i] = t
        c_adm[i] = discipline.n()
        q_adm[i] = len(queue) - qh
        if record_events:
            events.append((round(t * 1e9), FIRST_SCHEDULED, i))

    while done < n_tot:
        t_dep = discipline.next_departure(now, rng)
        t_arr = pending[0][0] if pending else math.inf
        if t_arr <= t_dep:
            discipline.advance(now, t_arr)
            now = t_arr
            _, i = heapq.heappop(pending)
            arrival[i] = now
            if record_events:
                events.append((round(now * 1e9), QUEUED, i))
            if discipline.n() < k and qh == len(queue):
                admit_one(i, now)
            else:
                queue.append(i)
            continue
        if t_dep == math.inf:
            raise RuntimeError("no event left before every request finished")
        discipline.advance(now, t_dep)
        now = t_dep
        j = discipline.depart(rng)
        finish[j] = now
        done += 1
        if record_events:
            events.append((round(now * 1e9), COMPLETED, j))
        if qh < len(queue):
            a = queue[qh]
            qh += 1
            admit_one(a, now)
        if arrivals is None and next_index < n_tot:
            heapq.heappush(pending, (now + rng.expovariate(1.0 / think_mean_s), next_index))
            next_index += 1
    return WorldRun(arrival=arrival, admit=admit, finish=finish, requests=list(requests), c_adm=c_adm,
                    q_adm=q_adm, events=events)


def poisson_schedule(rng: random.Random, lam: float, n: int) -> list[float]:
    t, out = 0.0, []
    for _ in range(n):
        t += rng.expovariate(lam)
        out.append(t)
    return out


# --- worlds -------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class World:
    """A synthetic world. ``simulate`` returns one run; ``mu`` is the true total service rate mu(1..K)
    for W1, W3 (LPS-equivalent) and WP, ``None`` for W2 (no birth-death truth)."""

    name: str
    kind: str  # "BIRTH_DEATH" | "FROZEN" | "DYNAMIC"
    mean_work: float
    lambda_cap_rps: float
    mu: tuple[float, ...] | None
    draw_request: Callable[[random.Random], Request]
    work_of: Callable[[Request], float]
    step: Callable[[int], float] | None = None
    draw_s: Callable[[Request, int, random.Random], float] | None = None
    k: int = K
    marks: tuple[Any, ...] = ()

    def draw_requests(self, rng: random.Random, n: int) -> list[Request]:
        return [self.draw_request(rng) for _ in range(n)]

    def simulate(
        self, requests: Sequence[Request], seed: int, *, arrivals: Sequence[float] | None = None,
        closed_k: int = 0, record_events: bool = False,
    ) -> WorldRun:
        rng = random.Random(seed)
        if self.kind == "BIRTH_DEATH":
            assert self.mu is not None
            disc: Any = _BirthDeath(self.mu)
            works = [0.0] * len(requests)
        elif self.kind == "FROZEN":
            assert self.draw_s is not None
            disc = _Frozen(self.draw_s, requests)
            works = [0.0] * len(requests)
        else:
            assert self.step is not None
            disc = _Dynamic(self.step)
            works = [self.work_of(r) for r in requests]
        return simulate_k_slots(disc, requests, works, rng, arrivals=arrivals, closed_k=closed_k, k=self.k,
                                record_events=record_events)

    def open_run(self, rho: float, n: int, seed: int, *, record_events: bool = False) -> WorldRun:
        """An empty-start open-loop run: Poisson at rho x lambda_cap, n requests, all drawn from ``seed``."""
        rng = random.Random(derive_seed(self.name, "open", rho, n, seed))
        arrivals = poisson_schedule(rng, rho * self.lambda_cap_rps, n)
        requests = self.draw_requests(rng, n)
        return self.simulate(requests, derive_seed(self.name, "sim", rho, n, seed), arrivals=arrivals,
                             record_events=record_events)

    def closed_run(self, k: int, n: int, seed: int, *, record_events: bool = False) -> WorldRun:
        rng = random.Random(derive_seed(self.name, "closed", k, n, seed))
        requests = self.draw_requests(rng, n)
        return self.simulate(requests, derive_seed(self.name, "sim-closed", k, n, seed), closed_k=k,
                             record_events=record_events)


def true_mu(world: World) -> tuple[float, ...] | None:
    """mu(c), c = 1..K, of W1, W3 and WP; ``None`` for W2."""
    return world.mu


def _mix1_moments(n: int = 400_000, seed: int = 12345) -> dict[str, float]:
    rng = random.Random(seed)
    reqs = [draw_mix1(rng) for _ in range(n)]
    lin = [W2_B1 * math.log1p(r.input_tokens) + W2_B2 * math.log1p(r.output_tokens) for r in reqs]
    return {
        "E_N": statistics.fmean(r.output_tokens for r in reqs),
        "E_L": statistics.fmean(r.input_tokens for r in reqs),
        "E_exp_lin": statistics.fmean(math.exp(v) for v in lin),
    }


def make_reference_worlds(moment_sample: int = 400_000) -> dict[str, World]:
    """W1, W2, W3 (E[w] and b0 from a fixed-seed moment sample of ``moment_sample`` requests)."""
    mom = _mix1_moments(moment_sample)
    ew = mom["E_N"] + KAPPA * mom["E_L"]
    mu = tuple(c / (tau(c) * ew) for c in range(1, K + 1))
    b0 = math.log(TAU1 * ew) - math.log(mom["E_exp_lin"]) - W2_SIGMA ** 2 / 2.0

    def w2_s(req: Request, c: int, rng: random.Random) -> float:
        return math.exp(b0 + W2_B1 * math.log1p(req.input_tokens) + W2_B2 * math.log1p(req.output_tokens)
                        + W2_B3 * math.log(c) + W2_SIGMA * rng.gauss(0.0, 1.0))

    def work(req: Request) -> float:
        return req.output_tokens + KAPPA * req.input_tokens

    # W2 has no birth-death truth; its lambda_cap is the all-busy rate K / E[S | C_adm = K].
    lcap_w2 = K / (TAU1 * ew * math.exp(W2_B3 * math.log(K)))
    return {
        "W1": World("W1", "BIRTH_DEATH", ew, mu[-1], mu, draw_mix1, work),
        "W2": World("W2", "FROZEN", ew, lcap_w2, None, draw_mix1, work, draw_s=w2_s),
        "W3": World("W3", "DYNAMIC", ew, mu[-1], mu, draw_mix1, work, step=tau),
    }


def load_wp_calibration(repo_dir: Path) -> list[tuple[int, int]]:
    """The (L, N) rows of ``world-cal-pilot2.json``, refused unless its SHA-256 is ``WP_CAL_SHA256``."""
    path = Path(repo_dir) / WP_CAL_PATH
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != WP_CAL_SHA256:
        raise ValueError(f"{path}: SHA-256 {sha} is not the pinned {WP_CAL_SHA256}")
    rows = json.loads(data)["rows"]
    out = [(int(length), int(n)) for length, n in rows]
    if not out or any(n < 1 or n > WP_OUTPUT_CAP or length < 1 for length, n in out):
        raise ValueError(f"{path}: rows must have L >= 1 and 1 <= N <= {WP_OUTPUT_CAP}")
    return out


def make_wp(repo_dir: Path, *, lambda_scale: float = 1.0) -> World:
    """The planning world WP. ``lambda_scale`` rescales the time unit only (the 3B world is the 7B world at
    the 3B lambda_cap, record 1 §5a); rho, C_adm and Q_adm laws do not depend on it."""
    rows = load_wp_calibration(repo_dir)
    reqs = tuple(Request(input_tokens=length, max_tokens=WP_OUTPUT_CAP, output_tokens=n) for length, n in rows)

    def work(req: Request) -> float:
        return req.output_tokens + WP_PREFILL_TOK[wp_mark(req.input_tokens)]

    ework = statistics.fmean(work(r) for r in reqs)

    def step(n: int) -> float:
        return wp_tpot(n) / lambda_scale

    mu = tuple(c / (ework * step(c)) for c in range(1, K + 1))

    def draw(rng: random.Random) -> Request:
        return reqs[rng.randrange(len(reqs))]

    return World("WP", "DYNAMIC", ework, mu[-1], mu, draw, work, step=step, marks=reqs)


# --- WP's DEV design after record 1 of 2026-12-07 ------------------------------------------------------
@dataclass(frozen=True)
class DevRun:
    model_id: str
    stage: str
    cell_id: str
    split: str
    seed: int
    n: int
    rho: float | None = None  # open loop (POISSON_RHO)
    closed_k: int | None = None  # closed loop / sequential

    @property
    def run_id(self) -> str:
        return f"{self.model_id}-{self.stage}-{self.cell_id}-{self.split}-{self.seed}"


def _dev_runs() -> tuple[DevRun, ...]:
    runs: list[DevRun] = []
    train = (11, 29)
    for k in (1, 2, 4, 8, 12, 16):
        for s in train:
            runs.append(DevRun("main7b", "CL-MIX1", f"K{k:02d}", "TRAIN", s, 10_000 if k == 16 else 1000, closed_k=k))
    for rho, n in ((0.20, 1000), (0.40, 2000), (0.75, 2000), (0.92, 2000)):
        for s in train:
            runs.append(DevRun("main7b", "OPEN-DEV", f"RHO{round(rho * 100):03d}", "TRAIN", s, n, rho=rho))
    for rho in (0.40, 0.75, 0.92):
        for s in (47, 61, 79):
            runs.append(DevRun("main7b", "OPEN-DEV", f"RHO{round(rho * 100):03d}", "SELECTION", s, 2000, rho=rho))
    for k in (1, 2, 4, 8, 12, 16):
        for s in train:
            runs.append(DevRun("external3b", "CL-MIX1-3B", f"K{k:02d}", "TRAIN", s, 1000, closed_k=k))
    for rho, n in ((0.20, 1500), (0.40, 2000), (0.75, 2000), (0.85, 2000)):
        for s in train:
            runs.append(DevRun("external3b", "OPEN-DEV-3B", f"RHO{round(rho * 100):03d}", "TRAIN", s, n, rho=rho))
    return tuple(runs)


# NATURAL_EOS TRAIN runs of both models and the 9 OPEN-DEV SELECTION runs of main7b (the runs that feed
# the kernel fit, the F3 support count and the mean-preservation check). E1 (FIXED_LENGTH, S0 only) and
# the CL-MIX1 SELECTION runs (never in the family selection, b4 §8 point 2) are not simulated.
WP_DEV_RUNS: Final = _dev_runs()


def dev_rows(world: World, run: DevRun, *, replication: int) -> list[dict[str, Any]]:
    """The completed NATURAL_EOS rows of one simulated DEV run, in the fields the kernel fit and the
    support count read (``service_model.fit_service``, ``wp5_gates.g3_support``)."""
    seed = derive_seed("WP-DEV", replication, run.run_id)
    if run.rho is not None:
        wr = world.open_run(run.rho, run.n, seed)
    else:
        assert run.closed_k is not None
        wr = world.closed_run(run.closed_k, run.n, seed)
    rows = []
    for i, req in enumerate(wr.requests):
        rows.append({
            "run_id": run.run_id, "model_id": run.model_id, "stage": run.stage, "cell_id": run.cell_id,
            "split": run.split, "seed": run.seed, "rho_target": run.rho,
            "generation_mode": "NATURAL_EOS", "completed": True, "state_qualified": True,
            "input_tokens": req.input_tokens, "max_tokens": req.max_tokens, "output_tokens": req.output_tokens,
            "c_adm": wr.c_adm[i], "q_adm": wr.q_adm[i], "service_s": wr.finish[i] - wr.admit[i],
        })
    return rows


def planning_world_summary(world: World) -> dict[str, Any]:
    return {"name": world.name, "K": world.k, "E_work_tokens": world.mean_work, "mu": list(world.mu or ()),
            "lambda_cap_rps": world.lambda_cap_rps, "rows": len(world.marks)}


def read_planning_full(repo_dir: Path) -> Mapping[str, Any]:
    return json.loads((Path(repo_dir) / WP_PLANNING_FULL_PATH).read_text(encoding="utf-8"))
