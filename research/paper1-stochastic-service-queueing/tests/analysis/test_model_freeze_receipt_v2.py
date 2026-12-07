"""Model-freeze receipt v2 tests (sample-size record 2026-12-04 §6D.2 a), added in 969640b.

Moved unchanged out of ``test_evaluation.py`` so that file matches the digest and test count the
t12 guard pins (reviewer ruling 2026-12-07, t12 option (a)).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis.main.evaluate import ManifestIntegrityError
from analysis.main.service_model import load_frozen_model_bundle, write_frozen_model_bundle
from tests.analysis.t8_fixtures import make_t8_freeze_fixture


def test_receipt_v2_commits_to_the_sealed_final_digest(tmp_path: Path) -> None:
    # sample-size record 2026-12-04 §6D.2 a
    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    v1 = write_frozen_model_bundle(manifest, tmp_path / "v1")
    assert v1["receipt"]["schema_version"] == "paper1-model-freeze-receipt-v1"
    assert "sealed_final_inventory_sha256" not in v1["receipt"]
    v2 = write_frozen_model_bundle(manifest, tmp_path / "v2", sealed_final_inventory_sha256="d" * 64)
    assert v2["receipt"]["schema_version"] == "paper1-model-freeze-receipt-v2"
    assert v2["receipt"]["sealed_final_inventory_sha256"] == "d" * 64
    assert v2["receipt_sha256"] != v1["receipt_sha256"]
    load_frozen_model_bundle(v2["manifest_path"], v2["receipt_path"], expected_receipt_sha256=v2["receipt_sha256"])
    body = json.loads(Path(v2["receipt_path"]).read_text())
    body["sealed_final_inventory_sha256"] = "e" * 64
    Path(v2["receipt_path"]).write_text(json.dumps(body))
    with pytest.raises(ManifestIntegrityError, match="receipt_sha256"):
        load_frozen_model_bundle(v2["manifest_path"], v2["receipt_path"], expected_receipt_sha256=v2["receipt_sha256"])
    with pytest.raises(ManifestIntegrityError):
        write_frozen_model_bundle(manifest, tmp_path / "bad", sealed_final_inventory_sha256="xyz")


def test_pod_verifier_is_v1_only(tmp_path: Path) -> None:
    # sample-size record 2026-12-04 §6D.2 a: under (e) no pod path reads an MF receipt (plan A1);
    # this pin keeps that boundary visible: the pod verifier accepts only the v1 receipt.
    from paper1.nvidia_evidence import verify_final_model_freeze_bundle

    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    v2 = write_frozen_model_bundle(manifest, tmp_path / "v2", sealed_final_inventory_sha256="d" * 64)
    with pytest.raises(ValueError, match="keys mismatch"):
        verify_final_model_freeze_bundle(
            manifest_path=Path(v2["manifest_path"]),
            receipt_path=Path(v2["receipt_path"]),
        )


