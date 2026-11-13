"""Ground truth of the rehearsal: a known output-length law and a known service law.

Nothing here is fitted. The analysis chain sees only rows drawn from this truth, so every number
it recovers can be compared with the value that generated it.

- Output length: per family F1..F5, a latent N* >= 1 with constant per-step stopping hazard
  ``h_f = 1 / mu_f`` (geometric, mean ``mu_f`` tokens), independent of the cap M; the observed
  N = min(N*, M). This matches the signed Gap 1 assumption that M is only a truncation point
  (``analysis.main.length_model._raw_hazard_features``).
- Service time S at isolation (c_adm = 1): ``eta = b0 + b1 * log1p(L) + b2 * log1p(N)``, the
  same feature form as ``analysis.main.service_model._feature_vector``. ``lognormal``: S has
  median ``exp(eta)`` and log-sd ``sigma``; ``gamma``: mean ``exp(eta)``, CV ``sigma``.
- Optional misspecification: with probability ``stall_prob`` S is multiplied by
  ``stall_factor`` (a tail no fitted family represents).
- The FINAL system is a single FIFO server with Poisson arrivals, so Q1-serial is the
  correctly specified queue abstraction when there is no stall.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Final

from analysis.workload.slice_p1a import MIX_MARKS, SLICE_FAMILIES

FAMILY_MEAN_TOKENS: Final = {"F1": 12.0, "F2": 40.0, "F3": 110.0, "F4": 250.0, "F5": 500.0}
MIX1_WEIGHTS: Final = dict.fromkeys(SLICE_FAMILIES, 0.2)
MIX2_WEIGHTS: Final = {"F1": 0.5, "F2": 0.0, "F3": 0.0, "F4": 0.0, "F5": 0.5}
MIX_WEIGHTS: Final = {"MIX1": MIX1_WEIGHTS, "MIX2": MIX2_WEIGHTS}


@dataclass(frozen=True)
class Truth:
    family: str = "lognormal"
    b0: float = -4.6
    b1: float = 0.06
    b2: float = 0.85
    sigma: float = 0.12
    stall_prob: float = 0.0
    stall_factor: float = 6.0
    mean_tokens: dict[str, float] = field(default_factory=lambda: dict(FAMILY_MEAN_TOKENS))

    def __post_init__(self) -> None:
        if self.family not in ("lognormal", "gamma"):
            raise ValueError(f"unsupported truth family {self.family!r}")

    # ---------------------------------------------------------------- length

    def hazard(self, family: str, cap: int) -> float:
        del cap  # the latent length does not depend on the cap
        return min(1.0, 1.0 / self.mean_tokens[family])

    def length_pmf(self, family: str, cap: int) -> list[float]:
        """P(N = n) for n = 0..cap (index 0 is 0)."""
        h = self.hazard(family, cap)
        pmf = [0.0] * (cap + 1)
        survive = 1.0
        for n in range(1, cap):
            pmf[n] = survive * h
            survive *= 1.0 - h
        pmf[cap] = survive
        return pmf

    def sample_length(self, family: str, cap: int, rng: random.Random) -> int:
        h = self.hazard(family, cap)
        n = 1
        while n < cap and rng.random() >= h:
            n += 1
        return n

    # ---------------------------------------------------------------- service

    def eta(self, input_tokens: int, n: int) -> float:
        return self.b0 + self.b1 * math.log1p(max(1, input_tokens)) + self.b2 * math.log1p(max(0, n))

    def sample_service(self, input_tokens: int, n: int, rng: random.Random) -> float:
        loc = math.exp(self.eta(input_tokens, n))
        if self.family == "lognormal":
            s = loc * math.exp(rng.gauss(0.0, self.sigma))
        else:
            k = 1.0 / self.sigma**2
            s = rng.gammavariate(k, loc / k)
        if self.stall_prob and rng.random() < self.stall_prob:
            s *= self.stall_factor
        return s

    def mean_service(self, input_tokens: int, n: int) -> float:
        loc = math.exp(self.eta(input_tokens, n))
        base = loc * math.exp(0.5 * self.sigma**2) if self.family == "lognormal" else loc
        return base * (1.0 + self.stall_prob * (self.stall_factor - 1.0))

    def mix_mean_service(self, workload: str, marks: tuple[tuple[int, int], ...] = MIX_MARKS) -> float:
        """E[S] of one request of a MIX workload: marks equally weighted, families by weight."""
        weights = MIX_WEIGHTS[workload]
        total = 0.0
        for L, cap in marks:
            for fam, w in weights.items():
                if w == 0.0:
                    continue
                pmf = self.length_pmf(fam, cap)
                total += (w / len(marks)) * math.fsum(
                    p * self.mean_service(L, n) for n, p in enumerate(pmf) if p > 0.0
                )
        return total

    def draw_request(
        self, workload: str, rng: random.Random, marks: tuple[tuple[int, int], ...] = MIX_MARKS
    ) -> tuple[int, int, str, int, float]:
        """(L, M, family, N, S) of one MIX request (marks equally weighted)."""
        L, cap = marks[rng.randrange(len(marks))]
        weights = MIX_WEIGHTS[workload]
        fams = [f for f in SLICE_FAMILIES if weights[f] > 0.0]
        fam = rng.choices(fams, weights=[weights[f] for f in fams], k=1)[0]
        n = self.sample_length(fam, cap, rng)
        return L, cap, fam, n, self.sample_service(L, n, rng)


def fifo(arrivals: list[float], services: list[float]) -> tuple[list[float], list[float]]:
    """Single-server FIFO from an empty start: (waits, totals)."""
    free_at = 0.0
    waits: list[float] = []
    totals: list[float] = []
    for a, s in zip(arrivals, services, strict=True):
        start = max(a, free_at)
        waits.append(start - a)
        free_at = start + s
        totals.append(free_at - a)
    return waits, totals


def pk_mean_wait(lam: float, es: float, es2: float) -> float:
    rho = lam * es
    if rho >= 1.0:
        raise ValueError("unstable")
    return lam * es2 / (2.0 * (1.0 - rho))
