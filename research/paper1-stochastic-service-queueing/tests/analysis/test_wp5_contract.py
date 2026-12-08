"""WP5 Q1-state contract helpers (record 2026-11-11, F15 provenance and F17 canonical hash).

Written RED before the implementation. Pure functions; QueuePolicy is not wired here.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from analysis.preregistered.wp5_contract import (
    REQUIRED_PROVENANCE_KEYS,
    compute_contract_sha256,
    validate_frozen_wp5_contract,
)


def _contract() -> dict[str, object]:
    return {
        "status": "FROZEN_WP5",
        "K": 16,
        "k_origin": "CONFIGURED",
        "k_sensitivity": [8, 12, 16],
        "max_supported_c_adm": 12,
        "max_supported_q_adm": None,
        "state_subset": ["c_adm"],
        "calibration_provenance": {
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "selection_run_ids": ["r-47", "r-61", "r-79"],
            "fitted_model_sha256": "c" * 64,
            "capacity_workload_sha256": "d" * 64,
            "admission_receipt_schema": "paper1-vllm-admission-receipt-v2",
            "release_json_sha256": "e" * 64,
            "decision_record_sha256": "f" * 64,
        },
    }


def test_contract_sha256_is_canonical_and_excludes_itself() -> None:
    c = _contract()
    digest = compute_contract_sha256(c)
    expected = hashlib.sha256(
        json.dumps(c, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    assert digest == expected
    assert compute_contract_sha256({**c, "contract_sha256": "0" * 64}) == digest
    # Key order does not matter; a value change does.
    assert compute_contract_sha256(dict(reversed(list(c.items())))) == digest
    assert compute_contract_sha256({**c, "K": 8}) != digest


def test_validate_accepts_complete_contract_and_returns_frozen_copy() -> None:
    c = _contract()
    c["contract_sha256"] = compute_contract_sha256(c)
    out = validate_frozen_wp5_contract(c)
    assert out["K"] == 16 and out["max_supported_c_adm"] == 12 and out["max_supported_q_adm"] is None
    assert set(REQUIRED_PROVENANCE_KEYS) <= set(out["calibration_provenance"])
    assert out is not c


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (lambda c: c.update(status="UNSUPPORTED"), "status"),
        (lambda c: c.update(K=0), "K"),
        (lambda c: c.update(max_supported_c_adm=17), "max_supported_c_adm"),
        (lambda c: c.update(max_supported_q_adm=True), "max_supported_q_adm"),
        (lambda c: c.update(state_subset=["q_adm"]), "state_subset"),
        (lambda c: c.update(k_origin="FITTED"), "k_origin"),
        (lambda c: c.update(k_sensitivity=[8, "12"]), "k_sensitivity"),
        (lambda c: c["calibration_provenance"].pop("release_json_sha256"), "release_json_sha256"),
        (lambda c: c["calibration_provenance"].update(fitted_model_sha256="zz"), "fitted_model_sha256"),
        (lambda c: c["calibration_provenance"].update(selection_run_ids=[]), "selection_run_ids"),
    ],
)
def test_validate_rejects_each_defect_naming_the_field(mutate, field) -> None:
    c = _contract()
    mutate(c)
    c["contract_sha256"] = compute_contract_sha256(c)
    with pytest.raises(ValueError, match=field):
        validate_frozen_wp5_contract(c)


def test_validate_rejects_missing_or_wrong_contract_sha256() -> None:
    c = _contract()
    with pytest.raises(ValueError, match="contract_sha256"):
        validate_frozen_wp5_contract(c)
    c["contract_sha256"] = "1" * 64
    with pytest.raises(ValueError, match="contract_sha256"):
        validate_frozen_wp5_contract(c)


def test_validate_refuses_q_adm_kernel_without_q_bound() -> None:
    """WP5 F4 (`max_supported_q_adm`), F12 (no clamping): reviewer ruling 2026-12-07 C.3 a."""
    c = _contract()
    c["contract_sha256"] = compute_contract_sha256(c)
    with pytest.raises(ValueError, match="max_supported_q_adm"):
        validate_frozen_wp5_contract(c, kernel_uses_q_adm=True)
    assert validate_frozen_wp5_contract(c, kernel_uses_q_adm=False)["max_supported_q_adm"] is None
    assert validate_frozen_wp5_contract(c)["max_supported_q_adm"] is None  # unchanged without the flag
    # The bounded q_adm contract this test accepted before is refused since record 2 of 2026-12-07
    # §2.3 (signed): F4 max_supported_q_adm is permanently null and state_subset is ["c_adm"].
    bounded = {**_contract(), "max_supported_q_adm": 6, "state_subset": ["c_adm", "q_adm"]}
    bounded["contract_sha256"] = compute_contract_sha256(bounded)
    with pytest.raises(ValueError, match="record 2 of 2026-12-07"):
        validate_frozen_wp5_contract(bounded, kernel_uses_q_adm=True)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"state_subset": ["c_adm", "q_adm"]}, "state_subset"),
        ({"state_subset": ["c_adm", "q_adm"], "max_supported_q_adm": 6}, "state_subset"),
        ({"max_supported_q_adm": 6}, "max_supported_q_adm"),
        ({"max_supported_q_adm": 0}, "max_supported_q_adm"),
    ],
)
def test_q_adm_leaves_the_contract_record_2(changes, field) -> None:
    """Record 2 of 2026-12-07 §2.3 (signed; batch plan A2): F4 permanently null, F5 state_subset
    ["c_adm"], q_adm no longer an allowed state_subset value. The C.3 refusal of a q_adm kernel
    without a bound (R2 §2.5) stays: it is test_validate_refuses_q_adm_kernel_without_q_bound."""
    c = {**_contract(), **changes}
    c["contract_sha256"] = compute_contract_sha256(c)
    with pytest.raises(ValueError, match=field):
        validate_frozen_wp5_contract(c)
