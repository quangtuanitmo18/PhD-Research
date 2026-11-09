"""Raw-evidence persistence tests (spec 2026-11-09-nvidia-raw-evidence-persistence)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from tests.raw_evidence_dryrun import canon, run_dryrun_campaign

GOLDEN_PATH = Path(__file__).parent / "fixtures" / "raw_evidence" / "golden-pre-v13.json"


def _observation_keys(outcome: dict) -> list[str]:
    obs = outcome.get("observations") or []
    keys: set[str] = set()
    for o in obs:
        keys.update(o.keys())
    return sorted(keys)


def _snapshot(tmp_path: Path) -> dict:
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    snap: dict[str, dict] = {}
    for run_dir in dry.run_dirs:
        outcome = json.loads((run_dir / "observations.json").read_text(encoding="utf-8"))
        snap[run_dir.name] = {
            "request_rows_canon": canon(outcome["request_rows"]),
            "status": outcome["status"],
            "admission_valid": outcome.get("admission_valid"),
            "observation_keys": _observation_keys(outcome),
        }
    return snap


def test_golden_pre_v13_request_rows_capture(tmp_path: Path) -> None:
    snap = _snapshot(tmp_path)
    if os.environ.get("P1_UPDATE_GOLDEN") == "1":
        GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN_PATH.write_text(
            json.dumps(snap, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert snap == golden
