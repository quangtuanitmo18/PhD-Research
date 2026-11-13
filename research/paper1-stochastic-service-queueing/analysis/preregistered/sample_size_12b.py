"""Task 12b completions per run for isolated cells (signed amendment R1-R9, 2026-11-13).

Rule source: ``docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md`` (pinned by
:data:`SIGNED_RECORD_SHA256`). Summary of what this module computes:

- R2: per source pilot cell (P02-P05), FIXED_LENGTH S of both pilot runs (seeds 11, 47), each
  divided by its own run median, pooled.
- R3: for each n in :data:`CANDIDATE_N`, ``K`` seeded draws of size n; p99 by Hyndman-Fan type 7;
  relative half-width = (q0.975 - q0.025) / 2 of the K estimates over the source p99. (a)
  nonparametric resampling, (b) lognormal MLE; the larger is used.
- R4: if |lag-1 autocorrelation| > 0.2 in a source run, the used value is multiplied by
  sqrt((1 + r) / (1 - r)), r = the lag-1 value with the largest absolute value.
- R1/R5: n = smallest candidate with used value <= 10 %, else 2,000 with ``fallback``; seed 11 is
  listed at 2,000 in every cell (tail anchor).
- R6: between-run CV corrected for within-run noise, per (cell, mode) and pooled; reported only.
- R7: target cell -> source pilot cell mapping.
- R8: NATURAL_EOS 10 % repeat subset per (cell, split), stratified by family, seed 20261113.

Interpretations fixed here (not stated in the record): usable rows are ``COMPLETED`` with a
numeric S, and FIXED_LENGTH rows must also have ``fixed_length_achieved`` true; completion order
within a run is the attempt index (all isolated cells are SEQUENTIAL with concurrency 1); R6
uses the pooled mean of squared CVs (df = rows with two runs); S01/S02 are NATURAL_EOS only, so
R1 does not apply to them; R3(b) divides by the fitted lognormal's p99 (its own "source
distribution"), R3(a) by the empirical p99; R4 is applied as written, so a dominant negative
lag-1 value gives a factor below 1; R8 rounds 10 % half up; R8 subsets for FINAL splits are drawn
from FINAL prompt ids in the slice manifest (design metadata, no measurement is read).

Pure Python (the project ``.venv`` has no numpy). Reads pilot TRAIN and SELECTION rows only
(R9); FINAL is refused by :mod:`analysis.preregistered.campaign_rows`.
"""

from __future__ import annotations

import hashlib
import math
import random
import statistics
import tomllib
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

RULES_RECORD: Final = "docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md"
SIGNED_RECORD_SHA256: Final = "e8e70c7f23bbbc8d4ecf7a2211da821603800b98e1c8ce19b93b5fc15e2855ed"
SCHEMA: Final = "p1a-sample-sizes-12b-v1"
CANDIDATE_N: Final = (300, 500, 1000, 2000)
TARGET_HALF_WIDTH: Final = 0.10
K_DRAWS: Final = 2000
SEED: Final = 20261113
RHO_TRIGGER: Final = 0.2
REPEAT_SHARE: Final = 0.10
TAIL_ANCHOR_SEED: Final = 11
TAIL_ANCHOR_N: Final = 2000
SOURCE_CELLS: Final = ("P02", "P03", "P04", "P05")
PILOT_SEEDS: Final = (11, 47)
FIXED_MAPPING: Final = {"P01": "P02", "P06": "P05"}
P99: Final = 0.99
_Z99: Final = statistics.NormalDist().inv_cdf(P99)


class RecordMismatchError(ValueError):
    """The rules record on disk is not the signed one."""


def check_rules_record(path: Path) -> str:
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if digest != SIGNED_RECORD_SHA256:
        raise RecordMismatchError(
            f"{path}: SHA-256 {digest} is not the signed Task 12b amendment {SIGNED_RECORD_SHA256}"
        )
    return digest


# ------------------------------------------------------------------------------- statistics


def type7(sorted_values: Sequence[float], q: float) -> float:
    """Hyndman-Fan type 7 quantile of an already sorted sequence."""
    n = len(sorted_values)
    if n == 0:
        raise ValueError("empty sample")
    if n == 1:
        return float(sorted_values[0])
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return float(sorted_values[lo] + (pos - lo) * (sorted_values[hi] - sorted_values[lo]))


def lag1_autocorrelation(values: Sequence[float]) -> float:
    n = len(values)
    if n < 3:
        raise ValueError("lag-1 autocorrelation needs at least 3 values")
    mean = math.fsum(values) / n
    den = math.fsum((v - mean) ** 2 for v in values)
    if den == 0:
        return 0.0
    num = math.fsum((values[i] - mean) * (values[i + 1] - mean) for i in range(n - 1))
    return num / den


def normalise_runs(runs: Mapping[str, Sequence[float]]) -> list[float]:
    """R2: each run's S divided by that run's median, pooled (run order sorted by id)."""
    pooled: list[float] = []
    for run_id in sorted(runs):
        values = runs[run_id]
        med = statistics.median(values)
        if not med > 0:
            raise ValueError(f"{run_id}: run median S must be > 0")
        pooled.extend(v / med for v in values)
    return pooled


def lognormal_mle(values: Sequence[float]) -> tuple[float, float]:
    logs = [math.log(v) for v in values]
    mu = math.fsum(logs) / len(logs)
    sigma = math.sqrt(math.fsum((x - mu) ** 2 for x in logs) / len(logs))
    return mu, sigma


def _rng(*parts: object) -> random.Random:
    return random.Random("|".join(str(p) for p in (SEED, *parts)))


def projected_half_width(
    source: Sequence[float], n: int, *, method: str, k: int = K_DRAWS, stream: str = ""
) -> float:
    """R3: relative 95 % half-width of the type-7 p99 estimator at sample size n."""
    rng = _rng(stream, n, method)
    estimates: list[float] = []
    if method == "nonparametric":
        pool = list(source)
        reference = type7(sorted(pool), P99)
        for _ in range(k):
            estimates.append(type7(sorted(rng.choices(pool, k=n)), P99))
    elif method == "lognormal":
        mu, sigma = lognormal_mle(source)
        reference = math.exp(mu + _Z99 * sigma)
        for _ in range(k):
            estimates.append(type7(sorted(rng.lognormvariate(mu, sigma) for _ in range(n)), P99))
    else:
        raise ValueError(f"unknown method {method!r}")
    estimates.sort()
    return (type7(estimates, 0.975) - type7(estimates, 0.025)) / 2.0 / reference


def ar1_factor(rhos: Sequence[float]) -> tuple[float, float | None]:
    """R4: (factor, rho used); factor 1 when no |rho| exceeds the trigger."""
    if not rhos:
        return 1.0, None
    rho = max(rhos, key=abs)
    if abs(rho) <= RHO_TRIGGER:
        return 1.0, None
    return math.sqrt((1 + rho) / (1 - rho)), rho


def project_source(
    runs: Mapping[str, Sequence[float]], *, k: int = K_DRAWS, stream: str = "",
    candidates: Sequence[int] = CANDIDATE_N,
) -> dict[str, object]:
    """R2-R4 for one source cell: per n, (a), (b), used value after R4."""
    source = normalise_runs(runs)
    rhos = {run_id: lag1_autocorrelation(v) for run_id, v in sorted(runs.items())}
    factor, rho_used = ar1_factor(list(rhos.values()))
    per_n = {}
    for n in candidates:
        a = projected_half_width(source, n, method="nonparametric", k=k, stream=stream)
        b = projected_half_width(source, n, method="lognormal", k=k, stream=stream)
        per_n[str(n)] = {"nonparametric": a, "lognormal": b, "used": max(a, b) * factor}
    return {
        "source_size": len(source),
        "lag1": rhos,
        "ar1_factor": factor,
        "ar1_rho_used": rho_used,
        "projection": per_n,
    }


def choose_n(projection: Mapping[str, Mapping[str, float]]) -> dict[str, object]:
    """R1/R5."""
    for n in CANDIDATE_N:
        if projection[str(n)]["used"] <= TARGET_HALF_WIDTH:
            return {"n": n, "fallback": False, "shortfall": None}
    last = projection[str(CANDIDATE_N[-1])]["used"]
    return {"n": CANDIDATE_N[-1], "fallback": True, "shortfall": last - TARGET_HALF_WIDTH}


def between_run(runs: Mapping[str, Sequence[float]]) -> dict[str, object]:
    """R6 for one (cell, mode): corrected between-run CV (method of moments)."""
    if len(runs) < 2:
        return {"runs": len(runs), "cv_between": None, "cv_within": None}
    means = [statistics.fmean(v) for v in runs.values()]
    var_means = statistics.variance(means)
    noise = statistics.fmean(statistics.variance(v) / len(v) for v in runs.values())
    sigma_b2 = max(0.0, var_means - noise)
    grand = statistics.fmean(means)
    cv_w = statistics.fmean(statistics.stdev(v) / statistics.fmean(v) for v in runs.values())
    return {"runs": len(runs), "cv_between": math.sqrt(sigma_b2) / grand, "cv_within": cv_w}


def pooled_between(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    usable = [r["cv_between"] for r in rows if r.get("cv_between") is not None]
    if not usable:
        return {"cv_between_pooled": None, "df": 0}
    return {
        "cv_between_pooled": math.sqrt(statistics.fmean(c * c for c in usable)),  # type: ignore[operator]
        "df": len(usable),
    }


# ------------------------------------------------------------------------------- R7 and R8


def source_mapping(
    targets: Mapping[str, tuple[int, int]], sources: Mapping[str, tuple[int, int]]
) -> dict[str, str]:
    """R7: fixed P01 -> P02, P06 -> P05; sources map to themselves; others by (log L, log M)."""
    out: dict[str, str] = {}
    for cell, (L, M) in sorted(targets.items()):
        if cell in FIXED_MAPPING:
            out[cell] = FIXED_MAPPING[cell]
        elif cell in sources:
            out[cell] = cell
        else:
            out[cell] = min(
                sources,
                key=lambda s: (
                    round(math.hypot(math.log(L / sources[s][0]), math.log(M / sources[s][1])), 12),
                    -sources[s][0],
                ),
            )
    return out


def repeat_subset(
    ids_by_family: Mapping[str, Sequence[str]], *, cell: str, split: str
) -> dict[str, list[str]]:
    """R8: 10 % (>= 1) of the cell's prompts, stratified by family, largest remainder."""
    families = sorted(f for f, ids in ids_by_family.items() if ids)
    total_prompts = sum(len(ids_by_family[f]) for f in families)
    if total_prompts == 0:
        raise ValueError(f"{cell}|{split}: no prompts")
    total = max(1, math.floor(REPEAT_SHARE * total_prompts + 0.5))
    quotas = {f: total * len(ids_by_family[f]) / total_prompts for f in families}
    alloc = {f: math.floor(q) for f, q in quotas.items()}
    order = sorted(families, key=lambda f: (-(quotas[f] - alloc[f]), f))
    for f in order[: total - sum(alloc.values())]:
        alloc[f] += 1
    return {
        f: sorted(_rng("R8", cell, split, f).sample(sorted(ids_by_family[f]), alloc[f]))
        for f in families
    }


# ------------------------------------------------------------------------------- inputs


@dataclass(frozen=True, slots=True)
class CellSpec:
    cell_id: str
    L: int
    M: int
    modes: tuple[str, ...]
    family_mix: str | None
    splits: tuple[str, ...]


def isolated_cells(config_path: Path) -> dict[str, CellSpec]:
    """SEQUENTIAL E1/E5 cells of a v3 campaign config."""
    with Path(config_path).open("rb") as handle:
        cfg = tomllib.load(handle)
    out = {}
    for cell in cfg.get("cells", []):
        if cell.get("arrival_mode") != "SEQUENTIAL" or cell.get("stage") not in ("E1", "E5"):
            continue
        out[cell["cell_id"]] = CellSpec(
            cell_id=cell["cell_id"],
            L=int(cell["input_tokens"]),
            M=int(cell["output_max_tokens"]),
            modes=tuple(cell["generation_modes"]),
            family_mix=cell.get("family_mix"),
            splits=tuple(sorted(set(cell.get("seed_splits", {}).values()))),
        )
    return out


def usable_s(rows) -> dict[tuple[str, str], dict[str, list[float]]]:
    """(cell, mode) -> run id -> S in attempt order, usable rows only."""
    out: dict[tuple[str, str], dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for r in sorted(rows, key=lambda r: (r.run_id, r.attempt_index)):
        if r.request_status != "COMPLETED" or r.s_ms is None or not math.isfinite(r.s_ms):
            continue
        if r.generation_mode == "FIXED_LENGTH" and r.fixed_length_achieved is not True:
            continue
        out[(r.cell_id, r.generation_mode)][r.run_id].append(float(r.s_ms))
    return {k: dict(v) for k, v in out.items()}


def compute(
    *, s_by_cell: Mapping[tuple[str, str], Mapping[str, Sequence[float]]],
    targets: Mapping[str, CellSpec], sources: Mapping[str, CellSpec],
    slice_cells: Mapping[tuple[str, int, str], Sequence[str]], k: int = K_DRAWS,
    run_seeds: Mapping[str, int] | None = None,
) -> dict[str, object]:
    variance_rows = []
    for (cell, mode), runs in sorted(s_by_cell.items()):
        variance_rows.append({"cell": cell, "mode": mode, **between_run(runs),
                              "n_completed": {r: len(v) for r, v in sorted(runs.items())}})
    projections = {}
    for cell in sorted(sources):
        runs = s_by_cell.get((cell, "FIXED_LENGTH"), {})
        seeds = sorted(run_seeds.get(r) for r in runs) if run_seeds is not None else None
        if len(runs) != len(PILOT_SEEDS) or (seeds is not None and seeds != sorted(PILOT_SEEDS)):
            raise ValueError(
                f"source cell {cell}: expected usable FIXED_LENGTH runs for seeds {list(PILOT_SEEDS)}, "
                f"got {len(runs)} run(s) with seeds {seeds}"
            )
        projections[cell] = project_source(runs, k=k, stream=cell)
    fixed_targets = {c: (s.L, s.M) for c, s in targets.items() if "FIXED_LENGTH" in s.modes}
    mapping = source_mapping(fixed_targets, {c: (s.L, s.M) for c, s in sources.items()})
    per_cell = {}
    for cell, src in sorted(mapping.items()):
        decision = choose_n(projections[src]["projection"])  # type: ignore[index]
        per_cell[cell] = {"source": src, **decision, "tail_anchor": {"seed": TAIL_ANCHOR_SEED, "n": TAIL_ANCHOR_N}}
    repeats = {}
    for cell, spec in sorted(targets.items()):
        if "NATURAL_EOS" not in spec.modes:
            continue
        for split in spec.splits:
            ids = {f: list(v) for (f, L, s), v in slice_cells.items() if L == spec.L and s == split}
            repeats[f"{cell}|{split}"] = repeat_subset(ids, cell=cell, split=split)
    return {
        "variance_components": variance_rows,
        "between_run_pooled": pooled_between(variance_rows),
        "source_projections": projections,
        "fixed_length_n": per_cell,
        "natural_eos_repeat_subsets": repeats,
    }


# ------------------------------------------------------------------------------- run + CLI

CODE_PATHS: Final = ("analysis/preregistered", "analysis/workload")


def _code_state(repo_root: Path) -> dict:
    from analysis.workload.provenance import code_state

    state = code_state(repo_root, CODE_PATHS)
    if state["dirty"]:
        raise RuntimeError(f"code paths {list(CODE_PATHS)} are dirty; commit before running")
    return state


def run(
    *, pilot_campaign: Path, asset_root: Path, slice_dir: Path, pilot_config: Path,
    main_config: Path, receipt: Path, rules_record: Path, repo_root: Path, out_path: Path,
    k: int = K_DRAWS, argv: Sequence[str] = (),
) -> dict[str, object]:
    from analysis.preregistered.campaign_rows import check_receipt, load_rows
    from analysis.workload.partition import _canonical
    from paper1.nvidia_raw_evidence import write_once
    from paper1.nvidia_workload import load_slice_assets

    check_rules_record(rules_record)
    if Path(out_path).exists() or Path(out_path).is_symlink():
        raise FileExistsError(f"{out_path} exists; outputs are written once")
    with Path(pilot_config).open("rb") as handle:
        pilot_campaign_id = tomllib.load(handle)["campaign_id"]
    receipt_sha = check_receipt(receipt, pilot_campaign, pilot_campaign_id)
    state = _code_state(repo_root)
    sources = {c: s for c, s in isolated_cells(pilot_config).items() if c in SOURCE_CELLS}
    if sorted(sources) != list(SOURCE_CELLS):
        raise ValueError(f"pilot config lacks source cells; found {sorted(sources)}")
    targets = {c: s for c, s in isolated_cells(main_config).items() if s.cell_id[0] in "PHS"}
    loaded = load_rows(
        pilot_campaign, asset_root, splits=["TRAIN", "SELECTION"],
        run_filter=lambda e: e.get("stage") == "E1" and int(e["replicate_seed"]) in PILOT_SEEDS,
    )
    rows = [r for r in loaded.rows if r.cell_id in SOURCE_CELLS]
    result = compute(
        s_by_cell=usable_s(rows), targets=targets, sources=sources,
        slice_cells=load_slice_assets(slice_dir).cells(), k=k,
        run_seeds={r.run_id: r.seed for r in rows},
    )
    body = {
        "schema_version": SCHEMA,
        "rules_record": RULES_RECORD,
        "rules_record_sha256": SIGNED_RECORD_SHA256,
        "inputs": {
            "pilot_ledger_sha256": hashlib.sha256(
                (Path(pilot_campaign) / "manifest" / "campaign-ledger.json").read_bytes()
            ).hexdigest(),
            "pilot_campaign_id": pilot_campaign_id,
            "verify_copy_receipt_sha256": receipt_sha,
            "asset_manifest_sha256": loaded.asset_manifest_sha256,
            "inventory_sha256": loaded.inventory_sha256,
            "slice_manifest_sha256": hashlib.sha256((Path(slice_dir) / "slice-manifest.json").read_bytes()).hexdigest(),
            "pilot_config_sha256": hashlib.sha256(Path(pilot_config).read_bytes()).hexdigest(),
            "main_config_sha256": hashlib.sha256(Path(main_config).read_bytes()).hexdigest(),
            "argv": list(argv),
            "runs_used": loaded.used_runs,
            "runs_excluded": loaded.excluded,
            "rows_read": len(rows),
            "k_draws": k,
            "seed": SEED,
        },
        "code_state": state,
        **result,
    }
    write_once(Path(out_path), _canonical(body))
    return body


def markdown(body: Mapping[str, object]) -> str:
    lines = ["| Cell | Mode | n completed | Within-run CV | Between-run CV (corrected) |", "|---|---|---|---|---|"]
    for r in body["variance_components"]:  # type: ignore[union-attr]
        cvb = "n/a" if r["cv_between"] is None else f"{r['cv_between']:.4f}"
        cvw = "n/a" if r["cv_within"] is None else f"{r['cv_within']:.4f}"
        lines.append(f"| {r['cell']} | {r['mode']} | {r['n_completed']} | {cvw} | {cvb} |")
    pooled = body["between_run_pooled"]
    lines += ["", f"Pooled between-run CV: {pooled['cv_between_pooled']}, df {pooled['df']} (reported only, R6)", ""]  # type: ignore[index]
    lines += ["| Cell | Source | Half-width at 300 / 500 / 1000 / 2000 (np / ln / used) | n | Fallback |", "|---|---|---|---|---|"]
    for cell, d in body["fixed_length_n"].items():  # type: ignore[union-attr]
        proj = body["source_projections"][d["source"]]["projection"]  # type: ignore[index]
        cells = "; ".join(
            f"{proj[str(n)]['nonparametric']:.4f} / {proj[str(n)]['lognormal']:.4f} / {proj[str(n)]['used']:.4f}"
            for n in CANDIDATE_N
        )
        lines.append(f"| {cell} | {d['source']} | {cells} | {d['n']} | {d['fallback']} |")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="python -m analysis.preregistered.sample_size_12b")
    for flag in ("--pilot-campaign", "--asset-root", "--slice-dir", "--pilot-config", "--main-config",
                 "--receipt", "--rules-record", "--repo-root", "--out"):
        parser.add_argument(flag, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        body = run(
            pilot_campaign=args.pilot_campaign, asset_root=args.asset_root, slice_dir=args.slice_dir,
            pilot_config=args.pilot_config, main_config=args.main_config, receipt=args.receipt,
            rules_record=args.rules_record, repo_root=args.repo_root, out_path=args.out,
            argv=list(argv) if argv is not None else sys.argv[1:],
        )
    except RecordMismatchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(markdown(body))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
