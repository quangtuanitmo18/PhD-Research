"""Synthetic collected-campaign directories in the v3 layout (see analysis/preregistered/campaign_rows)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class RunSpec:
    run_id: str
    cell_id: str
    split: str
    seed: int
    mode: str
    # one entry per attempt: (prompt_id, family, l_bin, out_max, n_actual, finish_reason, s_ms)
    attempts: Sequence[tuple]
    stage: str = "E1"
    status: str = "COMPLETE"
    raw_status: str = "CAPTURED"
    request_status: Callable[[int], str] = field(default=lambda _i: "COMPLETED")
    model_id: str = "main7b"
    # wait in ms per attempt (default 0); the last ``unsent`` attempts are scheduled but never sent
    waits_ms: Sequence[float] | None = None
    unsent: int = 0
    arrivals_s: Sequence[float] | None = None  # planned offsets; observed send = CLOCK0 + offset
    usage_prompt_tokens: Callable[[int, int], int] = field(default=lambda _i, l_bin: l_bin)
    fixed_length_achieved: Callable[[int], bool] = field(default=lambda _i: True)


CLOCK0 = 12345.678  # raw perf_counter origin of the client clock (arbitrary, as in the runner)


def build_campaign(
    root: Path, runs: Sequence[RunSpec], campaign_id: str | None = None
) -> tuple[Path, Path]:
    campaign = root / "campaign"
    assets = root / "assets"
    (campaign / "manifest").mkdir(parents=True)
    (assets / "workloads").mkdir(parents=True)
    ledger = {"runs": {}}
    if campaign_id is not None:
        ledger["campaign_id"] = campaign_id
    inventory = []
    for run in runs:
        ledger["runs"][run.run_id] = {
            "run_id": run.run_id,
            "model_id": run.model_id,
            "replicate_seed": run.seed,
            "stage": run.stage,
            "split": run.split,
            "status": run.status,
            "reason": None,
            "bundle_sha256": None,
        }
        rows = []
        observations = []
        for i, (pid, fam, l_bin, out_max, n, finish, s_ms) in enumerate(run.attempts):
            request_id = f"{run.run_id}-measurement-{i:05d}"
            inventory.append(
                {
                    "phase": "MEASUREMENT",
                    "run_id": run.run_id,
                    "attempt_index": i,
                    "request_id": request_id,
                    "split": run.split,
                    "l_bin": l_bin,
                    "family": fam,
                    "input_tokens": l_bin,
                    "output_tokens_max": out_max,
                    "prompt_id": pid,
                }
            )
            if i >= len(run.attempts) - run.unsent:
                continue
            wait = 0.0 if run.waits_ms is None else float(run.waits_ms[i])
            offset = float(i) if run.arrivals_s is None else float(run.arrivals_s[i])
            observations.append({
                "request_index": i,
                "request_id": request_id,
                "scheduled_offset_s": offset,
                "arrival_s": CLOCK0 + offset,
                "input_tokens": l_bin,
                "usage": {"prompt_tokens": run.usage_prompt_tokens(i, l_bin)},
            })
            rows.append(
                {
                    "request_id": request_id,
                    "generation_mode": run.mode,
                    "output_tokens_max": out_max,
                    "output_tokens_actual": n,
                    "request_status": run.request_status(i),
                    "finish_reason": finish,
                    "S_ms": s_ms,
                    "W_ms": None if s_ms is None else wait,
                    "T_ms": None if s_ms is None else wait + s_ms,
                    "C_adm": 1,
                    "Q_adm": 0,
                    "state_qualified": True,
                    "fixed_length_achieved": run.fixed_length_achieved(i) if run.mode == "FIXED_LENGTH" else None,
                }
            )
        sub = "sealed-final" if run.split == "FINAL" else "raw"
        bundle = {
            "schema_version": "paper1-nvidia-run-bundle-v1",
            "run_id": run.run_id,
            "stage": run.stage,
            "cell_id": run.cell_id,
            "split": run.split,
            "replicate_seed": run.seed,
            "model_id": run.model_id,
            "drain_evidence": {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0},
            "outcome": {
                "status": run.status,
                "raw_evidence": {"status": run.raw_status},
                "unsent_count": run.unsent,
                "unsent_reason": "SYNTHETIC" if run.unsent else None,
                "observations": observations,
                "request_rows": rows,
            },
        }
        path = campaign / sub / run.run_id / "bundle.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(bundle), encoding="utf-8")
        ledger["runs"][run.run_id]["bundle_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    (campaign / "manifest" / "campaign-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    inv_path = assets / "workloads" / "measurement-closed-inventory.jsonl"
    with inv_path.open("w") as handle:
        for row in inventory:
            handle.write(json.dumps(row) + "\n")
    files = {"workloads/measurement-closed-inventory.jsonl": hashlib.sha256(inv_path.read_bytes()).hexdigest()}
    (assets / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    return campaign, assets


def write_receipt(
    path: Path,
    campaign: Path,
    campaign_id: str,
    state: str = "COPY_VERIFIED",
    export_inventory_sha256: str | None = None,
    archive_sha256: str | None = None,
) -> Path:
    ledger = campaign / "manifest" / "campaign-ledger.json"
    body = {
        "schema_version": "paper1-nvidia-copy-receipt-v2",
        "campaign_id": campaign_id,
        "source_ledger_sha256": hashlib.sha256(ledger.read_bytes()).hexdigest(),
        "state": state,
    }
    if export_inventory_sha256 is not None:
        body["export_inventory_sha256"] = export_inventory_sha256
    if archive_sha256 is not None:
        body["archive_sha256"] = archive_sha256
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def write_export_inventory(campaign: Path, campaign_id: str) -> Path:
    """manifest/export-inventory.json over every file under the campaign except itself."""
    target = campaign / "manifest" / "export-inventory.json"
    files = {}
    for f in sorted(campaign.rglob("*")):
        if f.is_file() and f != target:
            data = f.read_bytes()
            files[f.relative_to(campaign).as_posix()] = {
                "sha256": hashlib.sha256(data).hexdigest(),
                "size_bytes": len(data),
            }
    ledger = campaign / "manifest" / "campaign-ledger.json"
    body = {
        "schema_version": "paper1-nvidia-export-inventory-v1",
        "campaign_id": campaign_id,
        "source_ledger_sha256": hashlib.sha256(ledger.read_bytes()).hexdigest(),
        "source_campaign_state": "COLLECTED",
        "files": files,
    }
    target.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def rehash_assets(assets: Path) -> None:
    """Re-record the inventory hash after a test edits the inventory on purpose."""
    inv_path = assets / "workloads" / "measurement-closed-inventory.jsonl"
    files = {"workloads/measurement-closed-inventory.jsonl": hashlib.sha256(inv_path.read_bytes()).hexdigest()}
    (assets / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")


def write_scenario_freeze(
    campaign: Path, schedules: dict[str, tuple[list[float], float]], grid_ms=(1000.0, 2000.0, 2500.0, 5000.0),
    external3b_grid_ms: Sequence[float] | None = None,
) -> Path:
    """A verified scenario freeze: run id -> (arrival offsets, frozen lambda); main7b deadline grid.

    ``external3b_grid_ms`` adds the 3B grid (and a 3B capacity), as a v4 freeze with E5 runs has.
    """
    import dataclasses

    from paper1.nvidia_calibration import ConcreteSchedule, ScenarioFreeze, scenario_freeze_to_dict
    from paper1.nvidia_evidence import canonical_sha256, scenario_freeze_payload

    scheds = {
        rid: ConcreteSchedule(run_id=rid, model_id="main7b", stage="E3", rho_nominal=None,
                              actual_lambda=lam, arrival_offsets_s=tuple(offs), schedule_sha256="0" * 64)
        for rid, (offs, lam) in schedules.items()
    }
    grids = {"main7b": tuple(grid_ms)}
    if external3b_grid_ms is not None:
        grids["external3b"] = tuple(external3b_grid_ms)
    freeze = ScenarioFreeze(capacities={m: 10.0 for m in grids}, deadline_grids=grids,
                            concrete_schedules=scheds, freeze_sha256="0" * 64,
                            capacity_evidence_sha256={}, deadline_source_sha256={})
    freeze = dataclasses.replace(freeze, freeze_sha256=canonical_sha256(scenario_freeze_payload(freeze)))
    path = campaign / "qualification" / "scenario-freeze.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(scenario_freeze_to_dict(freeze)), encoding="utf-8")
    return path


def rehash_bundle(campaign: Path, run_id: str) -> None:
    """Re-record a bundle's SHA-256 in the ledger after a test edits the bundle on purpose."""
    ledger_path = campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    sub = "sealed-final" if ledger["runs"][run_id]["split"] == "FINAL" else "raw"
    path = campaign / sub / run_id / "bundle.json"
    ledger["runs"][run_id]["bundle_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
