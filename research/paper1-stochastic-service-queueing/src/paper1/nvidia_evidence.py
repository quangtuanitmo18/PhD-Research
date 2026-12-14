"""Pure validation, canonical JSON hashing, and upstream evidence-chain verification for NVIDIA runs.

Note on integrity bindings: SHA-256 digests in manifests and approval records provide tamper-evident
content integrity bindings across artifacts; they are not cryptographic digital signatures.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import platform
import re
import time
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CAMPAIGN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def is_sha256_hex(value: object) -> bool:
    """Return True iff value is a 64-character lowercase hexadecimal SHA-256 string."""
    return type(value) is str and _SHA256_RE.fullmatch(value) is not None


def require_sha256_hex(value: object, *, field_name: str) -> str:
    """Validate and return a 64-character lowercase hex SHA-256 digest."""
    if not is_sha256_hex(value):
        raise ValueError(f"{field_name} must be a 64-character lowercase hex SHA-256 digest")
    return str(value)


def require_positive_finite_number(value: object, *, field_name: str) -> float:
    """Reject booleans, non-numbers, NaN/Inf, and non-positive values."""
    if type(value) not in (int, float):
        raise ValueError(f"{field_name} must be a positive finite number, not {type(value).__name__}")
    fval = float(value)  # type: ignore[arg-type]
    if not math.isfinite(fval) or fval <= 0.0:
        raise ValueError(f"{field_name} must be finite and > 0 (got {value!r})")
    return fval


def _reject_bool_in_numeric_tree(obj: object) -> None:
    if isinstance(obj, float) and not math.isfinite(obj):
        raise ValueError("canonical JSON payload cannot contain NaN or Infinity")
    if isinstance(obj, dict):
        for k, v in obj.items():
            if type(k) is not str:
                raise ValueError("canonical JSON keys must be strings")
            _reject_bool_in_numeric_tree(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _reject_bool_in_numeric_tree(item)


def _require_mapping(payload: object, *, label: str) -> Mapping[str, object]:
    if not isinstance(payload, Mapping):
        raise ValueError(f"{label} must be a Mapping")  # noqa: TRY004
    return payload


def canonical_json_bytes(payload: Mapping[str, object]) -> bytes:
    """Serialize Mapping to canonical UTF-8 JSON bytes (sorted keys, compact separators, no NaN/Inf)."""
    plain = dict(_require_mapping(payload, label="canonical_json_bytes payload"))
    _reject_bool_in_numeric_tree(plain)
    try:
        encoded = json.dumps(
            plain,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"payload cannot be serialized as canonical JSON: {exc}") from exc
    return encoded.encode("utf-8")


def canonical_sha256(payload: Mapping[str, object]) -> str:
    """Return the 64-hex SHA-256 integrity digest of canonical_json_bytes(payload)."""
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def validate_campaign_id(campaign_id: object) -> str:
    """Validate campaign_id and reject empty, absolute, or path-traversing identifiers."""
    if type(campaign_id) is not str:
        raise ValueError("campaign_id must be a string")
    if (
        not campaign_id
        or campaign_id in {".", ".."}
        or "/" in campaign_id
        or "\\" in campaign_id
        or ".." in campaign_id
        or not _CAMPAIGN_ID_RE.fullmatch(campaign_id)
    ):
        raise ValueError(f"invalid or unsafe campaign_id: {campaign_id!r}")
    return campaign_id


def resolve_campaign_dir(root: Path, campaign_id: str) -> Path:
    """Resolve the unique campaign directory <root>/<campaign-id> without traversal."""
    cid = validate_campaign_id(campaign_id)
    return Path(root) / cid


def validate_authorization(
    payload: Mapping[str, object],
    *,
    manifest_sha256: str,
    run_scope: str,
    consumed_identities: Collection[str] = (),
    now_epoch_s: float | None = None,
    expected_stage_scope: str | None = None,
) -> dict[str, object]:
    """Validate an explicit run authorization payload against expected manifest_sha256 and run_scope."""
    _require_mapping(payload, label="authorization payload")
    expected_sha = require_sha256_hex(manifest_sha256, field_name="expected manifest_sha256")
    expected_scope = validate_campaign_id(run_scope)

    for key in payload:
        key_lower = str(key).lower()
        if key_lower in {"shell_command", "cmd"} or "shell" in key_lower:
            raise ValueError(f"forbidden command/shell key in authorization: {key!r}")

    if "schema_version" in payload and payload["schema_version"] != "paper1-nvidia-authorization-v1":
        raise ValueError(f"unsupported authorization schema_version: {payload['schema_version']!r}")

    for req in ("manifest_sha256", "run_scope", "max_seconds", "max_usd"):
        if req not in payload:
            raise ValueError(f"authorization missing required field {req!r}")

    actual_sha = require_sha256_hex(payload["manifest_sha256"], field_name="manifest_sha256")
    if actual_sha != expected_sha:
        raise ValueError(
            f"authorization manifest_sha256 mismatch: expected {expected_sha}, got {actual_sha}"
        )

    actual_scope = validate_campaign_id(payload["run_scope"])
    if actual_scope != expected_scope:
        raise ValueError(
            f"authorization run_scope mismatch: expected {expected_scope!r}, got {actual_scope!r}"
        )

    actual_stage_scope = payload.get("stage_scope")
    if actual_stage_scope is not None and actual_stage_scope not in {"qualify", "estimate", "closing", "main"}:
        raise ValueError(f"invalid authorization stage_scope: {actual_stage_scope!r}")
    if expected_stage_scope is not None:
        if expected_stage_scope not in {"qualify", "estimate", "closing", "main"}:
            raise ValueError(f"invalid expected_stage_scope: {expected_stage_scope!r}")
        if expected_stage_scope == "main":
            if actual_stage_scope not in (None, "main"):
                raise ValueError(
                    f"stage authorization (stage_scope={actual_stage_scope!r}) cannot substitute for main authorization"
                )
        elif actual_stage_scope not in (None, expected_stage_scope):
            raise ValueError(
                f"authorization stage_scope mismatch: expected {expected_stage_scope!r}, got {actual_stage_scope!r}"
            )

    max_seconds = require_positive_finite_number(payload["max_seconds"], field_name="max_seconds")
    max_usd = require_positive_finite_number(payload["max_usd"], field_name="max_usd")

    if "expires_at_epoch_s" in payload and payload["expires_at_epoch_s"] is not None:
        expires_at = require_positive_finite_number(
            payload["expires_at_epoch_s"], field_name="expires_at_epoch_s"
        )
        effective_now = (
            time.time()
            if now_epoch_s is None
            else require_positive_finite_number(now_epoch_s, field_name="now_epoch_s")
        )
        if effective_now >= expires_at:
            raise ValueError("authorization has expired")

    auth_digest = canonical_sha256(payload)
    exec_id = payload.get("execution_id")
    if exec_id is not None:
        if type(exec_id) is not str or not exec_id.strip():
            raise ValueError("execution_id must be a non-empty string when provided")
        if exec_id in consumed_identities:
            raise ValueError(f"replayed execution_id rejected: {exec_id!r}")
    if auth_digest in consumed_identities:
        raise ValueError("replayed authorization payload digest rejected")

    return {
        "schema_version": "paper1-nvidia-authorization-v1",
        "manifest_sha256": actual_sha,
        "run_scope": actual_scope,
        "stage_scope": actual_stage_scope,
        "max_seconds": max_seconds,
        "max_usd": max_usd,
        "execution_id": exec_id,
        "authorization_sha256": auth_digest,
    }


def _load_registry_entries(registry_path: Path) -> list[dict[str, object]]:
    """Load and validate the replay-protection registry, failing closed if the file exists and is corrupted."""
    if not registry_path.exists() and not registry_path.is_symlink():
        return []
    if registry_path.is_symlink() or not registry_path.is_file():
        raise ValueError(
            f"corrupted or non-regular authorization replay registry at {registry_path}"
        )
    try:
        loaded = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(
            f"corrupted authorization replay registry at {registry_path}: {exc}"
        ) from exc
    if type(loaded) is not list:
        raise ValueError(
            f"corrupted authorization replay registry at {registry_path}: root must be a JSON list"
        )
    entries: list[dict[str, object]] = []
    for idx, entry in enumerate(loaded):
        if type(entry) is not dict:
            raise ValueError(
                f"corrupted authorization replay registry at {registry_path}: entry {idx} is not an object"
            )
        try:
            cid = validate_campaign_id(entry.get("campaign_id"))
            auth_sha = require_sha256_hex(
                entry.get("authorization_sha256"),
                field_name=f"registry[{idx}].authorization_sha256",
            )
        except ValueError as exc:
            raise ValueError(
                f"corrupted authorization replay registry at {registry_path}: {exc}"
            ) from exc
        terminal_val = entry.get("terminal")
        if type(terminal_val) is not bool:
            raise ValueError(
                f"corrupted authorization replay registry at {registry_path}: entry {idx} terminal must be bool"
            )
        exec_id = entry.get("execution_id")
        if exec_id is not None and (type(exec_id) is not str or not exec_id.strip()):
            raise ValueError(
                f"corrupted authorization replay registry at {registry_path}: entry {idx} invalid execution_id"
            )
        entries.append(
            {
                "campaign_id": cid,
                "authorization_sha256": auth_sha,
                "execution_id": exec_id,
                "terminal": terminal_val,
            }
        )
    return entries


def load_consumed_authorizations(
    campaigns_root: Path,
    *,
    current_campaign_id: str | None = None,
) -> set[str]:
    """Load consumed authorization digests and execution_ids across campaigns in campaigns_root.

    Distinguishes legitimate resume of an incomplete campaign (same campaign_id, non-terminal state)
    from cross-campaign reuse or post-completion replay. Fails closed if any registry or ledger on disk
    is unreadable or corrupted.
    """
    if current_campaign_id is not None:
        validate_campaign_id(current_campaign_id)
    consumed: set[str] = set()
    terminal_states = {"CAPTURE_COMPLETE", "FAILED", "COPY_VERIFIED"}
    root_path = Path(campaigns_root)
    if root_path.is_symlink() or (root_path.exists() and not root_path.is_dir()):
        raise ValueError(f"corrupted campaigns_root path at {root_path}")

    registry_path = root_path / ".consumed-authorizations.json"
    for entry in _load_registry_entries(registry_path):
        cid = str(entry["campaign_id"])
        terminal = bool(entry["terminal"])
        if current_campaign_id is None or cid != current_campaign_id or terminal:
            auth_sha = entry.get("authorization_sha256")
            exec_id = entry.get("execution_id")
            if type(auth_sha) is str and auth_sha:
                consumed.add(auth_sha)
            if type(exec_id) is str and exec_id:
                consumed.add(exec_id)

    if root_path.is_dir():
        for child in sorted(root_path.iterdir()):
            if not child.is_dir():
                continue
            ledger_path = child / "manifest" / "campaign-ledger.json"
            if not ledger_path.exists() and not ledger_path.is_symlink():
                continue
            if ledger_path.is_symlink() or not ledger_path.is_file():
                raise ValueError(f"corrupted or non-regular campaign ledger at {ledger_path}")
            try:
                ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise ValueError(f"corrupted campaign ledger at {ledger_path}: {exc}") from exc
            if type(ledger) is not dict:
                raise ValueError(
                    f"corrupted campaign ledger at {ledger_path}: root must be a JSON object"
                )
            try:
                cid = validate_campaign_id(ledger.get("campaign_id"))
            except ValueError as exc:
                raise ValueError(
                    f"corrupted campaign ledger at {ledger_path}: invalid campaign_id"
                ) from exc
            if cid != child.name:
                raise ValueError(
                    f"corrupted campaign ledger at {ledger_path}: campaign_id {cid!r} != {child.name!r}"
                )
            state = ledger.get("state")
            if type(state) is not str or not state.strip():
                raise ValueError(f"corrupted campaign ledger at {ledger_path}: missing state")
            auth_sha = ledger.get("authorization_sha256")
            ceiling = ledger.get("authorized_ceiling")
            if auth_sha is None and ceiling is None:
                raise ValueError(
                    f"corrupted campaign ledger at {ledger_path}: missing authorization binding"
                )
            checked_auth_sha: str | None = None
            if auth_sha is not None:
                try:
                    checked_auth_sha = require_sha256_hex(
                        auth_sha, field_name="ledger.authorization_sha256"
                    )
                except ValueError as exc:
                    raise ValueError(f"corrupted campaign ledger at {ledger_path}: {exc}") from exc
            checked_ceiling_sha: str | None = None
            checked_exec_id: str | None = None
            if ceiling is not None:
                if not isinstance(ceiling, Mapping):
                    raise ValueError(
                        f"corrupted campaign ledger at {ledger_path}: authorized_ceiling must be an object"
                    )
                try:
                    checked_ceiling_sha = canonical_sha256(ceiling)
                except ValueError as exc:
                    raise ValueError(f"corrupted campaign ledger at {ledger_path}: {exc}") from exc
                raw_exec_id = ceiling.get("execution_id")
                if raw_exec_id is not None:
                    if type(raw_exec_id) is not str or not raw_exec_id.strip():
                        raise ValueError(
                            f"corrupted campaign ledger at {ledger_path}: invalid execution_id"
                        )
                    checked_exec_id = raw_exec_id

            is_terminal = state in terminal_states
            if current_campaign_id is None or cid != current_campaign_id or is_terminal:
                if checked_auth_sha is not None:
                    consumed.add(checked_auth_sha)
                if checked_ceiling_sha is not None:
                    consumed.add(checked_ceiling_sha)
                if checked_exec_id is not None:
                    consumed.add(checked_exec_id)
    return consumed


def record_authorization_usage(
    campaigns_root: Path,
    *,
    campaign_id: str,
    authorization_sha256: str,
    execution_id: str | None = None,
    terminal: bool = False,
) -> None:
    """Persist authorization consumption state, failing closed without overwriting if registry is corrupted."""
    cid = validate_campaign_id(campaign_id)
    auth_sha = require_sha256_hex(authorization_sha256, field_name="authorization_sha256")
    if type(terminal) is not bool:
        raise ValueError("terminal must be a boolean")
    if execution_id is not None and (type(execution_id) is not str or not execution_id.strip()):
        raise ValueError("execution_id must be a non-empty string when provided")
    root_path = Path(campaigns_root)
    if root_path.is_symlink() or (root_path.exists() and not root_path.is_dir()):
        raise ValueError(f"corrupted campaigns_root path at {root_path}")
    registry_path = root_path / ".consumed-authorizations.json"
    entries = _load_registry_entries(registry_path)
    load_consumed_authorizations(root_path, current_campaign_id=cid)
    root_path.mkdir(parents=True, exist_ok=True)

    updated = False
    for entry in entries:
        if entry.get("campaign_id") == cid and entry.get("authorization_sha256") == auth_sha:
            entry["terminal"] = bool(entry.get("terminal", False) or terminal)
            if execution_id is not None:
                entry["execution_id"] = execution_id
            updated = True
    if not updated:
        entries.append(
            {
                "campaign_id": cid,
                "authorization_sha256": auth_sha,
                "execution_id": execution_id,
                "terminal": bool(terminal),
            }
        )
    tmp_path = registry_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(entries, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_path.replace(registry_path)



def validate_approvals(
    payload: Mapping[str, object],
    *,
    manifest_sha256: str,
    campaign_id: str,
) -> dict[str, object]:
    """Validate human approvals bound to the exact manifest_sha256 and campaign_id.

    Note: manifest_sha256 is a content-integrity hash binding, not a cryptographic signature.
    """
    _require_mapping(payload, label="approvals payload")
    expected_sha = require_sha256_hex(manifest_sha256, field_name="expected manifest_sha256")
    expected_cid = validate_campaign_id(campaign_id)

    schema_ver = payload.get("schema_version")
    if schema_ver != "paper1-nvidia-approvals-v2":
        raise ValueError(
            f"approvals schema_version must be 'paper1-nvidia-approvals-v2' (got {schema_ver!r})"
        )

    actual_cid = validate_campaign_id(payload.get("campaign_id"))
    if actual_cid != expected_cid:
        raise ValueError(
            f"approvals campaign_id mismatch: expected {expected_cid!r}, got {actual_cid!r}"
        )

    actual_sha = require_sha256_hex(payload.get("manifest_sha256"), field_name="manifest_sha256")
    if actual_sha != expected_sha:
        raise ValueError("approvals manifest_sha256 does not match frozen upstream manifest")

    cost_ok = payload.get("operator_cost_approved")
    if type(cost_ok) is not bool or cost_ok is not True:
        raise ValueError("approvals require explicit boolean operator_cost_approved=True")

    researcher = payload.get("researcher_approval") or payload.get("researcher_signature")
    supervisor = payload.get("supervisor_approval") or payload.get("supervisor_signature")
    if type(researcher) is not str or not researcher.strip():
        raise ValueError("approvals require non-empty researcher_approval")
    if type(supervisor) is not str or not supervisor.strip():
        raise ValueError("approvals require non-empty supervisor_approval")

    return {
        "schema_version": "paper1-nvidia-approvals-v2",
        "campaign_id": actual_cid,
        "manifest_sha256": actual_sha,
        "operator_cost_approved": True,
        "researcher_approval": researcher.strip(),
        "supervisor_approval": supervisor.strip(),
        "approvals_sha256": canonical_sha256(payload),
    }


def inspect_legacy_artifact_for_audit(payload: Mapping[str, object]) -> dict[str, object]:
    """Read a legacy v1 artifact for audit traceability without promoting it to the v2 main chain."""
    _require_mapping(payload, label="artifact payload")
    schema_ver = str(payload.get("schema_version", "unversioned"))
    is_legacy = schema_ver.endswith("-v1") or schema_ver == "unversioned"
    return {
        "schema_version": schema_ver,
        "audit_readable": True,
        "is_legacy": is_legacy,
        "promotable_to_main": False,
        "audit_sha256": canonical_sha256(payload),
    }


def verify_evidence_digest(
    payload: Mapping[str, object],
    *,
    expected_schema_version: str,
    digest_field: str = "evidence_sha256",
) -> str:
    """Verify schema version and recompute canonical content digest over all other fields."""
    _require_mapping(payload, label="evidence payload")
    actual_schema = payload.get("schema_version")
    if actual_schema != expected_schema_version:
        raise ValueError(
            f"schema_version mismatch or legacy artifact cannot be promoted: "
            f"expected {expected_schema_version!r}, got {actual_schema!r}"
        )
    expected_digest = require_sha256_hex(payload.get(digest_field), field_name=digest_field)
    body = {k: v for k, v in payload.items() if k != digest_field}
    recomputed = canonical_sha256(body)
    if recomputed != expected_digest:
        raise ValueError(
            f"{digest_field} mismatch: recorded {expected_digest}, recomputed {recomputed}"
        )
    return recomputed


def validate_raw_file_inventory(inventory: Mapping[str, object]) -> dict[str, str]:
    """Validate a raw-file inventory mapping relative POSIX paths to 64-hex SHA-256 digests."""
    _require_mapping(inventory, label="raw_file_inventory")
    normalized: dict[str, str] = {}

    for rel_path, sha in sorted(inventory.items()):
        if (
            type(rel_path) is not str
            or not rel_path.strip()
            or rel_path.startswith("/")
            or "\\" in rel_path
            or ".." in Path(rel_path).parts
        ):
            raise ValueError(f"unsafe or invalid path in raw_file_inventory: {rel_path!r}")
        normalized[rel_path] = require_sha256_hex(
            sha, field_name=f"raw_file_inventory[{rel_path!r}]"
        )
    return normalized


HOST_CPU_FIELDS = (
    "cpu_model_name",
    "cpu_sockets",
    "cpu_physical_cores",
    "cpu_logical_cpus",
    "kernel_release",
)


def parse_host_cpu(cpuinfo_text: str | None, kernel_release: str | None) -> dict[str, object]:
    """Pure parser for the host CPU identity (diagnostic only; never raises).

    Takes the text of ``/proc/cpuinfo`` and ``os.uname().release``. A value that cannot be read is
    ``None`` and the reason is recorded in ``error`` (``None`` when everything was read).
    """
    errors: list[str] = []
    out: dict[str, object] = {name: None for name in HOST_CPU_FIELDS}
    out["kernel_release"] = str(kernel_release) if kernel_release else None
    if not kernel_release:
        errors.append("KERNEL_RELEASE_UNAVAILABLE")
    models: list[str] = []
    physical_ids: set[str] = set()
    core_pairs: set[tuple[str, str]] = set()
    logical = 0
    for block in str(cpuinfo_text or "").split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            key, sep, value = line.partition(":")
            if sep and key.strip() not in fields:
                fields[key.strip()] = value.strip()
        if "processor" not in fields:
            continue
        logical += 1
        model = fields.get("model name")
        if model and model not in models:
            models.append(model)
        phys = fields.get("physical id")
        if phys is not None:
            physical_ids.add(phys)
            core = fields.get("core id")
            if core is not None:
                core_pairs.add((phys, core))
    if logical == 0:
        errors.append("CPUINFO_UNPARSEABLE")
    else:
        out["cpu_logical_cpus"] = logical
        if models:
            out["cpu_model_name"] = models[0] if len(models) == 1 else " | ".join(models)
        else:
            errors.append("CPU_MODEL_NAME_MISSING")
        if physical_ids:
            out["cpu_sockets"] = len(physical_ids)
        else:
            errors.append("CPU_PHYSICAL_ID_MISSING")
        if core_pairs:
            out["cpu_physical_cores"] = len(core_pairs)
        else:
            errors.append("CPU_CORE_ID_MISSING")
    out["error"] = ";".join(errors) if errors else None
    return out


def read_host_cpu(
    cpuinfo_path: str | os.PathLike[str] = "/proc/cpuinfo",
    *,
    system: str | None = None,
) -> dict[str, object]:
    """Read the host CPU identity. Fail-soft: non-Linux gives nulls with ``UNSUPPORTED_PLATFORM``."""
    try:
        if (system or platform.system()) != "Linux":
            res = parse_host_cpu(None, None)
            res["error"] = "UNSUPPORTED_PLATFORM"
            return res
        err: str | None = None
        try:
            text = Path(cpuinfo_path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            text = ""
            err = f"CPUINFO_READ_FAILED:{type(exc).__name__}"
        res = parse_host_cpu(text, os.uname().release)
        if err:
            res["error"] = err
        return res
    except Exception as exc:  # noqa: BLE001 - diagnostic probe must never fail a run
        res = parse_host_cpu(None, None)
        res["error"] = f"HOST_CPU_PROBE_FAILED:{type(exc).__name__}"
        return res


def preflight_report_payload(report: Any) -> dict[str, object]:
    """Build the canonical dictionary for a PreflightReport excluding evidence_sha256."""
    evidence = getattr(report, "evidence", None)
    release_id = getattr(report, "release_id", None)
    if evidence is None or type(release_id) is not str or not release_id.strip():
        raise ValueError("PreflightReport missing underlying RuntimeEvidence or release_id")
    payload: dict[str, object] = {
        "schema_version": "paper1-nvidia-preflight-v2",
        "release_id": release_id,
        "captured_on_gpu_host": bool(evidence.captured_on_gpu_host),
        "image_digest": str(evidence.image_digest),
        "gpu_count": int(evidence.gpu_count),
        "gpu_name": evidence.gpu_name,
        "gpu_uuid": evidence.gpu_uuid,
        "gpu_total_memory_mib": evidence.gpu_total_memory_mib,
        "mig_mode": evidence.mig_mode,
        "driver_version": evidence.driver_version,
        "cuda_runtime_version": evidence.cuda_runtime_version,
        "torch_version": evidence.torch_version,
        "vllm_version": evidence.vllm_version,
        "harness_python_version": str(evidence.harness_python_version),
        "vcpu_count": int(evidence.vcpu_count),
        "ram_total_gb": float(evidence.ram_total_gb),
        "workspace_free_disk_gb": float(evidence.workspace_free_disk_gb),
        "listening_ports": list(evidence.listening_ports),
        "listening_sockets": [dict(x) for x in getattr(evidence, "listening_sockets", ())],
        "foreign_gpu_pids": list(evidence.foreign_gpu_pids),
        "observed_model_revisions": dict(evidence.observed_model_revisions),
        "gpu_temperature_c": evidence.gpu_temperature_c,
        "nvidia_smi_sha256": str(evidence.nvidia_smi_sha256),
        "vllm_cli_help_sha256": str(evidence.vllm_cli_help_sha256),
        "effective_serving_config_sha256": str(evidence.effective_serving_config_sha256),
        "sanitized_log_sha256": hashlib.sha256(
            str(evidence.sanitized_log_excerpt).encode("utf-8")
        ).hexdigest(),
        "gpu_health_checked": bool(evidence.gpu_health_checked),
    }
    # Backward compatible: the key joins the digest only when captured, so the digest of evidence
    # written before the field existed is unchanged.
    host_cpu = getattr(evidence, "host_cpu", None)
    if host_cpu:
        payload["host_cpu"] = dict(host_cpu)
    return payload


def verify_preflight_report(report: Any) -> str:
    """Recompute and verify PreflightReport.evidence_sha256 from its RuntimeEvidence."""
    if report is None or getattr(report, "preflight_ok", False) is not True:
        raise ValueError("PreflightReport is missing or not preflight_ok=True")
    if tuple(getattr(report, "errors", ())) != ():
        raise ValueError("PreflightReport contains errors")
    recorded = require_sha256_hex(
        getattr(report, "evidence_sha256", ""),
        field_name="PreflightReport.evidence_sha256",
    )
    recomputed = canonical_sha256(preflight_report_payload(report))
    if recomputed != recorded:
        raise ValueError(
            f"PreflightReport evidence_sha256 digest mismatch: recorded={recorded} recomputed={recomputed}"
        )
    return recomputed


def qualification_report_payload(report: Any) -> dict[str, object]:
    """Build the canonical dictionary for a QualificationReport excluding evidence_sha256."""
    measurements_list = [
        {
            "model_id": str(m.model_id),
            "regime_id": str(m.regime_id),
            "block_index": int(m.block_index),
            "condition": str(m.condition),
            "setup_attempts": int(m.setup_attempts),
            "measured_attempts": int(m.measured_attempts),
            "mean_client_latency_ms": float(m.mean_client_latency_ms),
            "measured_makespan_ms": float(m.measured_makespan_ms),
            "overlap_observed": bool(m.overlap_observed),
            "queued_while_active_observed": bool(m.queued_while_active_observed),
            "event_integrity_ok": bool(m.event_integrity_ok),
            "fixed_length_incomplete": int(m.fixed_length_incomplete),
        }
        for m in getattr(report, "measurements", ())
    ]
    raw_inv = validate_raw_file_inventory(getattr(report, "raw_file_inventory", {}) or {})
    return {
        "schema_version": "paper1-nvidia-qualification-v2",
        "status": str(report.status),
        "main_allowed": bool(report.main_allowed),
        "attempts_per_model": int(report.attempts_per_model),
        "total_overhead_attempts": int(report.total_overhead_attempts),
        "reasons": [str(r) for r in report.reasons],
        "source_sha256": str(getattr(report, "source_sha256", "")),
        "config_sha256": str(getattr(report, "config_sha256", "")),
        "runtime_sha256": str(getattr(report, "runtime_sha256", "")),
        "raw_file_inventory": raw_inv,
        "measurements": measurements_list,
    }


def verify_qualification_report(report: Any) -> str:
    """Recompute and verify QualificationReport.evidence_sha256 from its full measurement rows."""
    if not getattr(report, "main_allowed", False) or getattr(report, "status", "") != "QUALIFIED":
        raise ValueError("QualificationReport is not QUALIFIED / main_allowed")
    if not getattr(report, "measurements", ()):
        raise ValueError("QualificationReport missing underlying ConditionBlockMeasurement rows")
    recorded = require_sha256_hex(
        getattr(report, "evidence_sha256", ""),
        field_name="QualificationReport.evidence_sha256",
    )
    recomputed = canonical_sha256(qualification_report_payload(report))
    if recomputed != recorded:
        raise ValueError(
            f"QualificationReport evidence_sha256 digest mismatch: recorded={recorded} recomputed={recomputed}"
        )
    return recomputed


def capacity_report_payload(report: Any) -> dict[str, object]:
    """Build the canonical dictionary for a CapacityReport excluding evidence_sha256."""
    probes_list = [
        {
            "rate_rps": float(p.rate_rps),
            "passed": bool(p.passed),
            "completion_ratio": float(p.completion_ratio),
            "queue_slope_per_s": float(p.queue_slope_per_s),
            "reasons": [str(r) for r in p.reasons],
            "observation": {
                "rate_rps": float(p.observation.rate_rps),
                "attempted_requests": int(p.observation.attempted_requests),
                "completed_requests": int(p.observation.completed_requests),
                "model_or_server_errors": int(p.observation.model_or_server_errors),
                "safety_cap_reached": bool(p.observation.safety_cap_reached),
                "dispatch_lag_p99_s": float(p.observation.dispatch_lag_p99_s),
                "window_mean_q": [float(q) for q in p.observation.window_mean_q],
                "resource_samples_count": int(p.observation.resource_samples_count),
            },
        }
        for p in getattr(report, "probes", ())
    ]
    # A failing probe can carry non-finite values (NONFINITE_METRIC, e.g. a probe with 0 completions):
    # they are recorded as null and listed in ``nonfinite_fields`` (decision of 2026-11-21). Before,
    # the canonical digest refused them and a RESOLVED search crashed estimate. A report with only
    # finite values has no ``nonfinite_fields`` key, so its payload and digest are unchanged.
    nonfinite: list[str] = []
    for i, probe in enumerate(probes_list):
        for key in ("rate_rps", "completion_ratio", "queue_slope_per_s"):
            if not math.isfinite(probe[key]):  # type: ignore[arg-type]
                probe[key] = None
                nonfinite.append(f"probes[{i}].{key}")
        obs = probe["observation"]
        for key in ("rate_rps", "dispatch_lag_p99_s"):
            if not math.isfinite(obs[key]):  # type: ignore[index]
                obs[key] = None  # type: ignore[index]
                nonfinite.append(f"probes[{i}].observation.{key}")
        wq = obs["window_mean_q"]  # type: ignore[index]
        for j, q in enumerate(wq):
            if not math.isfinite(q):
                wq[j] = None
                nonfinite.append(f"probes[{i}].observation.window_mean_q[{j}]")
    bracket = getattr(report, "bracket", None)
    raw_inv = validate_raw_file_inventory(getattr(report, "raw_file_inventory", {}) or {})
    if getattr(report, "schema_version", "paper1-nvidia-capacity-v2") == "paper1-nvidia-capacity-v3":
        # Signed uniform-cap amendment B2 (2026-11-25): closed-loop mu_hat(16) qualification. No R0
        # and no bracket; lambda_cap_hat is the mean of the replicates' mu16_rps. Replicate values
        # are finite or null (P10: halves null with ``halves_note``), never NaN.
        lam = getattr(report, "lambda_cap_hat", None)
        diff = getattr(report, "replicate_relative_diff", None)
        payload_v3: dict[str, object] = {
            "schema_version": "paper1-nvidia-capacity-v3",
            "method": str(report.method),
            "model_id": str(report.model_id),
            "status": str(report.status),
            "lambda_cap_hat_rps": float(lam) if lam is not None else None,
            "bracket_rps": None,
            "replicates": [dict(r) for r in getattr(report, "replicates", ())],
            "replicate_relative_diff": float(diff) if diff is not None else None,
            "qualification_completions": getattr(report, "qualification_completions", None),
            "next_qualification_completions": getattr(report, "next_qualification_completions", None),
            "probe_count": int(report.probe_count),
            "source_sha256": str(getattr(report, "source_sha256", "")),
            "config_sha256": str(getattr(report, "config_sha256", "")),
            "runtime_sha256": str(getattr(report, "runtime_sha256", "")),
            "raw_file_inventory": raw_inv,
            "probes": probes_list,
        }
        if nonfinite:
            payload_v3["nonfinite_fields"] = nonfinite
        return payload_v3
    payload: dict[str, object] = {
        "schema_version": "paper1-nvidia-capacity-v2",
        "model_id": str(report.model_id),
        "status": str(report.status),
        "initial_r0_rps": float(report.initial_r0),
        "lambda_cap_hat_rps": (
            float(report.lambda_cap_hat) if report.lambda_cap_hat is not None else None
        ),
        "bracket_rps": [float(bracket[0]), float(bracket[1])] if bracket is not None else None,
        "probe_count": int(report.probe_count),
        "source_sha256": str(getattr(report, "source_sha256", "")),
        "config_sha256": str(getattr(report, "config_sha256", "")),
        "runtime_sha256": str(getattr(report, "runtime_sha256", "")),
        "raw_file_inventory": raw_inv,
        "probes": probes_list,
    }
    if nonfinite:
        payload["nonfinite_fields"] = nonfinite
    return payload


def verify_capacity_report(report: Any, *, require_resolved: bool = True) -> str:
    """Recompute and verify CapacityReport.evidence_sha256 from all probe observations.

    ``require_resolved=False`` only verifies the digest (a v3 report is read back whatever its
    status, so that a CAPACITY_REPLICATES_DISAGREE file cannot be edited into RESOLVED unnoticed).
    """
    if require_resolved and (
        getattr(report, "status", "") != "RESOLVED" or getattr(report, "lambda_cap_hat", None) is None
    ):
        raise ValueError(
            f"CapacityReport for {getattr(report, 'model_id', '?')} is not RESOLVED "
            f"(status {getattr(report, 'status', '?')})"
        )
    recorded = require_sha256_hex(
        getattr(report, "evidence_sha256", ""),
        field_name="CapacityReport.evidence_sha256",
    )
    recomputed = canonical_sha256(capacity_report_payload(report))
    if recomputed != recorded:
        raise ValueError(
            f"CapacityReport evidence_sha256 digest mismatch for {report.model_id}: "
            f"recorded={recorded} recomputed={recomputed}"
        )
    return recomputed


_WARMUP_TIMEOUT_SOURCES = frozenset({"PRIOR_SAME_CELL", "OPEN_LOOP_SCHEDULE", "PRIOR_STAGE_BOUND"})


def normalize_warmup_timeouts(timeouts: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Canonical form of the frozen per-run warm-up timeouts (run-limits record L2, T-b)."""
    if not isinstance(timeouts, Mapping):
        raise ValueError("warmup_timeouts must be a mapping")  # noqa: TRY004
    out: dict[str, dict[str, Any]] = {}
    for run_id, entry in sorted(timeouts.items()):
        if not isinstance(entry, Mapping):
            raise ValueError(f"warmup_timeouts[{run_id!r}] must be a mapping")  # noqa: TRY004
        timeout = entry.get("timeout_s")
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
            raise ValueError(f"warmup_timeouts[{run_id!r}].timeout_s must be a positive integer")
        source = entry.get("source")
        if source not in _WARMUP_TIMEOUT_SOURCES:
            raise ValueError(f"warmup_timeouts[{run_id!r}].source is unknown: {source!r}")
        t_hat = entry.get("t_hat_s")
        out[str(run_id)] = {
            "expected_warmup_s": float(entry["expected_warmup_s"]),
            "timeout_s": int(timeout),
            "source": str(source),
            "t_hat_s": None if t_hat is None else float(t_hat),
            "expected_drain_s": float(entry["expected_drain_s"]),
        }
    return out


def scenario_freeze_payload(freeze: Any) -> dict[str, object]:
    """Build the canonical dictionary for a ScenarioFreeze excluding freeze_sha256."""
    schedules_dict = {}
    for run_id, sched in sorted(getattr(freeze, "concrete_schedules", {}).items()):
        schedules_dict[str(run_id)] = {
            "run_id": str(sched.run_id),
            "model_id": str(sched.model_id),
            "stage": str(sched.stage),
            "rho_nominal": float(sched.rho_nominal) if sched.rho_nominal is not None else None,
            "actual_lambda_rps": float(sched.actual_lambda),
            "arrival_offsets_s": [float(x) for x in sched.arrival_offsets_s],
            "skeleton_sha256": str(getattr(sched, "skeleton_sha256", "")),
            "schedule_sha256": str(sched.schedule_sha256),
        }
    raw_inv = validate_raw_file_inventory(getattr(freeze, "raw_file_inventory", {}) or {})
    quantiles = getattr(freeze, "deadline_quantiles_ms", None)
    labelled: dict[str, Any] = {}
    if quantiles is not None:
        # Campaign v4 (DR-5 R5.6). Absent for earlier campaigns: their payload is unchanged.
        labelled["deadline_quantiles_ms"] = {
            str(model): {str(label): float(value) for label, value in sorted(labels.items())}
            for model, labels in sorted(quantiles.items())
        }
        for model, labels in labelled["deadline_quantiles_ms"].items():
            grid = [float(x) for x in freeze.deadline_grids.get(model, ())]
            if any(value not in grid for value in labels.values()):
                raise ValueError(f"deadline_quantiles_ms[{model!r}] has a value outside the deadline grid")
    timeouts = getattr(freeze, "warmup_timeouts", None)
    if timeouts is not None:
        # Run-limits record L2 (T-b). Absent for campaigns frozen without a timing prior: their
        # payload and digest are unchanged.
        labelled["warmup_timeouts"] = normalize_warmup_timeouts(timeouts)
    prior_sha = getattr(freeze, "timing_prior_sha256", None)
    if prior_sha is not None:
        # Ruling R9: provenance of the timeouts; absent when no prior was used.
        labelled["timing_prior_sha256"] = require_sha256_hex(
            prior_sha, field_name="ScenarioFreeze.timing_prior_sha256"
        )
    report_sha = getattr(freeze, "feasibility_report_sha256", None)
    if report_sha is not None:
        # Run-limits record L6 (ruling R13): the feasibility report the freeze passed; absent when
        # no timing prior was used.
        labelled["feasibility_report_sha256"] = require_sha256_hex(
            report_sha, field_name="ScenarioFreeze.feasibility_report_sha256"
        )
    provenance = getattr(freeze, "capacity_provenance", None)
    if provenance is not None:
        # Config-digest note option A' (signed 2026-12-07): per-model provenance of capacity reports
        # from two campaign v4 DEV campaigns. Absent for every other freeze: payload unchanged.
        labelled["capacity_provenance"] = {
            str(model): {
                "source_campaign_id": str(entry["source_campaign_id"]),
                "config_sha256": require_sha256_hex(
                    entry["config_sha256"], field_name=f"capacity_provenance[{model!r}].config_sha256"
                ),
                "runtime_sha256": require_sha256_hex(
                    entry["runtime_sha256"], field_name=f"capacity_provenance[{model!r}].runtime_sha256"
                ),
            }
            for model, entry in sorted(provenance.items())
        }
    return {
        **labelled,
        "schema_version": "paper1-nvidia-scenario-freeze-v2",
        "capacities_rps": {str(k): float(v) for k, v in sorted(freeze.capacities.items())},
        "capacity_evidence_sha256": dict(
            sorted(getattr(freeze, "capacity_evidence_sha256", {}).items())
        ),
        "deadline_grids_ms": {
            str(k): [float(x) for x in v] for k, v in sorted(freeze.deadline_grids.items())
        },
        "deadline_source_sha256": dict(
            sorted(getattr(freeze, "deadline_source_sha256", {}).items())
        ),
        "source_sha256": str(getattr(freeze, "source_sha256", "")),
        "config_sha256": str(getattr(freeze, "config_sha256", "")),
        "runtime_sha256": str(getattr(freeze, "runtime_sha256", "")),
        "raw_file_inventory": raw_inv,
        "schedules": schedules_dict,
    }


def verify_scenario_freeze(freeze: Any) -> str:
    """Recompute and verify ScenarioFreeze.freeze_sha256 from all upstream digests and schedules."""
    recorded = require_sha256_hex(
        getattr(freeze, "freeze_sha256", ""),
        field_name="ScenarioFreeze.freeze_sha256",
    )
    recomputed = canonical_sha256(scenario_freeze_payload(freeze))
    if recomputed != recorded:
        raise ValueError(
            f"ScenarioFreeze freeze_sha256 digest mismatch: recorded={recorded} recomputed={recomputed}"
        )
    return recomputed


def _verify_upstream_report_provenance(
    report: Any,
    *,
    label: str,
    expected_source_sha256: str,
    expected_config_sha256: str,
    expected_runtime_sha256: str,
    main_raw_inventory: Mapping[str, str],
    allowed_config_sha256s: set[str] | None = None,
    inventory_namespace: str | None = None,
) -> None:
    rep_src = require_sha256_hex(
        getattr(report, "source_sha256", ""),
        field_name=f"{label}.source_sha256 (production provenance required)",
    )
    rep_cfg = require_sha256_hex(
        getattr(report, "config_sha256", ""),
        field_name=f"{label}.config_sha256 (production provenance required)",
    )
    rep_rt = require_sha256_hex(
        getattr(report, "runtime_sha256", ""),
        field_name=f"{label}.runtime_sha256 (production provenance required)",
    )
    if rep_src != expected_source_sha256:
        raise ValueError(
            f"{label} provenance mismatch on source_sha256: report={rep_src}, main={expected_source_sha256}"
        )
    valid_cfgs = {expected_config_sha256} | (allowed_config_sha256s or set())
    if rep_cfg not in valid_cfgs:
        raise ValueError(
            f"{label} provenance mismatch on config_sha256: report={rep_cfg}, main={expected_config_sha256}"
        )
    if rep_rt != expected_runtime_sha256:
        raise ValueError(
            f"{label} provenance mismatch on runtime_sha256: report={rep_rt}, main={expected_runtime_sha256}"
        )
    rep_inv = validate_raw_file_inventory(getattr(report, "raw_file_inventory", None) or {})
    if not rep_inv:
        raise ValueError(f"{label} provenance missing non-empty raw_file_inventory")
    for rel_path, sha in rep_inv.items():
        # Config-digest note option A': a capacity report of another campaign is keyed under it.
        main_key = f"{inventory_namespace}/{rel_path}" if inventory_namespace else rel_path
        if main_raw_inventory.get(main_key) != sha:
            raise ValueError(
                f"{label} raw_file_inventory[{main_key!r}] mismatch with main raw_file_inventory"
            )


def _verify_mapping_provenance(
    payload: Mapping[str, object],
    *,
    label: str,
    expected_source_sha256: str,
    expected_config_sha256: str,
    expected_runtime_sha256: str,
    main_raw_inventory: Mapping[str, str],
    allowed_config_sha256s: set[str] | None = None,
    inventory_namespace: str | None = None,
) -> None:
    rep_src = require_sha256_hex(
        payload.get("source_sha256"),
        field_name=f"{label}.source_sha256 (production provenance required)",
    )
    rep_cfg = require_sha256_hex(
        payload.get("config_sha256"),
        field_name=f"{label}.config_sha256 (production provenance required)",
    )
    rep_rt = require_sha256_hex(
        payload.get("runtime_sha256"),
        field_name=f"{label}.runtime_sha256 (production provenance required)",
    )
    if rep_src != expected_source_sha256:
        raise ValueError(
            f"{label} provenance mismatch on source_sha256: report={rep_src}, main={expected_source_sha256}"
        )
    valid_cfgs = {expected_config_sha256} | (allowed_config_sha256s or set())
    if rep_cfg not in valid_cfgs:
        raise ValueError(
            f"{label} provenance mismatch on config_sha256: report={rep_cfg}, main={expected_config_sha256}"
        )
    if rep_rt != expected_runtime_sha256:
        raise ValueError(
            f"{label} provenance mismatch on runtime_sha256: report={rep_rt}, main={expected_runtime_sha256}"
        )
    rep_inv = validate_raw_file_inventory(
        _require_mapping(payload.get("raw_file_inventory") or {}, label=f"{label}.raw_file_inventory")
    )
    if not rep_inv:
        raise ValueError(f"{label} provenance missing non-empty raw_file_inventory")
    for rel_path, sha in rep_inv.items():
        # Config-digest note option A': a capacity report of another campaign is keyed under it.
        main_key = f"{inventory_namespace}/{rel_path}" if inventory_namespace else rel_path
        if main_raw_inventory.get(main_key) != sha:
            raise ValueError(
                f"{label} raw_file_inventory[{main_key!r}] mismatch with main raw_file_inventory"
            )


def verify_v4_capacity_provenance(
    calibration_config_sha256: object,
    capacity_provenance: object,
    active_models: Sequence[str],
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """Config-digest note option A' (signed 2026-12-07): the per-model calibration provenance.

    Exactly two different contract digests, one per model, each recorded by the scenario freeze
    for that model with its fixed source campaign (7B <- nvidia-campaign-v4-dev, 3B <-
    nvidia-campaign-v4-dev-3b). Returns (digests, provenance). Raises ``ValueError``.
    """
    from paper1.nvidia_calibration import V4_CALIBRATING_CAMPAIGNS

    if calibration_config_sha256 is None or capacity_provenance is None:
        raise ValueError(
            "per-model calibration provenance needs both calibration_config_sha256 and the scenario "
            "freeze capacity_provenance"
        )
    cal = _require_mapping(calibration_config_sha256, label="calibration_config_sha256")
    prov = _require_mapping(capacity_provenance, label="scenario_freeze.capacity_provenance")
    if set(cal) != set(V4_CALIBRATING_CAMPAIGNS) or set(prov) != set(cal) or set(active_models) != set(cal):
        raise ValueError("per-model calibration provenance must name exactly main7b and external3b")
    digests = {
        str(m): require_sha256_hex(cal[m], field_name=f"calibration_config_sha256[{m!r}]") for m in sorted(cal)
    }
    if len(set(digests.values())) != 2:
        raise ValueError("calibration_config_sha256 must hold two different contract digests")
    clean: dict[str, dict[str, str]] = {}
    for model_id, digest in digests.items():
        entry = _require_mapping(prov[model_id], label=f"capacity_provenance[{model_id!r}]")
        if (
            set(entry) != {"source_campaign_id", "config_sha256", "runtime_sha256"}
            or entry.get("source_campaign_id") != V4_CALIBRATING_CAMPAIGNS[model_id]
            or entry.get("config_sha256") != digest
        ):
            raise ValueError(
                f"capacity_provenance[{model_id!r}] does not record the signed contract digest of "
                f"{V4_CALIBRATING_CAMPAIGNS[model_id]} (config_sha256)"
            )
        clean[model_id] = {
            "source_campaign_id": V4_CALIBRATING_CAMPAIGNS[model_id],
            "config_sha256": digest,
            "runtime_sha256": require_sha256_hex(
                entry.get("runtime_sha256"), field_name=f"capacity_provenance[{model_id!r}].runtime_sha256"
            ),
        }
    return digests, clean


def verify_shared_calibration_reuse(
    *,
    source_calibration_fingerprint: Mapping[str, object],
    target_fingerprint: Mapping[str, object],
    calibration_amendment_receipt: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Verify that DEVELOPMENT calibration can be reused in FINAL without silent hardware/runtime drift."""
    _require_mapping(source_calibration_fingerprint, label="source_calibration_fingerprint")
    _require_mapping(target_fingerprint, label="target_fingerprint")
    required_keys = ("gpu_uuid", "image_digest", "source_sha256", "runtime_sha256")
    optional_equivalence_keys = (
        "gpu_name",
        "gpu_total_memory_mib",
        "mig_mode",
        "driver_version",
        "cuda_runtime_version",
        "vllm_version",
        "vllm_git_commit",
        "effective_serving_config_sha256",
        "model_revisions",
        "observed_model_revisions",
    )
    drifted_keys: list[str] = []
    for key in required_keys:
        src_val = str(source_calibration_fingerprint.get(key) or "").strip()
        tgt_val = str(target_fingerprint.get(key) or "").strip()
        if not src_val or not tgt_val:
            raise ValueError(f"calibration reuse check missing required fingerprint field {key!r}")
        if src_val != tgt_val:
            drifted_keys.append(key)
    for opt_key in optional_equivalence_keys:
        src_present = opt_key in source_calibration_fingerprint and source_calibration_fingerprint[opt_key] is not None
        tgt_present = opt_key in target_fingerprint and target_fingerprint[opt_key] is not None
        if (src_present or tgt_present) and (
            source_calibration_fingerprint.get(opt_key) != target_fingerprint.get(opt_key)
        ):
            drifted_keys.append(opt_key)
    if drifted_keys:
        if calibration_amendment_receipt is None:
            raise ValueError(
                f"silent calibration reuse forbidden: hardware/runtime drift on {drifted_keys}; "
                "re-run pre-FINAL calibration and record a calibration_amendment_receipt"
            )
        _require_mapping(calibration_amendment_receipt, label="calibration_amendment_receipt")
        if calibration_amendment_receipt.get("schema_version") != "paper1-nvidia-calibration-amendment-v1":
            raise ValueError("invalid calibration_amendment_receipt schema_version")
        if calibration_amendment_receipt.get("final_started") is True:
            raise ValueError("calibration_amendment_receipt must be recorded pre-FINAL before FINAL starts")
        require_sha256_hex(
            calibration_amendment_receipt.get("recalibrated_qualification_sha256"),
            field_name="calibration_amendment_receipt.recalibrated_qualification_sha256",
        )
        if calibration_amendment_receipt.get("recalibrated_scenario_freeze_sha256") is not None:
            require_sha256_hex(
                calibration_amendment_receipt.get("recalibrated_scenario_freeze_sha256"),
                field_name="calibration_amendment_receipt.recalibrated_scenario_freeze_sha256",
            )
        for key in required_keys:
            if str(calibration_amendment_receipt.get(key) or "").strip() != str(target_fingerprint.get(key) or "").strip():
                raise ValueError(
                    f"calibration_amendment_receipt.{key} does not match target_fingerprint.{key}"
                )
        for opt_key in drifted_keys:
            if opt_key in calibration_amendment_receipt and (
                calibration_amendment_receipt.get(opt_key) != target_fingerprint.get(opt_key)
            ):
                raise ValueError(
                    f"calibration_amendment_receipt.{opt_key} does not match target_fingerprint.{opt_key}"
                )
        return {
            "reuse_mode": "AMENDED_RECALIBRATION",
            "drifted_keys": tuple(drifted_keys),
            "target_gpu_uuid": str(target_fingerprint["gpu_uuid"]),
        }
    return {
        "reuse_mode": "SHARED_CALIBRATION_REUSED",
        "drifted_keys": (),
        "target_gpu_uuid": str(target_fingerprint["gpu_uuid"]),
    }


_EXPECTED_MODEL_FREEZE_RECEIPT_KEYS = frozenset(
    {
        "schema_version",
        "manifest_schema_version",
        "manifest_payload_sha256",
        "manifest_file_sha256",
        "selection_provenance_sha256",
        "source_inventory_sha256",
        "crps_policy_schema_version",
        "crps_implementation_version",
        "units",
        "winning_family",
        "receipt_sha256",
    }
)

_EXPECTED_FROZEN_MODEL_MANIFEST_KEYS = frozenset(
    {
        "schema_version",
        "frozen",
        "winning_family",
        "service_model",
        "length_model",
        "mean_crps_by_family",
        "selection_report",
        "freeze_context",
        "manifest_sha256",
    }
)
# D-R3 (decision record 2026-11-13-paper1-analysis-chain-defects, signed; src/paper1 edit
# authorised in chat 2026-11-13): the B0 baseline frozen beside the winner is optional.
_OPTIONAL_FROZEN_MODEL_MANIFEST_KEYS = frozenset({"baseline_service_model"})


V4_CAMPAIGN_ID_PREFIX = "nvidia-campaign-v4"
V4_FINAL_NO_MODEL_FREEZE = (
    "a campaign v4 FINAL manifest carries no model freeze (sample-size record §6A.1 C2)"
)
_MODEL_FREEZE_MANIFEST_KEYS = (
    "model_freeze_receipt_sha256",
    "model_freeze_evidence",
    "model_freeze_receipt_sha256_external3b",
)


def is_v4_campaign_id(campaign_id: str) -> bool:
    """True for a campaign v4 id (decision (e) of the sample-size record is scoped to v4)."""
    return str(campaign_id).startswith(V4_CAMPAIGN_ID_PREFIX)


def v4_final_contract(contract_mode: object, campaign_id: object, cfg: Any | None = None) -> bool:
    """The one v4 FINAL condition (reviewer round-16 ruling item 55 (1)): of the main-manifest check and build here
    and of ``paper1ctl freeze`` / ``collect`` (``nvidia_commands`` re-exports it). A campaign v4 by its id, or by the
    schema 1.3.0 of its resolved config, with the FINAL contract mode. Sample-size record 2026-12-04 §6A.1 C1/C2,
    decision (e): a campaign v4 FINAL resolves no model-freeze bundle; the model freezes come after the sealed collect
    and its export. v2/v3 FINAL are not v4."""
    return str(getattr(contract_mode, "value", contract_mode)) == "FINAL" and (
        is_v4_campaign_id(str(campaign_id)) or getattr(cfg, "schema_version", None) == "1.3.0"
    )


def resolve_final_model_freeze_paths(
    campaign_dir: Path,
    hooks: Mapping[str, Any] | None = None,
    *,
    allow_sibling_fallback: bool = True,
) -> tuple[Path, Path]:
    """Resolve (manifest.json, freeze-receipt.json) paths for a FINAL campaign.

    ``allow_sibling_fallback=False`` (campaign v4) removes the lookup in a sibling
    ``nvidia-campaign-v2-dev`` directory: a v4 campaign must carry its 7B freeze bundle in its
    own directory or name it explicitly, so that a bundle of an older campaign is never picked
    up silently.
    """
    c_dir = Path(campaign_dir)
    if isinstance(hooks, Mapping):
        if hooks.get("frozen_model_bundle_dir"):
            b_dir = Path(str(hooks["frozen_model_bundle_dir"]))
            return (b_dir / "manifest.json", b_dir / "freeze-receipt.json")
        if hooks.get("frozen_model_manifest_path") or hooks.get("model_freeze_receipt_path"):
            r_path = (
                Path(str(hooks["model_freeze_receipt_path"]))
                if hooks.get("model_freeze_receipt_path")
                else c_dir / "manifest" / "frozen-models-main7b" / "freeze-receipt.json"
            )
            m_path = (
                Path(str(hooks["frozen_model_manifest_path"]))
                if hooks.get("frozen_model_manifest_path")
                else r_path.parent / "manifest.json"
            )
            return (m_path, r_path)

    candidate_dirs = (
        c_dir / "manifest" / "frozen-models-main7b",
        c_dir / "frozen-models-main7b",
        *(
            (
                c_dir.parent / "nvidia-campaign-v2-dev" / "manifest" / "frozen-models-main7b",
                c_dir.parent / "nvidia-campaign-v2-dev" / "frozen-models-main7b",
            )
            if allow_sibling_fallback
            else ()
        ),
    )
    for b_dir in candidate_dirs:
        m_cand = b_dir / "manifest.json"
        r_cand = b_dir / "freeze-receipt.json"
        if m_cand.is_file() or r_cand.is_file():
            return (m_cand, r_cand)

    legacy_receipt = c_dir / "manifest" / "model-freeze-receipt.json"
    legacy_manifest = c_dir / "manifest" / "model-freeze-manifest.json"
    if legacy_receipt.is_file() or legacy_manifest.is_file():
        return (legacy_manifest, legacy_receipt)

    default_dir = c_dir / "manifest" / "frozen-models-main7b"
    return (default_dir / "manifest.json", default_dir / "freeze-receipt.json")


def _freeze_receipt_payload_sha256(payload: Mapping[str, object]) -> str:
    return hashlib.sha256(canonical_json_bytes(payload) + b"\n").hexdigest()


def verify_model_freeze_evidence(
    evidence: Mapping[str, object],
    *,
    expected_receipt_sha256: str,
    expected_shared_calibration_config_sha256: str | None = None,
) -> dict[str, object]:
    """Verify embedded model_freeze_evidence inside a FINAL main manifest."""
    ev = _require_mapping(evidence, label="model_freeze_evidence")
    exp_receipt_sha = require_sha256_hex(
        expected_receipt_sha256, field_name="expected_receipt_sha256"
    )
    if ev.get("schema_version") != "paper1-nvidia-model-freeze-evidence-v1":
        raise ValueError(
            f"invalid model_freeze_evidence.schema_version: {ev.get('schema_version')!r}"
        )
    receipt_obj = _require_mapping(ev.get("receipt"), label="model_freeze_evidence.receipt")
    if set(receipt_obj.keys()) != _EXPECTED_MODEL_FREEZE_RECEIPT_KEYS:
        raise ValueError(
            f"model_freeze_evidence.receipt keys mismatch: {sorted(receipt_obj.keys())}"
        )
    if receipt_obj.get("schema_version") != "paper1-model-freeze-receipt-v1":
        raise ValueError(
            f"invalid freeze receipt schema_version: {receipt_obj.get('schema_version')!r}"
        )
    if receipt_obj.get("manifest_schema_version") != "paper1-frozen-model-manifest-v2":
        raise ValueError(
            f"invalid freeze receipt manifest_schema_version: {receipt_obj.get('manifest_schema_version')!r}"
        )
    stored_receipt_sha = require_sha256_hex(
        receipt_obj.get("receipt_sha256"),
        field_name="model_freeze_evidence.receipt.receipt_sha256",
    )
    receipt_core = {k: v for k, v in receipt_obj.items() if k != "receipt_sha256"}
    recomputed_receipt_sha = _freeze_receipt_payload_sha256(receipt_core)
    if recomputed_receipt_sha != stored_receipt_sha:
        raise ValueError(
            f"model_freeze_evidence receipt_sha256 mismatch: stored={stored_receipt_sha} != recomputed={recomputed_receipt_sha}"
        )
    if recomputed_receipt_sha != exp_receipt_sha:
        raise ValueError(
            f"model_freeze_evidence receipt_sha256 {recomputed_receipt_sha} != model_freeze_receipt_sha256 {exp_receipt_sha}"
        )
    ev_receipt_sha = require_sha256_hex(
        ev.get("receipt_sha256"), field_name="model_freeze_evidence.receipt_sha256"
    )
    if ev_receipt_sha != exp_receipt_sha:
        raise ValueError("model_freeze_evidence.receipt_sha256 mismatch")

    for digest_key in (
        "manifest_payload_sha256",
        "manifest_file_sha256",
        "selection_provenance_sha256",
        "source_inventory_sha256",
    ):
        val = require_sha256_hex(
            ev.get(digest_key), field_name=f"model_freeze_evidence.{digest_key}"
        )
        if val != require_sha256_hex(
            receipt_obj.get(digest_key),
            field_name=f"model_freeze_evidence.receipt.{digest_key}",
        ):
            raise ValueError(f"model_freeze_evidence.{digest_key} disagrees with receipt")

    winning_family = str(ev.get("winning_family") or "").strip()
    if not winning_family or winning_family != str(receipt_obj.get("winning_family") or "").strip():
        raise ValueError("model_freeze_evidence.winning_family disagrees with receipt")

    source_phase = str(ev.get("source_phase") or "").strip()
    if source_phase != "DEVELOPMENT":
        raise ValueError(
            f"FINAL model_freeze_evidence requires DEVELOPMENT provenance (got source_phase={source_phase!r})"
        )
    source_campaign_id = validate_campaign_id(ev.get("source_campaign_id"))
    if "pilot" in source_campaign_id.lower():
        raise ValueError(
            f"FINAL model_freeze_evidence cannot originate from a pilot campaign: {source_campaign_id!r}"
        )
    adequacy = str(ev.get("model_a_selection_adequacy") or "").strip()
    if adequacy != "ADEQUATE_IN_DECLARED_REGION":
        raise ValueError(
            f"FINAL model_freeze_evidence requires model_a_selection_adequacy='ADEQUATE_IN_DECLARED_REGION' (got {adequacy!r})"
        )
    decl_region = ev.get("declared_operating_region")
    if (
        not isinstance(decl_region, (list, tuple))
        or not decl_region
        or not all(isinstance(x, str) and x.strip() for x in decl_region)
    ):
        raise ValueError(
            "FINAL model_freeze_evidence requires non-empty declared_operating_region"
        )
    for prov_sha_key in (
        "selection_adequacy_report_sha256",
        "fitted_model_sha256",
        "train_split_sha256",
        "selection_split_sha256",
        "shared_calibration_config_sha256",
    ):
        require_sha256_hex(
            ev.get(prov_sha_key), field_name=f"model_freeze_evidence.{prov_sha_key}"
        )
    if expected_shared_calibration_config_sha256 is not None:
        exp_shared = require_sha256_hex(
            expected_shared_calibration_config_sha256,
            field_name="expected_shared_calibration_config_sha256",
        )
        if ev.get("shared_calibration_config_sha256") != exp_shared:
            raise ValueError(
                "FINAL model_freeze_evidence shared_calibration_config_sha256 mismatch with study contract"
            )
    return dict(ev)


def extract_development_manifest_provenance(
    campaign_main_manifest: Mapping[str, object],
) -> dict[str, str]:
    """Verify a DEVELOPMENT campaign main-manifest.json and extract provenance required for pre-FINAL model freeze."""
    manifest_map = _require_mapping(campaign_main_manifest, label="campaign_main_manifest")
    source_campaign_id = validate_campaign_id(manifest_map.get("campaign_id"))
    source_phase = str(manifest_map.get("contract_mode") or "").strip()
    if source_phase != "DEVELOPMENT":
        raise ValueError(
            f"Pre-FINAL model freeze requires DEVELOPMENT campaign manifest (got contract_mode={source_phase!r})"
        )
    if "pilot" in source_campaign_id.lower():
        raise ValueError(
            f"Pre-FINAL model freeze cannot originate from pilot campaign {source_campaign_id!r}"
        )
    verify_manifest_integrity(
        manifest_map, campaign_id=source_campaign_id, require_main_schema=True
    )
    shared_cal_sha = require_sha256_hex(
        manifest_map.get("shared_calibration_config_sha256"),
        field_name="campaign_main_manifest.shared_calibration_config_sha256",
    )
    return {
        "source_phase": source_phase,
        "source_campaign_id": source_campaign_id,
        "shared_calibration_config_sha256": shared_cal_sha,
    }


def deadlines_s_from_grid_ms(grid_ms: Sequence[float]) -> tuple[float, ...]:
    """O2 rounding rule (deadline-grid binding record, section 3): ``ms / 1000.0``, exact."""
    vals = tuple(float(v) for v in grid_ms)
    if not vals or any(not math.isfinite(v) or v <= 0.0 for v in vals) or any(
        b <= a for a, b in itertools.pairwise(vals)
    ):
        raise ValueError(f"deadline grid must be non-empty, positive and strictly increasing, got {vals}")
    return tuple(v / 1000.0 for v in vals)


def _verify_frozen_deadlines(
    freeze_ctx: Mapping[str, object],
    *,
    expected_deadline_grids_ms: Mapping[str, Sequence[float]],
    deadline_model_id: str,
) -> None:
    """O2: the frozen deadlines equal the campaign's calibration grid of the model, in seconds.

    A recorded ``deadline_source`` must name the same model and the same grid. Its
    ``scenario_freeze_sha256`` is provenance only (the DEVELOPMENT freeze the grid was read from at
    model freeze); it is not compared with the FINAL campaign's freeze, which is a different file.
    """
    policy = freeze_ctx.get("evaluation_policy")
    if not isinstance(policy, Mapping):
        raise ValueError("manifest.freeze_context.evaluation_policy must be a mapping")  # noqa: TRY004
    if deadline_model_id not in expected_deadline_grids_ms:
        raise ValueError(f"no calibration deadline grid for model {deadline_model_id!r}")
    expected = deadlines_s_from_grid_ms(expected_deadline_grids_ms[deadline_model_id])
    actual = tuple(float(d) for d in policy.get("deadlines_s") or ())
    if actual != expected:
        raise ValueError(
            f"frozen evaluation deadlines_s {actual} != calibration grid of {deadline_model_id!r} "
            f"converted to seconds {expected} (deadline-grid binding O2)"
        )
    source = policy.get("deadline_source")
    if isinstance(source, Mapping):
        if str(source.get("model_id")) != deadline_model_id:
            raise ValueError("frozen deadline_source model_id differs from the evaluated model")
        src_grid = source.get("deadline_grid_ms")
        if not isinstance(src_grid, Sequence) or isinstance(src_grid, (str, bytes)):
            raise ValueError("frozen deadline_source deadline_grid_ms must be a list")  # noqa: TRY004
        if tuple(float(v) for v in src_grid) != tuple(
            float(v) for v in expected_deadline_grids_ms[deadline_model_id]
        ):
            raise ValueError(
                f"frozen deadline_source deadline_grid_ms differs from this campaign's {deadline_model_id!r} "
                "calibration grid (deadline-grid binding O2)"
            )


def verify_final_model_freeze_bundle(
    *,
    manifest_path: Path,
    receipt_path: Path,
    expected_shared_calibration_config_sha256: str | None = None,
    expected_receipt_sha256: str | None = None,
    expected_deadline_grids_ms: Mapping[str, Sequence[float]] | None = None,
    deadline_model_id: str | None = None,
) -> dict[str, object]:
    """Load and cryptographically verify a frozen DEVELOPMENT model bundle for FINAL.

    With ``expected_deadline_grids_ms`` and ``deadline_model_id`` (O2, deadline-grid binding), the
    frozen ``evaluation_policy.deadlines_s`` must equal that model's grid divided by 1000 exactly.
    """
    if (expected_deadline_grids_ms is None) != (deadline_model_id is None):
        raise ValueError("expected_deadline_grids_ms and deadline_model_id go together")
    m_path = Path(manifest_path)
    r_path = Path(receipt_path)
    if not r_path.is_file() or r_path.is_symlink():
        raise ValueError(f"FINAL phase requires a real model freeze receipt file at {r_path}")
    if not m_path.is_file() or m_path.is_symlink():
        raise ValueError(
            f"FINAL phase requires a real frozen model manifest.json alongside {r_path} (missing {m_path})"
        )
    try:
        receipt_raw = r_path.read_text(encoding="utf-8")
        receipt_obj = json.loads(
            receipt_raw,
            parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"invalid JSON constant {c}")),
        )
    except Exception as exc:
        raise ValueError(f"freeze-receipt.json is not valid JSON: {exc}") from exc
    if not isinstance(receipt_obj, Mapping):
        raise ValueError("freeze-receipt.json must be a JSON object")  # noqa: TRY004
    if set(receipt_obj.keys()) != _EXPECTED_MODEL_FREEZE_RECEIPT_KEYS:
        raise ValueError(
            f"freeze-receipt.json keys mismatch: expected {sorted(_EXPECTED_MODEL_FREEZE_RECEIPT_KEYS)}, got {sorted(receipt_obj.keys())}"
        )
    if receipt_obj.get("schema_version") != "paper1-model-freeze-receipt-v1":
        raise ValueError(
            f"unsupported freeze receipt schema_version: {receipt_obj.get('schema_version')!r}"
        )
    if receipt_obj.get("manifest_schema_version") != "paper1-frozen-model-manifest-v2":
        raise ValueError(
            f"unsupported manifest_schema_version in receipt: {receipt_obj.get('manifest_schema_version')!r}"
        )
    stored_receipt_sha = require_sha256_hex(
        receipt_obj.get("receipt_sha256"), field_name="freeze-receipt.receipt_sha256"
    )
    receipt_core = {k: v for k, v in receipt_obj.items() if k != "receipt_sha256"}
    recomputed_receipt_sha = _freeze_receipt_payload_sha256(receipt_core)
    if recomputed_receipt_sha != stored_receipt_sha:
        raise ValueError(
            f"freeze-receipt.json hash mismatch: recomputed {recomputed_receipt_sha} != stored {stored_receipt_sha}"
        )
    if expected_receipt_sha256 is not None:
        exp_sha = require_sha256_hex(
            expected_receipt_sha256, field_name="expected_receipt_sha256"
        )
        if stored_receipt_sha != exp_sha:
            raise ValueError(
                f"freeze-receipt.json receipt_sha256 {stored_receipt_sha} != expected {exp_sha}"
            )

    manifest_bytes = m_path.read_bytes()
    actual_manifest_file_sha = hashlib.sha256(manifest_bytes).hexdigest()
    expected_manifest_file_sha = require_sha256_hex(
        receipt_obj.get("manifest_file_sha256"),
        field_name="freeze-receipt.manifest_file_sha256",
    )
    if actual_manifest_file_sha != expected_manifest_file_sha:
        raise ValueError(
            f"manifest.json file SHA-256 {actual_manifest_file_sha} != receipt manifest_file_sha256 {expected_manifest_file_sha}"
        )
    try:
        manifest_obj = json.loads(
            manifest_bytes.decode("utf-8"),
            parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"invalid JSON constant {c}")),
        )
    except Exception as exc:
        raise ValueError(f"manifest.json is not valid JSON: {exc}") from exc
    if not isinstance(manifest_obj, Mapping):
        raise ValueError("manifest.json must be a JSON object")  # noqa: TRY004
    extra_keys = set(manifest_obj.keys()) - _EXPECTED_FROZEN_MODEL_MANIFEST_KEYS
    if (
        not _EXPECTED_FROZEN_MODEL_MANIFEST_KEYS <= set(manifest_obj.keys())
        or not extra_keys <= _OPTIONAL_FROZEN_MODEL_MANIFEST_KEYS
    ):
        raise ValueError(
            f"manifest.json keys mismatch: {sorted(manifest_obj.keys())}"
        )
    if "baseline_service_model" in manifest_obj:
        baseline = manifest_obj["baseline_service_model"]
        if not isinstance(baseline, Mapping) or baseline.get("family") != "token_linear":
            raise ValueError("manifest.json baseline_service_model must be a token_linear service model")
    if manifest_obj.get("schema_version") != "paper1-frozen-model-manifest-v2":
        raise ValueError(
            f"unsupported frozen model manifest schema_version: {manifest_obj.get('schema_version')!r}"
        )
    if manifest_obj.get("frozen") is not True:
        raise ValueError("manifest.json frozen flag must be True")

    stored_manifest_payload_sha = require_sha256_hex(
        manifest_obj.get("manifest_sha256"), field_name="manifest.manifest_sha256"
    )
    expected_manifest_payload_sha = require_sha256_hex(
        receipt_obj.get("manifest_payload_sha256"),
        field_name="freeze-receipt.manifest_payload_sha256",
    )
    manifest_core = {k: v for k, v in manifest_obj.items() if k != "manifest_sha256"}
    recomputed_manifest_payload_sha = _freeze_receipt_payload_sha256(manifest_core)
    if (
        recomputed_manifest_payload_sha != stored_manifest_payload_sha
        or recomputed_manifest_payload_sha != expected_manifest_payload_sha
    ):
        raise ValueError(
            "frozen model manifest_sha256 payload digest mismatch against freeze-receipt.json"
        )

    # Also invoke analysis.main.service_model.load_frozen_model_bundle when available in repo context
    try:
        from analysis.main.service_model import (
            ManifestIntegrityError,
            load_frozen_model_bundle,
        )
    except ImportError:
        load_frozen_model_bundle = None  # type: ignore[assignment]
        ManifestIntegrityError = ValueError  # type: ignore[assignment,misc]
    if load_frozen_model_bundle is not None:
        try:
            load_frozen_model_bundle(
                m_path, r_path, expected_receipt_sha256=stored_receipt_sha
            )
        except ManifestIntegrityError as exc:
            raise ValueError(f"frozen model bundle integrity check failed: {exc}") from exc

    freeze_ctx = _require_mapping(
        manifest_obj.get("freeze_context"), label="manifest.freeze_context"
    )
    sel_prov = _require_mapping(
        freeze_ctx.get("selection_provenance"),
        label="manifest.freeze_context.selection_provenance",
    )
    if expected_deadline_grids_ms is not None and deadline_model_id is not None:
        _verify_frozen_deadlines(
            freeze_ctx,
            expected_deadline_grids_ms=expected_deadline_grids_ms,
            deadline_model_id=deadline_model_id,
        )
    sel_prov_sha = _freeze_receipt_payload_sha256(sel_prov)
    if sel_prov_sha != require_sha256_hex(
        receipt_obj.get("selection_provenance_sha256"),
        field_name="freeze-receipt.selection_provenance_sha256",
    ):
        raise ValueError("selection_provenance_sha256 mismatch between manifest and receipt")

    src_digests = _require_mapping(
        freeze_ctx.get("source_file_digests"),
        label="manifest.freeze_context.source_file_digests",
    )
    dep_lock_sha = require_sha256_hex(
        freeze_ctx.get("dependency_lock_sha256"),
        field_name="manifest.freeze_context.dependency_lock_sha256",
    )
    src_inv_sha = _freeze_receipt_payload_sha256(
        {
            "source_file_digests": dict(src_digests),
            "dependency_lock_sha256": dep_lock_sha,
        }
    )
    if src_inv_sha != require_sha256_hex(
        receipt_obj.get("source_inventory_sha256"),
        field_name="freeze-receipt.source_inventory_sha256",
    ):
        raise ValueError("source_inventory_sha256 mismatch between manifest and receipt")

    eval_pol = _require_mapping(
        freeze_ctx.get("evaluation_policy"),
        label="manifest.freeze_context.evaluation_policy",
    )
    crps_pol = _require_mapping(
        freeze_ctx.get("crps_policy"),
        label="manifest.freeze_context.crps_policy",
    )
    svc_model = _require_mapping(
        manifest_obj.get("service_model"), label="manifest.service_model"
    )
    sel_report = _require_mapping(
        manifest_obj.get("selection_report"), label="manifest.selection_report"
    )
    winning_family = str(manifest_obj.get("winning_family") or "").strip()
    if (
        not winning_family
        or winning_family != str(receipt_obj.get("winning_family") or "").strip()
        or winning_family != str(svc_model.get("family") or "").strip()
        or winning_family != str(sel_report.get("winning_family") or "").strip()
    ):
        raise ValueError("winning_family mismatch across receipt, manifest, and selection_report")
    if str(receipt_obj.get("units") or "") != str(eval_pol.get("units") or ""):
        raise ValueError("units mismatch between receipt and manifest evaluation_policy")
    if str(receipt_obj.get("crps_policy_schema_version") or "") != str(
        crps_pol.get("schema_version") or ""
    ):
        raise ValueError("crps_policy_schema_version mismatch between receipt and manifest")

    # Enforce DEVELOPMENT provenance and selection adequacy requirements for FINAL
    ev_kind = str(sel_prov.get("evidence_kind") or "").strip()
    if not ev_kind or "PILOT" in ev_kind.upper() or "FINAL" in ev_kind.upper():
        raise ValueError(
            f"FINAL model freeze bundle has forbidden selection_provenance.evidence_kind: {ev_kind!r}"
        )
    source_phase = str(
        sel_prov.get("source_phase") or sel_prov.get("contract_mode") or ""
    ).strip()
    if source_phase != "DEVELOPMENT":
        raise ValueError(
            f"FINAL model freeze bundle must originate from DEVELOPMENT phase (got source_phase={source_phase!r})"
        )
    source_campaign_id = str(sel_prov.get("source_campaign_id") or "").strip()
    if not source_campaign_id:
        raise ValueError(
            "FINAL model freeze bundle requires selection_provenance.source_campaign_id"
        )
    validate_campaign_id(source_campaign_id)
    if "pilot" in source_campaign_id.lower():
        raise ValueError(
            f"FINAL model freeze bundle cannot originate from pilot campaign {source_campaign_id!r}"
        )
    for run_list_key in ("train_run_ids", "selection_run_ids"):
        run_ids = sel_prov.get(run_list_key)
        if (
            not isinstance(run_ids, (list, tuple))
            or not run_ids
            or not all(isinstance(r, str) and r.strip() for r in run_ids)
        ):
            raise ValueError(
                f"selection_provenance.{run_list_key} must be a non-empty list of run IDs"
            )
        if any(
            str(r).endswith("-pilot") or "-pilot-" in str(r) for r in run_ids
        ):
            raise ValueError(
                f"selection_provenance.{run_list_key} contains PILOT run IDs; PILOT_ONLY cannot feed FINAL"
            )

    adequacy = str(sel_prov.get("model_a_selection_adequacy") or "").strip()
    if adequacy != "ADEQUATE_IN_DECLARED_REGION":
        raise ValueError(
            f"FINAL requires selection_provenance.model_a_selection_adequacy='ADEQUATE_IN_DECLARED_REGION' (got {adequacy!r})"
        )
    decl_region = sel_prov.get("declared_operating_region")
    if (
        not isinstance(decl_region, (list, tuple))
        or not decl_region
        or not all(isinstance(x, str) and x.strip() for x in decl_region)
    ):
        raise ValueError(
            "FINAL requires non-empty selection_provenance.declared_operating_region"
        )
    adeq_sha = require_sha256_hex(
        sel_prov.get("selection_adequacy_report_sha256"),
        field_name="selection_provenance.selection_adequacy_report_sha256",
    )
    fitted_sha = require_sha256_hex(
        sel_prov.get("fitted_model_sha256"),
        field_name="selection_provenance.fitted_model_sha256",
    )
    train_sha = require_sha256_hex(
        sel_prov.get("train_split_sha256"),
        field_name="selection_provenance.train_split_sha256",
    )
    sel_sha = require_sha256_hex(
        sel_prov.get("selection_split_sha256"),
        field_name="selection_provenance.selection_split_sha256",
    )
    bundle_shared_cal_sha = require_sha256_hex(
        sel_prov.get("shared_calibration_config_sha256"),
        field_name="selection_provenance.shared_calibration_config_sha256",
    )
    if expected_shared_calibration_config_sha256 is not None:
        exp_shared = require_sha256_hex(
            expected_shared_calibration_config_sha256,
            field_name="expected_shared_calibration_config_sha256",
        )
        if bundle_shared_cal_sha != exp_shared:
            raise ValueError(
                f"frozen model bundle shared_calibration_config_sha256 ({bundle_shared_cal_sha}) "
                f"does not match target study shared_calibration_config_sha256 ({exp_shared})"
            )

    evidence_payload: dict[str, object] = {
        "schema_version": "paper1-nvidia-model-freeze-evidence-v1",
        "receipt": {str(k): v for k, v in receipt_obj.items()},
        "receipt_sha256": stored_receipt_sha,
        "manifest_payload_sha256": expected_manifest_payload_sha,
        "manifest_file_sha256": expected_manifest_file_sha,
        "selection_provenance_sha256": sel_prov_sha,
        "source_inventory_sha256": src_inv_sha,
        "winning_family": winning_family,
        "source_phase": source_phase,
        "source_campaign_id": source_campaign_id,
        "shared_calibration_config_sha256": bundle_shared_cal_sha,
        "model_a_selection_adequacy": adequacy,
        "declared_operating_region": [str(x) for x in decl_region],
        "selection_adequacy_report_sha256": adeq_sha,
        "fitted_model_sha256": fitted_sha,
        "train_split_sha256": train_sha,
        "selection_split_sha256": sel_sha,
    }
    return verify_model_freeze_evidence(
        evidence_payload,
        expected_receipt_sha256=stored_receipt_sha,
        expected_shared_calibration_config_sha256=expected_shared_calibration_config_sha256,
    )


def build_stage_manifest(
    *,
    campaign_id: str,
    source_sha256: str,
    config_sha256: str,
    runtime_sha256: str,
    max_seconds: float,
    max_usd: float,
    stage_scope: str = "qualify",
) -> dict[str, object]:
    """Construct a stage manifest scoped strictly to qualification, calibration or the S6 closing
    capacity check (``closing``, sample-size record 2026-12-04 §5)."""
    cid = validate_campaign_id(campaign_id)
    if stage_scope not in {"qualify", "estimate", "closing"}:
        raise ValueError(f"stage_scope must be 'qualify', 'estimate' or 'closing' (got {stage_scope!r})")
    src_sha = require_sha256_hex(source_sha256, field_name="source_sha256")
    cfg_sha = require_sha256_hex(config_sha256, field_name="config_sha256")
    rt_sha = require_sha256_hex(runtime_sha256, field_name="runtime_sha256")
    sec_val = require_positive_finite_number(max_seconds, field_name="max_seconds")
    usd_val = require_positive_finite_number(max_usd, field_name="max_usd")
    body: dict[str, object] = {
        "schema_version": "paper1-nvidia-stage-manifest-v2",
        "campaign_id": cid,
        "run_scope": cid,
        "stage_scope": stage_scope,
        "source_sha256": src_sha,
        "config_sha256": cfg_sha,
        "runtime_sha256": rt_sha,
        "max_seconds": sec_val,
        "max_usd": usd_val,
    }
    manifest_sha = canonical_sha256(body)
    return {
        **body,
        "manifest_sha256": manifest_sha,
    }


def verify_manifest_integrity(
    manifest: Mapping[str, object],
    *,
    campaign_id: str,
    require_main_schema: bool = False,
    expected_stage_scope: str | None = None,
) -> str:
    """Recompute and verify a manifest's canonical SHA-256 digest and embedded upstream evidence."""
    _require_mapping(manifest, label="manifest")
    cid = validate_campaign_id(campaign_id)
    schema_ver = manifest.get("schema_version")
    allowed = (
        {"paper1-nvidia-main-manifest-v2"}
        if require_main_schema
        else {"paper1-nvidia-main-manifest-v2", "paper1-nvidia-stage-manifest-v2"}
    )
    if schema_ver not in allowed:
        raise ValueError(
            f"unsupported or unverified manifest schema_version (main required={require_main_schema}): {schema_ver!r}"
        )
    if validate_campaign_id(manifest.get("campaign_id")) != cid:
        raise ValueError("manifest campaign_id mismatch")
    if validate_campaign_id(manifest.get("run_scope")) != cid:
        raise ValueError("manifest run_scope mismatch")
    src_sha = require_sha256_hex(manifest.get("source_sha256"), field_name="manifest.source_sha256")
    cfg_sha = require_sha256_hex(manifest.get("config_sha256"), field_name="manifest.config_sha256")
    rt_sha = require_sha256_hex(manifest.get("runtime_sha256"), field_name="manifest.runtime_sha256")
    require_positive_finite_number(manifest.get("max_seconds"), field_name="manifest.max_seconds")
    require_positive_finite_number(manifest.get("max_usd"), field_name="manifest.max_usd")

    if schema_ver == "paper1-nvidia-stage-manifest-v2":
        stage_scope = manifest.get("stage_scope")
        if stage_scope not in {"qualify", "estimate", "closing"}:
            raise ValueError(
                f"stage manifest missing valid stage_scope ('qualify', 'estimate' or 'closing'): {stage_scope!r}"
            )
        if expected_stage_scope is not None and stage_scope != expected_stage_scope:
            raise ValueError(
                f"stage manifest stage_scope mismatch: expected {expected_stage_scope!r}, got {stage_scope!r}"
            )

    if schema_ver == "paper1-nvidia-main-manifest-v2":
        if manifest.get("stage_scope") not in (None, "main") or expected_stage_scope not in (None, "main"):
            raise ValueError("main manifest cannot be used with non-main stage_scope")
        contract_mode = manifest.get("contract_mode")
        if contract_mode is not None and contract_mode not in {
            "LEGACY_V1",
            "PILOT_ONLY",
            "DEVELOPMENT",
            "FINAL",
            "FULL_STUDY",
        }:
            raise ValueError(f"manifest has invalid contract_mode: {contract_mode!r}")
        if contract_mode == "PILOT_ONLY" and (
            manifest.get("model_freeze_receipt_sha256") is not None
            or manifest.get("model_freeze_evidence") is not None
        ):
            raise ValueError("PILOT_ONLY manifest must not carry a model_freeze_receipt_sha256")
        v4_final = v4_final_contract(contract_mode, cid)
        if v4_final:
            # Sample-size record 2026-12-04 §6A.1 C2 (decision (e)): the model freezes are bound
            # on the analysis side; a v4 FINAL manifest carrying any model-freeze key is refused.
            carried = [key for key in _MODEL_FREEZE_MANIFEST_KEYS if key in manifest]
            if carried:
                raise ValueError(f"{V4_FINAL_NO_MODEL_FREEZE}: {', '.join(carried)}")
        elif "model_freeze_receipt_sha256_external3b" in manifest:
            # §6A.1 C4: the 3B receipt is no longer sealed into any main manifest.
            raise ValueError(
                "model_freeze_receipt_sha256_external3b is not a main-manifest key (sample-size record §6A.1 C4)"
            )
        shared_cal_cfg_sha: set[str] = set()
        shared_cal_hex: str | None = None
        if manifest.get("shared_calibration_config_sha256") is not None:
            shared_cal_hex = require_sha256_hex(
                manifest.get("shared_calibration_config_sha256"),
                field_name="manifest.shared_calibration_config_sha256",
            )
            shared_cal_cfg_sha.add(shared_cal_hex)
        if manifest.get("source_qualification_config_sha256") is not None:
            src_qual_hex = require_sha256_hex(
                manifest.get("source_qualification_config_sha256"),
                field_name="manifest.source_qualification_config_sha256",
            )
            if src_qual_hex != cfg_sha and shared_cal_hex is None:
                raise ValueError(
                    "cross-phase source_qualification_config_sha256 requires shared_calibration_config_sha256"
                )
            shared_cal_cfg_sha.add(src_qual_hex)
        if manifest.get("calibration_reuse_verdict") is not None:
            cal_verdict = _require_mapping(
                manifest.get("calibration_reuse_verdict"),
                label="manifest.calibration_reuse_verdict",
            )
            if cal_verdict.get("reuse_mode") not in {
                "SHARED_CALIBRATION_REUSED",
                "AMENDED_RECALIBRATION",
            }:
                raise ValueError(
                    f"invalid calibration_reuse_verdict.reuse_mode: {cal_verdict.get('reuse_mode')!r}"
                )
        if contract_mode == "FINAL" and not v4_final:
            rec_sha = require_sha256_hex(
                manifest.get("model_freeze_receipt_sha256"),
                field_name="manifest.model_freeze_receipt_sha256 (required for FINAL phase)",
            )
            if manifest.get("model_freeze_evidence") is None:
                raise ValueError(
                    "FINAL manifest requires verified model_freeze_evidence alongside model_freeze_receipt_sha256"
                )
            verify_model_freeze_evidence(
                _require_mapping(
                    manifest.get("model_freeze_evidence"),
                    label="manifest.model_freeze_evidence",
                ),
                expected_receipt_sha256=rec_sha,
                expected_shared_calibration_config_sha256=shared_cal_hex,
            )
        elif manifest.get("model_freeze_receipt_sha256") is not None:
            rec_sha = require_sha256_hex(
                manifest.get("model_freeze_receipt_sha256"),
                field_name="manifest.model_freeze_receipt_sha256",
            )
            if manifest.get("model_freeze_evidence") is not None:
                verify_model_freeze_evidence(
                    _require_mapping(
                        manifest.get("model_freeze_evidence"),
                        label="manifest.model_freeze_evidence",
                    ),
                    expected_receipt_sha256=rec_sha,
                    expected_shared_calibration_config_sha256=shared_cal_hex,
                )
        qual_sha = require_sha256_hex(
            manifest.get("qualification_evidence_sha256"),
            field_name="manifest.qualification_evidence_sha256",
        )
        freeze_sha = require_sha256_hex(
            manifest.get("scenario_freeze_sha256"),
            field_name="manifest.scenario_freeze_sha256",
        )
        cap_map = _require_mapping(
            manifest.get("capacity_evidence_sha256"),
            label="manifest.capacity_evidence_sha256",
        )
        allowed_cap_sets = (
            ({"main7b", "external3b"}, {"main7b"})
            if contract_mode in {"PILOT_ONLY", "DEVELOPMENT"}
            else ({"main7b", "external3b"},)
        )
        if set(cap_map) not in allowed_cap_sets:
            raise ValueError("manifest.capacity_evidence_sha256 must contain main7b and external3b")
        active_cap_models = tuple(m for m in ("main7b", "external3b") if m in cap_map)
        expected_cap_shas = {
            m_id: require_sha256_hex(cap_map[m_id], field_name=f"capacity_evidence_sha256[{m_id!r}]")
            for m_id in active_cap_models
        }
        raw_inv = validate_raw_file_inventory(
            _require_mapping(manifest.get("raw_file_inventory"), label="manifest.raw_file_inventory")
        )
        if not raw_inv:
            raise ValueError("manifest.raw_file_inventory must not be empty")

        qual_ev = _require_mapping(
            manifest.get("qualification_evidence"),
            label="manifest.qualification_evidence",
        )
        if (
            qual_ev.get("schema_version") != "paper1-nvidia-qualification-v2"
            or qual_ev.get("status") != "QUALIFIED"
            or qual_ev.get("main_allowed") is not True
            or not isinstance(qual_ev.get("measurements"), list)
            or len(qual_ev["measurements"]) == 0
        ):
            raise ValueError("main manifest contains invalid or unqualified qualification_evidence")
        if canonical_sha256(qual_ev) != qual_sha:
            raise ValueError("main manifest qualification_evidence digest mismatch")
        _verify_mapping_provenance(
            qual_ev,
            label="manifest.qualification_evidence",
            expected_source_sha256=src_sha,
            expected_config_sha256=cfg_sha,
            expected_runtime_sha256=rt_sha,
            main_raw_inventory=raw_inv,
            allowed_config_sha256s=shared_cal_cfg_sha,
        )

        cap_ev_map = _require_mapping(
            manifest.get("capacity_evidence"),
            label="manifest.capacity_evidence",
        )
        if set(cap_ev_map) != set(active_cap_models):
            raise ValueError("manifest.capacity_evidence must contain main7b and external3b")
        v4_cal: tuple[dict[str, str], dict[str, dict[str, str]]] | None = None
        freeze_prov_ev = _require_mapping(
            manifest.get("scenario_freeze") or {}, label="manifest.scenario_freeze"
        ).get("capacity_provenance")
        if manifest.get("calibration_config_sha256") is not None or freeze_prov_ev is not None:
            v4_cal = verify_v4_capacity_provenance(
                manifest.get("calibration_config_sha256"), freeze_prov_ev, active_cap_models
            )
        for m_id in active_cap_models:
            cap_ev = _require_mapping(
                cap_ev_map[m_id],
                label=f"manifest.capacity_evidence[{m_id!r}]",
            )
            cap_schema = cap_ev.get("schema_version")
            if (
                cap_schema not in {"paper1-nvidia-capacity-v2", "paper1-nvidia-capacity-v3"}
                or cap_ev.get("model_id") != m_id
                or cap_ev.get("status") != "RESOLVED"
                or not isinstance(cap_ev.get("probes"), list)
                # v2: the CAP-CAL probes; v3 (B2, closed-loop mu_hat(16)): the probes list holds at
                # most the check probe, and the replicates carry the evidence
                or (cap_schema == "paper1-nvidia-capacity-v2" and len(cap_ev["probes"]) == 0)
                or (
                    cap_schema == "paper1-nvidia-capacity-v3"
                    and (
                        cap_ev.get("method") != "CLOSED_LOOP_MU16"
                        or not isinstance(cap_ev.get("replicates"), list)
                        or len(cap_ev["replicates"]) == 0
                    )
                )
            ):
                raise ValueError(f"main manifest contains unresolved capacity_evidence for {m_id!r}")
            require_positive_finite_number(
                cap_ev.get("lambda_cap_hat_rps"),
                field_name=f"capacity_evidence[{m_id!r}].lambda_cap_hat_rps",
            )
            if canonical_sha256(cap_ev) != expected_cap_shas[m_id]:
                raise ValueError(f"main manifest capacity_evidence digest mismatch for {m_id!r}")
            if v4_cal is not None:
                # Config-digest note option A': exactly the model's signed digest and the runtime
                # digest the freeze recorded; the stable-field rule is re-checked by collect.
                _verify_mapping_provenance(
                    cap_ev,
                    label=f"manifest.capacity_evidence[{m_id!r}]",
                    expected_source_sha256=src_sha,
                    expected_config_sha256=v4_cal[0][m_id],
                    expected_runtime_sha256=v4_cal[1][m_id]["runtime_sha256"],
                    main_raw_inventory=raw_inv,
                    inventory_namespace=v4_cal[1][m_id]["source_campaign_id"],
                )
                continue
            _verify_mapping_provenance(
                cap_ev,
                label=f"manifest.capacity_evidence[{m_id!r}]",
                expected_source_sha256=src_sha,
                expected_config_sha256=cfg_sha,
                expected_runtime_sha256=rt_sha,
                main_raw_inventory=raw_inv,
                allowed_config_sha256s=shared_cal_cfg_sha,
            )

        freeze_ev = _require_mapping(
            manifest.get("scenario_freeze"),
            label="manifest.scenario_freeze",
        )
        if (
            freeze_ev.get("schema_version") != "paper1-nvidia-scenario-freeze-v2"
            or dict(freeze_ev.get("capacity_evidence_sha256") or {}) != expected_cap_shas
        ):
            raise ValueError("main manifest scenario_freeze invalid or mismatched capacity_evidence_sha256")
        if canonical_sha256(freeze_ev) != freeze_sha:
            raise ValueError("main manifest scenario_freeze digest mismatch")
        _verify_mapping_provenance(
            freeze_ev,
            label="manifest.scenario_freeze",
            expected_source_sha256=src_sha,
            expected_config_sha256=cfg_sha,
            expected_runtime_sha256=rt_sha,
            main_raw_inventory=raw_inv,
            allowed_config_sha256s=shared_cal_cfg_sha,
        )

    recorded_sha = require_sha256_hex(
        manifest.get("manifest_sha256"), field_name="manifest.manifest_sha256"
    )
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    recomputed_sha = canonical_sha256(body)
    if recomputed_sha != recorded_sha:
        raise ValueError(
            f"manifest_sha256 mismatch: recorded={recorded_sha} recomputed={recomputed_sha}"
        )
    return recomputed_sha


def build_main_manifest(
    *,
    campaign_id: str,
    qualification_report: Any,
    capacity_reports: Mapping[str, Any],
    scenario_freeze: Any,
    source_sha256: str,
    config_sha256: str,
    runtime_sha256: str,
    raw_file_inventory: Mapping[str, str],
    max_seconds: float,
    max_usd: float,
    contract_mode: str | None = None,
    shared_calibration_config_sha256: str | None = None,
    source_qualification_config_sha256: str | None = None,
    model_freeze_receipt_sha256: str | None = None,
    model_freeze_evidence: Mapping[str, object] | None = None,
    calibration_reuse_verdict: Mapping[str, object] | None = None,
    hourly_rate_usd: float | None = None,
    calibration_config_sha256: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Recompute all upstream evidence digests, enforce cross-report provenance, and build v2 main manifest.

    ``calibration_config_sha256`` (config-digest note option A', signed 2026-12-07): the two signed
    contract digests per model when the capacity reports come from two campaign v4 DEV campaigns;
    each capacity report is then checked against its own model's digest and the runtime digest the
    scenario freeze recorded for it, and the manifest carries the two digests.

    A campaign v4 FINAL manifest carries no model freeze (sample-size record 2026-12-04 §6A.1
    C2, C4; decision (e)): the 7B and 3B model-freeze receipts are bound to the sealed inventory
    on the analysis side. FINAL manifests of earlier campaigns still require the 7B model freeze.
    """
    cid = validate_campaign_id(campaign_id)
    qual_sha = verify_qualification_report(qualification_report)
    if contract_mode is not None and contract_mode not in {
        "LEGACY_V1",
        "PILOT_ONLY",
        "DEVELOPMENT",
        "FINAL",
        "FULL_STUDY",
    }:
        raise ValueError(f"invalid contract_mode: {contract_mode!r}")
    allowed_cap_sets = (
        ({"main7b", "external3b"}, {"main7b"})
        if contract_mode in {"PILOT_ONLY", "DEVELOPMENT"}
        else ({"main7b", "external3b"},)
    )
    if set(capacity_reports) not in allowed_cap_sets:
        raise ValueError("build_main_manifest requires both main7b and external3b capacity_reports")
    active_cap_models = tuple(m for m in ("main7b", "external3b") if m in capacity_reports)
    cap_shas = {
        model_id: verify_capacity_report(capacity_reports[model_id])
        for model_id in active_cap_models
    }
    freeze_sha = verify_scenario_freeze(scenario_freeze)
    if dict(getattr(scenario_freeze, "capacity_evidence_sha256", {})) != cap_shas:
        raise ValueError("ScenarioFreeze capacity_evidence_sha256 does not match capacity_reports")

    src_sha = require_sha256_hex(source_sha256, field_name="source_sha256")
    cfg_sha = require_sha256_hex(config_sha256, field_name="config_sha256")
    rt_sha = require_sha256_hex(runtime_sha256, field_name="runtime_sha256")
    raw_inv = validate_raw_file_inventory(raw_file_inventory)
    if not raw_inv:
        raise ValueError("raw_file_inventory must not be empty for main manifest")

    allowed_cal_cfgs: set[str] = set()
    shared_cal_hex: str | None = None
    if shared_calibration_config_sha256 is not None:
        shared_cal_hex = require_sha256_hex(
            shared_calibration_config_sha256,
            field_name="shared_calibration_config_sha256",
        )
        allowed_cal_cfgs.add(shared_cal_hex)
    src_qual_hex: str | None = None
    if source_qualification_config_sha256 is not None:
        src_qual_hex = require_sha256_hex(
            source_qualification_config_sha256,
            field_name="source_qualification_config_sha256",
        )
        if src_qual_hex != cfg_sha and shared_cal_hex is None:
            raise ValueError(
                "cross-phase source_qualification_config_sha256 requires shared_calibration_config_sha256"
            )
        allowed_cal_cfgs.add(src_qual_hex)
    clean_cal_verdict: dict[str, object] | None = None
    if calibration_reuse_verdict is not None:
        cal_verdict = _require_mapping(
            calibration_reuse_verdict, label="calibration_reuse_verdict"
        )
        if cal_verdict.get("reuse_mode") not in {
            "SHARED_CALIBRATION_REUSED",
            "AMENDED_RECALIBRATION",
        }:
            raise ValueError(
                f"invalid calibration_reuse_verdict.reuse_mode: {cal_verdict.get('reuse_mode')!r}"
            )
        clean_cal_verdict = {
            "reuse_mode": str(cal_verdict["reuse_mode"]),
            "drifted_keys": [str(k) for k in cal_verdict.get("drifted_keys", ())],  # type: ignore[union-attr]
            "target_gpu_uuid": str(cal_verdict.get("target_gpu_uuid") or ""),
        }
    if contract_mode == "PILOT_ONLY" and (
        model_freeze_receipt_sha256 is not None or model_freeze_evidence is not None
    ):
        raise ValueError("PILOT_ONLY manifest must not carry a model_freeze_receipt_sha256")
    clean_freeze_ev: dict[str, object] | None = None
    v4_final = v4_final_contract(contract_mode, cid)
    if v4_final:
        if model_freeze_receipt_sha256 is not None or model_freeze_evidence is not None:
            raise ValueError(V4_FINAL_NO_MODEL_FREEZE)
    elif contract_mode == "FINAL":
        rec_sha = require_sha256_hex(
            model_freeze_receipt_sha256,
            field_name="model_freeze_receipt_sha256 (required for FINAL phase)",
        )
        if model_freeze_evidence is None:
            raise ValueError(
                "FINAL manifest requires verified model_freeze_evidence alongside model_freeze_receipt_sha256"
            )
        clean_freeze_ev = verify_model_freeze_evidence(
            model_freeze_evidence,
            expected_receipt_sha256=rec_sha,
            expected_shared_calibration_config_sha256=shared_cal_hex,
        )
    elif model_freeze_receipt_sha256 is not None:
        rec_sha = require_sha256_hex(
            model_freeze_receipt_sha256,
            field_name="model_freeze_receipt_sha256",
        )
        if model_freeze_evidence is not None:
            clean_freeze_ev = verify_model_freeze_evidence(
                model_freeze_evidence,
                expected_receipt_sha256=rec_sha,
                expected_shared_calibration_config_sha256=shared_cal_hex,
            )

    _verify_upstream_report_provenance(
        qualification_report,
        label="QualificationReport",
        expected_source_sha256=src_sha,
        expected_config_sha256=cfg_sha,
        expected_runtime_sha256=rt_sha,
        main_raw_inventory=raw_inv,
        allowed_config_sha256s=allowed_cal_cfgs,
    )
    freeze_prov = getattr(scenario_freeze, "capacity_provenance", None)
    v4_cal: tuple[dict[str, str], dict[str, dict[str, str]]] | None = None
    if calibration_config_sha256 is not None or freeze_prov is not None:
        v4_cal = verify_v4_capacity_provenance(calibration_config_sha256, freeze_prov, active_cap_models)
    for model_id in active_cap_models:
        if v4_cal is not None:
            _verify_upstream_report_provenance(
                capacity_reports[model_id],
                label=f"CapacityReport[{model_id!r}]",
                expected_source_sha256=src_sha,
                expected_config_sha256=v4_cal[0][model_id],
                expected_runtime_sha256=v4_cal[1][model_id]["runtime_sha256"],
                main_raw_inventory=raw_inv,
                inventory_namespace=v4_cal[1][model_id]["source_campaign_id"],
            )
            continue
        _verify_upstream_report_provenance(
            capacity_reports[model_id],
            label=f"CapacityReport[{model_id!r}]",
            expected_source_sha256=src_sha,
            expected_config_sha256=cfg_sha,
            expected_runtime_sha256=rt_sha,
            main_raw_inventory=raw_inv,
            allowed_config_sha256s=allowed_cal_cfgs,
        )
    _verify_upstream_report_provenance(
        scenario_freeze,
        label="ScenarioFreeze",
        expected_source_sha256=src_sha,
        expected_config_sha256=cfg_sha,
        expected_runtime_sha256=rt_sha,
        main_raw_inventory=raw_inv,
        allowed_config_sha256s=allowed_cal_cfgs,
    )

    sec_val = require_positive_finite_number(max_seconds, field_name="max_seconds")
    usd_val = require_positive_finite_number(max_usd, field_name="max_usd")

    body: dict[str, object] = {
        "schema_version": "paper1-nvidia-main-manifest-v2",
        "campaign_id": cid,
        "run_scope": cid,
        "qualification_evidence_sha256": qual_sha,
        "capacity_evidence_sha256": cap_shas,
        "scenario_freeze_sha256": freeze_sha,
        "qualification_evidence": qualification_report_payload(qualification_report),
        "capacity_evidence": {
            model_id: capacity_report_payload(capacity_reports[model_id])
            for model_id in active_cap_models
        },
        "scenario_freeze": scenario_freeze_payload(scenario_freeze),
        "source_sha256": src_sha,
        "config_sha256": cfg_sha,
        "runtime_sha256": rt_sha,
        "raw_file_inventory": raw_inv,
        "max_seconds": sec_val,
        "max_usd": usd_val,
    }
    if contract_mode is not None:
        body["contract_mode"] = contract_mode
    if shared_cal_hex is not None:
        body["shared_calibration_config_sha256"] = shared_cal_hex
    if src_qual_hex is not None:
        body["source_qualification_config_sha256"] = src_qual_hex
    if clean_cal_verdict is not None:
        body["calibration_reuse_verdict"] = clean_cal_verdict
    if model_freeze_receipt_sha256 is not None:
        body["model_freeze_receipt_sha256"] = model_freeze_receipt_sha256
    if clean_freeze_ev is not None:
        body["model_freeze_evidence"] = clean_freeze_ev
    if v4_cal is not None:
        body["calibration_config_sha256"] = v4_cal[0]
    if hourly_rate_usd is not None:
        # Note D4 (signed 2026-11-20): the pod's listed price, sealed into the signed manifest.
        body["hourly_rate_usd"] = require_positive_finite_number(hourly_rate_usd, field_name="hourly_rate_usd")
    manifest_sha = canonical_sha256(body)
    return {
        **body,
        "manifest_sha256": manifest_sha,
    }


RAW_ITL_ANOMALY_COUNT_SCHEMA = "paper1-raw-itl-anomaly-count-v1"


def _is_valid_raw_itl(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value)) and float(value) >= 0.0


def count_raw_itl_anomalies(campaign_root: Path, *, include_final: bool = False) -> dict[str, Any]:
    """Offline count of persisted raw ``mean_itl_ms`` anomalies per run and per cell (Gap 6B, Option 6B-2 §2.4).

    Under 6B-2 an explicitly invalid ``mean_itl_ms`` never downgrades ``QUALIFIED_SERVER``; it is
    sanitised to ``tpot_ms = None`` and counted here from the immutable run bundles. Each
    ``bundle.json`` is read only after its SHA-256 matches ``bundle_sha256`` in
    ``manifest/campaign-ledger.json``; ``observations.json`` copies are never used. An observation
    is an anomaly when ``raw_metrics["mean_itl_ms"]`` is present, not ``None`` and not a finite
    non-negative number (``bool`` counts as an anomaly). Runs without a recorded bundle digest are
    listed, not counted.

    FINAL isolation (guardrail 7): a run whose ledger ``split`` is ``FINAL`` or whose bundle lies
    under ``sealed-final/`` is never opened unless ``include_final=True``; such runs are listed in
    ``final_runs_not_read`` instead.
    """
    root = Path(campaign_root)
    ledger_path = root / "manifest" / "campaign-ledger.json"
    if ledger_path.is_symlink() or not ledger_path.is_file():
        raise ValueError(f"missing or non-regular campaign ledger at {ledger_path}")
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    if type(ledger) is not dict or type(ledger.get("runs")) is not dict:
        raise ValueError(f"corrupted campaign ledger at {ledger_path}: runs must be a JSON object")

    per_run: dict[str, dict[str, Any]] = {}
    per_cell: dict[str, dict[str, int]] = {}
    without_bundle: list[str] = []
    final_not_read: list[str] = []
    for run_id in sorted(ledger["runs"]):
        entry = ledger["runs"][run_id]
        digest = entry.get("bundle_sha256") if isinstance(entry, Mapping) else None
        if digest is None:
            without_bundle.append(str(run_id))
            continue
        is_final = (isinstance(entry, Mapping) and entry.get("split") == "FINAL") or os.path.lexists(
            root / "sealed-final" / str(run_id)
        )
        if is_final and not include_final:
            final_not_read.append(str(run_id))
            continue
        candidates = [root / folder / str(run_id) / "bundle.json" for folder in ("raw", "sealed-final")]
        found = [c for c in candidates if c.is_file() and not c.is_symlink()]
        if len(found) != 1:
            raise ValueError(
                f"run {run_id!r}: expected exactly one bundle.json under raw/ or sealed-final/, found {len(found)}"
            )
        data = found[0].read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        if actual != str(digest):
            raise ValueError(
                f"run {run_id!r}: bundle.json digest {actual} != ledger bundle_sha256 {digest}; refusing to count"
            )
        payload = json.loads(data.decode("utf-8"))
        if type(payload) is not dict or payload.get("run_id") != run_id:
            raise ValueError(f"run {run_id!r}: bundle.json run_id mismatch")
        cell_id = str(payload.get("cell_id", "UNKNOWN"))
        outcome = payload.get("outcome")
        observations = outcome.get("observations", ()) if isinstance(outcome, Mapping) else ()
        n_obs = 0
        n_with = 0
        n_anom = 0
        for obs in observations:
            n_obs += 1
            raw = obs.get("raw_metrics") if isinstance(obs, Mapping) else None
            if not isinstance(raw, Mapping) or "mean_itl_ms" not in raw or raw["mean_itl_ms"] is None:
                continue
            n_with += 1
            if not _is_valid_raw_itl(raw["mean_itl_ms"]):
                n_anom += 1
        per_run[str(run_id)] = {
            "cell_id": cell_id,
            "observations": n_obs,
            "with_mean_itl_ms": n_with,
            "anomalies": n_anom,
        }
        cell = per_cell.setdefault(cell_id, {"runs": 0, "observations": 0, "with_mean_itl_ms": 0, "anomalies": 0})
        cell["runs"] += 1
        cell["observations"] += n_obs
        cell["with_mean_itl_ms"] += n_with
        cell["anomalies"] += n_anom
    return {
        "schema_version": RAW_ITL_ANOMALY_COUNT_SCHEMA,
        "campaign_id": ledger.get("campaign_id"),
        "source": "bundle.json verified against campaign-ledger.json bundle_sha256",
        "per_run": per_run,
        "per_cell": per_cell,
        "runs_without_bundle": without_bundle,
        "include_final": include_final,
        "final_runs_not_read": final_not_read,
    }
