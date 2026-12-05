"""Measurement-checks report of a campaign v4 tree (spec v4 item S8, acceptance criterion).

One row per check and run, and one row per campaign-level check. Every row has an ``outcome``
in ``PASS`` / ``FAIL`` / ``NOT_COMPUTED`` and a ``reason``; no check is ever left out: a run
that could not be read gets every row as ``NOT_COMPUTED`` with the cause, and the builder
raises if a run ends up without one of the checks of ``RUN_CHECKS``.

The numbers come from ``measurement_checks_v4`` (the signed criteria of DR-4 section 4); this
module only feeds them and maps their statuses to the three outcomes:

| status of the check | outcome | |
|---|---|---|
| ``PASS`` | ``PASS`` | |
| ``REPORTED`` (a check with no pass criterion) | ``PASS`` | computed and recorded |
| ``FAIL`` | ``FAIL`` | |
| ``FLAGGED``, ``INCOMPLETE``, ``INCONCLUSIVE`` | ``FAIL`` | computed, criterion or flag threshold not met |
| ``OFF``, ``MISSING``, a missing input | ``NOT_COMPUTED`` | |

``blocking`` says whether a ``FAIL`` stops something (signed consequences): M1 and M5 make
the run unusable; M4 must be fixed before DEV, and its 5 ms criterion binds at rho 0.92 and
above and for every Gamma (E6) run; the sampler pair decides whether the sampler is kept (its
``INCONCLUSIVE`` is the one exception: ``FAIL`` under the conservative mapping, not blocking). An
open-loop bundle without the mandatory measurement origin is invalid (M4 ``FAIL``, blocking,
run not usable). Every other ``FAIL`` is a report to read.

Split isolation: rows are read through ``campaign_rows.load_rows`` with TRAIN and SELECTION
only. A FINAL run is listed with every check ``NOT_COMPUTED`` ("FINAL run, not opened");
``sealed-final/`` is never opened. Nothing is fitted or selected here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from analysis.main.service_rate import TrajectoryIntegrityError, Window, running_trajectory
from analysis.preregistered import measurement_checks_v4 as mc
from analysis.preregistered.campaign_rows import LEDGER, CampaignRows, MeasurementRow, load_rows
from analysis.preregistered.raw_bundle_fields_v4 import ORIGIN_FIELD, RunRawFields, read_raw_fields

SCHEMA: Final = "paper1-measurement-report-v4"
RUN_CHECKS: Final = ("M1", "M2", "M3", "M4", "M5", "M6", "M7", "M9")
CAMPAIGN_CHECKS: Final = ("M8", "SAMPLER_PAIR")
PASS, FAIL, NOT_COMPUTED = "PASS", "FAIL", "NOT_COMPUTED"
SPLITS: Final = ("TRAIN", "SELECTION")
KV_SAMPLER_DIR: Final = Path("logs") / "kv-sampler"
SAMPLER_OFF_STAGE: Final = "OPEN-DEV-NOSAMPLER"
SAMPLER_ON_STAGE: Final = "OPEN-DEV-LONG"
M4_BINDING_RHO: Final = 0.92
GAMMA_MODE: Final = "GAMMA_RENEWAL"
NATURAL_EOS: Final = "NATURAL_EOS"

_OUTCOME_OF_STATUS: Final = {
    mc.PASS: PASS, mc.REPORTED: PASS, mc.FAIL: FAIL, mc.FLAGGED: FAIL,
    "INCOMPLETE": FAIL, mc.INCONCLUSIVE: FAIL, "OFF": NOT_COMPUTED, "MISSING": NOT_COMPUTED,
    "NOT_COMPUTED": NOT_COMPUTED,
}
_NO_ORIGIN: Final = (
    f"invalid bundle: an open-loop run without the mandatory measurement origin "
    f"(outcome.{ORIGIN_FIELD}, decision D1 of 2026-11-16); the generator lag cannot be formed"
)


def _row(check: str, outcome: str, reason: str, *, blocking: bool = False,
         details: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if outcome not in (PASS, FAIL, NOT_COMPUTED):
        raise ValueError(f"{check}: unknown outcome {outcome!r}")
    if not reason:
        raise ValueError(f"{check}: a row needs a reason")
    return {
        "check": check, "outcome": outcome, "blocking": bool(blocking and outcome == FAIL),
        "reason": reason, "details": dict(details or {}),
    }


def _from_check(result: Mapping[str, Any], reason: str, *, blocking: bool = False) -> dict[str, Any]:
    status = str(result["status"])
    return _row(str(result["check"]), _OUTCOME_OF_STATUS[status], reason, blocking=blocking,
                details={k: v for k, v in result.items() if k != "check"})


def _row_dicts(rows: Sequence[MeasurementRow]) -> list[dict[str, Any]]:
    return [
        {"request_status": r.request_status, "w_ms": r.w_ms, "s_ms": r.s_ms, "t_ms": r.t_ms,
         "prompt_id": r.prompt_id, "l_bin": r.l_bin, "output_tokens_actual": r.output_tokens_actual}
        for r in rows
    ]


def _m1(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result = mc.m1_identity(rows)
    if result["status"] == mc.PASS:
        reason = (f"|W + S - T| at most {result['max_abs_gap_ms']:.3g} ms on "
                  f"{result['completed_rows']} completed rows (tolerance 1 microsecond)")
    elif not result["completed_rows"]:
        reason = "no completed row: the identity cannot be checked"
    else:
        reason = (f"{result['violations']} rows above 1 microsecond, "
                  f"{result['rows_missing_a_component']} rows without W, S or T")
    return _from_check(result, reason, blocking=True)


def _m2(raw: RunRawFields) -> dict[str, Any]:
    if raw.request_rows == 0:
        return _row("M2", NOT_COMPUTED, "the bundle has no request rows")
    if raw.preemption_count is None:
        return _row("M2", NOT_COMPUTED,
                    f"{raw.rows_without_preemption_count} request rows have no preemption_count")
    result = mc.m2_preemptions(raw.preemption_count, raw.request_rows)
    reason = (f"{raw.preemption_count} preemptions in {raw.request_rows} requests"
              + (" (above 0.1 %: flag for a separate record; the run is kept)"
                 if result["status"] == mc.FLAGGED else " (reported, no gate)"))
    return _from_check(result, reason)


def _sampler_file(campaign_dir: Path, run_id: str) -> Path | None:
    """The sampler file of the run's last attempt (``<run>.jsonl``, then ``.attempt<k>``)."""
    directory = Path(campaign_dir) / KV_SAMPLER_DIR
    best: tuple[int, Path] | None = None
    first = directory / f"{run_id}.jsonl"
    if first.is_file():
        best = (1, first)
    prefix = f"{run_id}.attempt"
    if directory.is_dir():
        for path in directory.iterdir():
            middle = path.name[len(prefix):-len(".jsonl")] if path.name.startswith(prefix) and path.name.endswith(".jsonl") else ""
            if middle.isdigit() and path.is_file() and (best is None or int(middle) > best[0]):
                best = (int(middle), path)
    return None if best is None else best[1]


def _m3(campaign_dir: Path, run_id: str, stage: str, raw: RunRawFields) -> dict[str, Any]:
    if stage == SAMPLER_OFF_STAGE:
        return _row("M3", NOT_COMPUTED, "sampler off by design (the sampler-off run of the signed pair)")
    path = _sampler_file(campaign_dir, run_id)
    if path is None:
        return _row("M3", NOT_COMPUTED, f"no sampler file under {KV_SAMPLER_DIR.as_posix()}/ for this run")
    if raw.run_seconds is None:
        return _row("M3", NOT_COMPUTED, "the run's duration cannot be read from its observations")
    samples = []
    for line in path.read_text(encoding="utf-8").split("\n"):
        if line.strip():
            samples.append(json.loads(line))
    result = mc.m3_kv_peak(samples, raw.run_seconds)
    if result["status"] == "NOT_COMPUTED":
        reason = f"KV gauge never read: {result['reason']} (the run is kept)"
    elif result["status"] == mc.REPORTED:
        reason = (f"peak kv_cache_usage_perc {result['peak_kv_cache_usage_perc']} from "
                  f"{result['samples']} samples over {raw.run_seconds:.1f} s (reported, no gate)")
    else:
        reason = (f"{result['samples']} valid samples for {raw.run_seconds:.1f} s of run: fewer than "
                  f"{mc.M3_MIN_SAMPLE_SHARE:.0%} of the seconds at 1 Hz (the run is kept)")
    return _from_check(result, reason)


def _lags(raw: RunRawFields) -> tuple[list[float] | None, str]:
    if not raw.is_open_loop:
        return None, f"not an open-loop run (adapter {raw.adapter_kind}): there is no planned send time"
    if raw.measurement_origin_ns is None:
        return None, _NO_ORIGIN
    offsets = raw.send_offsets_s()
    if offsets is None:
        return None, "an observation has no planned offset or no client send time"
    return mc.generator_lags_ms(*offsets), ""


def _m4(raw: RunRawFields, *, binding: bool) -> dict[str, Any]:
    lags, why = _lags(raw)
    if lags is None and raw.is_open_loop:
        # an open-loop bundle that cannot give the lag is invalid, whatever the load
        return _row("M4", FAIL, why, blocking=True, details={"criterion_binds": binding, "invalid_bundle": True})
    if lags is None:
        return _row("M4", NOT_COMPUTED, why, details={"criterion_binds": binding})
    result = {**mc.m4_generator_lag(lags), "criterion_binds": binding}
    scope = ("criterion binds: rho 0.92 or above, or Gamma arrivals" if binding
             else "reported: the 5 ms criterion binds at rho 0.92 and for Gamma runs only")
    reason = f"p99 generator lag {result['p99_lag_ms']:.3f} ms over {result['requests']} requests ({scope})"
    return _from_check(result, reason, blocking=binding)


def _m5(drain_evidence: Any) -> dict[str, Any]:
    result = mc.m5_drain(drain_evidence if isinstance(drain_evidence, Mapping) else None)
    reason = ("drained, nothing running or waiting at the origin" if result["status"] == mc.PASS
              else str(result.get("reason") or
                       f"drained={result.get('drained')}, running={result.get('running')}, "
                       f"waiting={result.get('waiting')}"))
    return _from_check(result, reason, blocking=True)


def _m6(raw: RunRawFields) -> dict[str, Any]:
    """Reconstruction gate R2.2 of the service-rate estimator, on the run's stored trace."""
    if raw.trace_events is None:
        return _row("M6", NOT_COMPUTED, str(raw.trace_problem))
    if not raw.trace_events:
        return _row("M6", NOT_COMPUTED, "the admission-trace sidecar has no event")
    try:
        times = [int(e["monotonic_ns"]) for e in raw.trace_events]
        window = Window(start_ns=min(times), end_ns=max(max(times), min(times) + 1))
        steps = running_trajectory(raw.trace_events, window, initial_running_ids=raw.initial_running_ids)
    except (TrajectoryIntegrityError, KeyError, TypeError, ValueError) as exc:
        return _row("M6", FAIL, f"the running-count trajectory cannot be rebuilt: {exc}",
                    details={"events": len(raw.trace_events)})
    return _row("M6", PASS,
                f"running-count trajectory rebuilt from {len(raw.trace_events)} events",
                details={"events": len(raw.trace_events), "segments": len(steps),
                         "max_running": max(c for _a, _b, c in steps)})


def _m7(raw: RunRawFields) -> dict[str, Any]:
    result = {**mc.m7_cap_fallback(raw.cap_fallback_count, raw.completed),
              "finish_reason_length_count": raw.finish_length_count}
    if raw.cap_fallback_count:
        result["status"] = mc.FLAGGED
        reason = (f"{raw.cap_fallback_count} of {raw.completed} completed observations took the output "
                  "cap as their length (DR-3 R3.10: the pilot must show this branch is never taken)")
    else:
        reason = (f"no observation on the output-cap fallback ({raw.completed} completed; "
                  f"{raw.finish_length_count} ended at the cap with a reported count)")
    return _from_check(result, reason)


def _m9(rows: list[dict[str, Any]], unsent: int) -> dict[str, Any]:
    result = mc.m9_unresolved([*rows, *({"request_status": "UNSENT"} for _ in range(unsent))])
    if result["status"] == mc.FAIL:
        return _row("M9", NOT_COMPUTED, "the run has no request")
    reason = (f"{result['unresolved']} of {result['requests']} requests unresolved"
              + (" (above 1 %: the run's p99 is a lower bound)" if result["status"] == mc.FLAGGED
                 else " (reported)"))
    return _from_check(result, reason)


def _all_not_computed(reason: str) -> list[dict[str, Any]]:
    return [_row(check, NOT_COMPUTED, reason) for check in RUN_CHECKS]


def _first(loaded: CampaignRows, run_id: str, key: str) -> Any:
    rows = loaded.inventory_by_run.get(run_id) or []
    return rows[0].get(key) if rows else None


class SliceManifestError(ValueError):
    """The slice manifest given to the report is not the one the asset tree binds."""


def resolve_slice_manifest(asset_root: Path, slice_manifest: Path | None) -> Path | None:
    """The slice manifest M8 reads: the given path, else the asset tree's own copy when it exists.

    Sample-size record §8: pilot 1 and 2 exports are frozen and carry no slice manifest, so the report
    takes it by path. Whichever file is used must hash to ``slice_bindings.slice_manifest_sha256`` of
    ``asset_root/manifest.json`` (that manifest is chained to the scenario-freeze pin by
    ``check_asset_root``).
    """
    asset_root = Path(asset_root)
    path = Path(slice_manifest) if slice_manifest is not None else asset_root / "workloads" / "slice" / "slice-manifest.json"
    if slice_manifest is None and not path.is_file():
        return None
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        bound = json.loads((asset_root / "manifest.json").read_text(encoding="utf-8"))["slice_bindings"]["slice_manifest_sha256"]
    except (OSError, KeyError, TypeError, ValueError):
        bound = None
    if not isinstance(bound, str):
        raise SliceManifestError(f"SLICE_MANIFEST_UNBOUND: the asset manifest has no slice_bindings.slice_manifest_sha256 for {path}")
    if digest != bound:
        raise SliceManifestError(f"SLICE_MANIFEST_MISMATCH: {path} has sha256 {digest}, the asset manifest binds {bound}")
    return path


def _m8(loaded: CampaignRows, by_run: Mapping[str, list[MeasurementRow]], manifest_path: Path | None) -> list[dict[str, Any]]:
    if manifest_path is None or not Path(manifest_path).is_file():
        return [_row("M8", NOT_COMPUTED, "the asset tree has no slice manifest with a repeat subset")]
    repeat = json.loads(manifest_path.read_text(encoding="utf-8")).get("repeat_subset")
    if not isinstance(repeat, Mapping):
        return [_row("M8", NOT_COMPUTED, "the slice manifest has no repeat_subset")]
    groups: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}
    for run_id, rows in by_run.items():
        natural = [r for r in rows if r.generation_mode == NATURAL_EOS and r.request_status == mc.COMPLETED
                   and r.l_bin in mc.MIX1_MARKS]
        if natural:
            key = (str(loaded.run_meta[run_id].get("model_id")), natural[0].split)
            groups.setdefault(key, {})[run_id] = _row_dicts(natural)
    out: list[dict[str, Any]] = []
    for (model, split), runs in sorted(groups.items()):
        subset = {mark: list(repeat.get(f"{mark}|{split}", ())) for mark in mc.MIX1_MARKS}
        result = mc.m8_n_repeatability(runs, subset)
        compared = sum(v["prompts_served_by_two_or_more_runs"] for v in result["per_mark"].values())
        identical = sum(v["identical_n"] for v in result["per_mark"].values())
        scope = {"model_id": model, "split": split}
        if not compared:
            out.append(_row("M8", NOT_COMPUTED,
                            f"{model} {split}: no repeat prompt was served by two runs ({len(runs)} runs)",
                            details={**scope, **{k: v for k, v in result.items() if k != "check"}}))
            continue
        row = _from_check(result, f"{model} {split}: N identical for {identical} of {compared} repeat "
                                  f"prompts served by two or more of {len(runs)} runs (reported per mark, no gate)")
        row["details"].update(scope)
        out.append(row)
    return out or [_row("M8", NOT_COMPUTED, "no NATURAL_EOS run with MIX1 rows was read")]


def _sampler_pair(loaded: CampaignRows, raws: Mapping[str, RunRawFields],
                  ledger_runs: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    off_runs = sorted(r for r, e in ledger_runs.items() if e.get("stage") == SAMPLER_OFF_STAGE)
    if not off_runs:
        return [_row("SAMPLER_PAIR", NOT_COMPUTED, "the campaign has no sampler-off run")]
    out: list[dict[str, Any]] = []
    for off_id in off_runs:
        entry = ledger_runs[off_id]
        on_ids = [r for r, e in ledger_runs.items()
                  if e.get("stage") == SAMPLER_ON_STAGE and e.get("replicate_seed") == entry.get("replicate_seed")
                  and e.get("model_id") == entry.get("model_id")]
        details = {"sampler_off_run": off_id, "sampler_on_runs": on_ids}
        if len(on_ids) != 1:
            out.append(_row("SAMPLER_PAIR", NOT_COMPUTED,
                            f"expected one {SAMPLER_ON_STAGE} run with the seed of {off_id}, found {len(on_ids)}",
                            details=details))
            continue
        on_id = on_ids[0]
        missing = [r for r in (on_id, off_id) if r not in raws]
        if missing:
            out.append(_row("SAMPLER_PAIR", NOT_COMPUTED, f"run not usable: {', '.join(missing)}", details=details))
            continue
        on_ids_seq = [s[0].rsplit("-", 1)[-1] for s in raws[on_id].sends]
        off_ids_seq = [s[0].rsplit("-", 1)[-1] for s in raws[off_id].sends]
        n = len(off_ids_seq)
        same_plan = (
            n > 0 and on_ids_seq[:n] == off_ids_seq
            and [s[1] for s in raws[on_id].sends[:n]] == [s[1] for s in raws[off_id].sends]
        )
        if not same_plan:
            out.append(_row("SAMPLER_PAIR", FAIL,
                            "the sampler-off run does not have the planned send times of the first "
                            f"{n} attempts of the sampler-on run: the two runs are not a pair",
                            details=details))
            continue
        lags_on, why_on = _lags(raws[on_id])
        lags_off, why_off = _lags(raws[off_id])
        if lags_on is None or lags_off is None:
            out.append(_row("SAMPLER_PAIR", FAIL, why_on or why_off, blocking=True,
                            details={**details, "requests": n}))
            continue
        result = mc.sampler_pair(lags_on[:n], lags_off, seed_label=f"{on_id}|{off_id}")
        # Blocking when it FAILs (signed 2026-11-16): the result decides whether the sampler is
        # kept. INCONCLUSIVE does not block: its signed consequence, "reported; the sampler
        # stays on", prevails for this check (resolution signed 2026-11-16); the row stays FAIL
        # under the conservative mapping, with the status in details.
        inconclusive = result["status"] == mc.INCONCLUSIVE
        row = _from_check(
            result,
            f"p99 lag with the sampler minus without: {result['difference_ms']:.3f} ms, "
            f"95 % interval {result['interval_95_ms']} ms, limit 1 ms over {n} paired requests"
            + (" (inconclusive: reported, the sampler stays on; not blocking)" if inconclusive else ""),
            blocking=not inconclusive,
        )
        row["details"].update(details)
        out.append(row)
    return out


TIMED_OUT: Final = "TIMED_OUT"
TIMEOUT_LAYER: Final = (
    "TOTAL_DEADLINE: the stream inactivity limit equals [limits] request_timeout_s and the total "
    "deadline is the remaining part of it, so the inactivity limit never fires first (note D2)"
)
GAP_STATUSES: Final = ("FAILED", "PARTIAL", "STARTED", "PLANNED_NOT_STARTED")


def _timeouts(loaded: CampaignRows) -> dict[str, Any]:
    """Note D2 (signed 2026-11-20): TIMED_OUT attempts per cell; expected 0, never dropped."""
    per_cell: dict[str, dict[str, Any]] = {}
    for row in loaded.rows:
        key = f"{row.stage}/{row.cell_id}"
        cell = per_cell.setdefault(key, {"attempts": 0, "timed_out": 0, "runs_with_timeouts": []})
        cell["attempts"] += 1
        if row.request_status == TIMED_OUT:
            cell["timed_out"] += 1
            if row.run_id not in cell["runs_with_timeouts"]:
                cell["runs_with_timeouts"].append(row.run_id)
    total = sum(c["timed_out"] for c in per_cell.values())
    return {
        "per_cell": dict(sorted(per_cell.items())),
        "timed_out_total": total,
        "layer": TIMEOUT_LAYER,
        "treatment": (
            "none: no attempt timed out" if total == 0 else
            "censored at the deadline, kept in the data; their treatment in the analysis needs a "
            "written decision before the sample-size record is signed (note D2)"
        ),
    }


def _gaps(ledger_runs: Mapping[str, Mapping[str, Any]], ledger: Mapping[str, Any] | None = None,
          campaign_dir: Path | None = None) -> list[dict[str, Any]]:
    """Runs that left a hole in the data (note D1: a BOOT_ID_CHANGED run is never re-run), and an
    unconfirmed stop that was resolved (signed note 2026-11-21, U5): listed, never hidden."""
    gaps = [
        {"run_id": run_id, "stage": entry.get("stage"), "split": entry.get("split"),
         "status": entry.get("status"), "reason": entry.get("reason")}
        for run_id, entry in sorted(ledger_runs.items())
        if str(entry.get("status")) in GAP_STATUSES
    ]
    ref = (ledger or {}).get("unconfirmed_stop_resolved")
    if isinstance(ref, Mapping):
        record: dict[str, Any] = {}
        if campaign_dir is not None:
            path = Path(campaign_dir) / str(ref.get("path", ""))
            if path.is_file() and not path.is_symlink():
                record = json.loads(path.read_text(encoding="utf-8"))
        gaps.append({"run_id": None, "stage": None, "split": None, "status": "UNCONFIRMED_STOP_RESOLVED",
                     "reason": record.get("original_unconfirmed_stop_reason"), "record": ref.get("path"),
                     "record_sha256": ref.get("sha256")})
    return gaps


W1_SIMULATED_MAX_MISSING_SHARE: Final = 0.10


def _warmup_per_token(campaign_dir: Path, ledger_runs: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Signed W-1 amendment 2a (2026-11-23): per run, the per-token counts of the two warm-up gate
    windows and the missing share. Diagnostic only, no check and no gate. A share above 10 % is outside
    the simulated range: its handling is decided in writing before the sample-size record is signed.
    Reads raw/ only (TRAIN and SELECTION runs; sealed-final/ is never opened here)."""
    runs: dict[str, Any] = {}
    for run_id, entry in sorted(ledger_runs.items()):
        if str(entry.get("split")).upper() not in SPLITS:
            continue
        run_dir = campaign_dir / "raw" / run_id
        counts, source = None, None
        bundle, artifact = run_dir / "bundle.json", run_dir / "failure-artifact.json"
        if bundle.is_file():
            counts = (json.loads(bundle.read_text(encoding="utf-8")).get("warmup_evidence") or {}).get(
                "engine_warmth_window_counts")
            source = "bundle.warmup_evidence"
        if counts is None and artifact.is_file():
            counts = (json.loads(artifact.read_text(encoding="utf-8")).get("detail") or {}).get(
                "engine_warmth_window_counts")
            source = "failure-artifact.detail"
        share = counts.get("missing_share") if isinstance(counts, Mapping) else None
        runs[run_id] = {
            "status": entry.get("status"), "reason": entry.get("reason"), "source": source if counts else None,
            "window_counts": counts, "missing_share": share,
            "above_simulated_range": (share > W1_SIMULATED_MAX_MISSING_SHARE) if isinstance(share, (int, float)) else None,
        }
    shares = [r["missing_share"] for r in runs.values() if isinstance(r["missing_share"], (int, float))]
    return {
        "role": "DIAGNOSTIC_ONLY (signed W-1 amendment 2a)",
        "simulated_max_missing_share": W1_SIMULATED_MAX_MISSING_SHARE,
        "runs": runs,
        "runs_with_counts": len(shares),
        "max_missing_share": max(shares) if shares else None,
        "runs_above_simulated_range": sorted(k for k, r in runs.items() if r["above_simulated_range"]),
    }


SEND_TO_QUEUED_SLOW_MS: Final = 100.0


def _budget_record(campaign_dir: Path, run_id: str) -> dict[str, Any]:
    """Information only (D4 note section 7): how stale the budget record got in this run.
    run-timings.json v1 has no such field; a missing or unreadable file gives None, never a failure. A
    symlink or a non-regular file is not read (as in ``_gaps``) and gives None too."""
    out: dict[str, Any] = {"run_timings_schema": None, "record_age_max_ms": None}
    path = campaign_dir / "raw" / run_id / "run-timings.json"
    if path.is_symlink() or not path.is_file():
        return out
    try:
        timings = json.loads(path.read_text(encoding="utf-8"))
        out["run_timings_schema"] = timings.get("schema_version")
        age = (timings.get("persist") or {}).get("record_age_max_ms")
        if isinstance(age, (int, float)) and not isinstance(age, bool):
            out["record_age_max_ms"] = age
    except (OSError, ValueError, AttributeError):
        pass
    return out


def _send_to_queued(raw: RunRawFields, t_ms_by_attempt: Mapping[int, float | None]) -> dict[str, Any]:
    """Send-to-QUEUED gap of one run (signed amendment C2): reported only, never a check outcome.

    T, W and S keep the engine QUEUED origin; ``share_of_mean_t`` is the mean gap over the mean T of
    the joined rows that have a T. The p99 is the 'higher' empirical quantile (an observed value)."""
    gaps = list(raw.send_to_queued_ms)
    section: dict[str, Any] = {
        "role": "REPORTED_ONLY (signed amendment C2)", "joined": len(gaps),
        "unjoined": raw.send_to_queued_unjoined, "median_ms": None, "p99_ms": None,
        "share_above_100ms": None, "share_of_mean_t": None,
    }
    if not gaps:
        return section
    ordered = sorted(gaps)
    section["median_ms"] = float(statistics.median(ordered))
    section["p99_ms"] = mc.quantile_higher(ordered, 0.99)
    section["share_above_100ms"] = sum(1 for g in gaps if g > SEND_TO_QUEUED_SLOW_MS) / len(gaps)
    pairs = [(g, t_ms_by_attempt[a]) for a, g in raw.send_to_queued_by_attempt if t_ms_by_attempt.get(a) is not None]
    if pairs and sum(t for _g, t in pairs) > 0:
        section["share_of_mean_t"] = sum(g for g, _t in pairs) / sum(t for _g, t in pairs)
    return section


VLLM_LOG_DIR: Final = Path("logs") / "vllm"
EXPORT_INVENTORY: Final = Path("manifest") / "export-inventory.json"
_ADMISSION_SESSION_OK: Final = frozenset({"COLLECTOR_FINAL", "SEALED"})


def _vllm_logs_truncated(campaign_dir: Path) -> list[str]:
    """Names of ``logs/vllm/*.log`` that carry the harness truncation marker (streamed, never printed)."""
    from paper1.nvidia_runtime import VLLM_LOG_TRUNCATION_MARKER

    log_dir = campaign_dir / VLLM_LOG_DIR
    if not log_dir.is_dir():
        return []
    marker, keep = VLLM_LOG_TRUNCATION_MARKER, len(VLLM_LOG_TRUNCATION_MARKER) - 1
    found: list[str] = []
    for path in sorted(log_dir.glob("*.log")):
        if path.is_symlink() or not path.is_file():
            continue
        tail = b""
        with path.open("rb") as fh:
            while chunk := fh.read(1 << 20):
                if marker in (window := tail + chunk):
                    found.append(path.name)
                    break
                tail = window[-keep:]
    return found


def _evidence_integrity(campaign_dir: Path, ledger_runs: Mapping[str, Mapping[str, Any]],
                        run_ids: Collection[str], *, campaign_id: str | None = None) -> dict[str, Any]:
    """Seal, segment and truncation rows (sample-size record 6D.5 F3, 6D.6 G4).

    Failures are visible, never blocking: pilot trees are unsealed by history and must still produce a
    report. ``sealed-final/`` is never opened. Bytes and names only; nothing from a session is parsed.
    """
    from paper1.nvidia_raw_evidence import (
        admission_segment_problems,
        admission_session_label,
        admission_session_status,
        admission_session_traces,
    )

    campaign_dir = Path(campaign_dir)
    sessions = {
        admission_session_label(campaign_dir, trace): admission_session_status(trace)
        for trace in admission_session_traces(campaign_dir, include_sealed_final=False)
    }
    # The ledger's campaign id: the report runs on $R/extract, whose name is not the id (A2 final review I2).
    segment_problems = admission_segment_problems(campaign_dir, ledger_runs, run_ids=set(run_ids),
                                                  campaign_id=campaign_id or campaign_dir.name)
    truncated = _vllm_logs_truncated(campaign_dir)
    failures = [f"ADMISSION_SESSION_{status}:{name}" for name, status in sessions.items()
                if status not in _ADMISSION_SESSION_OK]
    failures += segment_problems
    failures += [f"VLLM_LOG_TRUNCATED:{name}" for name in truncated]
    recorded: list[str] = []
    inventory = campaign_dir / EXPORT_INVENTORY
    if inventory.is_file():
        try:
            payload = json.loads(inventory.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
        defects = payload.get("admission_evidence_defects") if isinstance(payload, Mapping) else None
        if isinstance(defects, list):
            failures += [f"EXPORT_INVENTORY_ADMISSION_DEFECT:{d}" for d in defects]
        elif isinstance(payload, Mapping) and defects is None:
            failures.append("EXPORT_INVENTORY_PRE_A2_NO_ADMISSION_KEY")
        else:
            failures.append("EXPORT_INVENTORY_UNREADABLE")
        # 6D.6 G4 for FINAL (A2 final review I4): export records truncation flags by existence, FINAL
        # included; a DEV log the local scan already lists is not repeated. sealed-final/ is never opened.
        recorded_raw = payload.get("vllm_log_truncations") if isinstance(payload, Mapping) else None
        if isinstance(recorded_raw, list):
            recorded = [str(r) for r in recorded_raw]
            local = {f"{VLLM_LOG_DIR.as_posix()}/{name}" for name in truncated}
            failures += [f"VLLM_LOG_TRUNCATED:{r}" for r in recorded if r not in local]
    return {
        "role": "INTEGRITY (sample-size record 6D.5 F3, 6D.6 G4)",
        "admission_sessions": sessions,
        "segment_problems": segment_problems,
        "vllm_logs_truncated": truncated,
        "vllm_log_truncations_recorded": recorded,
        "failures": failures,
    }


def build_report(campaign_dir: Path, asset_root: Path, *, slice_manifest: Path | None = None) -> dict[str, Any]:
    """The measurement-checks report of the TRAIN and SELECTION runs of a campaign tree."""
    campaign_dir, asset_root = Path(campaign_dir), Path(asset_root)
    manifest_path = resolve_slice_manifest(asset_root, slice_manifest)
    loaded = load_rows(campaign_dir, asset_root, splits=SPLITS)
    raws = read_raw_fields(campaign_dir, loaded)
    ledger = json.loads((campaign_dir / LEDGER).read_text(encoding="utf-8"))
    ledger_runs: Mapping[str, Mapping[str, Any]] = ledger["runs"]
    by_run: dict[str, list[MeasurementRow]] = {run_id: [] for run_id in loaded.used_runs}
    for row in loaded.rows:
        by_run[row.run_id].append(row)
    excluded = {e["run_id"]: e["reason"] for e in loaded.excluded}
    runs: dict[str, Any] = {}
    for run_id, entry in sorted(ledger_runs.items()):
        split = str(entry.get("split")).upper()
        header = {"stage": entry.get("stage"), "split": split, "model_id": entry.get("model_id"),
                  "replicate_seed": entry.get("replicate_seed")}
        if run_id in raws:
            raw, meta = raws[run_id], loaded.run_meta[run_id]
            rows = _row_dicts(by_run[run_id])
            stage = str(meta.get("stage"))
            mode = _first(loaded, run_id, "arrival_mode")
            rho = raw.rho_nominal
            binding = mode == GAMMA_MODE or (rho is not None and rho >= M4_BINDING_RHO)
            header.update({"arrival_mode": mode, "adapter_kind": raw.adapter_kind, "rho_nominal": rho})
            checks = [_m1(rows), _m2(raw), _m3(campaign_dir, run_id, stage, raw), _m4(raw, binding=binding),
                      _m5(meta.get("drain_evidence")), _m6(raw), _m7(raw),
                      _m9(rows, int(meta.get("unsent_count") or 0))]
        elif split not in SPLITS:
            checks = _all_not_computed(f"{split} run, not opened by this report")
        else:
            checks = _all_not_computed(f"run not usable: {excluded.get(run_id, 'not selected')}")
        names = [c["check"] for c in checks]
        if names != list(RUN_CHECKS):
            raise RuntimeError(f"{run_id}: report rows {names} are not the checks {list(RUN_CHECKS)}")
        runs[run_id] = {
            **header,
            "usable": run_id in raws and not any(
                c["blocking"] and (c["check"] in ("M1", "M5") or c["details"].get("invalid_bundle"))
                for c in checks
            ),
            "checks": checks,
        }
        if run_id in raws:
            runs[run_id]["budget_record"] = _budget_record(campaign_dir, run_id)
            runs[run_id]["send_to_queued"] = _send_to_queued(
                raws[run_id], {r.attempt_index: r.t_ms for r in by_run[run_id]})
    campaign_rows = [*_m8(loaded, by_run, manifest_path), *_sampler_pair(loaded, raws, ledger_runs)]
    if {c["check"] for c in campaign_rows} != set(CAMPAIGN_CHECKS):
        raise RuntimeError("a campaign-level check has no row")
    integrity = _evidence_integrity(campaign_dir, ledger_runs, set(loaded.used_runs),
                                    campaign_id=ledger.get("campaign_id"))
    every = [c for body in runs.values() for c in body["checks"]] + campaign_rows
    return {
        "schema_version": SCHEMA,
        "campaign_id": ledger.get("campaign_id"),
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "splits_read": list(SPLITS),
        "run_checks": list(RUN_CHECKS),
        "campaign_check_names": list(CAMPAIGN_CHECKS),
        "runs": runs,
        "campaign_checks": campaign_rows,
        "timeouts": _timeouts(loaded),
        "warmup_per_token": _warmup_per_token(campaign_dir, ledger_runs),
        "gaps": _gaps(ledger_runs, ledger, campaign_dir),
        "evidence_integrity": integrity,
        "summary": {
            "runs": len(runs),
            "rows": len(every),
            "integrity_failures": integrity["failures"],
            "outcomes": {name: sum(1 for c in every if c["outcome"] == name) for name in (PASS, FAIL, NOT_COMPUTED)},
            "blocking_failures": sorted(
                [f"{run_id}:{c['check']}" for run_id, body in runs.items() for c in body["checks"] if c["blocking"]]
                + [f"campaign:{c['check']}" for c in campaign_rows if c["blocking"]]
            ),
            "not_computed_by_check": {
                name: sum(1 for c in every if c["check"] == name and c["outcome"] == NOT_COMPUTED)
                for name in (*RUN_CHECKS, *CAMPAIGN_CHECKS)
            },
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--campaign-dir", type=Path, required=True)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--slice-manifest", type=Path, default=None,
        help="slice manifest for M8 (checked against the asset tree's slice binding); default: the asset tree's own",
    )
    parser.add_argument(
        "--rehearsal", action="store_true",
        help="read a rehearsal campaign (output must be under ~/paper1-results/rehearsal/)",
    )
    args = parser.parse_args(argv)
    if args.out.exists():
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    from analysis.preregistered.campaign_rows import AssetRootMismatchError, check_asset_root
    from paper1.nvidia_rehearsal import RehearsalError, analysis_guard

    try:
        analysis_guard(args.campaign_dir, rehearsal_flag=args.rehearsal, out=args.out)
        check_asset_root(args.campaign_dir, args.asset_root)
        resolve_slice_manifest(args.asset_root, args.slice_manifest)
    except (RehearsalError, AssetRootMismatchError, SliceManifestError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    from analysis.preregistered.campaign_rows import allow_rehearsal_data

    if args.rehearsal:
        with allow_rehearsal_data():
            report = build_report(args.campaign_dir, args.asset_root, slice_manifest=args.slice_manifest)
        report["rehearsal"] = True
        report["rehearsal_note"] = "REHEARSAL_NOT_EVIDENCE: never cited, never used for any decision"
    else:
        report = build_report(args.campaign_dir, args.asset_root, slice_manifest=args.slice_manifest)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = report["summary"]
    print(json.dumps({"out": str(args.out), **summary["outcomes"],
                      "blocking_failures": len(summary["blocking_failures"]),
                      "integrity_failures": len(summary["integrity_failures"])}, sort_keys=True))
    return 1 if summary["blocking_failures"] else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
