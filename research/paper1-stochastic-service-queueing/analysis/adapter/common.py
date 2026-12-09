"""Shared inputs of the adapter: run plans, scenario freeze, constants of the signed choices."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

# C1 (signed): no task-class feature for real prompts; the contract's first class, constant.
TASK_CLASS: Final = "SYNTHETIC_RETRIEVAL"
# Open-loop arrival modes: their runs have frozen arrival offsets and a frozen rate in the scenario freeze.
# GAMMA_RENEWAL (v4 E6, schema 1.3.0) added by F10 (reviewer ruling 2026-12-09 Q37): E6 bundles carry their
# frozen offsets and planned_rate_rps; an E6 row's rho_target is the plan's rho_nominal (DR-2 R4.4 point 1).
OPEN_LOOP_MODES: Final = frozenset({"POISSON_RHO", "PERIODIC_POISSON", "GAMMA_RENEWAL"})
SCENARIO_FREEZE: Final = Path("qualification") / "scenario-freeze.json"
MS: Final = 1000.0


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_plans(campaign_config: Path) -> dict[str, Any]:
    """run id -> ``paper1.nvidia_contract.RunPlan`` of the campaign config (read only)."""
    from paper1.nvidia_contract import expand_runs, load_campaign

    return {plan.run_id: plan for plan in expand_runs(load_campaign(Path(campaign_config)))}


def plan_field(plan: Any, name: str) -> Any:
    value = getattr(plan, name)
    return getattr(value, "value", value)


def transfer_mode(stage: str, *, campaign_version: int = 3) -> str:
    """Transfer mode of a bundle by stage and campaign version.

    v3 (signed D9): Paper 1 claims RQ4a only (zero-shot transfer of the frozen main7b manifest).
    v4 (DR-2 R4.6, replacing the D9 deferral for the recalibrated mode; A-1 Table 4: recalibrated
    is the primary 3B result; Plan D Task 8): E5 bundles are ``CALIBRATED``. The zero-shot block
    is produced from the same bundles by ``evaluate_e5_v4``, not from a second bundle set.
    """
    if campaign_version not in (3, 4):
        raise ValueError(f"campaign_version must be 3 or 4, got {campaign_version!r}")
    if stage != "E5":
        return "NOT_APPLICABLE"
    return "CALIBRATED" if campaign_version == 4 else "ZERO_SHOT"


def load_scenario_freeze(campaign_dir: Path) -> Any:
    """Verified ``ScenarioFreeze`` (``scenario_freeze_from_dict`` recomputes its SHA-256)."""
    from paper1.nvidia_calibration import scenario_freeze_from_dict

    path = Path(campaign_dir) / SCENARIO_FREEZE
    return scenario_freeze_from_dict(json.loads(path.read_text(encoding="utf-8")))


def frozen_deadlines_s(freeze: Any, model_id: str) -> tuple[float, ...]:
    """O2 (signed deadline-grid binding): the model's calibration grid, ms / 1000.0 exactly."""
    from analysis.main.service_model import deadlines_s_from_calibration_grid_ms

    grid = freeze.deadline_grids.get(model_id)
    if not grid:
        raise ValueError(f"scenario freeze has no deadline grid for {model_id}")
    return deadlines_s_from_calibration_grid_ms(grid)


def deadline_source(freeze: Any, model_id: str) -> dict[str, Any]:
    """The ``deadline_source`` recorded in the T10 evaluation policy (O2)."""
    return {
        "model_id": model_id,
        "deadline_grid_ms": [float(v) for v in freeze.deadline_grids[model_id]],
        "scenario_freeze_sha256": str(freeze.freeze_sha256),
    }


def ms_to_s(value: float | None) -> float | None:
    return None if value is None else float(value) / MS


def canonical_bytes(obj: Mapping[str, Any] | list) -> bytes:
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
