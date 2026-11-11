"""Gap 6B, Option 6B-2 §2.4: offline count of persisted raw `mean_itl_ms` anomalies.

Written RED before the implementation (decision record 2026-11-09, §2.3 scoped on 2026-11-11).
The count reads each run's immutable `bundle.json` only after its SHA-256 matches the
campaign ledger, never `observations.json`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from paper1.nvidia_evidence import count_raw_itl_anomalies


def _write_campaign(root: Path, *, tamper: bool = False) -> None:
    runs = {
        "e1-r1": ("E1-CELL", "raw", [-5.0, True, None, 3.0, float("nan"), "x"]),
        "e3-r1": ("E3-CELL", "sealed-final", [2.5, 4.0]),
        "e3-r2": ("E3-CELL", "sealed-final", [-1.0]),
    }
    ledger_runs: dict[str, dict[str, object]] = {}
    for run_id, (cell_id, folder, itl_values) in runs.items():
        observations = []
        for idx, val in enumerate(itl_values):
            raw: dict[str, object] = {"queue_time_ms": 1.0}
            if val is not None:
                raw["mean_itl_ms"] = val
            observations.append({"request_id": f"{run_id}-req-{idx}", "raw_metrics": raw})
        # An observation without any mean_itl_ms key is not an anomaly.
        observations.append({"request_id": f"{run_id}-req-none", "raw_metrics": {"queue_time_ms": 1.0}})
        payload = {
            "schema_version": "paper1-nvidia-run-bundle-v1",
            "campaign_id": "camp-1",
            "run_id": run_id,
            "cell_id": cell_id,
            "split": "FINAL" if folder == "sealed-final" else "TRAIN",
            "outcome": {"observations": observations},
        }
        encoded = (json.dumps(payload, indent=2, sort_keys=True, allow_nan=True) + "\n").encode("utf-8")
        bundle_path = root / folder / run_id / "bundle.json"
        bundle_path.parent.mkdir(parents=True)
        bundle_path.write_bytes(encoded)
        digest = hashlib.sha256(encoded).hexdigest()
        if tamper and run_id == "e3-r2":
            bundle_path.write_bytes(encoded.replace(b"-1.0", b"1.0"))
        ledger_runs[run_id] = {"run_id": run_id, "status": "COMPLETE", "bundle_sha256": digest}
    ledger_runs["e3-r3"] = {"run_id": "e3-r3", "status": "PLANNED_NOT_STARTED", "bundle_sha256": None}
    (root / "manifest").mkdir()
    (root / "manifest" / "campaign-ledger.json").write_text(
        json.dumps({"schema_version": "paper1-nvidia-campaign-ledger-v1", "campaign_id": "camp-1", "runs": ledger_runs}),
        encoding="utf-8",
    )


def test_count_raw_itl_anomalies_per_run_and_per_cell(tmp_path: Path) -> None:
    _write_campaign(tmp_path)
    # FINAL bundles are counted only on explicit opt-in (guardrail 7; see the default test below)
    report = count_raw_itl_anomalies(tmp_path, include_final=True)

    assert report["schema_version"] == "paper1-raw-itl-anomaly-count-v1"
    # e1-r1: -5.0, True (bool), NaN, "x" are anomalies; None and absent keys are not; 3.0 is valid.
    assert report["per_run"]["e1-r1"] == {
        "cell_id": "E1-CELL",
        "observations": 7,
        "with_mean_itl_ms": 5,
        "anomalies": 4,
    }
    assert report["per_run"]["e3-r1"]["anomalies"] == 0
    assert report["per_run"]["e3-r2"]["anomalies"] == 1
    assert report["per_cell"]["E3-CELL"] == {"runs": 2, "observations": 5, "with_mean_itl_ms": 3, "anomalies": 1}
    assert report["runs_without_bundle"] == ["e3-r3"]
    assert report["source"] == "bundle.json verified against campaign-ledger.json bundle_sha256"


def test_count_raw_itl_anomalies_fails_closed_on_digest_mismatch(tmp_path: Path) -> None:
    _write_campaign(tmp_path, tamper=True)
    with pytest.raises(ValueError, match="bundle_sha256"):
        count_raw_itl_anomalies(tmp_path, include_final=True)


def test_count_raw_itl_anomalies_never_opens_final_bundles_by_default(tmp_path: Path) -> None:
    # e3-r2 lives in sealed-final/ and is tampered: reading it would raise on the digest check,
    # so a clean default report proves FINAL bundles are not opened.
    _write_campaign(tmp_path, tamper=True)
    report = count_raw_itl_anomalies(tmp_path)

    assert set(report["per_run"]) == {"e1-r1"}
    assert set(report["per_cell"]) == {"E1-CELL"}
    assert report["final_runs_not_read"] == ["e3-r1", "e3-r2"]
    assert report["include_final"] is False
    assert report["runs_without_bundle"] == ["e3-r3"]


def test_count_raw_itl_anomalies_skips_ledger_final_split_outside_sealed_final(
    tmp_path: Path,
) -> None:
    _write_campaign(tmp_path)
    ledger_path = tmp_path / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    ledger["runs"]["e1-r1"]["split"] = "FINAL"  # FINAL by the ledger although under raw/
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    report = count_raw_itl_anomalies(tmp_path)

    assert report["per_run"] == {}
    assert report["final_runs_not_read"] == ["e1-r1", "e3-r1", "e3-r2"]
