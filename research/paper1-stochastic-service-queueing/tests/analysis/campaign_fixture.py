"""Synthetic collected-campaign directories in the v3 layout (see analysis/preregistered/campaign_rows)."""

from __future__ import annotations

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


def build_campaign(root: Path, runs: Sequence[RunSpec]) -> tuple[Path, Path]:
    campaign = root / "campaign"
    assets = root / "assets"
    (campaign / "manifest").mkdir(parents=True)
    (assets / "workloads").mkdir(parents=True)
    ledger = {"runs": {}}
    inventory = []
    for run in runs:
        ledger["runs"][run.run_id] = {
            "run_id": run.run_id,
            "model_id": "main7b",
            "replicate_seed": run.seed,
            "stage": run.stage,
            "split": run.split,
            "status": run.status,
            "reason": None,
            "bundle_sha256": None,
        }
        rows = []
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
                    "output_tokens_max": out_max,
                    "prompt_id": pid,
                }
            )
            rows.append(
                {
                    "request_id": request_id,
                    "generation_mode": run.mode,
                    "output_tokens_max": out_max,
                    "output_tokens_actual": n,
                    "request_status": run.request_status(i),
                    "finish_reason": finish,
                    "S_ms": s_ms,
                    "fixed_length_achieved": True if run.mode == "FIXED_LENGTH" else None,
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
            "outcome": {
                "status": run.status,
                "raw_evidence": {"status": run.raw_status},
                "request_rows": rows,
            },
        }
        path = campaign / sub / run.run_id / "bundle.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(bundle), encoding="utf-8")
    (campaign / "manifest" / "campaign-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    with (assets / "workloads" / "measurement-closed-inventory.jsonl").open("w") as handle:
        for row in inventory:
            handle.write(json.dumps(row) + "\n")
    return campaign, assets
