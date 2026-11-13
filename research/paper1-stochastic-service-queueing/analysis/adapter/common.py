"""Shared inputs of the adapter: run plans, scenario freeze, constants of the signed choices."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

# C1 (signed): no task-class feature for real prompts; the contract's first class, constant.
TASK_CLASS: Final = "SYNTHETIC_RETRIEVAL"
OPEN_LOOP_MODES: Final = frozenset({"POISSON_RHO", "PERIODIC_POISSON"})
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


def transfer_mode(stage: str) -> str:
    """Signed D9: Paper 1 claims RQ4a only (zero-shot transfer of the frozen main7b manifest)."""
    return "ZERO_SHOT" if stage == "E5" else "NOT_APPLICABLE"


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
