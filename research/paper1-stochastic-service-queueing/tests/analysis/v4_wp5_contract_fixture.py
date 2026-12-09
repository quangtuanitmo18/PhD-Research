"""The DEV-campaign records the WP5 contract writer reads (reviewer ruling 2026-12-09 WP5 contract writer).

Added to a ``v4_dev_tree_fixture`` tree BEFORE the DEV fit (the receipts change bundle and ledger digests):
``manifest/release.json`` as preflight writes it (canonical copy), ``qualification/capacity-workload-<model>.json``
bound in the scenario freeze's ``raw_file_inventory`` (CAP-CAL decision C7), and an ``admission-receipt.json``
sidecar on every ``raw/`` run. Fixture values only; nothing here is a measurement.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

from tests.analysis.campaign_fixture import rehash_bundle

RECEIPT_SCHEMA = "paper1-vllm-admission-receipt-v2"
FIXTURE_RELEASE: dict[str, Any] = {"schema_version": "paper1-nvidia-release-v2", "release_id": "fixture-release",
                                   "file_digests": {"configs/x.toml": "a" * 64}}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def add_wp5_dev_records(campaign: Path, model_id: str = "main7b", *, receipt_schema: str = RECEIPT_SCHEMA,
                        skip_receipt: frozenset[str] = frozenset()) -> dict[str, str]:
    """Write the three records; return the recorded release_json_sha256 and capacity_workload_sha256."""
    from paper1.nvidia_calibration import scenario_freeze_from_dict, scenario_freeze_to_dict
    from paper1.nvidia_evidence import canonical_sha256, scenario_freeze_payload

    release = (json.dumps(FIXTURE_RELEASE, indent=2, sort_keys=True) + "\n").encode("utf-8")
    (campaign / "manifest").mkdir(parents=True, exist_ok=True)
    (campaign / "manifest" / "release.json").write_bytes(release)
    key = f"qualification/capacity-workload-{model_id}.json"
    workload = json.dumps({"model_id": model_id, "workload": {"fixture": True}}, sort_keys=True).encode("utf-8")
    (campaign / key).write_bytes(workload)
    freeze_path = campaign / "qualification" / "scenario-freeze.json"
    freeze = scenario_freeze_from_dict(json.loads(freeze_path.read_text()))
    inventory = {**dict(freeze.raw_file_inventory or {}), key: _sha(workload)}
    freeze = dataclasses.replace(freeze, raw_file_inventory=inventory)
    freeze = dataclasses.replace(freeze, freeze_sha256=canonical_sha256(scenario_freeze_payload(freeze)))
    freeze_path.write_text(json.dumps(scenario_freeze_to_dict(freeze)))
    for run_dir in sorted((campaign / "raw").iterdir()):
        if run_dir.name in skip_receipt:
            continue
        add_receipt(campaign, run_dir.name, receipt_schema)
    return {"release_json_sha256": _sha(release), "capacity_workload_sha256": _sha(workload)}


def add_receipt(campaign: Path, run_id: str, schema: str) -> None:
    path = campaign / "raw" / run_id / "bundle.json"
    bundle = json.loads(path.read_text())
    receipt = json.dumps({"schema_version": schema, "complete": True, "success": True}).encode("utf-8")
    (path.parent / "evidence").mkdir(exist_ok=True)
    (path.parent / "evidence" / "admission-receipt.json").write_bytes(receipt)
    raw = bundle["outcome"].setdefault("raw_evidence", {})
    raw.setdefault("sidecars", {})["admission-receipt.json"] = {"sha256": _sha(receipt), "bytes": len(receipt)}
    path.write_text(json.dumps(bundle))
    rehash_bundle(campaign, run_id)


def decision_report(fit: Any, dev_fit_sha256: str, ledger_sha256: str, **over: Any) -> dict[str, Any]:
    """A ``paper1-wp5-gates-v1`` report with decision ELIGIBLE, bound to the fit (hand-built; wp5_gates.main is
    tested in test_wp5_gates.py). ``over`` replaces top-level keys; ``g2`` / ``support`` keys patch those blocks."""
    from analysis.preregistered import wp5_gates as wg

    family = fit.selection_report.winning_family
    g2 = {"gate": "G2", "outcome": "PASS", "K": 16, "k_origin": "CONFIGURED", **over.pop("g2", {})}
    support = {"max_supported_c_adm": 12, "support_basis": wg.G3_WINNER_BASIS, "provisional": False,
               "winning_family": family, "model_id": "main7b", **over.pop("support", {})}
    outcomes = {g: "PASS" for g in wg.GATES}
    report = {
        "schema_version": "paper1-wp5-gates-v1", "record": wg.WP5_RECORD, "ledger_sha256": ledger_sha256,
        "asset_manifest_sha256": "0" * 64,
        "gates": {"G2": g2, "G3": {"gate": "G3", "support": support, "outcome": "PASS"}},
        "outcomes": outcomes,
        "eligible_kernel": {"eligible": True, "winning_family": family, "dev_fit_sha256": dev_fit_sha256},
        "decision": {"decision": wg.ELIGIBLE, "outcomes": outcomes},
    }
    report.update(over)
    return report


def write_json(path: Path, body: Any) -> str:
    data = json.dumps(body, sort_keys=True).encode("utf-8")
    path.write_bytes(data)
    return _sha(data)


SIGNOFF = '| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-20 | Signed in chat ("Đã ký") |'
EMPTY_SIGNOFF = "| Researcher | | | |"
COMMIT = "1" * 40


def resign_record(rows: list[str], *, signoff: str = SIGNOFF, commit: str | None = COMMIT) -> str:
    """A re-sign record made of the dry run's rows (code_commit filled) and a sign-off row."""
    filled = []
    for row in rows:
        if "`code_commit`" in row and commit is not None:
            row = row.replace("`code_commit` |  |", f'`code_commit` | `"{commit}"` |')
        filled.append(row)
    return "\n".join(["# WP5 re-sign values (fixture)", "", "| Field | Key | Value |", "|---|---|---|", *filled, "",
                      "## Sign-off", "", "| Role | Name | Date | Signature / note |", "|---|---|---|---|", signoff,
                      ""])
