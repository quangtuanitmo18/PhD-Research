#!/usr/bin/env python3
"""Offline helper to prepare reviewable stage and candidate-main manifests and unsigned requests.

This script never fabricates human approvals, never writes live authorization replay
entries, never advances campaign state, and never starts inference or provider actions.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

# Ensure repository src is on sys.path for direct CLI script invocation
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

if "pydantic" not in sys.modules:
    try:
        import pydantic.fields  # noqa: F401
    except (ImportError, ModuleNotFoundError):
        import types

        pydantic_shim = types.ModuleType("pydantic")
        pydantic_shim.__path__ = []  # type: ignore[attr-defined]
        pydantic_fields_shim = types.ModuleType("pydantic.fields")

        class _FieldInfo:
            def __init__(self, **kwargs: object) -> None:
                self.default = kwargs.get("default")
                self.default_factory = kwargs.get("default_factory")

        pydantic_fields_shim.FieldInfo = _FieldInfo  # type: ignore[attr-defined]

        class _BaseModel:
            def __init__(self, **kwargs: object) -> None:
                for k, v in kwargs.items():
                    setattr(self, k, v)

            def model_dump(self, **_kwargs: object) -> dict[str, object]:
                return dict(self.__dict__)

        def _ConfigDict(**kwargs: object) -> dict[str, object]:
            return kwargs

        def _Field(*args: object, **kwargs: object) -> object:
            return kwargs.get("default")

        def _field_validator(*args: object, **kwargs: object) -> object:
            return lambda f: f

        def _model_validator(*args: object, **kwargs: object) -> object:
            return lambda f: f

        pydantic_shim.BaseModel = _BaseModel  # type: ignore[attr-defined]
        pydantic_shim.ConfigDict = _ConfigDict  # type: ignore[attr-defined]
        pydantic_shim.Field = _Field  # type: ignore[attr-defined]
        pydantic_shim.field_validator = _field_validator  # type: ignore[attr-defined]
        pydantic_shim.model_validator = _model_validator  # type: ignore[attr-defined]
        pydantic_shim.fields = pydantic_fields_shim  # type: ignore[attr-defined]
        sys.modules["pydantic"] = pydantic_shim
        sys.modules["pydantic.fields"] = pydantic_fields_shim

if "pyarrow" not in sys.modules:
    try:
        import pyarrow  # noqa: F401
    except (ImportError, ModuleNotFoundError):
        import types

        pyarrow_shim = types.ModuleType("pyarrow")
        pyarrow_parquet_shim = types.ModuleType("pyarrow.parquet")
        sys.modules["pyarrow"] = pyarrow_shim
        sys.modules["pyarrow.parquet"] = pyarrow_parquet_shim

from paper1.nvidia_commands import DEV_FREEZE_TARGETS as _NV_DEV_FREEZE_TARGETS
from paper1.nvidia_commands import prepare_candidate_main_manifest
from paper1.nvidia_evidence import (
    build_stage_manifest,
    canonical_sha256,
    require_positive_finite_number,
    require_sha256_hex,
    resolve_campaign_dir,
    validate_campaign_id,
    verify_manifest_integrity,
    verify_preflight_report,
    verify_qualification_report,
)
from paper1.nvidia_qualification import (
    preflight_report_from_dict,
    qualification_report_from_dict,
)
from paper1.nvidia_release import (
    _atomic_write_no_replace,
    _has_symlink_in_path,
    _rename_no_replace,
    verify_release_descriptor,
)

# Seconds to wait for a vLLM server to become healthy (decision 2026-11-20, audit item 1).
VLLM_STARTUP_TIMEOUT_S = 600.0


def _load_strict_json_object(path: Path, *, label: str) -> dict[str, Any]:
    path = Path(path)
    if _has_symlink_in_path(path):
        raise ValueError(f"symlink rejected for {label}: {path}")
    if not path.is_file():
        raise FileNotFoundError(f"missing required {label}: {path}")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"{label} must be a regular file: {path}")
        raw_bytes = stream.read()

    def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, val in pairs:
            if not isinstance(key, str):
                raise ValueError(f"non-string key in {label}")  # noqa: TRY004
            if key in obj:
                raise ValueError(f"duplicate JSON key {key!r} in {label}")
            obj[key] = val
        return obj

    try:
        parsed = json.loads(raw_bytes.decode("utf-8"), object_pairs_hook=_reject_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON in {label}: {exc}") from exc
    if type(parsed) is not dict:
        raise ValueError(f"{label} root must be a JSON object")
    return parsed


def _load_verified_preflight(campaign_dir: Path) -> Any:
    pre_path = campaign_dir / "qualification" / "preflight-report.json"
    if not pre_path.is_file():
        pre_path = campaign_dir / "preflight.json"
    pre_dict = _load_strict_json_object(pre_path, label="preflight-report.json")
    pre_rep = preflight_report_from_dict(pre_dict)
    verify_preflight_report(pre_rep)
    return pre_rep


def _load_verified_qualification(campaign_dir: Path) -> Any:
    qual_path = campaign_dir / "qualification" / "qualification-report.json"
    if not qual_path.is_file():
        qual_path = campaign_dir / "qualification.json"
    qual_dict = _load_strict_json_object(qual_path, label="qualification-report.json")
    qual_rep = qualification_report_from_dict(qual_dict)
    verify_qualification_report(qual_rep)
    return qual_rep


def _verify_release_and_extract_bindings(
    release_path: Path,
    *,
    allow_repo_fallback: bool = False,
    campaign_id: str | None = None,
) -> tuple[str, str]:
    rel_payload = _load_strict_json_object(release_path, label="release.json")
    repo_root: Path | None = None
    if allow_repo_fallback:
        cand_parent = release_path.resolve().parent
        if not (
            (cand_parent.name == "nvidia" and cand_parent.parent.name == "environment")
            or (cand_parent / "pyproject.toml").is_file()
            or (cand_parent.parent.parent / "pyproject.toml").is_file()
        ) and (
            rel_payload.get("schema_version") == "paper1-nvidia-release-v2"
            or "models" in rel_payload
        ):
            for fallback in (Path.cwd().resolve(), Path(__file__).resolve().parents[2]):
                if (fallback / "pyproject.toml").is_file():
                    repo_root = fallback
                    break
    report = verify_release_descriptor(release_path, repo_root=repo_root)
    if not report.descriptor_verified:
        raise ValueError(
            "release descriptor failed verification: " + ", ".join(report.errors)
        )
    source_sha = require_sha256_hex(
        report.build_code_sha256,
        field_name="release.build_code_sha256",
    )
    if "build_code_sha256" in rel_payload:
        declared_src = require_sha256_hex(
            rel_payload.get("build_code_sha256"),
            field_name="release.build_code_sha256",
        )
        if declared_src != source_sha:
            raise ValueError("release build_code_sha256 mismatch")

    file_digests = rel_payload.get("file_digests")
    contract_rel = str(rel_payload.get("contract_path", "configs/nvidia-campaign-v1.toml"))
    raw_contract_sha = rel_payload.get("contract_sha256")

    if campaign_id is not None and campaign_id != str(rel_payload.get("campaign_id") or ""):
        matched_phase = False
        study_contract = rel_payload.get("study_contract")
        if (
            isinstance(study_contract, Mapping)
            and study_contract.get("campaign_id") == campaign_id
        ):
            contract_rel = str(study_contract.get("contract_path") or f"configs/{campaign_id}.toml")
            raw_contract_sha = study_contract.get("contract_sha256")
            matched_phase = True
        phase_entries: list[Any] = []
        for block_name in ("phase_campaigns", "phase_campaigns_v3"):  # R20: v3 sibling block
            if isinstance(rel_payload.get(block_name), Mapping):
                phase_entries.extend(rel_payload[block_name].values())
        if not matched_phase and phase_entries:
            for p_entry in phase_entries:
                if isinstance(p_entry, Mapping) and p_entry.get("campaign_id") == campaign_id:
                    contract_rel = str(p_entry.get("contract_path") or f"configs/{campaign_id}.toml")
                    raw_contract_sha = p_entry.get("contract_sha256")
                    matched_phase = True
                    break
        if (
            not matched_phase
            and isinstance(file_digests, Mapping)
            and f"configs/{campaign_id}.toml" in file_digests
        ):
            contract_rel = f"configs/{campaign_id}.toml"
            raw_contract_sha = file_digests[contract_rel]

    if raw_contract_sha is None and isinstance(file_digests, Mapping):
        raw_contract_sha = file_digests.get(contract_rel)
    config_sha = require_sha256_hex(
        raw_contract_sha,
        field_name="release.contract_sha256",
    )
    if (
        isinstance(file_digests, Mapping)
        and contract_rel in file_digests
        and file_digests[contract_rel] != config_sha
    ):
        raise ValueError("release contract_sha256 disagrees with file_digests contract hash")
    return source_sha, config_sha


def _publish_output_directory(output_dir: Path, files: Mapping[str, dict[str, Any]]) -> None:
    output_dir = Path(output_dir)
    if _has_symlink_in_path(output_dir):
        raise ValueError(f"symlink rejected for output_dir: {output_dir}")
    if os.path.lexists(output_dir):
        raise FileExistsError(f"refusing to overwrite existing output_dir: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    if _has_symlink_in_path(output_dir.parent):
        raise ValueError(f"symlink rejected for output_dir parent: {output_dir.parent}")

    staging: Path | None = Path(
        tempfile.mkdtemp(
            prefix=f".{output_dir.name}.staging-",
            dir=str(output_dir.parent),
        )
    )
    try:
        for rel_name, payload in sorted(files.items()):
            serialized = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
            _atomic_write_no_replace(staging / rel_name, serialized)
        parent_fd = os.open(output_dir.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            _rename_no_replace(staging, output_dir)
            staging = None
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    finally:
        if staging is not None and os.path.lexists(staging) and not os.path.islink(staging):
            shutil.rmtree(staging, ignore_errors=True)


def _require_campaign_quiescent(campaign_dir: Path, *, campaign_id: str) -> None:
    from paper1.nvidia_campaign import (
        CompetingLauncherError,
        _verify_campaign_quiescent_for_export,
    )

    manifest_dir = campaign_dir / "manifest"
    dot_lock = campaign_dir / ".campaign.lock"
    if os.path.lexists(dot_lock):
        raise ValueError(
            f"cannot modify active stage-manifest.json while .campaign.lock is present: {dot_lock}"
        )
    ledger_path = manifest_dir / "campaign-ledger.json"
    ledger: Mapping[str, Any] = {}
    if os.path.lexists(ledger_path):
        ledger = _load_strict_json_object(ledger_path, label="campaign-ledger.json")
    try:
        _verify_campaign_quiescent_for_export(
            campaign_dir,
            campaign_id=campaign_id,
            ledger=ledger,
        )
    except CompetingLauncherError as exc:
        raise ValueError(
            f"cannot modify active stage-manifest.json for non-quiescent campaign: {exc}"
        ) from exc


# Stage scopes this tool prepares and installs, with the active scope each transition replaces.
# "closing" is the S6 closing capacity check (sample-size record 2026-12-04 §5 S6, §6D; pre-DEV
# note 2026-12-05 §3); paper1ctl closing-check requires a stage authorization with that scope.
# closing replaces qualify or estimate: a DEV campaign runs estimate before it, the v4 FINAL campaign
# qualifies on itself and never runs estimate (record 1 §9, reviewer decision 2026-12-07).
STAGE_SCOPES: tuple[str, ...] = ("qualify", "estimate", "closing")
PREVIOUS_STAGE_SCOPES: dict[str, tuple[str, ...]] = {
    "estimate": ("qualify",),
    "closing": ("qualify", "estimate"),
}


def install_active_stage_manifest(
    campaign_dir: Path,
    *,
    campaign_id: str,
    stage_scope: str,
    candidate_stage_manifest: Path,
) -> dict[str, Any]:
    """Controlled installation/transition of <campaign>/manifest/stage-manifest.json.

    - Qualify: installs candidate stage-manifest.json into an absent active slot.
    - Estimate: verifies qualification report on disk first, preserves and rehashes the
      previous qualify stage-manifest.json under manifest/stage-history/, verifies no
      active launcher lock, and atomically replaces only the active stage-manifest.json.
    - Closing: the same transition, from the active qualify or estimate stage-manifest.json
      (archived as stage-history/<scope>-stage-manifest.json under its own scope name), to the
      closing one that ``paper1ctl closing-check`` requires (S6 closing check, signed sample-size
      record 2026-12-04 §5 S6 and §6D, pre-DEV note 2026-12-05 §3; reviewer ruling 2026-12-07 C.6,
      rehearsal defect D3). A DEV campaign goes qualify -> estimate -> closing; the v4 FINAL
      campaign qualifies on itself and goes qualify -> closing (record 1 §9). The tool cannot tell
      the two apart: the operator follows the campaign's order.
    """
    cid = validate_campaign_id(campaign_id)
    if stage_scope not in STAGE_SCOPES:
        raise ValueError(f"stage_scope must be 'qualify', 'estimate' or 'closing', got {stage_scope!r}")
    campaign_dir = Path(campaign_dir)
    candidate_stage_manifest = Path(candidate_stage_manifest)
    if _has_symlink_in_path(campaign_dir) or _has_symlink_in_path(candidate_stage_manifest):
        raise ValueError("symlink path rejected for active stage installation")
    if campaign_dir.name != cid:
        raise ValueError(f"campaign_dir name {campaign_dir.name!r} != campaign_id {cid!r}")

    manifest_dir = campaign_dir / "manifest"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    if _has_symlink_in_path(manifest_dir):
        raise ValueError(f"symlink rejected on manifest directory: {manifest_dir}")

    _require_campaign_quiescent(campaign_dir, campaign_id=cid)

    cand_payload = _load_strict_json_object(
        candidate_stage_manifest,
        label="candidate stage-manifest.json",
    )
    cand_sha = verify_manifest_integrity(
        cand_payload,
        campaign_id=cid,
        require_main_schema=False,
        expected_stage_scope=stage_scope,
    )
    cand_bytes = (json.dumps(cand_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")

    active_path = manifest_dir / "stage-manifest.json"
    if os.path.islink(active_path):
        raise ValueError(f"active stage-manifest.json is a symlink: {active_path}")

    if stage_scope == "qualify":
        if os.path.lexists(active_path):
            raise FileExistsError(f"active stage-manifest.json already exists: {active_path}")
        _atomic_write_no_replace(active_path, cand_bytes)
        return {
            "status": "INSTALLED",
            "campaign_id": cid,
            "stage_scope": "qualify",
            "active_stage_manifest": str(active_path.resolve()),
            "manifest_sha256": cand_sha,
            "archived_previous_stage_manifest": None,
        }

    # stage_scope estimate or closing: verify qualification report BEFORE touching active file
    allowed_previous = PREVIOUS_STAGE_SCOPES[stage_scope]
    allowed_label = " or ".join(allowed_previous)
    qual_rep = _load_verified_qualification(campaign_dir)
    if (
        cand_payload.get("source_sha256") != qual_rep.source_sha256
        or cand_payload.get("config_sha256") != qual_rep.config_sha256
        or cand_payload.get("runtime_sha256") != qual_rep.runtime_sha256
    ):
        raise ValueError(
            f"{stage_scope} candidate stage-manifest provenance disagrees with verified qualification report"
        )

    if not active_path.is_file():
        raise FileNotFoundError(
            f"expected existing {allowed_label} stage-manifest.json before {stage_scope} transition: {active_path}"
        )
    old_payload = _load_strict_json_object(active_path, label=f"active {allowed_label} stage-manifest.json")
    # The active manifest's own scope, when allowed; otherwise the first allowed scope, so that
    # verify_manifest_integrity refuses the mismatch. The archive is named after that scope.
    active_scope = old_payload.get("stage_scope")
    previous_scope = active_scope if active_scope in allowed_previous else allowed_previous[0]
    verify_manifest_integrity(
        old_payload,
        campaign_id=cid,
        require_main_schema=False,
        expected_stage_scope=previous_scope,
    )
    old_bytes = active_path.read_bytes()
    old_raw_sha = hashlib.sha256(old_bytes).hexdigest()

    history_dir = manifest_dir / "stage-history"
    history_dir.mkdir(parents=True, exist_ok=True)
    if _has_symlink_in_path(history_dir):
        raise ValueError(f"symlink rejected on stage-history directory: {history_dir}")
    history_path = history_dir / f"{previous_scope}-stage-manifest.json"
    if os.path.lexists(history_path):
        raise FileExistsError(f"stage history file already exists: {history_path}")
    _atomic_write_no_replace(history_path, old_bytes)

    archived_bytes = history_path.read_bytes()
    if hashlib.sha256(archived_bytes).hexdigest() != old_raw_sha:
        raise ValueError(f"archived {previous_scope}-stage-manifest.json failed SHA-256 verification")
    archived_payload = _load_strict_json_object(
        history_path, label=f"archived {previous_scope}-stage-manifest.json"
    )
    verify_manifest_integrity(
        archived_payload,
        campaign_id=cid,
        require_main_schema=False,
        expected_stage_scope=previous_scope,
    )

    _require_campaign_quiescent(campaign_dir, campaign_id=cid)

    tmp_fd, tmp_name = tempfile.mkstemp(
        prefix=".stage-manifest.json.tmp-",
        dir=str(manifest_dir),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(tmp_fd, "wb") as stream:
            stream.write(cand_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, active_path)
        tmp_path = None
        dir_fd = os.open(manifest_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if tmp_path is not None and os.path.lexists(tmp_path):
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return {
        "status": "TRANSITIONED",
        "campaign_id": cid,
        "stage_scope": stage_scope,
        "active_stage_manifest": str(active_path.resolve()),
        "manifest_sha256": cand_sha,
        "archived_previous_stage_manifest": str(history_path.resolve()),
        "archived_previous_sha256": old_raw_sha,
    }


def _run_stage_mode(args: argparse.Namespace) -> dict[str, Any]:
    cid = validate_campaign_id(args.campaign)
    _refuse_rehearsal_campaign(args.root, cid)
    if _has_symlink_in_path(args.root) or _has_symlink_in_path(args.release) or _has_symlink_in_path(args.output_dir):
        raise ValueError("symlink path rejected")
    if os.path.lexists(args.output_dir):
        raise FileExistsError(f"output_dir already exists: {args.output_dir}")
    max_sec = require_positive_finite_number(args.max_seconds, field_name="max_seconds")
    max_usd = require_positive_finite_number(args.max_usd, field_name="max_usd")
    hourly_rate = getattr(args, "hourly_rate_usd", None)
    if hourly_rate is not None:
        hourly_rate = require_positive_finite_number(hourly_rate, field_name="hourly_rate_usd")
    elif cid.startswith("nvidia-campaign-v4"):
        # Note D4 (signed 2026-11-20): the pod's listed price at creation, from the RunPod
        # API or console, recorded in the rental log.
        raise ValueError("--hourly-rate-usd is required for campaign v4 (note D4)")
    campaign_dir = resolve_campaign_dir(args.root, cid)
    if _has_symlink_in_path(campaign_dir):
        raise ValueError(f"symlink campaign_dir rejected: {campaign_dir}")

    source_sha, config_sha = _verify_release_and_extract_bindings(
        args.release, campaign_id=cid
    )
    pre_rep = _load_verified_preflight(campaign_dir)
    runtime_sha = require_sha256_hex(
        pre_rep.evidence_sha256,
        field_name="PreflightReport.evidence_sha256",
    )

    if args.scope in ("estimate", "closing"):
        # closing (reviewer ruling 2026-12-07 C.6): bound to the same verified qualification
        # report as estimate, so the S6 closing stage runs on the qualified release and host.
        qual_rep = _load_verified_qualification(campaign_dir)
        if qual_rep.source_sha256 != source_sha:
            raise ValueError(
                f"qualification source_sha256 {qual_rep.source_sha256!r} != release build_code_sha256 {source_sha!r}"
            )
        if qual_rep.config_sha256 != config_sha:
            raise ValueError(
                f"qualification config_sha256 {qual_rep.config_sha256!r} != release contract_sha256 {config_sha!r}"
            )
        if qual_rep.runtime_sha256 != runtime_sha:
            raise ValueError(
                f"qualification runtime_sha256 {qual_rep.runtime_sha256!r} != preflight evidence_sha256 {runtime_sha!r}"
            )

    stage_manifest = build_stage_manifest(
        campaign_id=cid,
        source_sha256=source_sha,
        config_sha256=config_sha,
        runtime_sha256=runtime_sha,
        max_seconds=max_sec,
        max_usd=max_usd,
        stage_scope=args.scope,
    )
    manifest_sha = str(stage_manifest["manifest_sha256"])
    auth_request: dict[str, Any] = {
        "schema_version": "paper1-nvidia-authorization-request-v1",
        "target_schema_version": "paper1-nvidia-authorization-v1",
        "request_status": "UNSIGNED_HUMAN_CHECKPOINT_REQUIRED",
        "campaign_id": cid,
        "run_scope": cid,
        "stage_scope": args.scope,
        "manifest_sha256": manifest_sha,
        "max_seconds": float(stage_manifest["max_seconds"]),
        "max_usd": float(stage_manifest["max_usd"]),
    }
    if hourly_rate is not None:
        auth_request["hourly_rate_usd"] = float(hourly_rate)

    _publish_output_directory(
        args.output_dir,
        {
            "stage-manifest.json": dict(stage_manifest),
            "authorization.request.json": auth_request,
        },
    )
    out_abs = args.output_dir.resolve()
    return {
        "schema_version": "paper1-nvidia-prepared-stage-inputs-v1",
        "campaign_id": cid,
        "stage_scope": args.scope,
        "manifest_sha256": manifest_sha,
        "stage_manifest_path": str(out_abs / "stage-manifest.json"),
        "authorization_request_path": str(out_abs / "authorization.request.json"),
    }


def _allowed_qualification_config_digests(
    cid: str, release: Mapping[str, Any], cfg_sha: str
) -> set[str]:
    """The contract digests candidate-main accepts on the campaign's qualification report.

    A v4 campaign accepts its own contract digest only: FINAL qualifies on itself and no DEV
    qualification report is copied (record 1 of 2026-12-07 §9.3, §9.6). R20: a v3 campaign also
    accepts phase_campaigns_v3.DEVELOPMENT; a v2 campaign phase_campaigns.DEVELOPMENT (unchanged).
    """
    allowed = {str(cfg_sha)}
    if cid.startswith(_V4_ID_PREFIX):
        return allowed
    phase_map = release.get(
        "phase_campaigns_v3" if cid.startswith("nvidia-campaign-v3-") else "phase_campaigns"
    )
    if isinstance(phase_map, Mapping):
        dev_entry = phase_map.get("DEVELOPMENT")
        if isinstance(dev_entry, Mapping) and isinstance(dev_entry.get("contract_sha256"), str):
            allowed.add(str(dev_entry["contract_sha256"]))
    return allowed


def _run_candidate_main_mode(args: argparse.Namespace) -> dict[str, Any]:
    cid = validate_campaign_id(args.campaign)
    _refuse_rehearsal_campaign(args.root, cid)
    if (
        _has_symlink_in_path(args.root)
        or _has_symlink_in_path(args.cost_approval)
        or _has_symlink_in_path(args.output_dir)
    ):
        raise ValueError("symlink path rejected")
    if os.path.lexists(args.output_dir):
        raise FileExistsError(f"output_dir already exists: {args.output_dir}")
    campaign_dir = resolve_campaign_dir(args.root, cid)
    if _has_symlink_in_path(campaign_dir):
        raise ValueError(f"symlink campaign_dir rejected: {campaign_dir}")

    cost_payload = _load_strict_json_object(args.cost_approval, label="cost-approval.json")
    if validate_campaign_id(cost_payload.get("campaign_id")) != cid:
        raise ValueError("cost_approval campaign_id mismatch")
    if cost_payload.get("operator_cost_approved") is not True:
        raise ValueError("cost_approval requires operator_cost_approved=true")
    approved_by = cost_payload.get("approved_by")
    if not isinstance(approved_by, str) or not approved_by.strip():
        raise ValueError("cost_approval requires non-empty approved_by string")
    max_sec = require_positive_finite_number(
        cost_payload.get("max_seconds"),
        field_name="cost_approval.max_seconds",
    )
    max_usd = require_positive_finite_number(
        cost_payload.get("max_usd"),
        field_name="cost_approval.max_usd",
    )
    cost_hourly_rate = cost_payload.get("hourly_rate_usd")
    if cost_hourly_rate is not None:
        cost_hourly_rate = require_positive_finite_number(
            cost_hourly_rate, field_name="cost_approval.hourly_rate_usd"
        )
    elif cid.startswith("nvidia-campaign-v4"):
        raise ValueError("cost_approval requires hourly_rate_usd for campaign v4 (note D4)")

    pre_rep = _load_verified_preflight(campaign_dir)
    qual_rep = _load_verified_qualification(campaign_dir)
    if qual_rep.runtime_sha256 != pre_rep.evidence_sha256:
        raise ValueError("qualification runtime_sha256 mismatches preflight evidence_sha256")
    rel_copy = campaign_dir / "manifest" / "release.json"
    if rel_copy.is_file():
        src_sha, cfg_sha = _verify_release_and_extract_bindings(
            rel_copy,
            allow_repo_fallback=True,
            campaign_id=cid,
        )
        rel_copy_obj = _load_strict_json_object(rel_copy, label="release.json")
        allowed_qual_cfgs = _allowed_qualification_config_digests(cid, rel_copy_obj, cfg_sha)
        if qual_rep.source_sha256 != src_sha or qual_rep.config_sha256 not in allowed_qual_cfgs:
            raise ValueError("qualification provenance mismatches stored campaign release.json")

    feasibility_report: dict[str, Any] = {}
    main_manifest, _freeze, _sched = prepare_candidate_main_manifest(
        campaign_dir,
        campaign_id=cid,
        max_seconds=max_sec,
        max_usd=max_usd,
        operator_cost_approved=True,
        runtime_hooks=None,
        persist_schedules=False,
        hourly_rate_usd=cost_hourly_rate,
        # Run-limits record L2 (ruling R9): the same prior as `freeze --timing-prior`, so the digest
        # signed here equals the one freeze computes. None leaves the candidate unchanged.
        timing_prior_path=args.timing_prior,
        # Run-limits record L6 (ruling R13): the report freeze writes to
        # qualification/feasibility-report.json, byte for byte; a refusal raises before anything is published.
        feasibility_report_out=feasibility_report,
    )
    manifest_sha = str(main_manifest["manifest_sha256"])

    approvals_request: dict[str, Any] = {
        "schema_version": "paper1-nvidia-approvals-request-v1",
        "target_schema_version": "paper1-nvidia-approvals-v2",
        "request_status": "UNSIGNED_HUMAN_CHECKPOINT_REQUIRED",
        "campaign_id": cid,
        "manifest_sha256": manifest_sha,
        "max_seconds": max_sec,
        "max_usd": max_usd,
        "operator_cost_approved": True,
        "cost_approved_by": approved_by.strip(),
    }
    if cost_hourly_rate is not None:
        approvals_request["hourly_rate_usd"] = float(cost_hourly_rate)
    main_auth_request: dict[str, Any] = {
        "schema_version": "paper1-nvidia-authorization-request-v1",
        "target_schema_version": "paper1-nvidia-authorization-v1",
        "request_status": "UNSIGNED_HUMAN_CHECKPOINT_REQUIRED",
        "campaign_id": cid,
        "run_scope": cid,
        "stage_scope": "main",
        "manifest_sha256": manifest_sha,
        "max_seconds": max_sec,
        "max_usd": max_usd,
        "operator_cost_approved": True,
    }
    if cost_hourly_rate is not None:
        main_auth_request["hourly_rate_usd"] = float(cost_hourly_rate)

    _publish_output_directory(
        args.output_dir,
        {
            "candidate-main.json": dict(main_manifest),
            "approvals.request.json": approvals_request,
            "main-authorization.request.json": main_auth_request,
            "feasibility-report.json": feasibility_report,
        },
    )
    out_abs = args.output_dir.resolve()
    return {
        "schema_version": "paper1-nvidia-prepared-candidate-main-v1",
        "campaign_id": cid,
        "manifest_sha256": manifest_sha,
        "candidate_main_path": str(out_abs / "candidate-main.json"),
        "approvals_request_path": str(out_abs / "approvals.request.json"),
        "main_authorization_request_path": str(out_abs / "main-authorization.request.json"),
        "feasibility_report_path": str(out_abs / "feasibility-report.json"),
    }


def _parse_skeletons_from_jsonl(skel_path: Path) -> list[dict[str, Any]]:
    run_meta: dict[str, tuple[str, str, float | None]] = {}
    for camp_cand in (
        skel_path.parent / "campaign.json",
        skel_path.parent / "workloads" / "campaign.json",
    ):
        if camp_cand.is_file() and not camp_cand.is_symlink():
            try:
                from paper1.nvidia_contract import expand_runs
                from paper1.nvidia_workload import _campaign_from_json

                camp_obj = _campaign_from_json(
                    json.loads(camp_cand.read_text(encoding="utf-8"))
                )
                for r in expand_runs(camp_obj):
                    run_meta[r.run_id] = (
                        str(r.model_id),
                        str(getattr(r.stage, "value", r.stage)),
                        float(r.rho_nominal) if r.rho_nominal is not None else None,
                    )
                break
            except (KeyError, TypeError, ValueError, OSError):
                run_meta = {}

    runs_data: dict[str, list[tuple[int, float]]] = {}
    row_meta: dict[str, tuple[str, str, float | None]] = {}
    has_attempt_index = False
    try:
        with open(skel_path, "r", encoding="utf-8") as f:
            for line in f:
                line_str = line.strip()
                if not line_str:
                    continue
                row = json.loads(line_str)
                rid = str(row.get("run_id", ""))
                if not rid:
                    continue
                draw = row.get("integrated_intensity_draw")
                if draw is None:
                    continue
                if "attempt_index" in row:
                    has_attempt_index = True
                att_idx = int(row.get("attempt_index", len(runs_data.get(rid, []))))
                runs_data.setdefault(rid, []).append((att_idx, float(draw)))
                if "model_id" in row and rid not in row_meta:
                    row_meta[rid] = (
                        str(row["model_id"]),
                        str(row.get("stage", "OPEN-DEV")),
                        float(row["rho_nominal"]) if row.get("rho_nominal") is not None else None,
                    )
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return []

    result: list[dict[str, Any]] = []
    for rid, pairs in sorted(runs_data.items()):
        pairs.sort(key=lambda p: p[0])
        offsets = [float(p[1]) for p in pairs]
        if rid in run_meta:
            m_id, stg, rho_nom = run_meta[rid]
        elif rid in row_meta:
            m_id, stg, rho_nom = row_meta[rid]
        else:
            m_id = "external3b" if "external3b" in rid else "main7b"
            if "OPEN-DEV" in rid:
                stg = "OPEN-DEV"
            elif "E4" in rid:
                stg = "E4"
            elif "E5" in rid:
                stg = "E5"
            elif "E3" in rid:
                stg = "E3"
            else:
                stg = "OPEN-DEV"

            if stg == "E4":
                rho_nom = None
            elif "RHO020" in rid:
                rho_nom = 0.20
            elif "RHO040" in rid or "MIX040" in rid:
                rho_nom = 0.40
            elif "RHO060" in rid:
                rho_nom = 0.60
            elif "RHO075" in rid:
                rho_nom = 0.75
            elif "RHO085" in rid or "MIX085" in rid:
                rho_nom = 0.85
            elif "RHO092" in rid:
                rho_nom = 0.92
            else:
                rho_nom = 0.40

        skel_dict: dict[str, Any] = {
            "model_id": m_id,
            "rho_nominal": rho_nom,
            "run_id": rid,
            "stage": stg,
            "unit_arrival_offsets_s": offsets,
        }
        if has_attempt_index or bool(run_meta):
            skel_dict["skeleton_sha256"] = canonical_sha256(skel_dict)
        else:
            skel_dict["skeleton_sha256"] = hashlib.sha256(
                json.dumps(offsets).encode("utf-8")
            ).hexdigest()
        result.append(skel_dict)
    return result


def _compute_source_manifest(source_path: Path, *, label: str) -> dict[str, str]:
    p = Path(source_path)
    if not p.exists() or p.is_symlink():
        raise FileNotFoundError(f"{label} source path does not exist or is symlink: {p}")
    if p.is_file():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, Mapping) and loaded and all(
                isinstance(k, str) and isinstance(v, str) for k, v in loaded.items()
            ):
                return {str(k): str(v) for k, v in loaded.items()}
        except (ValueError, OSError):
            pass
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()}
    if p.is_dir():
        manifest: dict[str, str] = {}
        for f in sorted(p.rglob("*")):
            if not f.is_file() or f.is_symlink():
                continue
            rel = f.relative_to(p).as_posix()
            if "__pycache__" in rel.split("/") or ".git" in rel.split("/"):
                continue
            manifest[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
        if not manifest:
            raise ValueError(f"{label} source directory contains no regular files: {p}")
        return manifest
    raise ValueError(f"unsupported {label} source path: {p}")


# R23: keys of the shipped release-assets-v2 manifest that every v3 pod build must reproduce.
_V3_REPRODUCED_KEYS = (
    "prompt_bank_v2_sha256",
    "slice_bindings",
    "mix1_weights_sha256",
    "mix2_weights_sha256",
    "empty_cells",
    "dropped_prompt_ids",
    "dropped_prompt_ids_final",
    "dropped_prompts",
    "tokenizer_equivalent",
)
_V3_SAME_CAMPAIGN_KEYS = ("mix2_status", "mix2_blocked_run_ids")
_V3_INVENTORY_FILES = (
    "workloads/measurement-closed-inventory.jsonl",
    "workloads/measurement-open-skeleton.jsonl",
    "workloads/warmup-closed-inventory.jsonl",
    "workloads/warmup-open-skeleton.jsonl",
)


def _require_v3_reproduction(
    cid: str, workload_dir: Path, shipped: Mapping[str, Any], *, same_campaign: bool
) -> None:
    """R23: the pod-built v3 workload must reproduce the gated release-assets-v2 tree.

    The prompt bank and every campaign-independent binding must match; the four inventory
    shas are compared when the pod campaign is the one the shipped tree was built for (other
    campaigns have other run ids, hence other inventories). A mismatch removes the built
    workload and refuses the campaign, naming the differing keys.
    """
    rebuilt = _load_strict_json_object(workload_dir / "manifest.json", label="rebuilt manifest")
    differing = [key for key in _V3_REPRODUCED_KEYS if rebuilt.get(key) != shipped.get(key)]
    if same_campaign:
        # Ruling R26: the MIX2 gate depends on the campaign (the shipped main tree is
        # BLOCKED_UNTIL_WEIGHTS, a pilot build NOT_REQUIRED), so it is compared only here;
        # mix2_weights_sha256 above carries the campaign-independent part.
        differing.extend(
            key for key in _V3_SAME_CAMPAIGN_KEYS if rebuilt.get(key) != shipped.get(key)
        )
        rebuilt_files = rebuilt.get("files") if isinstance(rebuilt.get("files"), Mapping) else {}
        shipped_files = shipped.get("files") if isinstance(shipped.get("files"), Mapping) else {}
        differing.extend(
            rel for rel in _V3_INVENTORY_FILES if rebuilt_files.get(rel) != shipped_files.get(rel)
        )
    if differing:
        shutil.rmtree(workload_dir, ignore_errors=True)
        raise ValueError(
            f"refusing v3 campaign {cid}: the pod build does not reproduce the shipped "
            f"release-assets-v2 manifest; differing: {differing}"
        )


# Campaign v4 (label-free tree, manifest 2.2.0): keys every pod build must reproduce (P6).
_V4_REPRODUCED_KEYS = (
    "prompt_bank_v2_sha256",
    "slice_bindings",
    "slice_mode",
    "empty_bins",
    "dropped_prompt_ids",
    "dropped_prompt_ids_final",
    "dropped_prompts",
    "tokenizer_equivalent",
)
_V4_ID_PREFIX = "nvidia-campaign-v4"
_V4_SCHEMA = "1.3.0"
_V4_SHIPPED_MANIFEST_SCHEMA = "2.2.0"


def _require_v4_reproduction(
    cid: str, workload_dir: Path, shipped: Mapping[str, Any], *, same_campaign: bool
) -> None:
    """The pod-built v4 workload must reproduce the gated label-free release-assets-v2 tree.

    Campaign-independent keys always; the four inventory digests (and the request-sequence
    sources) only when the pod campaign is the one the shipped tree was built from.
    """
    rebuilt = _load_strict_json_object(workload_dir / "manifest.json", label="rebuilt manifest")
    differing = [key for key in _V4_REPRODUCED_KEYS if rebuilt.get(key) != shipped.get(key)]
    if same_campaign:
        if rebuilt.get("request_sequence_sources") != shipped.get("request_sequence_sources"):
            differing.append("request_sequence_sources")
        rebuilt_files = rebuilt.get("files") if isinstance(rebuilt.get("files"), Mapping) else {}
        shipped_files = shipped.get("files") if isinstance(shipped.get("files"), Mapping) else {}
        differing.extend(
            rel for rel in _V3_INVENTORY_FILES if rebuilt_files.get(rel) != shipped_files.get(rel)
        )
    if differing:
        shutil.rmtree(workload_dir, ignore_errors=True)
        raise ValueError(
            f"refusing v4 campaign {cid}: the pod build does not reproduce the shipped "
            f"release-assets-v2 manifest; differing: {differing}"
        )


def _v4_campaign_refusal(cid: str, loaded_cfg: Any | None) -> str | None:
    """Why ``cid`` cannot be initialised as a campaign v4, or None (P6, mandatory refusal).

    A campaign whose id or whose config says v4 is never handed to the copy branch: it is a
    known v4 campaign with a schema 1.3.0 config of the same id, or it is refused.
    """
    from paper1.nvidia_contract import V4_CAMPAIGNS, V4_PILOT_CAMPAIGN_ID

    by_id = cid.startswith(_V4_ID_PREFIX)
    by_schema = getattr(loaded_cfg, "schema_version", None) == _V4_SCHEMA
    if not by_id and not by_schema:
        return None
    known = {*V4_CAMPAIGNS, V4_PILOT_CAMPAIGN_ID}
    if cid not in known:
        return (
            f"refusing campaign {cid}: it is not a campaign v4 of the contract "
            f"({sorted(known)}); a schema 1.3.0 campaign is never initialised from a copied workload"
        )
    if loaded_cfg is None:
        return f"refusing v4 campaign {cid}: no campaign config configs/{cid}.toml was found"
    if not by_schema or getattr(loaded_cfg, "campaign_id", None) != cid:
        return (
            f"refusing v4 campaign {cid}: its config has schema "
            f"{getattr(loaded_cfg, 'schema_version', None)!r} and campaign_id "
            f"{getattr(loaded_cfg, 'campaign_id', None)!r} (expected {_V4_SCHEMA!r}, {cid!r})"
        )
    return None


def init_campaign(
    campaign_id: str,
    root: Path,
    workload_root: Path,
    receipt_path: Path | None = None,
    receipt_dir: Path | None = None,
    source_manifests_path: Path | None = None,
    *,
    condition_a_source: Path | None = None,
    condition_b_source: Path | None = None,
    condition_c_source: Path | None = None,
    release_path: Path | None = None,
    campaign_config_path: Path | None = None,
    reuse_calibration_from: Path | None = None,
    frozen_model_bundle_dir: Path | None = None,
    synthetic_tokenizers: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    cid = validate_campaign_id(campaign_id)
    if reuse_calibration_from is not None and cid.startswith(_V4_ID_PREFIX):
        # Record 1 of 2026-12-07 §9.6, reviewer ruling 2026-12-08 Q5: the legacy reuse path overwrites the
        # campaign's own preflight with the source's; under v4 FINAL qualifies on itself and no DEV
        # qualification report is copied. v2/v3 keep the path unchanged.
        raise ValueError(
            f"LEGACY_REUSE_REFUSED_V4: --reuse-calibration-from is removed for campaign v4 ({cid}); FINAL "
            "qualifies on itself (record 1 of 2026-12-07 §9.6)"
        )
    if frozen_model_bundle_dir is not None:
        from paper1.nvidia_contract import _CONTRACT_MODE_BY_CAMPAIGN
        from paper1.nvidia_evidence import v4_final_contract

        modes = {mode for (_schema, known), mode in _CONTRACT_MODE_BY_CAMPAIGN.items() if known == cid}
        if any(v4_final_contract(mode, cid) for mode in modes):
            # FINAL-branch table P14 (2026-12-15); Category A, decided overnight by the controller under the
            # researcher's delegation, for reviewer re-check. Sample-size record 2026-12-04 §6A.1 C1/C2: a v4 FINAL
            # carries no model freeze; its freezes come after the sealed collect.
            raise ValueError(
                f"FROZEN_MODEL_BUNDLE_REFUSED_V4_FINAL: --frozen-model-bundle is refused for {cid}; a campaign v4 "
                "FINAL carries no model freeze (sample-size record 2026-12-04 §6A.1 C1/C2)"
            )
    campaign_dir = resolve_campaign_dir(root, cid)

    # 1. Automatically create <campaign>/manifest, <campaign>/qualification, <campaign>/logs/admission, <campaign>/workload
    manifest_dir = campaign_dir / "manifest"
    qualification_dir = campaign_dir / "qualification"
    admission_logs_dir = campaign_dir / "logs" / "admission"
    workload_dir = campaign_dir / "workload"

    manifest_dir.mkdir(parents=True, exist_ok=True)
    qualification_dir.mkdir(parents=True, exist_ok=True)
    admission_logs_dir.mkdir(parents=True, exist_ok=True)
    workload_dir.mkdir(parents=True, exist_ok=True)

    # Discover enclosing bundle/release root when running from a staged bundle or repository
    bundle_root = Path(__file__).resolve().parents[2]
    if release_path is not None:
        rp_abs = Path(release_path).resolve()
        if len(rp_abs.parents) >= 3 and (rp_abs.parents[2] / "configs").is_dir():
            bundle_root = rp_abs.parents[2]

    resolved_cfg_toml: Path | None = None
    if campaign_config_path is not None:
        cp_in = Path(campaign_config_path)
        if not cp_in.is_file() or cp_in.is_symlink():
            raise FileNotFoundError(
                f"campaign_config_path does not exist or is symlink: {cp_in}"
            )
        resolved_cfg_toml = cp_in.resolve()
    else:
        cand_cfg = bundle_root / "configs" / f"{cid}.toml"
        if cand_cfg.is_file() and not cand_cfg.is_symlink():
            resolved_cfg_toml = cand_cfg.resolve()

    loaded_phase_cfg = None
    if resolved_cfg_toml is not None:
        from paper1.nvidia_contract import load_campaign

        loaded_phase_cfg = load_campaign(resolved_cfg_toml)
        dst_toml = manifest_dir / f"{cid}.toml"
        if dst_toml.resolve() != resolved_cfg_toml:
            shutil.copy2(resolved_cfg_toml, dst_toml)

    # 2. Copy or materialize workload assets to <campaign>/workload
    wl_root = Path(workload_root)
    is_v3_phase = cid in {
        "nvidia-campaign-v3-pilot",
        "nvidia-campaign-v3-dev",
        "nvidia-campaign-v3-final",
        "nvidia-campaign-v3-main",
    }
    is_v2_phase = is_v3_phase or cid in {
        "nvidia-campaign-v2-pilot",
        "nvidia-campaign-v2-dev",
        "nvidia-campaign-v2-final",
        "nvidia-campaign-v2-main",
    }
    v4_refusal = _v4_campaign_refusal(cid, loaded_phase_cfg)
    if v4_refusal is not None:
        raise ValueError(v4_refusal)
    is_v4_phase = cid.startswith(_V4_ID_PREFIX)
    v3_slice_dir: Path | None = None
    v3_shipped: dict[str, Any] | None = None
    v3_shipped_cid: str | None = None
    if is_v3_phase or is_v4_phase:
        # v3 campaigns serve the Paper A slice shipped in release-assets-v2 (Task 12). R21: the tree
        # is built locally by build_assets (v3 main config + slice dir) once Tasks 9-11 replace the
        # placeholder; until then the AWAITING_SLICE placeholder blocks every v3 pod run.
        from paper1.nvidia_release import (
            WORKLOAD_ASSETS_V2_BUILT,
            WORKLOAD_ASSETS_V2_DIR,
            WORKLOAD_ASSETS_V2_MANIFEST,
            workload_assets_v2_status,
        )

        generation = "v4" if is_v4_phase else "v3"
        v2_manifest = bundle_root / WORKLOAD_ASSETS_V2_MANIFEST
        if not v2_manifest.is_file() or v2_manifest.is_symlink():
            raise ValueError(
                f"{generation} campaign {cid} requires {WORKLOAD_ASSETS_V2_MANIFEST} in the bundle"
            )
        v2_status = workload_assets_v2_status(v2_manifest)
        if v2_status != WORKLOAD_ASSETS_V2_BUILT:
            raise ValueError(
                f"refusing {generation} campaign {cid}: {WORKLOAD_ASSETS_V2_MANIFEST} status is "
                f"{v2_status} (the AWAITING_SLICE placeholder blocks every {generation} run)"
            )
        v3_slice_dir = bundle_root / WORKLOAD_ASSETS_V2_DIR / "slice"
        # R23: the pod build is a reproduction check of the shipped (gated) tree.
        v3_shipped = _load_strict_json_object(v2_manifest, label="release-assets-v2 manifest")
        # One shipped tree (P4): a label-free tree (manifest 2.2.0) serves campaign v4 only, a
        # labelled tree (2.1.0) campaign v3 only. Each refuses the other with its reason.
        shipped_is_v4 = v3_shipped.get("schema_version") == _V4_SHIPPED_MANIFEST_SCHEMA
        if is_v4_phase != shipped_is_v4:
            raise ValueError(
                f"refusing {generation} campaign {cid}: the shipped {WORKLOAD_ASSETS_V2_MANIFEST} "
                f"has schema {v3_shipped.get('schema_version')!r}, the tree of campaign "
                f"{'v4' if shipped_is_v4 else 'v3'}; this release serves that generation only"
            )
        try:
            v3_shipped_cid = json.loads(
                (bundle_root / WORKLOAD_ASSETS_V2_DIR / "workloads" / "campaign.json").read_text(
                    encoding="utf-8"
                )
            ).get("campaign_id")
        except (OSError, ValueError, AttributeError):
            v3_shipped_cid = None
    wl_camp_json = wl_root / "workloads" / "campaign.json" if wl_root.exists() else None
    wl_camp_id: str | None = None
    if wl_camp_json is not None and wl_camp_json.is_file():
        try:
            wl_camp_obj = json.loads(wl_camp_json.read_text(encoding="utf-8"))
            if isinstance(wl_camp_obj, Mapping) and isinstance(
                wl_camp_obj.get("campaign_id"), str
            ):
                wl_camp_id = str(wl_camp_obj["campaign_id"])
        except (OSError, ValueError):
            wl_camp_id = None

    if is_v2_phase and wl_root.exists() and not wl_camp_id:
        raise ValueError(
            "existing workload root has no valid campaign identity in workloads/campaign.json; "
            "use a verified asset bundle or an absent path for explicit phase materialization"
        )
    # R23: a v3 campaign is always rebuilt from the shipped slice and checked against the gate.
    need_materialize_phase_wl = is_v3_phase or is_v4_phase or is_v2_phase and (
        not wl_root.exists() or (wl_camp_id is not None and wl_camp_id != cid)
    )
    if need_materialize_phase_wl:
        tok_7b = (
            bundle_root
            / "inputs"
            / "upstream"
            / "qwen2.5-7b-instruct-a09a3545-tokenizer"
        )
        tok_3b = (
            bundle_root
            / "inputs"
            / "upstream"
            / "qwen2.5-3b-instruct-aa8e7253-tokenizer"
        )
        if (
            resolved_cfg_toml is None
            or loaded_phase_cfg is None
            or not tok_7b.is_dir()
            or not tok_3b.is_dir()
        ):
            if not wl_root.exists():
                raise FileNotFoundError(f"workload root does not exist: {wl_root}")
            raise ValueError(
                f"workload_root campaign_id {wl_camp_id!r} != {cid!r} and local tokenizers/TOML unavailable to materialize phase workload"
            )
        from paper1.nvidia_workload import (
            AssetBuildConfig,
            SnapshotFile,
            SnapshotPath,
            build_assets,
            capacity_sources_from_configs,
        )

        if v3_slice_dir is not None:
            if not v3_slice_dir.is_dir() or v3_slice_dir.is_symlink():
                raise FileNotFoundError(f"v3 slice directory missing: {v3_slice_dir}")
            if not is_v4_phase and not (v3_slice_dir / "mix1-weights.json").is_file():
                raise FileNotFoundError(
                    f"v3 slice directory has no mix1-weights.json: {v3_slice_dir}"
                )
            shipped_bindings = (v3_shipped or {}).get("slice_bindings")
            bound_sha = (
                shipped_bindings.get("slice_manifest_sha256")
                if isinstance(shipped_bindings, Mapping)
                else None
            )
            served_sha = hashlib.sha256(
                (v3_slice_dir / "slice-manifest.json").read_bytes()
            ).hexdigest()
            if served_sha != bound_sha:
                raise ValueError(
                    f"refusing campaign {cid}: release-assets-v2/slice/slice-manifest.json "
                    f"sha256 {served_sha} != the gated slice_bindings.slice_manifest_sha256 "
                    f"{bound_sha}"
                )

        tok_dirs = {"main7b": tok_7b, "external3b": tok_3b}
        snap_paths: dict[str, SnapshotPath] = {}
        for m_spec in loaded_phase_cfg.models:
            t_dir = tok_dirs[m_spec.model_id]
            s_files: list[SnapshotFile] = []
            for f_path in sorted(t_dir.iterdir()):
                if not f_path.is_file() or f_path.is_symlink():
                    continue
                role_lit: Any = (
                    "LICENSE"
                    if f_path.name == "LICENSE"
                    else ("REVISION" if f_path.name == "REVISION" else "TOKENIZER_INPUT")
                )
                s_files.append(
                    SnapshotFile(
                        path=f_path.name,
                        role=role_lit,
                        sha256=hashlib.sha256(f_path.read_bytes()).hexdigest(),
                    )
                )
            snap_paths[m_spec.model_id] = SnapshotPath(
                path=t_dir,
                tokenizer=(
                    synthetic_tokenizers[m_spec.model_id]
                    if synthetic_tokenizers is not None
                    else None
                ),
                provenance_kind=(
                    "SYNTHETIC_FIXTURE"
                    if synthetic_tokenizers is not None
                    else "LOCAL_TOKENIZER_SNAPSHOT"
                ),
                revision=m_spec.revision,
                files=tuple(s_files),
            )
        shutil.rmtree(workload_dir, ignore_errors=True)
        build_assets(
            AssetBuildConfig(
                campaign=loaded_phase_cfg,
                source_root=bundle_root,
                source_allowlist=("pyproject.toml", "uv.lock", f"configs/{cid}.toml"),
                tokenizer_label=(
                    "synthetic-v2-fixture"
                    if synthetic_tokenizers is not None
                    else "qwen2.5-local-tokenizer-v1"
                ),
                slice_dir=v3_slice_dir,
                # record 1 of 2026-12-07 §9.1: FINAL's capacity set from the release's DEV opening configs
                capacity_sources=capacity_sources_from_configs(loaded_phase_cfg, bundle_root / "configs"),
            ),
            snap_paths,
            workload_dir,
            dropped_prompt_ids=(
                frozenset(
                    [
                        *(v3_shipped or {}).get("dropped_prompt_ids", []),
                        *(v3_shipped or {}).get("dropped_prompt_ids_final", []),
                    ]
                )
                if v3_shipped is not None
                else frozenset()
            ),
        )
        if v3_shipped is not None:
            (_require_v4_reproduction if is_v4_phase else _require_v3_reproduction)(
                cid, workload_dir, v3_shipped, same_campaign=v3_shipped_cid == cid
            )
    else:
        if not wl_root.exists():
            raise FileNotFoundError(f"workload root does not exist: {wl_root}")
        wl_root_resolved = wl_root.resolve()
        if workload_dir.resolve() != wl_root_resolved:
            if wl_root_resolved.is_dir():
                shutil.copytree(wl_root_resolved, workload_dir, dirs_exist_ok=True)
            else:
                shutil.copy2(wl_root_resolved, workload_dir)

    # Optional cross-phase calibration reuse from a prior phase (e.g. DEVELOPMENT -> FINAL)
    if reuse_calibration_from is not None:
        src_in = Path(reuse_calibration_from).resolve()
        if (src_in / "qualification").is_dir():
            src_camp_dir = src_in
            src_qual_dir = src_in / "qualification"
        elif (src_in / "qualification-report.json").is_file():
            src_camp_dir = src_in.parent
            src_qual_dir = src_in
        else:
            raise FileNotFoundError(
                f"reuse_calibration_from missing qualification directory: {src_in}"
            )
        for q_fname in (
            "preflight-report.json",
            "qualification-report.json",
            "capacity-main7b.json",
            "capacity-external3b.json",
            "capacity-workload-main7b.json",
            "capacity-workload-external3b.json",
            "deadline-cal-main7b.json",
            "deadline-cal-external3b.json",
            "skeletons.json",
        ):
            src_q_file = src_qual_dir / q_fname
            if src_q_file.is_file() and not src_q_file.is_symlink():
                shutil.copy2(src_q_file, qualification_dir / q_fname)
        src_raw_dir = src_camp_dir / "raw"
        if src_raw_dir.is_dir() and not src_raw_dir.is_symlink():
            shutil.copytree(src_raw_dir, campaign_dir / "raw", dirs_exist_ok=True)
        src_pre_file = src_qual_dir / "preflight-report.json"
        src_qual_file = src_qual_dir / "qualification-report.json"
        if src_pre_file.is_file() and src_qual_file.is_file():
            shutil.copy2(src_pre_file, qualification_dir / "source-preflight-report.json")
            src_pre_obj = _load_strict_json_object(
                src_pre_file, label="source preflight-report.json"
            )
            src_qual_obj = _load_strict_json_object(
                src_qual_file, label="source qualification-report.json"
            )
            src_ev = (
                dict(src_pre_obj["evidence"])
                if isinstance(src_pre_obj.get("evidence"), Mapping)
                else {}
            )
            src_fp_payload: dict[str, Any] = {
                "gpu_uuid": str(src_ev.get("gpu_uuid") or "GPU-1111"),
                "image_digest": str(
                    src_ev.get("container_image_digest")
                    or src_ev.get("image_digest")
                    or ("sha256:" + "a" * 64)
                ),
                "source_sha256": str(src_qual_obj.get("source_sha256") or ""),
                "runtime_sha256": str(src_qual_obj.get("runtime_sha256") or ""),
            }
            for opt_k in (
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
            ):
                if opt_k in src_ev and src_ev[opt_k] is not None:
                    src_fp_payload[opt_k] = src_ev[opt_k]
            (qualification_dir / "source-calibration-fingerprint.json").write_text(
                json.dumps(src_fp_payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )

    # Optional frozen DEVELOPMENT model bundle installation for FINAL
    if frozen_model_bundle_dir is not None:
        from paper1.nvidia_contract import compute_shared_calibration_config_sha256
        from paper1.nvidia_evidence import verify_final_model_freeze_bundle

        src_bundle = Path(frozen_model_bundle_dir).resolve()
        src_m = src_bundle / "manifest.json"
        src_r = src_bundle / "freeze-receipt.json"
        exp_shared_sha = (
            compute_shared_calibration_config_sha256(loaded_phase_cfg)
            if loaded_phase_cfg is not None
            else None
        )
        verify_final_model_freeze_bundle(
            manifest_path=src_m,
            receipt_path=src_r,
            expected_shared_calibration_config_sha256=exp_shared_sha,
        )
        dst_bundle = manifest_dir / "frozen-models-main7b"
        dst_bundle.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_m, dst_bundle / "manifest.json")
        shutil.copy2(src_r, dst_bundle / "freeze-receipt.json")

    # 3. Resolve prepared assets receipt
    resolved_receipt: Path | None = None
    if receipt_path is not None:
        rp = Path(receipt_path)
        if rp.is_dir():
            rp = rp / "prepared-assets-receipt.json"
        resolved_receipt = rp
    elif receipt_dir is not None:
        resolved_receipt = Path(receipt_dir) / "prepared-assets-receipt.json"
    else:
        for cand in (
            workload_dir / "prepared-assets-receipt.json",
            workload_dir / "workloads" / "prepared-assets-receipt.json",
            manifest_dir / "prepared-assets-receipt.json",
            campaign_dir / "assets" / "prepared-assets-receipt.json",
            Path("/workspace/models/qwen2.5-v1/prepared-assets-receipt.json"),
        ):
            if cand.is_file():
                resolved_receipt = cand
                break
    if resolved_receipt is None:
        resolved_receipt = Path("/workspace/models/qwen2.5-v1/prepared-assets-receipt.json")

    # 4. Write <campaign>/manifest/source-manifests.json ONLY from verified source inputs (never fabricate hardcoded hashes)
    from paper1.nvidia_qualification import check_source_manifest_diff, derive_v4_source_manifests

    is_v4_init = loaded_phase_cfg is not None and str(cid).startswith("nvidia-campaign-v4")
    sm_file = manifest_dir / "source-manifests.json"
    sm_written = False
    if source_manifests_path is not None:
        sm_in = Path(source_manifests_path)
        if not sm_in.is_file() or sm_in.is_symlink():
            raise FileNotFoundError(f"source_manifests_path does not exist or is symlink: {sm_in}")
        sm_content = _load_strict_json_object(sm_in, label="source-manifests")
        for req_key in ("a_source_manifest", "b_source_manifest", "c_source_manifest"):
            val = sm_content.get(req_key)
            if not isinstance(val, Mapping) or not val:
                raise ValueError(f"source-manifests file missing non-empty {req_key}")
        if is_v4_init:
            check_source_manifest_diff(
                sm_content["a_source_manifest"], sm_content["b_source_manifest"], sm_content["c_source_manifest"]
            )
        sm_file.write_text(json.dumps(sm_content, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        sm_written = True
    elif (
        condition_a_source is not None
        or condition_b_source is not None
        or condition_c_source is not None
    ):
        if condition_a_source is None or condition_b_source is None or condition_c_source is None:
            raise ValueError(
                "all three of --condition-a-source, --condition-b-source, and --condition-c-source must be provided together"
            )
        sm_content = {
            "schema_version": "paper1-nvidia-source-manifests-v1",
            "a_source_manifest": _compute_source_manifest(condition_a_source, label="condition-a"),
            "b_source_manifest": _compute_source_manifest(condition_b_source, label="condition-b"),
            "c_source_manifest": _compute_source_manifest(condition_c_source, label="condition-c"),
        }
        if is_v4_init:
            check_source_manifest_diff(
                sm_content["a_source_manifest"], sm_content["b_source_manifest"], sm_content["c_source_manifest"]
            )
        sm_file.write_text(json.dumps(sm_content, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        sm_written = True
    elif is_v4_init:
        # Note D5 (signed 2026-11-20): campaign v4 derives A/B/C itself in the image.
        sm_content = derive_v4_source_manifests(os.environ.get("PAPER1_UPSTREAM_PYTHON", "").strip())
        sm_file.write_text(json.dumps(sm_content, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        sm_written = True
    else:
        if sm_file.exists():
            sm_file.unlink()

    # 5. Materialize <campaign>/manifest/skeletons.json from workload/workloads/measurement-open-skeleton.jsonl
    skel_file = manifest_dir / "skeletons.json"
    candidate_skeleton_paths = (
        workload_dir / "workloads" / "measurement-open-skeleton.jsonl",
        workload_dir / "measurement-open-skeleton.jsonl",
        wl_root / "workloads" / "measurement-open-skeleton.jsonl",
        wl_root / "measurement-open-skeleton.jsonl",
    )
    found_skel_source: Path | None = None
    for cand in candidate_skeleton_paths:
        if cand.is_file():
            found_skel_source = cand
            break

    skeletons_data: list[dict[str, Any]] = []
    if found_skel_source is not None:
        skeletons_data = _parse_skeletons_from_jsonl(found_skel_source)
    skel_file.write_text(json.dumps(skeletons_data, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # 6. Write <campaign>/manifest/runtime-config.json
    receipt_str = str(resolved_receipt.resolve()) if resolved_receipt.exists() else str(resolved_receipt)
    runtime_cfg: dict[str, Any] = {
        "schema_version": "paper1-nvidia-runtime-config-v1",
        "campaign_id": cid,
        "prepared_assets_receipt": receipt_str,
        "workload_dir": str(workload_dir),
        "warmup_schedule_dir": str(workload_dir),
        "skeletons_path": "manifest/skeletons.json",
        "source_manifests_path": "manifest/source-manifests.json",
        "admission_log_dir": str(admission_logs_dir),
        "single_gpu_lifecycle": True,
        # vLLM cold start (weights + CUDA graphs) on the A100 takes minutes (2026-11-20, audit item 1).
        "startup_timeout_s": VLLM_STARTUP_TIMEOUT_S,
        "health_timeout_s": VLLM_STARTUP_TIMEOUT_S,
    }
    if resolved_cfg_toml is not None and (manifest_dir / f"{cid}.toml").is_file():
        runtime_cfg["campaign_config_path"] = f"manifest/{cid}.toml"
    if loaded_phase_cfg is not None and loaded_phase_cfg.schema_version != "1.0.0":
        runtime_cfg["contract_mode"] = str(loaded_phase_cfg.resolved_contract_mode.value)
    if is_v4_init:
        # Note D1/D2 (signed 2026-11-20): clock-domain label, request and drain timeouts and
        # max_num_seqs come from the signed TOML; the harness refuses any other value.
        from paper1.nvidia_commands import signed_runtime_values

        runtime_cfg.update(signed_runtime_values(loaded_phase_cfg))
    if condition_a_source is not None and Path(condition_a_source).exists():
        runtime_cfg["condition_a_source_dir"] = str(Path(condition_a_source).resolve())
    if condition_b_source is not None and Path(condition_b_source).exists():
        runtime_cfg["condition_b_source_dir"] = str(Path(condition_b_source).resolve())
    if condition_c_source is not None and Path(condition_c_source).exists():
        runtime_cfg["condition_c_source_dir"] = str(Path(condition_c_source).resolve())
    rt_cfg_file = manifest_dir / "runtime-config.json"
    rt_cfg_file.write_text(json.dumps(runtime_cfg, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return {
        "schema_version": "paper1-nvidia-initialized-campaign-v1",
        "campaign_id": cid,
        "campaign_dir": str(campaign_dir.resolve()),
        "runtime_config_path": str(rt_cfg_file.resolve()),
        "source_manifests_path": str(sm_file.resolve()) if sm_written else None,
        "skeletons_path": str(skel_file.resolve()),
        "workload_dir": str(workload_dir.resolve()),
    }


# Config-digest note option A' (signed 2026-12-07, §5-§6): which calibrating campaigns' preflights a
# later campaign of the signed pod order reads (sample-size record 2026-12-04 §6A.1, decision (e)).
SOURCE_PREFLIGHT_TARGETS: dict[str, tuple[str, ...]] = {
    "nvidia-campaign-v4-dev-3b": ("nvidia-campaign-v4-dev",),
    "nvidia-campaign-v4-final": ("nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b"),
    # DR-4 §5 top-up (Plan A1 Task 10): uses the DEV calibration of both models, as FINAL does
    "nvidia-campaign-v4-dev-topup": ("nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b"),
    # replacement runs (record 1 of 2026-12-07 §6.1 a; batch plan I3): the DEV calibration, as the top-up
    "nvidia-campaign-v4-dev-replacement": ("nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b"),
}


def copy_source_preflights(root: Path, campaign_id: str, sources: Sequence[Path]) -> dict[str, Any]:
    """Write ``<campaign>/qualification/source-preflight-report-<source>.json`` for each source.

    Each copy is the verbatim bytes of the source campaign's own ``qualification/preflight-report.json``.
    Refused (nothing written for any source) when: the pair is outside the signed pod order; the source
    preflight is missing, not passing, or its ``evidence_sha256`` does not recompute; the source's
    capacity report of the model it calibrates is missing; or that report's ``runtime_sha256`` is not
    the preflight's ``evidence_sha256``. An existing copy with the same bytes is kept; a different one
    is refused. No host-identity record is written (a host change is out of scope for this step).
    """
    from paper1.nvidia_calibration import SOURCE_PREFLIGHT_COPY_TEMPLATE, V4_CALIBRATING_CAMPAIGNS
    from paper1.nvidia_commands import _verified_preflight_payload

    cid = validate_campaign_id(campaign_id)
    allowed = SOURCE_PREFLIGHT_TARGETS.get(cid)
    if allowed is None:
        raise ValueError(f"source-preflights: {cid!r} reads no source preflight in the signed pod order")
    if not sources:
        raise ValueError("source-preflights: at least one --source is required")
    model_of = {campaign: model for model, campaign in V4_CALIBRATING_CAMPAIGNS.items()}
    campaign_dir = resolve_campaign_dir(root, cid)
    qual_dir = campaign_dir / "qualification"
    if _has_symlink_in_path(qual_dir) or not qual_dir.is_dir():
        raise FileNotFoundError(f"source-preflights: {qual_dir} is not a qualification directory")

    planned: list[tuple[str, str, Path, bytes, str]] = []
    for source in sources:
        src_dir = Path(source)
        src_cid = src_dir.name
        if src_cid not in allowed:
            raise ValueError(
                f"source-preflights: {cid!r} takes preflight copies only from {', '.join(allowed)}, "
                f"not from {src_cid!r}"
            )
        model_id = model_of[src_cid]
        pre_path = src_dir / "qualification" / "preflight-report.json"
        cap_path = src_dir / "qualification" / f"capacity-{model_id}.json"
        raw = pre_path.read_bytes() if pre_path.is_file() and not _has_symlink_in_path(pre_path) else None
        if raw is None:
            raise FileNotFoundError(f"source-preflights: missing source {src_cid}/qualification/preflight-report.json")
        evidence_sha, _payload = _verified_preflight_payload(
            _load_strict_json_object(pre_path, label=f"{src_cid} preflight-report.json"),
            label=f"{src_cid}/qualification/preflight-report.json",
        )
        if _has_symlink_in_path(cap_path) or not cap_path.is_file():
            raise FileNotFoundError(
                f"source-preflights: missing {src_cid}/qualification/capacity-{model_id}.json"
            )
        cap = _load_strict_json_object(cap_path, label=f"{src_cid} capacity-{model_id}.json")
        if str(cap.get("runtime_sha256") or "") != evidence_sha:
            raise ValueError(
                f"source-preflights: {src_cid} preflight evidence_sha256 {evidence_sha} is not the "
                f"runtime_sha256 of its capacity-{model_id}.json ({cap.get('runtime_sha256')!r})"
            )
        name = SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=src_cid)
        planned.append((src_cid, model_id, qual_dir / name, raw, evidence_sha))

    copies: dict[str, dict[str, Any]] = {}
    for src_cid, _model_id, dst, raw, _sha in planned:
        if os.path.lexists(dst) and (dst.is_symlink() or dst.read_bytes() != raw):
            raise ValueError(f"source-preflights: {dst} exists and differs from {src_cid}'s preflight")
    for src_cid, model_id, dst, raw, evidence_sha in planned:
        if os.path.lexists(dst):
            status = "ALREADY_PRESENT"
        else:
            _atomic_write_no_replace(dst, raw)
            status = "WRITTEN"
        copies[src_cid] = {
            "status": status,
            "model_id": model_id,
            "path": str(dst),
            "evidence_sha256": evidence_sha,
            "file_sha256": hashlib.sha256(raw).hexdigest(),
        }
    return {
        "schema_version": "paper1-nvidia-source-preflights-v1",
        "campaign_id": cid,
        "copies": copies,
    }


def _run_source_preflights_mode(args: argparse.Namespace) -> dict[str, Any]:
    return copy_source_preflights(args.root, args.campaign, list(args.source or []))


def _refuse_rehearsal_campaign(root: Path, campaign_id: str) -> None:
    """stage/candidate-main never run in a rehearsal (option A, decision 2026-11-20, §9.2)."""
    from paper1.nvidia_rehearsal import REHEARSAL_MARKER

    if (resolve_campaign_dir(root, campaign_id) / REHEARSAL_MARKER).exists():
        raise ValueError("REHEARSAL_STAGE_REFUSED: a rehearsal campaign only runs collect, verify and export")


def _run_init_campaign_mode(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "rehearsal", False) or getattr(args, "from_frozen", None) is not None:
        from paper1.nvidia_rehearsal import init_rehearsal_from_frozen

        if not args.rehearsal or args.from_frozen is None:
            raise ValueError("--rehearsal and --from-frozen go together")
        validate_campaign_id(args.campaign)
        if Path(args.from_frozen).name != args.campaign:
            raise ValueError("--from-frozen must be the frozen campaign directory of --campaign")
        target = init_rehearsal_from_frozen(Path(args.from_frozen), rehearsal_root=Path(args.root))
        return {
            "schema_version": "paper1-nvidia-rehearsal-init-v1",
            "campaign_id": args.campaign,
            "rehearsal": True,
            "campaign_dir": str(target),
            "source_campaign_dir": str(Path(args.from_frozen).resolve()),
        }
    if args.workload_root is None:
        raise ValueError("--workload-root is required")
    return init_campaign(
        campaign_id=args.campaign,
        root=args.root,
        workload_root=args.workload_root,
        receipt_path=args.receipt,
        receipt_dir=args.receipt_dir,
        source_manifests_path=getattr(args, "source_manifests", None),
        condition_a_source=getattr(args, "condition_a_source", None),
        condition_b_source=getattr(args, "condition_b_source", None),
        condition_c_source=getattr(args, "condition_c_source", None),
        release_path=getattr(args, "release", None),
        campaign_config_path=getattr(args, "campaign_config", None),
        reuse_calibration_from=getattr(args, "reuse_calibration_from", None),
        frozen_model_bundle_dir=getattr(args, "frozen_model_bundle", None),
    )


_HEX64_PATTERN = re.compile(r"^[0-9a-f]{64}$")


HF_WEIGHT_DIGEST_SOURCE = "HF_LFS_SHA256_METADATA"
HF_WEIGHT_INDEX_FILE = "model.safetensors.index.json"
# The index gives the total tensor bytes; each shard file adds its own safetensors header.
HF_MAX_HEADER_BYTES_PER_SHARD = 4 * 1024 * 1024
_HEX40_PATTERN = re.compile(r"[0-9a-f]{40}")


def _hf_fetch(url: str) -> bytes:
    """One GET of a Hugging Face metadata URL (file listing or the small index JSON)."""
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": "weights-metadata-client"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def hf_weight_metadata(
    repo_id: str,
    revision: str,
    required_weight_files: Sequence[str],
    *,
    fetch: Callable[[str], bytes] = _hf_fetch,
) -> dict[str, Any]:
    """Digests and sizes of a model's weight files from Hugging Face metadata, without the weights.

    Signed 2026-11-17 (option W-b). The revision must be a commit id, never a branch or a tag.
    Each safetensors shard takes its SHA-256 and size from the LFS entry of the repository
    listing at that commit (the LFS object id is the SHA-256 of the file). The index file is
    small and not an LFS object: it is downloaded and hashed. Cross-checks, each of which
    refuses: every required file is listed; the shards named in the index's ``weight_map`` are
    exactly the required shards; the shard sizes sum to the index's ``total_size`` plus a
    header allowance per shard. The pod hashes the downloaded bytes against these values at
    O04, so a wrong value cannot pass there.
    """
    if not _HEX40_PATTERN.fullmatch(str(revision)):
        raise ValueError(f"{repo_id}: revision must be a 40-hex commit id, got {revision!r}")
    if HF_WEIGHT_INDEX_FILE not in required_weight_files:
        raise ValueError(f"{repo_id}: {HF_WEIGHT_INDEX_FILE} is not among the required weight files")
    tree_url = f"https://huggingface.co/api/models/{repo_id}/tree/{revision}"
    listing = json.loads(fetch(tree_url))
    if not isinstance(listing, list):
        raise ValueError(f"{repo_id}@{revision}: the file listing is not a list")  # noqa: TRY004
    by_path = {str(e.get("path")): e for e in listing if isinstance(e, dict)}
    missing = sorted(w for w in required_weight_files if w not in by_path)
    if missing:
        raise ValueError(f"{repo_id}@{revision}: required weight files not in the listing: {missing}")
    digests: dict[str, str] = {}
    sizes: dict[str, int] = {}
    shards = [w for w in required_weight_files if w != HF_WEIGHT_INDEX_FILE]
    for name in shards:
        lfs = by_path[name].get("lfs")
        oid = lfs.get("oid") if isinstance(lfs, dict) else None
        size = lfs.get("size") if isinstance(lfs, dict) else None
        if not isinstance(oid, str) or not _HEX64_PATTERN.match(oid) or type(size) is not int or size <= 0:
            raise ValueError(f"{repo_id}@{revision}: {name} has no usable LFS sha256 / size in the listing")
        if by_path[name].get("size") not in (None, size):
            raise ValueError(f"{repo_id}@{revision}: {name} lists two different sizes")
        digests[name], sizes[name] = oid.lower(), size
    index_url = f"https://huggingface.co/{repo_id}/resolve/{revision}/{HF_WEIGHT_INDEX_FILE}"
    index_bytes = fetch(index_url)
    listed_index_size = by_path[HF_WEIGHT_INDEX_FILE].get("size")
    if type(listed_index_size) is int and listed_index_size != len(index_bytes):
        raise ValueError(f"{repo_id}@{revision}: {HF_WEIGHT_INDEX_FILE} has {len(index_bytes)} bytes, listed {listed_index_size}")
    index = json.loads(index_bytes)
    weight_map = index.get("weight_map") if isinstance(index, dict) else None
    total_size = (index.get("metadata") or {}).get("total_size") if isinstance(index, dict) else None
    if not isinstance(weight_map, dict) or not weight_map or type(total_size) is not int:
        raise ValueError(f"{repo_id}@{revision}: {HF_WEIGHT_INDEX_FILE} has no weight_map / metadata.total_size")
    if set(weight_map.values()) != set(shards):
        raise ValueError(
            f"{repo_id}@{revision}: the index names {len(set(weight_map.values()))} shards, "
            f"the release requires {len(shards)}; the two sets differ"
        )
    overhead = sum(sizes.values()) - total_size
    if not 0 < overhead <= HF_MAX_HEADER_BYTES_PER_SHARD * len(shards):
        raise ValueError(
            f"{repo_id}@{revision}: shard sizes sum to {sum(sizes.values())} bytes, the index says "
            f"{total_size} tensor bytes; the difference {overhead} is not a header allowance"
        )
    digests[HF_WEIGHT_INDEX_FILE] = hashlib.sha256(index_bytes).hexdigest()
    sizes[HF_WEIGHT_INDEX_FILE] = len(index_bytes)
    return {
        "weight_file_digests": {w: digests[w] for w in required_weight_files},
        "weight_file_sizes": {w: sizes[w] for w in required_weight_files},
        "weight_digest_source": {
            "kind": HF_WEIGHT_DIGEST_SOURCE,
            "statement": "HF LFS sha256 metadata, verified byte-for-byte on the pod at O04",
            "repo_id": repo_id,
            "revision": revision,
            "listing_url": tree_url,
            "index_file": f"{HF_WEIGHT_INDEX_FILE}: downloaded ({len(index_bytes)} bytes) and hashed here",
            "shards": len(shards),
            "shard_bytes_total": sum(sizes[s] for s in shards),
            "index_total_size_tensor_bytes": total_size,
            "tensors_in_index": len(weight_map),
        },
    }


def lock_weights(
    *,
    release_path: Path,
    assets_root: Path | None = None,
    hf_cache: Path | None = None,
    output_path: Path | None = None,
    download: bool = False,
    from_hf_metadata: bool = False,
    hf_fetch: Callable[[str], bytes] = _hf_fetch,
) -> dict[str, Any]:
    """Inspect model weight shards, compute SHA-256 digests, and populate release descriptor.

    ``from_hf_metadata`` (option W-b, signed 2026-11-17) pins the digests from Hugging Face
    metadata at the pinned commits instead of hashing local files; see
    :func:`hf_weight_metadata`. Nothing is written unless every file of every model is pinned.
    """
    release_path = Path(release_path)
    if not release_path.is_file():
        raise FileNotFoundError(f"Release descriptor not found: {release_path}")

    if from_hf_metadata:
        payload = json.loads(release_path.read_text(encoding="utf-8"))
        models_dict = payload.get("models")
        if not isinstance(models_dict, dict):
            raise TypeError("Release payload missing 'models' dictionary")
        target_models = [m for m in ("external3b", "main7b") if m in models_dict]
        if target_models != ["external3b", "main7b"]:
            raise ValueError(f"lock-weights needs both models in the release, found {target_models}")
        pinned: dict[str, dict[str, Any]] = {}
        for model_key in target_models:  # every model first; a failure leaves the file untouched
            info = models_dict[model_key]
            pinned[model_key] = hf_weight_metadata(
                str(info.get("repo_id", "")), str(info.get("revision", "")),
                list(info.get("required_weight_files") or []), fetch=hf_fetch,
            )
        for model_key, values in pinned.items():
            models_dict[model_key].update(values)
        dest_path = Path(output_path) if output_path is not None else release_path
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = dest_path.with_name(f".{dest_path.name}.lock-weights.tmp")
        temp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temp_path, dest_path)
        return {
            "schema_version": "paper1-nvidia-locked-weights-v1",
            "release_path": str(dest_path.resolve()),
            "target_models": target_models,
            "total_locked_files": sum(len(v["weight_file_digests"]) for v in pinned.values()),
            "model_digests": {k: v["weight_file_digests"] for k, v in pinned.items()},
            "model_sizes": {k: v["weight_file_sizes"] for k, v in pinned.items()},
            "digest_source": {k: v["weight_digest_source"] for k, v in pinned.items()},
            "status": "LOCKED",
        }

    if assets_root is None and hf_cache is None:
        raise ValueError("Either --assets-root or --hf-cache must be specified for lock-weights")

    assets_root_p = Path(assets_root) if assets_root is not None else None
    hf_cache_p = Path(hf_cache) if hf_cache is not None else None

    payload = json.loads(release_path.read_text(encoding="utf-8"))
    models_dict = payload.get("models")
    if not isinstance(models_dict, dict):
        raise TypeError("Release payload missing 'models' dictionary")

    target_models = [m for m in ("external3b", "main7b") if m in models_dict]
    if not target_models:
        raise ValueError("No target models ('external3b', 'main7b') found in release descriptor")

    old_offline = os.environ.get("HF_HUB_OFFLINE")
    try:
        if download:
            os.environ["HF_HUB_OFFLINE"] = "0"

        model_results: dict[str, dict[str, str]] = {}
        total_files = 0

        for model_key in target_models:
            model_info = models_dict[model_key]
            required_weight_files = model_info.get("required_weight_files", [])
            if not required_weight_files:
                raise ValueError(f"Model {model_key} has empty required_weight_files")

            repo_id = model_info.get("repo_id", "")
            revision = model_info.get("revision", "")
            local_tok = model_info.get("local_tokenizer_dir", "")

            candidate_dirs: list[Path] = []
            if assets_root_p is not None:
                candidate_dirs.extend([
                    assets_root_p / "models" / "qwen2.5-v1" / model_key,
                    assets_root_p / "qwen2.5-v1" / model_key,
                    assets_root_p / model_key,
                    assets_root_p / "models" / model_key,
                ])
                if local_tok:
                    candidate_dirs.append(assets_root_p / Path(local_tok).name)
                    candidate_dirs.append(assets_root_p / local_tok)
                if repo_id and revision:
                    org_model = "models--" + repo_id.replace("/", "--")
                    candidate_dirs.extend([
                        assets_root_p / org_model / "snapshots" / revision,
                        assets_root_p / "hub" / org_model / "snapshots" / revision,
                    ])
            if hf_cache_p is not None and repo_id and revision:
                org_model = "models--" + repo_id.replace("/", "--")
                candidate_dirs.extend([
                    hf_cache_p / org_model / "snapshots" / revision,
                    hf_cache_p / "hub" / org_model / "snapshots" / revision,
                    hf_cache_p / model_key,
                ])

            found_dir: Path | None = None
            for cand in candidate_dirs:
                if cand.is_dir() and all((cand / w).is_file() for w in required_weight_files):
                    found_dir = cand
                    break

            if found_dir is None and download and repo_id and revision:
                try:
                    from huggingface_hub import snapshot_download
                except ImportError as exc:
                    raise RuntimeError(
                        "huggingface_hub package is required when --download is specified."
                    ) from exc

                dest_cache = str(hf_cache_p or assets_root_p)
                downloaded_path = snapshot_download(
                    repo_id=repo_id,
                    revision=revision,
                    cache_dir=dest_cache,
                )
                cand = Path(downloaded_path)
                if all((cand / w).is_file() for w in required_weight_files):
                    found_dir = cand

            if found_dir is None:
                raise FileNotFoundError(
                    f"Cannot locate all required weight files for model '{model_key}' "
                    f"({required_weight_files}) in candidates: {[str(c) for c in candidate_dirs]}"
                )

            weight_digests: dict[str, str] = {}
            for w in required_weight_files:
                w_path = found_dir / w
                if not w_path.is_file():
                    raise FileNotFoundError(f"Missing required weight shard: {w_path}")
                h = hashlib.sha256()
                with open(w_path, "rb") as stream:
                    while chunk := stream.read(65536):
                        h.update(chunk)
                digest = h.hexdigest().lower()
                if not _HEX64_PATTERN.match(digest):
                    raise ValueError(f"Computed invalid SHA-256 digest for {w_path}: {digest}")
                weight_digests[w] = digest

            model_info["weight_file_digests"] = weight_digests
            model_results[model_key] = weight_digests
            total_files += len(weight_digests)

    finally:
        if old_offline is not None:
            os.environ["HF_HUB_OFFLINE"] = old_offline
        else:
            os.environ["HF_HUB_OFFLINE"] = "1"

    dest_path = Path(output_path) if output_path is not None else release_path
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=dest_path.parent,
        prefix=f".{dest_path.name}.",
        delete=False,
    ) as temp_file:
        temp_name = temp_file.name
        temp_file.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        temp_file.flush()
        os.fsync(temp_file.fileno())

    try:
        os.replace(temp_name, dest_path)
    except Exception:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise

    return {
        "schema_version": "paper1-nvidia-locked-weights-v1",
        "release_path": str(dest_path.resolve()),
        "target_models": target_models,
        "total_locked_files": total_files,
        "model_digests": model_results,
        "status": "LOCKED",
    }


def _run_lock_weights_mode(args: argparse.Namespace) -> dict[str, Any]:
    return lock_weights(
        release_path=args.release,
        assets_root=getattr(args, "assets_root", None),
        hf_cache=getattr(args, "hf_cache", None),
        output_path=getattr(args, "output", None),
        download=getattr(args, "download", False),
        from_hf_metadata=getattr(args, "from_hf_metadata", False),
    )


# ---------------------------------------------------------------------------------------------
# Post-signature batch plan I5 (reviewer requirement (a), 2026-12-07): the operator copy steps of the
# signed pod order, done by the tool instead of by hand. Each step copies by digest (the source bytes
# are bound by a digest the campaign already holds), verifies the copy, writes a receipt, refuses to
# overwrite anything, and prints only paths, ids and SHA-256 values: no number of a copied body is
# ever printed (FINAL values in particular). Refusal messages carry no body value either.
# ---------------------------------------------------------------------------------------------

_V4_DEV = "nvidia-campaign-v4-dev"
_V4_DEV_3B = "nvidia-campaign-v4-dev-3b"
# target campaign -> {source campaign -> models whose calibration files it copies} (signed pod order:
# DEV -> DEV-3B 7B; DEV-3B -> FINAL both; DEV-3B -> top-up both, Plan A1 Task 10)
CALIBRATION_COPY_SOURCES: dict[str, dict[str, tuple[str, ...]]] = {
    _V4_DEV_3B: {_V4_DEV: ("main7b",)},
    "nvidia-campaign-v4-final": {_V4_DEV_3B: ("main7b", "external3b")},
    "nvidia-campaign-v4-dev-topup": {_V4_DEV_3B: ("main7b", "external3b")},
    "nvidia-campaign-v4-dev-replacement": {_V4_DEV_3B: ("main7b", "external3b")},  # batch plan I3
}
CALIBRATION_FILE_PATTERNS: tuple[str, ...] = ("capacity-{m}.json", "deadline-cal-{m}.json", "capacity-workload-{m}.json")
# campaigns whose freeze is compared with both DEV scenario freezes (nvidia_commands
# v4_final_freeze_equals_dev_refusal): the copies and the runtime-config keys that name them. One list,
# shared with validate_v4_runtime_config (D7, reviewer ruling 2026-12-11 item 49).
DEV_FREEZE_TARGETS = _NV_DEV_FREEZE_TARGETS


def _dev_freeze_copies() -> tuple[tuple[str, str, str], ...]:
    from paper1.nvidia_commands import DEV3B_SCENARIO_FREEZE_PATH_KEY, DEV_SCENARIO_FREEZE_PATH_KEY

    return (
        (_V4_DEV, "dev-scenario-freeze.json", DEV_SCENARIO_FREEZE_PATH_KEY),
        (_V4_DEV_3B, "dev3b-scenario-freeze.json", DEV3B_SCENARIO_FREEZE_PATH_KEY),
    )


def _require_receipt_free(receipt_out: Path) -> None:
    if _has_symlink_in_path(Path(receipt_out)) or os.path.lexists(receipt_out):
        raise FileExistsError(f"RECEIPT_EXISTS: {receipt_out} exists or is reached through a symlink")


def _require_target_free(target: Path) -> None:
    if _has_symlink_in_path(target) or os.path.lexists(target):
        raise FileExistsError(f"TARGET_EXISTS: {target} exists; an operator copy never overwrites")


def _copy_verified(planned: Sequence[tuple[Path, Path, bytes, str]]) -> dict[str, dict[str, str]]:
    """Write every planned copy (no replace), then re-read each and compare its SHA-256 with the source's."""
    written: dict[str, dict[str, str]] = {}
    for src, dst, raw, digest in planned:
        _atomic_write_no_replace(dst, raw)
        if hashlib.sha256(dst.read_bytes()).hexdigest() != digest:
            raise ValueError(f"COPY_VERIFY_FAILED: {dst} is not a byte-equal copy of {src}")
        written[dst.name] = {"source": str(src), "target": str(dst), "sha256": digest}
    return written


def _verified_source_freeze(src_dir: Path) -> tuple[Path, Any]:
    """The source campaign's own scenario freeze, with its freeze_sha256 recomputed."""
    from paper1.nvidia_calibration import scenario_freeze_from_dict

    path = Path(src_dir) / "qualification" / "scenario-freeze.json"
    if _has_symlink_in_path(path) or not path.is_file():
        raise FileNotFoundError(f"{path} is missing; the source campaign must be frozen before its files are copied")
    try:
        freeze = scenario_freeze_from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"SCENARIO_FREEZE_DIGEST_MISMATCH: {path} is not a scenario freeze whose freeze_sha256 recomputes"
        ) from exc
    return path, freeze


def _calibration_file_digest_refusal(path: Path, name: str, model_id: str, freeze: Any) -> str | None:
    """None when the file is the one the source freeze binds for ``model_id``; the reason otherwise."""
    from paper1.nvidia_calibration import capacity_report_from_dict, deadline_calibration_from_dict
    from paper1.nvidia_commands import CAPACITY_WORKLOAD_INVENTORY_KEY
    from paper1.nvidia_evidence import canonical_sha256, verify_capacity_report

    mismatch = f"CALIBRATION_DIGEST_MISMATCH: {path} is not the {name} the source scenario freeze binds"
    try:
        if name == f"capacity-{model_id}.json":
            bound = dict(freeze.capacity_evidence_sha256).get(model_id)
            report = capacity_report_from_dict(json.loads(path.read_text(encoding="utf-8")))
            return None if bound and verify_capacity_report(report) == bound else mismatch
        if name == f"deadline-cal-{model_id}.json":
            bound = dict(freeze.deadline_source_sha256).get(model_id)
            dl = deadline_calibration_from_dict(json.loads(path.read_text(encoding="utf-8")))
            # the digest freeze_rates_and_deadlines records for this model (nvidia_calibration)
            digest = canonical_sha256({
                "model_id": dl.model_id, "stage": dl.stage, "seed": dl.seed,
                "attempted_requests": dl.attempted_requests, "completed_requests": dl.completed_requests,
                "engine_total_ms": [float(x) for x in dl.engine_total_ms], "source_sha256": dl.source_sha256,
            })
            return None if bound and digest == bound and dl.model_id == model_id else mismatch
        key = CAPACITY_WORKLOAD_INVENTORY_KEY.format(model_id=model_id)
        bound = dict(freeze.raw_file_inventory or {}).get(key)
        return None if bound and hashlib.sha256(path.read_bytes()).hexdigest() == bound else mismatch
    except (KeyError, TypeError, ValueError):  # the parser's message may quote body values: not printed
        return mismatch


def copy_calibration(
    root: Path, campaign_id: str, source: Path, models: Sequence[str], receipt_out: Path
) -> dict[str, Any]:
    """Copy the calibration files of ``models`` from a frozen source campaign into ``<campaign>/qualification``.

    Each source file must be the one the source's own scenario freeze binds (capacity evidence digest,
    deadline source digest, capacity-workload inventory digest); refused on any mismatch, on a pair
    outside the signed pod order, on an existing target or receipt. Nothing is written unless every
    file passes.
    """
    cid = validate_campaign_id(campaign_id)
    src_dir = Path(source)
    src_cid = src_dir.name
    allowed = CALIBRATION_COPY_SOURCES.get(cid, {}).get(src_cid)
    wanted = tuple(dict.fromkeys(models))
    if allowed is None or not wanted or any(m not in allowed for m in wanted):
        raise ValueError(
            f"copy-calibration: {cid!r} does not take {list(wanted)} calibration files from {src_cid!r} in the "
            "signed pod order"
        )
    _require_receipt_free(receipt_out)
    qual_dir = resolve_campaign_dir(root, cid) / "qualification"
    if _has_symlink_in_path(qual_dir) or not qual_dir.is_dir():
        raise FileNotFoundError(f"copy-calibration: {qual_dir} is not a qualification directory")
    freeze_path, freeze = _verified_source_freeze(src_dir)
    planned: list[tuple[Path, Path, bytes, str]] = []
    for model_id in wanted:
        for pattern in CALIBRATION_FILE_PATTERNS:
            name = pattern.format(m=model_id)
            src = src_dir / "qualification" / name
            if _has_symlink_in_path(src) or not src.is_file():
                raise FileNotFoundError(f"copy-calibration: missing {src}")
            refusal = _calibration_file_digest_refusal(src, name, model_id, freeze)
            if refusal is not None:
                raise ValueError(refusal)
            dst = qual_dir / name
            _require_target_free(dst)
            raw = src.read_bytes()
            planned.append((src, dst, raw, hashlib.sha256(raw).hexdigest()))
    receipt = {
        "schema_version": "paper1-nvidia-operator-copy-v1",
        "mode": "copy-calibration",
        "campaign_id": cid,
        "source_campaign_id": src_cid,
        "anchor": {"path": str(freeze_path), "freeze_sha256": str(freeze.freeze_sha256)},
        "files": _copy_verified(planned),
    }
    _atomic_write_no_replace(Path(receipt_out), (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode())
    return receipt


def name_dev_scenario_freezes(root: Path, campaign_id: str, sources: Sequence[Path], receipt_out: Path) -> dict[str, Any]:
    """Copy both DEV scenario freezes into ``<campaign>/manifest/`` and name them in its runtime config.

    Each source is the DEV (or DEV-3B) campaign's own ``qualification/scenario-freeze.json`` whose
    ``freeze_sha256`` recomputes. Refused for a campaign outside the pod order, an existing target,
    a runtime-config key already set, or an existing receipt.
    """
    cid = validate_campaign_id(campaign_id)
    if cid not in DEV_FREEZE_TARGETS:
        raise ValueError(f"name-dev-scenario-freezes: {cid!r} reads no DEV scenario freeze in the signed pod order")
    by_name = {Path(s).name: Path(s) for s in sources}
    pairs = _dev_freeze_copies()
    if set(by_name) != {src for src, _name, _key in pairs} or len(by_name) != len(sources):
        raise ValueError(
            f"name-dev-scenario-freezes: --source must name exactly {_V4_DEV} and {_V4_DEV_3B} once each"
        )
    _require_receipt_free(receipt_out)
    campaign_dir = resolve_campaign_dir(root, cid)
    manifest_dir = campaign_dir / "manifest"
    rt_path = manifest_dir / "runtime-config.json"
    if _has_symlink_in_path(rt_path) or not rt_path.is_file():
        raise FileNotFoundError(f"name-dev-scenario-freezes: {rt_path} is missing")
    rt_raw = rt_path.read_bytes()
    rt = _load_strict_json_object(rt_path, label="runtime-config.json")
    planned: list[tuple[Path, Path, bytes, str]] = []
    for src_cid, name, key in pairs:
        if key in rt:
            raise ValueError(f"RUNTIME_CONFIG_KEY_EXISTS: {rt_path} already sets {key}")
        src_path, _freeze = _verified_source_freeze(by_name[src_cid])
        dst = manifest_dir / name
        _require_target_free(dst)
        raw = src_path.read_bytes()
        planned.append((src_path, dst, raw, hashlib.sha256(raw).hexdigest()))
    files = _copy_verified(planned)
    for _src_cid, name, key in pairs:
        rt[key] = f"manifest/{name}"
    new_rt = (json.dumps(rt, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".runtime-config.json.staging-", dir=manifest_dir)
    with os.fdopen(fd, "wb") as handle:
        handle.write(new_rt)
        handle.flush()
        os.fsync(handle.fileno())
    if rt_path.read_bytes() != rt_raw:
        Path(tmp_name).unlink()
        raise ValueError(f"name-dev-scenario-freezes: {rt_path} changed while it was being updated")
    os.replace(tmp_name, rt_path)
    receipt = {
        "schema_version": "paper1-nvidia-operator-copy-v1",
        "mode": "name-dev-scenario-freezes",
        "campaign_id": cid,
        "files": files,
        "runtime_config": {
            "path": str(rt_path),
            "keys": [key for _s, _n, key in pairs],
            "sha256_before": hashlib.sha256(rt_raw).hexdigest(),
            "sha256_after": hashlib.sha256(rt_path.read_bytes()).hexdigest(),
        },
    }
    _atomic_write_no_replace(Path(receipt_out), (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode())
    return receipt


def install_e3_sizes(
    root: Path, campaign_id: str, receipt_out: Path, *, record: Path | None = None, campaign_config: Path | None = None
) -> dict[str, Any]:
    """Copy the signed E3 sizes record into the campaign at its ``[final_sample_size] record`` path.

    The record's bytes must hash to the config's ``record_sha256`` (the binding collect re-checks,
    ``nvidia_contract.require_final_executable``). The body is never parsed or printed. Refused for a
    config without a SIGNED ``[final_sample_size]``, a digest mismatch, an existing target or receipt.
    """
    from paper1.nvidia_commands import (
        _resolve_campaign_confined_path,
        _resolve_campaign_toml_and_config,
    )
    from paper1.nvidia_contract import FINAL_SAMPLE_SIZE_SIGNED, load_campaign

    cid = validate_campaign_id(campaign_id)
    _require_receipt_free(receipt_out)
    campaign_dir = resolve_campaign_dir(root, cid)
    if campaign_config is not None:
        cfg_path: Path | None = Path(campaign_config)
        cfg = load_campaign(cfg_path)
    else:
        rt_path = campaign_dir / "manifest" / "runtime-config.json"
        rt = _load_strict_json_object(rt_path, label="runtime-config.json") if rt_path.is_file() else {}
        cfg, _sha = _resolve_campaign_toml_and_config(campaign_dir, cid, rt_cfg=rt)
        cfg_path = None
        if cfg is None:
            cfg_path = _REPO_ROOT / "configs" / f"{cid}.toml"
            cfg = load_campaign(cfg_path)
    if getattr(cfg, "campaign_id", None) != cid:
        raise ValueError(f"install-e3-sizes: the campaign config is not the config of {cid!r}")
    sizes = cfg.final_sample_size
    if sizes is None or sizes.status != FINAL_SAMPLE_SIZE_SIGNED or not sizes.record or not sizes.record_sha256:
        raise ValueError(f"install-e3-sizes: {cid!r} has no SIGNED [final_sample_size] record to install")
    src = Path(record) if record is not None else _REPO_ROOT / "configs" / "nvidia-campaign-v4-e3-final-sizes.json"
    if _has_symlink_in_path(src) or not src.is_file():
        raise FileNotFoundError(f"install-e3-sizes: missing {src}")
    raw = src.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != sizes.record_sha256:
        raise ValueError(
            f"E3_SIZES_DIGEST_MISMATCH: {src} has sha256 {digest}; the config binds {sizes.record_sha256}"
        )
    dst, _rel = _resolve_campaign_confined_path(campaign_dir, sizes.record, label="final_sample_size.record")
    _require_target_free(dst)
    files = _copy_verified([(src, dst, raw, digest)])
    receipt = {
        "schema_version": "paper1-nvidia-operator-copy-v1",
        "mode": "install-e3-sizes",
        "campaign_id": cid,
        "campaign_config": str(cfg_path) if cfg_path is not None else "resolved from the campaign directory",
        "record_sha256": str(sizes.record_sha256),
        "source": str(src),
        "target": str(dst),
        "sha256": files[dst.name]["sha256"],
    }
    _atomic_write_no_replace(Path(receipt_out), (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode())
    return receipt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prepare-operator-inputs.py",
        description="Prepare reviewable stage and candidate-main manifests and unsigned approval requests.",
    )
    sub = parser.add_subparsers(dest="mode", required=True)

    p_stage = sub.add_parser("stage")
    p_stage.add_argument("--campaign", type=str, required=True)
    p_stage.add_argument("--root", type=Path, required=True)
    p_stage.add_argument("--scope", choices=STAGE_SCOPES, required=True)
    p_stage.add_argument("--release", type=Path, required=True)
    p_stage.add_argument("--max-seconds", type=float, required=True)
    p_stage.add_argument("--max-usd", type=float, required=True)
    p_stage.add_argument("--hourly-rate-usd", type=float, default=None)
    p_stage.add_argument("--output-dir", type=Path, required=True)

    p_cand = sub.add_parser("candidate-main")
    p_cand.add_argument("--campaign", type=str, required=True)
    p_cand.add_argument("--root", type=Path, required=True)
    p_cand.add_argument("--cost-approval", type=Path, required=True)
    p_cand.add_argument("--output-dir", type=Path, required=True)
    p_cand.add_argument("--timing-prior", type=Path, default=None)

    p_init = sub.add_parser("init-campaign")
    p_init.add_argument("--campaign", type=str, required=True)
    p_init.add_argument("--root", type=Path, required=True)
    p_init.add_argument("--workload-root", type=Path, default=None)
    p_init.add_argument("--receipt", type=Path, default=None)
    p_init.add_argument("--receipt-dir", type=Path, default=None)
    p_init.add_argument("--source-manifests", type=Path, default=None)
    p_init.add_argument("--condition-a-source", type=Path, default=None)
    p_init.add_argument("--condition-b-source", type=Path, default=None)
    p_init.add_argument("--condition-c-source", type=Path, default=None)
    p_init.add_argument("--release", type=Path, default=None)
    p_init.add_argument("--campaign-config", type=Path, default=None)
    p_init.add_argument(
        "--reuse-calibration-from", type=Path, default=None,
        help="v2/v3 only; refused for campaign v4 (record 1 of 2026-12-07 §9.6)",
    )
    p_init.add_argument("--frozen-model-bundle", type=Path, default=None)
    p_init.add_argument(
        "--rehearsal",
        action="store_true",
        help="create a rehearsal copy of a frozen pilot (decision 2026-11-20, §9); needs --from-frozen",
    )
    p_init.add_argument("--from-frozen", type=Path, default=None)

    # Config-digest note A' (signed 2026-12-07): verbatim copies of the calibrating campaigns' preflights.
    p_spre = sub.add_parser("source-preflights")
    p_spre.add_argument("--campaign", type=str, required=True)
    p_spre.add_argument("--root", type=Path, required=True)
    p_spre.add_argument("--source", type=Path, action="append", required=True,
                        help="a calibrating campaign directory (repeat for FINAL: DEV and DEV-3B)")

    # Batch plan I5 (reviewer requirement (a)): the operator copy steps of the signed pod order.
    p_ccal = sub.add_parser("copy-calibration")
    p_ccal.add_argument("--campaign", type=str, required=True)
    p_ccal.add_argument("--root", type=Path, required=True)
    p_ccal.add_argument("--source", type=Path, required=True, help="the frozen source campaign directory")
    p_ccal.add_argument("--model", action="append", required=True, choices=("main7b", "external3b"))
    p_ccal.add_argument("--receipt-out", type=Path, required=True)

    p_nfrz = sub.add_parser("name-dev-scenario-freezes")
    p_nfrz.add_argument("--campaign", type=str, required=True)
    p_nfrz.add_argument("--root", type=Path, required=True)
    p_nfrz.add_argument("--source", type=Path, action="append", required=True,
                        help="the DEV and the DEV-3B campaign directories")
    p_nfrz.add_argument("--receipt-out", type=Path, required=True)

    p_e3 = sub.add_parser("install-e3-sizes")
    p_e3.add_argument("--campaign", type=str, required=True)
    p_e3.add_argument("--root", type=Path, required=True)
    p_e3.add_argument("--record", type=Path, default=None,
                      help="default: configs/nvidia-campaign-v4-e3-final-sizes.json of this release")
    p_e3.add_argument("--campaign-config", type=Path, default=None)
    p_e3.add_argument("--receipt-out", type=Path, required=True)

    # Batch plan I3 (record 1 of 2026-12-07 §6.1 a): the run-limits tool of the replacement runs.
    p_nrep = sub.add_parser("name-replacement")
    p_nrep.add_argument("--root", type=Path, required=True)
    p_nrep.add_argument("--lost-run", type=str, default=None,
                        help="optional check: the DEV OPEN-DEV SELECTION run id expected next; the tool names lost "
                             "runs in DEV run-table order (reviewer ruling 2026-12-09 Q35)")

    p_rrep = sub.add_parser("replacement-report")
    p_rrep.add_argument("--root", type=Path, required=True)

    p_lock = sub.add_parser("lock-weights")
    p_lock.add_argument("--release", type=Path, required=True, help="Path to release descriptor JSON")
    p_lock.add_argument(
        "--assets-root",
        "--asset-root",
        dest="assets_root",
        type=Path,
        default=None,
        help="Path to assets root directory",
    )
    p_lock.add_argument(
        "--hf-cache",
        type=Path,
        default=None,
        help="Path to HuggingFace cache directory",
    )
    p_lock.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output path for updated release descriptor JSON",
    )
    p_lock.add_argument(
        "--download",
        action="store_true",
        default=False,
        help="Download snapshots from HuggingFace Hub if missing locally",
    )
    p_lock.add_argument(
        "--from-hf-metadata",
        action="store_true",
        default=False,
        help=(
            "Pin digests and sizes from Hugging Face metadata at the pinned commits (LFS sha256); "
            "no weight is downloaded"
        ),
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.mode == "stage":
            result = _run_stage_mode(args)
        elif args.mode == "candidate-main":
            result = _run_candidate_main_mode(args)
        elif args.mode == "init-campaign":
            result = _run_init_campaign_mode(args)
        elif args.mode == "lock-weights":
            result = _run_lock_weights_mode(args)
        elif args.mode == "source-preflights":
            result = _run_source_preflights_mode(args)
        elif args.mode == "copy-calibration":
            result = copy_calibration(args.root, args.campaign, args.source, args.model, args.receipt_out)
        elif args.mode == "name-dev-scenario-freezes":
            result = name_dev_scenario_freezes(args.root, args.campaign, list(args.source), args.receipt_out)
        elif args.mode == "name-replacement":
            from paper1.nvidia_commands import name_next_replacement

            result = {"schema_version": "paper1-nvidia-name-replacement-v1", "status": "NAMED",
                      "replacement": name_next_replacement(args.root, args.lost_run)}
        elif args.mode == "replacement-report":
            from paper1.nvidia_commands import v4_replacement_report

            result = v4_replacement_report(args.root)
        elif args.mode == "install-e3-sizes":
            result = install_e3_sizes(args.root, args.campaign, args.receipt_out, record=args.record,
                                      campaign_config=args.campaign_config)
        else:
            raise ValueError(f"unsupported mode: {args.mode!r}")
    except (FileExistsError, FileNotFoundError, KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        print(
            json.dumps(
                {
                    "schema_version": "paper1-nvidia-operator-input-error-v1",
                    "mode": str(getattr(args, "mode", "")),
                    "status": "FAILED",
                    "error": str(exc),
                },
                sort_keys=True,
            )
        )
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


def load_helper_module(script_path: Path | None = None) -> Any:
    """Helper loader for importing prepare-operator-inputs.py by path."""
    target = script_path or Path(__file__).resolve()
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", target)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load {target}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


if __name__ == "__main__":
    raise SystemExit(main())
