"""Write simulated runs as a collected v3 campaign tree, so the rehearsal can go through the adapter.

Layout and fields follow the runner (``paper1.nvidia_campaign`` ledger and bundles,
``paper1.nvidia_runtime.request_row_to_dict`` request rows, bundle ``outcome.observations``,
``qualification/scenario-freeze.json``) and the asset tree (``workloads/*inventory*.jsonl`` with
``manifest.json`` file hashes). Simulated data only: the ledger carries the real v3 run ids so
that the adapter's plan checks run, and every file says nothing about real measurements.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

CLOCK0: Final = 50_000.0  # raw client clock origin (arbitrary, as perf_counter)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TreeWriter:
    """Accumulates runs, then writes ledger, bundles, inventory, asset manifest, freeze, receipt."""

    def __init__(self, root: Path, campaign_id: str) -> None:
        self.campaign = Path(root) / "campaign"
        self.assets = Path(root) / "assets"
        self.campaign_id = campaign_id
        self.ledger: dict[str, Any] = {"runs": {}}
        self.inventory: list[dict[str, Any]] = []
        self.schedules: dict[str, tuple[list[float], float]] = {}

    def add_run(
        self,
        *,
        run_id: str,
        plan: Any,
        attempts: Sequence[Mapping[str, Any]],
        offsets: Sequence[float] | None = None,
        rate: float | None = None,
    ) -> None:
        """attempts: dicts with prompt_id, family, l_bin, input_tokens, out_max, n, s_s, w_s."""
        split = str(getattr(plan.split, "value", plan.split))
        stage = str(plan.stage)
        mode = str(getattr(plan.generation_mode, "value", plan.generation_mode))
        rows, obs = [], []
        for i, a in enumerate(attempts):
            rid = f"{run_id}-measurement-{i:05d}"
            off = 0.0 if offsets is None else float(offsets[i])
            self.inventory.append({
                "phase": "MEASUREMENT", "run_id": run_id, "attempt_index": i, "request_id": rid,
                "split": split, "l_bin": a["l_bin"], "family": a["family"], "input_tokens": a["input_tokens"],
                "output_tokens_max": a["out_max"], "prompt_id": a["prompt_id"],
            })
            s_ms, w_ms = 1000.0 * a["s_s"], 1000.0 * a.get("w_s", 0.0)
            rows.append({
                "request_id": rid, "generation_mode": mode, "output_tokens_max": a["out_max"],
                "output_tokens_actual": a["n"], "request_status": "COMPLETED",
                "finish_reason": "length" if a["n"] >= a["out_max"] else "stop",
                "C_adm": 1, "Q_adm": 0, "W_ms": w_ms, "S_ms": s_ms, "T_ms": w_ms + s_ms,
                "state_qualified": True,
                "fixed_length_achieved": True if mode == "FIXED_LENGTH" else None,
            })
            obs.append({"request_index": i, "request_id": rid, "scheduled_offset_s": off,
                        "arrival_s": CLOCK0 + off, "input_tokens": a["input_tokens"],
                        "usage": {"prompt_tokens": a["input_tokens"]}})
        sub = "sealed-final" if split == "FINAL" else "raw"
        bundle = {
            "schema_version": "paper1-nvidia-run-bundle-v1", "campaign_id": self.campaign_id,
            "run_id": run_id, "model_id": plan.model_id, "stage": stage, "cell_id": plan.cell_id,
            "split": split, "replicate_seed": plan.replicate_seed,
            "drain_evidence": {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0},
            "outcome": {"status": "COMPLETE", "raw_evidence": {"status": "CAPTURED"}, "unsent_count": 0,
                        "unsent_reason": None, "observations": obs, "request_rows": rows},
        }
        path = self.campaign / sub / run_id / "bundle.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(bundle), encoding="utf-8")
        self.ledger["runs"][run_id] = {
            "run_id": run_id, "model_id": plan.model_id, "replicate_seed": plan.replicate_seed,
            "stage": stage, "split": split, "status": "COMPLETE", "reason": None, "bundle_sha256": _sha(path),
        }
        if offsets is not None and rate is not None:
            self.schedules[run_id] = (list(offsets), float(rate))

    def write(self, *, deadline_grid_ms: Iterable[float]) -> tuple[Path, Path, Path, str]:
        """Write the shared files; returns (campaign, assets, receipt, asset manifest SHA-256)."""
        import dataclasses

        from paper1.nvidia_calibration import (
            ConcreteSchedule,
            ScenarioFreeze,
            scenario_freeze_to_dict,
        )
        from paper1.nvidia_evidence import canonical_sha256, scenario_freeze_payload

        (self.campaign / "manifest").mkdir(parents=True, exist_ok=True)
        ledger_path = self.campaign / "manifest" / "campaign-ledger.json"
        ledger_path.write_text(json.dumps(self.ledger), encoding="utf-8")
        inv = self.assets / "workloads" / "measurement-closed-inventory.jsonl"
        inv.parent.mkdir(parents=True)
        inv.write_text("".join(json.dumps(r) + "\n" for r in self.inventory), encoding="utf-8")
        manifest = self.assets / "manifest.json"
        manifest.write_text(json.dumps({"files": {"workloads/measurement-closed-inventory.jsonl": _sha(inv)}}),
                            encoding="utf-8")
        scheds = {
            rid: ConcreteSchedule(run_id=rid, model_id="main7b", stage="E3", rho_nominal=None, actual_lambda=lam,
                                  arrival_offsets_s=tuple(offs), schedule_sha256="0" * 64)
            for rid, (offs, lam) in self.schedules.items()
        }
        freeze = ScenarioFreeze(capacities={"main7b": 1.0}, deadline_grids={"main7b": tuple(deadline_grid_ms)},
                                concrete_schedules=scheds, freeze_sha256="0" * 64,
                                capacity_evidence_sha256={}, deadline_source_sha256={})
        freeze = dataclasses.replace(freeze, freeze_sha256=canonical_sha256(scenario_freeze_payload(freeze)))
        fpath = self.campaign / "qualification" / "scenario-freeze.json"
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_text(json.dumps(scenario_freeze_to_dict(freeze)), encoding="utf-8")
        receipt = self.campaign.parent / "verify-copy-receipt.json"
        receipt.write_text(json.dumps({
            "schema_version": "paper1-nvidia-copy-receipt-v2", "campaign_id": self.campaign_id,
            "source_ledger_sha256": _sha(ledger_path), "state": "COPY_VERIFIED",
        }), encoding="utf-8")
        return self.campaign, self.assets, receipt, _sha(manifest)
