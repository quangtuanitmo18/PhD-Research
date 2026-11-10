"""Sealing entry point: signed acceptance rule (amendment B2), input cross-checks, content digest.

Authority: docs/decisions/2026-11-10-paper1-partition-acceptance-rule.md (A2, A3, C-1, C-3, C-4),
as amended by docs/decisions/2026-11-10-paper1-partition-balance-amendment.md (signed "Ky B2"):
R-a's 1 %-of-pool cap is replaced by the fixed-point cap c*, and assignment is hybrid-balanced.
Nothing here tunes shares, seeds or thresholds: a failed A2 or A3 raises. Offline only.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Final

import pyarrow as pa
import pyarrow.parquet as pq

from analysis.workload.near_dup import NEAR_DUP_PARAMS
from analysis.workload.partition import (
    ASSIGNMENT_METHOD,
    BALANCE_SMALL_MAX,
    PARTITION_SEED,
    PARTITION_SHARES,
    _canonical,
    balanced_assign,
    write_partition_manifests,
)
from analysis.workload.provenance import (
    WILDCHAT_REVISION,
    code_state,
    require_pinned_pyarrow,
    sha256_file,
)
from paper1.nvidia_raw_evidence import write_once

P1A_UNIT_CAP_FRACTION: Final = 0.01  # A3: a unit holds at most 1 % of P1A
SHARE_TOLERANCE: Final = 0.02
CAP_RULE: Final = "fixed-point: c <= floor(0.01*0.40*kept(c))"
REMEDY: Final = "B2"
_PROJECT_ROOT: Final = Path(__file__).resolve().parents[2]
ACCEPTANCE_REPORT_NAME: Final = "acceptance-report.json"
EXCLUDED_UNITS_NAME: Final = "excluded-units.json"
EXCLUDED_SCHEMA: Final = "pool-excluded-v1"
ACCEPTANCE_REPORT_SCHEMA: Final = "pool-acceptance-v2"


class AcceptanceError(ValueError):
    """A2 or A3 failed after the B2 cap; reports were written, no manifests."""


@dataclass(frozen=True)
class AcceptanceReport:
    total_units: int
    cap_units: int  # c* (fixed-point cap); partition units larger than this are excluded
    cap_rule: str
    assignment_method: str
    small_max: int
    excluded_partition_units: dict[str, int]  # partition_unit_id -> prompt-unit count (sorted keys)
    excluded_prompt_units: int
    realized_shares: dict[str, float]
    share_ok: bool  # True iff every acceptance check (A2 shares, A3 unit cap) passed
    failures: list[str]


def _p1a_cap_factor() -> Fraction:
    """0.01 * 0.40 as an exact fraction (1/250), from the constants via Fraction(str(x))."""
    return Fraction(str(P1A_UNIT_CAP_FRACTION)) * Fraction(str(dict(PARTITION_SHARES)["P1A"]))


def _floor_frac(factor: Fraction, n: int) -> int:
    return (factor.numerator * n) // factor.denominator


def fixed_point_cap(sizes: Iterable[int]) -> int:
    """Largest integer c in [0, max(sizes)] with c <= floor(0.01 * 0.40 * kept(c)) (amendment B2).

    kept(c) is the sum of sizes <= c. kept is a step function, so on each interval between
    consecutive distinct sizes the right-hand side is constant and the largest valid c there is
    min(interval end, floor(...)). The result equals a brute-force scan of c = 0..max(sizes) (the
    condition is not monotone in c, so this is the largest c, not the first failure). Empty -> 0.
    Exact integer arithmetic only.
    """
    counts = Counter(sizes)
    if any(s < 1 for s in counts):
        raise ValueError("partition-unit sizes must be >= 1")
    factor = _p1a_cap_factor()
    distinct = sorted(counts)
    best = 0  # c = 0 always holds (0 <= floor(f * kept(0)) = 0)
    kept = 0
    for i, size in enumerate(distinct):
        kept += size * counts[size]
        end = distinct[i + 1] - 1 if i + 1 < len(distinct) else size
        candidate = min(end, _floor_frac(factor, kept))
        if candidate >= size:
            best = candidate
    return best


def pool_content_digest(pool_path: Path) -> str:
    """SHA-256 over length-prefixed (unit_id, text) sorted by unit_id; independent of l_tokens/parquet bytes.

    Deviation from the brief's NUL/newline framing (fix round 1): that framing is not injective when
    texts contain NUL or newline; 8-byte big-endian length prefixes are.
    """
    table = pq.read_table(Path(pool_path), columns=["unit_id", "text"])
    pairs = sorted(zip(table.column("unit_id").to_pylist(), table.column("text").to_pylist(), strict=True))
    digest = hashlib.sha256()
    for unit_id, text in pairs:  # length-prefixed fields: the framing is injective
        ub, tb = unit_id.encode("utf-8"), text.encode("utf-8")
        digest.update(len(ub).to_bytes(8, "big") + ub + len(tb).to_bytes(8, "big") + tb)
    return digest.hexdigest()


def check_acceptance(
    unit_map: Mapping[str, str],
) -> tuple[AcceptanceReport, dict[str, str], dict[str, str]]:
    """Amendment B2: exclude units above c*, balanced assignment, then A2 (shares) and A3 (unit cap).

    Returns (report, kept unit_map, assignment partition_unit_id -> partition for kept units).
    """
    total = len(unit_map)
    sizes = Counter(unit_map.values())
    cap = fixed_point_cap(sizes.values())
    excluded = {pu: sizes[pu] for pu in sorted(sizes) if sizes[pu] > cap}
    kept = {u: pu for u, pu in unit_map.items() if pu not in excluded}
    kept_sizes = {pu: n for pu, n in sizes.items() if pu not in excluded}
    assignment = balanced_assign(kept_sizes)
    counts = dict.fromkeys((n for n, _ in PARTITION_SHARES), 0)
    for pu, part in assignment.items():
        counts[part] += kept_sizes[pu]
    failures: list[str] = []
    if not kept:
        shares = dict.fromkeys(counts, 0.0)
        failures.append("no prompt units remain after the c* exclusion")
    else:
        shares = {n: c / len(kept) for n, c in counts.items()}
        for name, target in PARTITION_SHARES:
            if abs(shares[name] - target) > SHARE_TOLERANCE + 1e-12:
                failures.append(
                    f"{name}: realized share {shares[name]:.6f} outside "
                    f"target {target:.2f} +/- {SHARE_TOLERANCE}"
                )
        p1a_count = counts["P1A"]
        p1a_cap = _floor_frac(Fraction(str(P1A_UNIT_CAP_FRACTION)), p1a_count)
        over = sum(1 for pu, part in assignment.items() if part == "P1A" and kept_sizes[pu] > p1a_cap)
        if over:
            failures.append(
                f"A3: {over} partition unit(s) assigned to P1A exceed the unit cap {p1a_cap} "
                f"= floor({P1A_UNIT_CAP_FRACTION} * {p1a_count} realized P1A prompt units)"
            )
    report = AcceptanceReport(
        total_units=total,
        cap_units=cap,
        cap_rule=CAP_RULE,
        assignment_method=ASSIGNMENT_METHOD,
        small_max=BALANCE_SMALL_MAX,
        excluded_partition_units=excluded,
        excluded_prompt_units=total - len(kept),
        realized_shares=shares,
        share_ok=not failures,
        failures=failures,
    )
    return report, kept, assignment


def _unique_violations(keys: list[str], pus: list[str]) -> int:
    seen: dict[str, set[str]] = {}
    for k, pu in zip(keys, pus, strict=True):
        seen.setdefault(k, set()).add(pu)
    return sum(1 for v in seen.values() if len(v) > 1)


def seal_partitions(
    pool_path: Path,
    clusters_path: Path,
    out_dir: Path,
    *,
    repo_root: Path | None = None,
) -> AcceptanceReport:
    """Validate the inputs, apply the signed acceptance rule and write the sealed partition set.

    Refuses to run unless ``analysis/workload`` is committed and clean in the git repository at
    ``repo_root`` (default: the project root); the commit is recorded as ``code_commit`` in
    ``pool-manifest.json``. Every input check, including the signed near-duplicate ``params`` and
    the WildChat ``source_revision``, runs before the first file is written.
    """
    require_pinned_pyarrow()
    state = code_state(_PROJECT_ROOT if repo_root is None else Path(repo_root))
    if state["dirty"]:
        raise RuntimeError(
            f"refusing to seal: {len(state['dirty'])} dirty path(s) under analysis/workload "
            "(uncommitted or untracked); commit the code first so the seal names its revision"
        )
    code_commit = state["commit"]
    pool_path, clusters_path, out_dir = Path(pool_path), Path(clusters_path), Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"refusing to seal into a non-empty directory: {out_dir}")

    pool_sha256 = sha256_file(pool_path)
    summary_path = clusters_path.parent / "clusters-summary.json"
    summary: dict[str, Any] = json.loads(summary_path.read_text(encoding="utf-8"))
    if summary.get("pool_sha256") != pool_sha256:
        raise ValueError(
            f"clusters-summary pool_sha256 {summary.get('pool_sha256')!r} != pool.parquet {pool_sha256}"
        )
    if summary.get("clusters_sha256") != sha256_file(clusters_path):
        raise ValueError(
            f"clusters-summary clusters_sha256 {summary.get('clusters_sha256')!r} "
            "does not match clusters.parquet"
        )
    pool_summary: dict[str, Any] = json.loads(
        (pool_path.parent / "pool-summary.json").read_text(encoding="utf-8")
    )
    if pool_summary.get("pool_sha256") != pool_sha256:
        raise ValueError(
            f"pool-summary pool_sha256 {pool_summary.get('pool_sha256')!r} does not match pool.parquet"
        )
    source_revision = pool_summary.get("source_revision")
    if source_revision != WILDCHAT_REVISION:
        raise ValueError(
            f"pool-summary source_revision {source_revision!r} is not the signed {WILDCHAT_REVISION}"
        )
    near_dup_params = summary.get("params")
    if _canonical(near_dup_params) != _canonical(dict(NEAR_DUP_PARAMS)):  # exact values and types
        raise ValueError(
            f"clusters-summary params {near_dup_params!r} are not the signed {dict(NEAR_DUP_PARAMS)!r}"
        )

    pool = pq.read_table(pool_path, columns=["unit_id", "user_key"]).to_pydict()
    clusters = pq.read_table(clusters_path, columns=["unit_id", "cluster_id", "partition_unit_id"]).to_pydict()
    pool_ids, cluster_ids = set(pool["unit_id"]), set(clusters["unit_id"])
    if len(pool_ids) != len(pool["unit_id"]) or len(cluster_ids) != len(clusters["unit_id"]):
        raise ValueError("duplicate unit_id in pool or clusters")
    if pool_ids != cluster_ids:
        raise ValueError(
            f"unit_id sets differ: {len(pool_ids - cluster_ids)} only in pool, "
            f"{len(cluster_ids - pool_ids)} only in clusters"
        )
    pu_of = dict(zip(clusters["unit_id"], clusters["partition_unit_id"], strict=True))
    user_bad = _unique_violations(pool["user_key"], [pu_of[u] for u in pool["unit_id"]])
    if user_bad:
        raise ValueError(f"{user_bad} user_key values map to more than one partition unit")
    cluster_bad = _unique_violations(clusters["cluster_id"], clusters["partition_unit_id"])
    if cluster_bad:
        raise ValueError(f"{cluster_bad} cluster_id values map to more than one partition unit")

    content_digest = pool_content_digest(pool_path)
    report, kept, assignment = check_acceptance(pu_of)

    excluded_ids = sorted(set(pu_of) - set(kept))
    report_body = {"schema_version": ACCEPTANCE_REPORT_SCHEMA, **asdict(report)}
    write_once(out_dir / ACCEPTANCE_REPORT_NAME, _canonical(report_body))
    write_once(
        out_dir / EXCLUDED_UNITS_NAME,
        _canonical({"schema_version": EXCLUDED_SCHEMA, "unit_ids": excluded_ids}),
    )
    if not report.share_ok:
        raise AcceptanceError("acceptance (A2/A3) failed: " + "; ".join(report.failures))

    write_partition_manifests(
        kept,
        out_dir,
        pool_sha256=pool_sha256,
        assignment=assignment,
        extra={
            "pool_content_digest": content_digest,
            "clusters_sha256": summary["clusters_sha256"],
            "near_dup_params": near_dup_params,
            "source_revision": source_revision,
            "code_commit": code_commit,
            "pyarrow_version": pa.__version__,
            "acceptance": {
                "remedy": REMEDY,
                "cap_rule": CAP_RULE,
                "cap_units": report.cap_units,
                "p1a_unit_cap_fraction": P1A_UNIT_CAP_FRACTION,
                "share_tolerance": SHARE_TOLERANCE,
                "excluded_prompt_units": report.excluded_prompt_units,
                "assignment": {
                    "method": ASSIGNMENT_METHOD,
                    "small_max": BALANCE_SMALL_MAX,
                    "seed": PARTITION_SEED,
                },
            },
        },
    )
    return report
