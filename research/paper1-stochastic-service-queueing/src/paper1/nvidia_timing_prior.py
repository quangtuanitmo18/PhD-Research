"""Timing prior for the run-limits rules L2 and L6 (signed run-limits record).

The prior is the expected time per request of each cell, read from an EARLIER campaign's export
archive. It uses warm-up data only: the COMPLETED warm-up dispatch latencies, and, for a cell that
has only failed runs, the median service time of the windows in its failure artifacts. It never
opens measurement data (``observations.json``, ``bundle.json``, ``evidence/*``, ``sealed-final/*``).
"""

from __future__ import annotations

import json
import re
import statistics
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from paper1.nvidia_campaign import verify_archive_against_sums

# v2: each cell records the output cap in force when it was measured (B4 guard, 2026-11-25).
SCHEMA_VERSION = "paper1-nvidia-timing-prior-v2"

LEDGER_MEMBER = "manifest/campaign-ledger.json"
PREFLIGHT_MEMBER = "preflight.json"
_WARMUP_RE = re.compile(r"^raw/([^/]+)/warmup-evidence\.json$")
_FAILURE_RE = re.compile(r"^raw/([^/]+)/failure-artifact\.json$")
_TOML_RE = re.compile(r"^manifest/([^/]+)\.toml$")
# Workload rows (ids and token counts, no prompt text): only run_id and output_tokens_max are read from
# them, to derive the output caps of a workload cell (B4 guard, 2026-11-25). Never printed or stored.
WORKLOAD_ROW_MEMBERS = (
    "workload/workloads/measurement-closed-inventory.jsonl",
    "workload/workloads/measurement-open-skeleton.jsonl",
    "workload/workloads/warmup-closed-inventory.jsonl",
    "workload/workloads/warmup-open-skeleton.jsonl",
)

# Predicates over archive member names; run ids and the campaign id vary, so these are patterns.
# Any member that matches none of them is never opened. The raw/ copy of warm-up evidence is used
# (the runs/ copy would double count).
TIMING_PRIOR_ALLOWED_MEMBERS = (
    _WARMUP_RE.pattern,
    _FAILURE_RE.pattern,
    "^" + re.escape(LEDGER_MEMBER) + "$",
    _TOML_RE.pattern,
    "^" + re.escape(PREFLIGHT_MEMBER) + "$",
    *("^" + re.escape(m) + "$" for m in WORKLOAD_ROW_MEMBERS),
)


def is_allowed_member(name: str) -> bool:
    return any(re.match(p, name) for p in TIMING_PRIOR_ALLOWED_MEMBERS)


def preflight_gpu_name(preflight: Any) -> str | None:
    """The GPU name of a preflight report: ``evidence.gpu_name``, else top-level ``gpu_name``.

    Ruling R11: the one lookup shared by the timing-prior producer and the freeze consumer, so the
    two names are compared as exact strings read the same way.
    """
    if not isinstance(preflight, dict):
        return None
    evidence = preflight.get("evidence")
    gpu_name = (evidence.get("gpu_name") if isinstance(evidence, dict) else None) or preflight.get("gpu_name")
    return gpu_name if isinstance(gpu_name, str) and gpu_name else None


def _median_or_none(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _collect_workload_caps(data: bytes, out: dict[str, set[int]]) -> None:
    """Add ``output_tokens_max`` per ``run_id`` of one workload JSONL member; reads no other field."""
    for line in data.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        run_id, cap = row.get("run_id"), row.get("output_tokens_max")
        if isinstance(run_id, str) and isinstance(cap, int) and not isinstance(cap, bool):
            out.setdefault(run_id, set()).add(cap)


def build_timing_prior(archive: Path, sums: Path) -> dict[str, Any]:
    """Build the timing prior from an export archive after checking it against its SHA256SUMS.

    This verifies the archive digest only. The full inventory and ledger check is the CLI's job
    (``verify_campaign_copy``); library callers must run that first.
    """
    from paper1.nvidia_contract import expand_runs, load_campaign

    archive = Path(archive)
    archive_sha = verify_archive_against_sums(archive, sums)

    warmup: dict[str, bytes] = {}
    failure: dict[str, bytes] = {}
    toml_members: dict[str, bytes] = {}
    ledger_bytes: bytes | None = None
    preflight_bytes: bytes | None = None
    workload_caps_by_run: dict[str, set[int]] = {}
    with tarfile.open(archive, "r:") as tf:
        for member in tf.getmembers():  # headers only
            name = member.name
            if not member.isfile() or not is_allowed_member(name):
                continue
            handle = tf.extractfile(member)
            if handle is None:
                raise ValueError(f"unable to read archive member: {name!r}")
            data = handle.read()
            if name in WORKLOAD_ROW_MEMBERS:
                _collect_workload_caps(data, workload_caps_by_run)
                continue
            if (m := _WARMUP_RE.match(name)) is not None:
                warmup[m.group(1)] = data
            elif (m := _FAILURE_RE.match(name)) is not None:
                failure[m.group(1)] = data
            elif name == LEDGER_MEMBER:
                ledger_bytes = data
            elif name == PREFLIGHT_MEMBER:
                preflight_bytes = data
            elif (m := _TOML_RE.match(name)) is not None:
                toml_members[m.group(1)] = data

    if ledger_bytes is None:
        raise ValueError(f"archive missing {LEDGER_MEMBER}")
    if preflight_bytes is None:
        raise ValueError(f"archive missing {PREFLIGHT_MEMBER}")
    ledger = json.loads(ledger_bytes)
    campaign_id = str(ledger.get("campaign_id", ""))
    if campaign_id not in toml_members:
        raise ValueError(f"archive missing manifest/{campaign_id}.toml")

    gpu_name = preflight_gpu_name(json.loads(preflight_bytes))
    if gpu_name is None:
        raise ValueError("preflight.json has no gpu_name")

    # run_id -> (model, stage, cell, concurrency) from the archived campaign TOML, never from run ids.
    with tempfile.TemporaryDirectory() as tmp:
        toml_path = Path(tmp) / f"{campaign_id}.toml"
        toml_path.write_bytes(toml_members[campaign_id])
        plans = {str(r.run_id): r for r in expand_runs(load_campaign(toml_path))}

    def key_of(run_id: str) -> tuple[str, Any]:
        plan = plans.get(run_id)
        if plan is None:
            raise ValueError(f"run {run_id!r} is not in the archived campaign TOML")
        return f"{plan.model_id}/{plan.stage}/{plan.cell_id}", plan

    cell_runs: dict[tuple[str, str, str], list[str]] = {}
    for rid, pl in plans.items():
        cell_runs.setdefault((str(pl.model_id), str(pl.stage), str(pl.cell_id)), []).append(rid)

    def _cap_of(plan: Any) -> Any:
        if plan.output_max_tokens is not None:
            return int(plan.output_max_tokens)
        # A workload cell: the caps its requests were frozen with, from the archived workload rows
        # (never from the MIX marks in code, which may have changed since).
        caps: set[int] = set()
        for rid in cell_runs[(str(plan.model_id), str(plan.stage), str(plan.cell_id))]:
            caps |= workload_caps_by_run.get(rid, set())
        if not caps:
            raise ValueError(
                f"TIMING_PRIOR_NO_WORKLOAD_ROWS: the archive has no workload rows for cell "
                f"{plan.model_id}/{plan.stage}/{plan.cell_id} (run {plan.run_id!r}); cannot derive its output cap"
            )
        return sorted(caps)

    def _same_cap(key: str, cell: dict[str, Any], plan: Any) -> None:
        if cell["cap"] != _cap_of(plan):
            raise ValueError(f"cell {key!r} has runs with different output caps in the archived campaign TOML")

    pooled: dict[str, dict[str, Any]] = {}
    for run_id, raw in sorted(warmup.items()):
        key, plan = key_of(run_id)
        obs = json.loads(raw).get("warmup_evidence", {}).get("dispatch_observations") or []
        lat = [float(o["latency_ms"]) for o in obs if o.get("status") == "COMPLETED"]
        if not lat:
            continue
        cell = pooled.setdefault(key, {"lat": [], "runs": 0, "conc": int(plan.client_concurrency or 0),
                                            "cap": _cap_of(plan)})
        _same_cap(key, cell, plan)
        cell["lat"].extend(lat)
        cell["runs"] += 1

    failed: dict[str, dict[str, Any]] = {}
    for run_id, raw in sorted(failure.items()):
        key, plan = key_of(run_id)
        windows = (json.loads(raw).get("detail") or {}).get("windows") or []
        medians = [float(w["median_service_ms"]) for w in windows if w.get("median_service_ms") is not None]
        if not medians:
            continue
        cell = failed.setdefault(key, {"med": [], "n": 0, "runs": 0, "conc": int(plan.client_concurrency or 0),
                                                 "cap": _cap_of(plan)})
        _same_cap(key, cell, plan)
        cell["med"].extend(medians)
        cell["n"] += sum(int(w.get("completions") or 0) for w in windows)
        cell["runs"] += 1

    cells: dict[str, dict[str, Any]] = {}
    for key, c in sorted(pooled.items()):
        cells[key] = {
            "median_latency_s": float(_median_or_none(c["lat"])) / 1000.0,
            "n_requests": len(c["lat"]),
            "n_runs": c["runs"],
            "concurrency": c["conc"],
            "output_max_tokens": c["cap"],
            "source": "WARMUP_DISPATCH",
        }
    for key, c in sorted(failed.items()):
        if key in cells:
            continue
        cells[key] = {
            "median_latency_s": max(c["med"]) / 1000.0,
            "n_requests": c["n"],
            "n_runs": c["runs"],
            "concurrency": c["conc"],
            "output_max_tokens": c["cap"],
            "source": "FAILURE_WINDOW",
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "source_archive_sha256": archive_sha,
        "campaign_id": campaign_id,
        "gpu_name": gpu_name,
        "cells": cells,
    }
