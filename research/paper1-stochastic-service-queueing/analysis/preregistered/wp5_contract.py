"""WP5 Q1-state contract helpers (decision record 2026-11-11, fields F2–F5, F15–F17).

``compute_contract_sha256`` implements F17: SHA-256 of the canonical JSON (sorted keys, no
whitespace, UTF-8) of the contract mapping with ``contract_sha256`` removed.
``validate_frozen_wp5_contract`` checks a ``FROZEN_WP5`` mapping against the record, including
the calibration provenance of F15 that ``QueuePolicy`` does not validate (record §5 item 2).
These are pure functions; wiring into ``QueuePolicy`` is a separate, release-tracked change.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
REQUIRED_PROVENANCE_KEYS: tuple[str, ...] = (
    "train_split_sha256",
    "selection_split_sha256",
    "selection_run_ids",
    "fitted_model_sha256",
    "capacity_workload_sha256",
    "admission_receipt_schema",
    "release_json_sha256",
    "decision_record_sha256",
)
_HEX_PROVENANCE_KEYS = tuple(k for k in REQUIRED_PROVENANCE_KEYS if k.endswith("_sha256"))
_K_ORIGINS = ("CONFIGURED", "ESTIMATED")
# Record 2 of 2026-12-07 §2.3 (signed): Q_adm left the Q1-state kernels. F4 max_supported_q_adm is
# permanently null and F5 state_subset is ["c_adm"]; q_adm is no longer an allowed value.
STATE_SUBSET_V4: tuple[str, ...] = ("c_adm",)
_RECORD_2 = "record 2 of 2026-12-07 §2.3"


def compute_contract_sha256(contract: Mapping[str, Any]) -> str:
    """F17: canonical-JSON SHA-256 of the contract without its own ``contract_sha256`` field."""
    body = {k: v for k, v in contract.items() if k != "contract_sha256"}
    canonical = json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _strict_int(value: Any, field: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{field} must be an int >= {minimum}, got {value!r}")
    return value


def validate_frozen_wp5_contract(
    contract: Mapping[str, Any], *, kernel_uses_q_adm: bool | None = None
) -> dict[str, Any]:
    """Validate a FROZEN_WP5 contract mapping; return a normalised copy or raise ValueError naming the field.

    ``kernel_uses_q_adm=True`` (the frozen kernel reads Q_adm) requires ``max_supported_q_adm``
    (WP5 F4, F12; reviewer ruling 2026-12-07 C.3), which record 2 of 2026-12-07 §2.3 fixes at null:
    such a kernel is therefore always refused. ``state_subset`` must be ``["c_adm"]`` (§2.3).
    """
    if not isinstance(contract, Mapping):
        raise TypeError("contract must be a mapping")
    c = dict(contract)
    if c.get("status") != "FROZEN_WP5":
        raise ValueError(f"status must be 'FROZEN_WP5', got {c.get('status')!r}")
    k_val = _strict_int(c.get("K"), "K", minimum=1)
    max_c = _strict_int(c.get("max_supported_c_adm"), "max_supported_c_adm", minimum=1)
    if max_c > k_val:
        raise ValueError(f"max_supported_c_adm ({max_c}) must not exceed K ({k_val})")
    max_q = c.get("max_supported_q_adm")
    if max_q is not None:
        max_q = _strict_int(max_q, "max_supported_q_adm", minimum=0)
    subset = c.get("state_subset")
    if not isinstance(subset, list) or tuple(subset) != STATE_SUBSET_V4:
        raise ValueError(f"state_subset must be {list(STATE_SUBSET_V4)} ({_RECORD_2}), got {subset!r}")
    if kernel_uses_q_adm and max_q is None:
        # WP5 F4, F12; reviewer ruling 2026-12-07 C.3 a. Kept as a guard (record 2 §2.5).
        raise ValueError("max_supported_q_adm must be set when the frozen kernel uses q_adm (WP5 F4, F12)")
    if max_q is not None:
        raise ValueError(f"max_supported_q_adm (WP5 F4) is permanently null ({_RECORD_2}), got {max_q!r}")
    if c.get("k_origin") not in _K_ORIGINS:
        raise ValueError(f"k_origin must be one of {_K_ORIGINS}, got {c.get('k_origin')!r}")
    sens = c.get("k_sensitivity")
    if not isinstance(sens, list) or not sens:
        raise ValueError(f"k_sensitivity must be a non-empty list of ints, got {sens!r}")
    sens = [_strict_int(v, "k_sensitivity", minimum=1) for v in sens]
    prov = c.get("calibration_provenance")
    if not isinstance(prov, Mapping):
        raise TypeError("calibration_provenance must be a mapping")
    for key in REQUIRED_PROVENANCE_KEYS:
        if key not in prov:
            raise ValueError(f"calibration_provenance.{key} is missing")
    for key in _HEX_PROVENANCE_KEYS:
        if not isinstance(prov[key], str) or not _HEX64.fullmatch(prov[key]):
            raise ValueError(f"calibration_provenance.{key} must be a 64-hex SHA-256")
    run_ids = prov["selection_run_ids"]
    if not isinstance(run_ids, list) or not run_ids or any(not isinstance(r, str) or not r for r in run_ids):
        raise ValueError("calibration_provenance.selection_run_ids must be a non-empty list of run ids")
    if not isinstance(prov["admission_receipt_schema"], str) or not prov["admission_receipt_schema"]:
        raise ValueError("calibration_provenance.admission_receipt_schema must be a non-empty string")
    declared = c.get("contract_sha256")
    expected = compute_contract_sha256(c)
    if not isinstance(declared, str) or declared != expected:
        raise ValueError(
            f"contract_sha256 must equal the canonical digest {expected}, got {declared!r}"
        )
    return {
        **c,
        "K": k_val,
        "max_supported_c_adm": max_c,
        "max_supported_q_adm": max_q,
        "state_subset": list(subset),
        "k_sensitivity": sens,
        "calibration_provenance": dict(prov),
        "contract_sha256": declared,
    }


__all__ = ["REQUIRED_PROVENANCE_KEYS", "STATE_SUBSET_V4", "compute_contract_sha256", "validate_frozen_wp5_contract"]
