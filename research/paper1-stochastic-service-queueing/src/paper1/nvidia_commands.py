from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from paper1.nvidia_calibration import ProbeObservation

from paper1.nvidia_campaign import (
    CampaignState,
    export_campaign_archive,
    verify_campaign_copy,
)
from paper1.nvidia_evidence import (
    is_sha256_hex,
    load_consumed_authorizations,
    resolve_campaign_dir,
    validate_authorization,
    validate_campaign_id,
    verify_manifest_integrity,
)

# The replacement rule (reviewer ruling 2026-12-09 Q42/Q43): moved to paper1.nvidia_replacement, re-imported here
# so every caller and the pod-side behaviour are unchanged.
from paper1.nvidia_replacement import (  # noqa: F401 (re-exported names)
    _DEV_RUN_PENDING,
    REPLACEMENT_LOSS_REASON,
    REPLACEMENT_LOST_ACCEPTED,
    REPLACEMENT_NOT_REPLACED_REASON,
    V4_DEV_CAMPAIGN_ID,
    V4_FINAL_CAMPAIGN_ID,
    _dev_run_table_order,
    _replacement_eligibility_refusal,
    is_v4_replacement_campaign,
    lost_runs_in_dev_table_order,
    replaceable_dev_runs,
    replacement_plan,
    v4_dev_complete_refusal,
)


def _ensure_optional_c_ext_fallbacks() -> None:
    try:
        import pydantic.fields  # noqa: F401
    except (ImportError, ModuleNotFoundError):
        import types

        pyd_mod = types.ModuleType("pydantic")
        pyd_mod.__path__ = []  # type: ignore[attr-defined]
        pyd_fields = types.ModuleType("pydantic.fields")

        class _FieldInfo:
            def __init__(self, **kwargs: Any) -> None:
                self.default = kwargs.get("default")
                self.default_factory = kwargs.get("default_factory")

        pyd_fields.FieldInfo = _FieldInfo  # type: ignore[attr-defined]

        class _BaseModel:
            def __init__(self, **kwargs: Any) -> None:
                for k, v in kwargs.items():
                    setattr(self, k, v)

            def model_dump(self, **_kwargs: Any) -> dict[str, Any]:
                return dict(self.__dict__)

            @classmethod
            def model_validate(cls, obj: Any) -> Any:
                if isinstance(obj, cls):
                    return obj
                if isinstance(obj, dict):
                    return cls(**obj)
                return obj

        pyd_mod.BaseModel = _BaseModel  # type: ignore[attr-defined]
        pyd_mod.ConfigDict = lambda **kwargs: kwargs  # type: ignore[attr-defined]
        pyd_mod.Field = lambda *args, **kwargs: kwargs.get("default")  # type: ignore[attr-defined]
        pyd_mod.field_validator = lambda *args, **kwargs: (lambda f: f)  # type: ignore[attr-defined]
        pyd_mod.model_validator = lambda *args, **kwargs: (lambda f: f)  # type: ignore[attr-defined]
        pyd_mod.fields = pyd_fields  # type: ignore[attr-defined]
        sys.modules["pydantic"] = pyd_mod
        sys.modules["pydantic.fields"] = pyd_fields

    try:
        if getattr(sys.modules.get("pydantic"), "__file__", None) is None:
            raise ImportError("pydantic is shimmed")
        import openai  # noqa: F401
    except (ImportError, ModuleNotFoundError, AttributeError):
        import types

        openai_mod = types.ModuleType("openai")

        class _APIConnectionError(Exception):
            def __init__(
                self, message: str = "Connection error.", *, request: Any = None
            ) -> None:
                super().__init__(message)
                self.request = request

        class _APITimeoutError(_APIConnectionError):
            def __init__(self, request: Any = None) -> None:
                super().__init__("Request timed out.", request=request)

        class _APIStatusError(Exception):
            def __init__(
                self,
                message: str,
                *,
                response: Any = None,
                body: Any = None,
            ) -> None:
                super().__init__(message)
                self.response = response
                self.body = body
                self.status_code = getattr(response, "status_code", None)

        class _AsyncOpenAI:
            def __init__(self, **kwargs: Any) -> None:
                self._kwargs = kwargs

            async def close(self) -> None:
                return None

        openai_mod.APIConnectionError = _APIConnectionError  # type: ignore[attr-defined]
        openai_mod.APITimeoutError = _APITimeoutError  # type: ignore[attr-defined]
        openai_mod.APIStatusError = _APIStatusError  # type: ignore[attr-defined]
        openai_mod.AsyncOpenAI = _AsyncOpenAI  # type: ignore[attr-defined]
        sys.modules["openai"] = openai_mod


_ensure_optional_c_ext_fallbacks()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paper1ctl",
        description="Paper 1 NVIDIA rental campaign operator CLI (thin dispatch only).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_rel = sub.add_parser("release-check")
    p_rel.add_argument("--release", type=Path, required=True)
    p_rel.add_argument("--offline", action="store_true")
    p_rel.add_argument("--receipt", type=Path, default=None)
    p_rel.add_argument("--asset-root", type=Path, default=None)
    p_rel.add_argument("--descriptor-only", action="store_true")
    p_rel.add_argument("--require-full-weights", action="store_true")
    # Final review I3: exit non-zero unless the report's v3_release_ready is true.
    p_rel.add_argument("--require-v3", action="store_true")

    p_prep = sub.add_parser("prepare-assets")
    p_prep.add_argument("--release", type=Path, required=True)
    p_prep.add_argument("--asset-root", type=Path, required=True)
    p_prep.add_argument("--source-root", type=Path, default=None)
    p_prep.add_argument("--hf-cache", type=Path, default=None)
    p_prep.add_argument("--require-full-weights", action="store_true")
    p_prep.add_argument("--allow-tokenizer-only", action="store_true")
    p_prep.add_argument("--download-pinned-snapshot", action="store_true")
    p_prep.add_argument("--authorization", type=Path, default=None)
    p_prep.add_argument("--receipt-out", type=Path, default=None)

    p_pre = sub.add_parser("preflight")
    p_pre.add_argument("--release", type=Path, required=True)
    p_pre.add_argument("--campaign", type=str, required=True)
    p_pre.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))

    p_qual = sub.add_parser("qualify")
    p_qual.add_argument("--campaign", type=str, required=True)
    p_qual.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))
    p_qual.add_argument("--authorization", type=Path, default=None)
    # Record 1 of 2026-12-07 §9.5; reviewer ruling 2026-12-08 (second) Q17/Q19/Q22 d: FINAL v4 and the top-up
    # qualify one model right before its block (two k = 16 replicates of the DEV opening, the 5 % stop).
    p_qual.add_argument("--model", type=str, default=None)
    p_qual.add_argument("--release", type=Path, default=None)  # as closing-check; required with --model (X1)

    p_est = sub.add_parser("estimate")
    p_est.add_argument("--campaign", type=str, required=True)
    p_est.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))
    p_est.add_argument("--authorization", type=Path, default=None)
    p_est.add_argument("--release", type=Path, default=None)  # as collect; required for a v4 campaign (X1)

    # S6 closing capacity check (signed sample-size record 2026-12-04 §5, form (i)): writes only under closing/
    p_close = sub.add_parser("closing-check")
    p_close.add_argument("--campaign", type=str, required=True)
    p_close.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))
    p_close.add_argument("--authorization", type=Path, default=None)
    p_close.add_argument("--release", type=Path, default=None)

    p_frz = sub.add_parser("freeze")
    p_frz.add_argument("--campaign", type=str, required=True)
    p_frz.add_argument("--approvals", type=Path, required=True)
    p_frz.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))
    # Run-limits record L2 (T-b): the per-run warm-up timeout is frozen from this prior. Optional:
    # without it the freeze is unchanged (no warmup_timeouts) and NO_TIMING_PRIOR is printed.
    p_frz.add_argument("--timing-prior", type=Path, default=None)

    p_col = sub.add_parser("collect")
    p_col.add_argument("--campaign", type=str, required=True)
    p_col.add_argument("--manifest", type=Path, required=True)
    p_col.add_argument("--release", type=Path, default=None)
    p_col.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))
    # FINAL v4 / top-up: one model's block per collect, after that model's `qualify --model` (ruling Q19)
    p_col.add_argument("--model", type=str, default=None)
    # Sample-size record 6D.7: safety-copy spool (one tar unit per terminal run), outside the campaign root.
    p_col.add_argument(
        "--spool-dir", type=Path, default=None,
        help="safety-copy spool directory outside the campaign root (required for main campaigns). "
             "The operator stop request <spool-dir>/STOP_AFTER_RUN (first line P1-STOP-AFTER-RUN-V1, then the "
             "reason) is checked between runs only and is not available without --spool-dir.",
    )

    p_stat = sub.add_parser("status")
    p_stat.add_argument("--campaign", type=str, required=True)
    p_stat.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("--campaign", type=str, required=True)
    p_ver.add_argument("--measurement-only", action="store_true")
    p_ver.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))

    p_exp = sub.add_parser("export")
    p_exp.add_argument("--campaign", type=str, required=True)
    p_exp.add_argument("--destination", type=Path, required=True)
    p_exp.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))

    p_vcopy = sub.add_parser("verify-copy")
    p_vcopy.add_argument("--archive", type=Path, required=True)
    p_vcopy.add_argument("--sums", type=Path, default=None)
    p_vcopy.add_argument("--receipt-out", type=Path, default=None)

    # Sample-size record 6D.7 / 6D.12 item 1: the safety-copy spool. Neither command takes --root or
    # --campaign, so neither argv names the campaign (stop rule 13).
    p_sstat = sub.add_parser("spool-status")
    p_sstat.add_argument("--spool-dir", type=Path, required=True)
    p_sver = sub.add_parser("verify-spool")
    p_sver.add_argument("--spool-dir", type=Path, required=True)
    p_sver.add_argument("--receipt-out", type=Path, required=True)
    p_sver.add_argument("--archive", type=Path, default=None)
    p_sver.add_argument("--sums", type=Path, default=None)

    # Run-limits record (L2/L6): timing prior from an earlier campaign's export, warm-up data only.
    p_tprior = sub.add_parser("timing-prior")
    p_tprior.add_argument("--archive", type=Path, required=True)
    p_tprior.add_argument("--sums", type=Path, required=True)
    p_tprior.add_argument("--out", type=Path, required=True)

    p_stop = sub.add_parser("stop-owned")
    p_stop.add_argument("--campaign", type=str, required=True)
    p_stop.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))

    # Signed note 2026-11-21 (unconfirmed-stop resolution, U1-U7): after stop-owned, prove no writer is
    # left and record it, so that export and resume accept a campaign cut by a cap or a watchdog timeout.
    p_rus = sub.add_parser("resolve-unconfirmed-stop")
    p_rus.add_argument("--campaign", type=str, required=True)
    p_rus.add_argument("--root", type=Path, default=Path("/workspace/campaigns"))
    p_rus.add_argument("--operator", type=str, required=True)

    p_bun = sub.add_parser("release-bundle")
    p_bun.add_argument("--output", type=Path, required=True)
    p_bun.add_argument("--release", type=Path, default=None)

    p_rc = sub.add_parser(
        "recount-slice",
        help="tokenizer gate R0-R4: recount the release-assets-v2 prompt bank in the image",
        description=_RECOUNT_LOOP_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_rc.add_argument("--assets", type=Path, required=True)
    p_rc.add_argument("--snapshot", type=Path, required=True)
    p_rc.add_argument("--out", type=Path, required=True)
    p_rc.add_argument("--slice-manifest-sha", type=str, default=None)
    p_rc.add_argument("--image-id", type=str, default=None)

    p_kv = sub.add_parser(
        "kv-sample",
        help="out-of-band sampler: scrape the server's /metrics at most once per second",
    )
    p_kv.add_argument("--url", type=str, required=True)
    p_kv.add_argument("--out", type=Path, required=True)
    p_kv.add_argument("--interval", type=float, default=1.0)
    p_kv.add_argument("--max-seconds", type=float, default=None)

    p_rp = sub.add_parser(
        "recount-pool",
        help="count P1A pool prompts with the in-image tokenizer (same function as recount-slice)",
    )
    p_rp.add_argument("--input", type=Path, required=True, help="JSONL of {unit_id, text}")
    p_rp.add_argument("--snapshot", type=Path, required=True)
    p_rp.add_argument("--out-dir", type=Path, required=True)
    p_rp.add_argument("--image-id", type=str, default=None)

    p_ba = sub.add_parser(
        "build-assets-v3",
        help="build release-assets-v2 locally from a v3 config and the Paper A slice (R21)",
        description=_RECOUNT_LOOP_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_ba.add_argument("--config", type=Path, required=True)
    p_ba.add_argument("--slice-dir", type=Path, required=True)
    p_ba.add_argument(
        "--snapshots", nargs="+", required=True, metavar="MODEL=DIR",
        help="tokenizer snapshot dir per model, e.g. main7b=inputs/upstream/qwen2.5-7b-...",
    )
    p_ba.add_argument("--out", type=Path, required=True)
    p_ba.add_argument("--dropped-from", type=Path, default=None)

    return parser


def _require_valid_manifest_authorization(
    manifest_path: Path | None,
    *,
    expected_scope: str,
    campaign_dir: Path | None = None,
    stage_scope: str = "main",
) -> dict[str, Any] | None:
    from paper1.nvidia_evidence import validate_approvals

    if manifest_path is not None and not isinstance(manifest_path, Path):
        manifest_path = Path(manifest_path)
    if manifest_path is None or not manifest_path.is_file():
        return None
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None

    require_main = stage_scope == "main"
    expected_schema = (
        "paper1-nvidia-main-manifest-v2" if require_main else "paper1-nvidia-stage-manifest-v2"
    )
    manifest_filename = "main-manifest.json" if require_main else "stage-manifest.json"

    manifest_candidate: dict[str, Any] | None = None
    if campaign_dir is not None:
        candidate_path = campaign_dir / "manifest" / manifest_filename
        if candidate_path.is_symlink():
            return None
        if candidate_path.is_file():
            try:
                loaded = json.loads(candidate_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            if not isinstance(loaded, dict):
                return None
            if payload.get("schema_version") == expected_schema and payload != loaded:
                return None
            manifest_candidate = loaded
    if manifest_candidate is None and payload.get("schema_version") == expected_schema:
        manifest_candidate = payload
    if manifest_candidate is None:
        return None

    try:
        expected_manifest_sha = verify_manifest_integrity(
            manifest_candidate,
            campaign_id=expected_scope,
            require_main_schema=require_main,
            expected_stage_scope=stage_scope,
        )
        if require_main:
            if campaign_dir is None:
                return None
            approvals_path = campaign_dir / "manifest" / "approvals.json"
            if not approvals_path.is_file():
                return None
            try:
                approvals_payload = json.loads(approvals_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            if not isinstance(approvals_payload, dict):
                return None
            validate_approvals(
                approvals_payload,
                manifest_sha256=expected_manifest_sha,
                campaign_id=expected_scope,
            )
        consumed = (
            load_consumed_authorizations(campaign_dir.parent, current_campaign_id=expected_scope)
            if campaign_dir is not None
            else ()
        )
        if "operator_cost_approved" in payload and payload["operator_cost_approved"] is not True:
            return None
        auth_view = dict(payload)
        if auth_view.get("schema_version") == expected_schema:
            auth_view.pop("schema_version", None)
        validated = dict(
            validate_authorization(
                auth_view,
                manifest_sha256=expected_manifest_sha,
                run_scope=expected_scope,
                consumed_identities=consumed,
                expected_stage_scope=stage_scope,
            )
        )
        if "operator_cost_approved" in payload:
            validated["operator_cost_approved"] = True
        if "hourly_rate_usd" in payload:
            raw_rate = payload["hourly_rate_usd"]
            if type(raw_rate) not in {int, float} or float(raw_rate) <= 0.0:
                return None
            validated["hourly_rate_usd"] = float(raw_rate)
        return validated
    except ValueError:
        return None


def _is_safe_rel_path(rel_path: object) -> bool:
    if not isinstance(rel_path, str) or not rel_path.strip():
        return False
    if rel_path.startswith("/") or "\\" in rel_path:
        return False
    return ".." not in Path(rel_path).parts


def _release_descriptor_root(
    release_path: Path,
    payload: Mapping[str, Any],
    *,
    allow_repo_fallback: bool,
) -> tuple[Path | None, list[str]]:
    """The tree a release descriptor's digests are checked against, and the paths tried.

    A descriptor at ``<root>/environment/nvidia/release.json`` (or with ``pyproject.toml`` two levels
    up) names its own root. Elsewhere (a campaign's ``manifest/release.json`` copy), ``allow_repo_fallback``
    tries the source checkout the module runs from. In the image the module is installed in
    ``site-packages``, so that fallback is not a release tree: the root is then ``None``
    (RELEASE_ROOT_NOT_FOUND), never the copy's own directory (T9 on image 2i, 2026-11-27).
    """
    parent = release_path.resolve().parent
    tried = [str(parent)]
    if (parent.name == "nvidia" and parent.parent.name == "environment") or (
        parent.parent.parent / "pyproject.toml"
    ).is_file():
        return parent.parent.parent, tried
    if (parent / "pyproject.toml").is_file():
        return parent, tried
    if allow_repo_fallback and (
        payload.get("schema_version") == "paper1-nvidia-release-v2" or "models" in payload
    ):
        checkout = Path(__file__).resolve().parents[2]
        tried.append(str(checkout))
        if (checkout / "pyproject.toml").is_file():
            return checkout, tried
        return None, tried
    return parent, tried


def _release_tree_or_none() -> Path | None:
    """``nvidia_release.release_root()``, or None when no release tree is known (X3: never the
    installed module's ``parents[2]``, which in the image is not a release tree)."""
    from paper1.nvidia_release import ReleaseRootNotFoundError, release_root

    try:
        return release_root()
    except ReleaseRootNotFoundError:
        return None


class StageReleaseRefused(ValueError):
    """A stage cannot use the release descriptor it was given; ``code`` is the refusal reason."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ResolvedRelease:
    """The release a stage runs under: ``release`` as the runtime takes it, ``path`` when it is a file."""

    release: Any
    path: Path | None


def _checked_release_payload(release_path: Path, payload: Mapping[str, Any]) -> Any:
    if payload.get("schema_version") != "paper1-nvidia-release-v2":
        return payload
    root, tried = _release_descriptor_root(release_path, payload, allow_repo_fallback=True)
    if root is None:
        raise StageReleaseRefused(
            "RELEASE_ROOT_NOT_FOUND",
            f"no release tree for {release_path}; tried {', '.join(tried)} (none is a release tree). "
            "Pass --release <release root>/environment/nvidia/release.json",
        )
    if not _verify_release_digests(release_path, dict(payload), allow_repo_fallback=True):
        raise StageReleaseRefused("RELEASE_DIGESTS_DO_NOT_VERIFY", f"digests of {release_path} do not verify against {root}")
    return {**dict(payload), "schema_version": "paper1-nvidia-release-v1"}


def resolve_stage_release(
    stage: str,
    campaign_dir: Path,
    campaign_id: str,
    runtime_hooks: Mapping[str, Any] | None,
    release_arg: Path | None,
) -> ResolvedRelease:
    """The one release resolver of estimate and collect (reviewer ruling X1, 2026-11-27).

    The descriptor is the explicit one: the ``release_manifest`` hook, else ``--release``. A v4
    campaign without it is refused (RELEASE_ARGUMENT_REQUIRED): its copy ``manifest/release.json``
    sits outside any release tree, so it verifies only through the source checkout, which the image
    does not have. Older campaigns keep the copy, checked as before, or no release when there is no
    copy (``release`` None; collect then refuses). Raises ``StageReleaseRefused``.
    """
    hooked = runtime_hooks.get("release_manifest") if isinstance(runtime_hooks, Mapping) else None
    explicit: Any = hooked if hooked is not None else release_arg
    default_copy = campaign_dir / "manifest" / "release.json"
    if explicit is None:
        if is_v4_campaign(campaign_id):
            raise StageReleaseRefused(
                "RELEASE_ARGUMENT_REQUIRED",
                f"{stage} of a v4 campaign takes --release <release root>/environment/nvidia/release.json "
                f"(as collect); the campaign copy {default_copy} is not used alone",
            )
        if not default_copy.is_file():
            return ResolvedRelease(None, None)  # as before: estimate needs none; collect refuses a None release
        try:
            explicit = json.loads(default_copy.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StageReleaseRefused("RELEASE_NOT_FOUND", f"{default_copy}: {type(exc).__name__}") from exc
    if isinstance(explicit, (str, Path)):
        path = Path(explicit)
        if not path.is_file():
            raise StageReleaseRefused("RELEASE_NOT_FOUND", f"{path} is not a file")
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StageReleaseRefused("RELEASE_NOT_FOUND", f"{path}: {type(exc).__name__}") from exc
        if not isinstance(loaded, dict):
            raise StageReleaseRefused("RELEASE_NOT_AN_OBJECT", str(path))
        return ResolvedRelease(_checked_release_payload(path, loaded), path)
    if isinstance(explicit, Mapping) and explicit.get("schema_version") == "paper1-nvidia-release-v2":
        check_path = release_arg if isinstance(release_arg, Path) and release_arg.is_file() else default_copy
        if not check_path.is_file():
            raise StageReleaseRefused("RELEASE_NOT_FOUND", f"no file to check the release mapping against: {check_path}")
        return ResolvedRelease(_checked_release_payload(check_path, explicit), None)
    return ResolvedRelease(explicit, None)


def _verify_release_digests(
    release_path: Path,
    payload: dict[str, Any],
    *,
    allow_repo_fallback: bool = False,
) -> bool:
    from paper1.nvidia_release import _has_symlink_in_path, verify_release_descriptor

    if _has_symlink_in_path(release_path):
        return False
    if payload.get("schema_version") not in {
        "paper1-nvidia-release-v1",
        "paper1-nvidia-release-v2",
    }:
        return False
    file_digests = payload.get("file_digests")
    if not isinstance(file_digests, dict) or len(file_digests) == 0:
        return False
    base_root, _tried = _release_descriptor_root(release_path, payload, allow_repo_fallback=allow_repo_fallback)
    if base_root is None:
        return False
    for rel_path, expected_sha in file_digests.items():
        if not _is_safe_rel_path(rel_path) or not is_sha256_hex(expected_sha):
            return False
    if "workload_assets" in payload:
        workload_assets = payload.get("workload_assets")
        if not isinstance(workload_assets, dict):
            return False
        manifest_rel = workload_assets.get("manifest_path")
        expected_manifest_sha = workload_assets.get("manifest_sha256")
        if not _is_safe_rel_path(manifest_rel) or not is_sha256_hex(expected_manifest_sha):
            return False
    if "workload_assets_v2" in payload:
        workload_assets_v2 = payload.get("workload_assets_v2")
        if not isinstance(workload_assets_v2, dict):
            return False
        manifest_rel = workload_assets_v2.get("manifest_path")
        expected_manifest_sha = workload_assets_v2.get("manifest_sha256")
        if not _is_safe_rel_path(manifest_rel) or not is_sha256_hex(expected_manifest_sha):
            return False
    report = verify_release_descriptor(release_path, repo_root=base_root)
    return bool(report.descriptor_verified)


def _verify_execution_assets_ready(
    campaign_dir: Path,
    runtime_hooks: Mapping[str, Any],
    rt_cfg: Mapping[str, Any] | None = None,
    release_path: Path | None = None,
) -> bool:
    from paper1.nvidia_release import verify_prepared_assets_receipt

    target: Path | None = None
    for source in (runtime_hooks, rt_cfg or {}):
        if isinstance(source, Mapping):
            for key in ("asset_root", "assets_receipt", "prepared_assets_receipt"):
                val = source.get(key)
                if isinstance(val, (str, Path)) and str(val).strip():
                    target = Path(val)
                    break
        if target is not None:
            break

    if target is None:
        for cand in (
            campaign_dir / "manifest" / "prepared-assets-receipt.json",
            campaign_dir / "manifest" / "assets-receipt.json",
            campaign_dir / "assets" / "prepared-assets-receipt.json",
            campaign_dir / "assets" / "assets-receipt.json",
        ):
            if os.path.lexists(cand):
                target = cand
                break

    rel_p = release_path
    if rel_p is None:
        for source in (runtime_hooks, rt_cfg or {}):
            if isinstance(source, Mapping) and isinstance(source.get("release"), (str, Path)):
                rel_p = Path(source["release"])
                break
    if rel_p is None:
        cand_rel = campaign_dir / "manifest" / "release.json"
        if os.path.lexists(cand_rel):
            rel_p = cand_rel

    if target is None:
        if rel_p is not None and rel_p.is_file():
            try:
                rel_payload = json.loads(rel_p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return False
            if isinstance(rel_payload, Mapping) and (
                rel_payload.get("schema_version") == "paper1-nvidia-release-v2"
                or "models" in rel_payload
            ):
                return False
        return True

    if rel_p is None:
        tree = _release_tree_or_none()  # X3: was the installed module's parents[2]
        if tree is None:
            return False
        rel_p = tree / "environment" / "nvidia" / "release.json"

    res = verify_prepared_assets_receipt(
        target,
        release_json_path=rel_p,
        require_full_weights=True,
    )
    return bool(res.verified and res.full_weights_ready and res.execution_ready)


_FORBIDDEN_PRODUCTION_PROBE_KEYS: frozenset[str] = frozenset(
    {
        "probe_outputs",
        "mock_probes",
        "synthetic_probes",
        "probe_runner",
        "require_persistent_mount",
        "proc_mounts_path",
        "workspace_path",
        "running_container_image_digest",
        "container_release_root",
        "build_receipt_path",
        "require_container_runtime_identity",
        "proc_root",
    }
)


def _contains_forbidden_probe_overrides(rt_cfg: Mapping[str, Any] | None) -> bool:
    """Return True if a production runtime config dictionary contains synthetic probe overrides."""
    if not isinstance(rt_cfg, Mapping):
        return False
    return any(key in rt_cfg for key in _FORBIDDEN_PRODUCTION_PROBE_KEYS)


# Note docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md (signed 2026-11-20).
# D1: one fixed clock-domain label, written by init-campaign for the client side and exported to
# every vLLM the lifecycle starts (PAPER1_CLOCK_DOMAIN_ID), so engine events carry the same id.
V4_CLOCK_DOMAIN_ID = "paper1-host-monotonic"
# D2: drain waits use [limits] drain_timeout_s; a per-stage override is refused in v4.
_V4_REFUSED_DRAIN_OVERRIDES = ("r0_drain_timeout_s", "poisson_drain_timeout_s", "deadline_cal_drain_timeout_s")


# Signed uniform-cap amendment B2 / reviewer R5 (2026-11-25): the closed-loop capacity qualification
# takes its replicate count and D16 target from the signed [capacity_qualification] table only.
CAPACITY_QUALIFICATION_RUNTIME_KEYS = (
    "capacity_qualification_replicates", "capacity_qualification_completions",
)


def signed_runtime_values(cfg: Any) -> dict[str, Any]:
    """Runtime-config values a v4 campaign takes from its signed TOML (note D1, D2; B2/R5).

    Raises ``ValueError`` (``CAPACITY_QUALIFICATION_CONFIG_MISSING``) for a contract without the
    ``[capacity_qualification]`` table: there is no default.
    """
    from paper1.nvidia_contract import require_capacity_qualification

    cap_q = require_capacity_qualification(cfg)
    return {
        "clock_domain_id": V4_CLOCK_DOMAIN_ID,
        "client_clock_domain_id": V4_CLOCK_DOMAIN_ID,
        "request_timeout_s": float(cfg.limits.request_timeout_s),
        "drain_timeout_s": float(cfg.limits.drain_timeout_s),
        "max_num_seqs": int(cfg.serving.max_num_seqs),
        "capacity_qualification_replicates": int(cap_q.replicates),
        "capacity_qualification_completions": int(cap_q.qualification_completions),
    }


# The keys a v4 production runtime-config may carry (sweep of 2026-11-22, after the T2 regex guard
# missed a read pattern for the third time: a continued line, then ``_cfg_lookup``, and the sweep
# found more, such as the nested ``admission_config`` and ``hardware_overrides`` mappings and
# alternative path keys). init-campaign writes the first set (prepare-operator-inputs.py, step 6,
# without the optional condition source dirs);
# init --rehearsal adds the second. Every other key must be one of the classified optional keys
# (second source, default only, signed TOML) and pass their own checks; anything else is refused,
# whatever pattern the code uses to read it.
V4_INIT_WRITTEN_KEYS: frozenset[str] = frozenset(
    {
        "schema_version", "campaign_id", "prepared_assets_receipt", "workload_dir", "warmup_schedule_dir",
        "skeletons_path", "source_manifests_path", "admission_log_dir", "single_gpu_lifecycle",
        "startup_timeout_s", "health_timeout_s", "campaign_config_path", "contract_mode",
    }
)
# Not allowed in v4 although init can write them (only with --condition-*-source): they take
# precedence over the init-derived source-manifests.json in _resolve_source_manifests_from_cfg,
# so D5 would hash a directory instead of the installed vLLM. The rental guide passes none.
V4_REHEARSAL_INIT_KEYS: frozenset[str] = frozenset({"rehearsal", "rehearsal_source_campaign_dir"})


# Optional runtime-config keys whose signed value is the campaign TOML (T9 follow-up, 2026-11-22).
# init does not write them; nvidia_calibration.resolve_calibration_outstanding_cap reads them first
# (top level, then a nested ``limits`` mapping) and would otherwise override the signed [limits]
# outstanding_cap. In a real v4 campaign each must be absent or equal to the TOML value.
V4_SIGNED_OPTIONAL_KEYS: dict[str, Callable[[Any], Any]] = {
    "outstanding_cap": lambda cfg: int(cfg.limits.outstanding_cap),
    "max_outstanding_requests": lambda cfg: int(cfg.limits.outstanding_cap),
}


def _signed_optional_mismatches(runtime_cfg: Mapping[str, Any], signed_cfg: Any) -> list[str]:
    nested = runtime_cfg.get("limits")
    places: list[tuple[str, Mapping[str, Any]]] = [("", runtime_cfg)]
    if isinstance(nested, Mapping):
        places.append(("limits.", nested))
    out = []
    for key, signed in V4_SIGNED_OPTIONAL_KEYS.items():
        want = signed(signed_cfg)
        for prefix, where in places:
            if key in where:
                raw = where[key]
                if isinstance(raw, bool) or type(raw) is not type(want) or raw != want:
                    out.append(f"{prefix}{key}={raw!r} (signed {want!r})")
    return sorted(out)


V4_CAMPAIGN_ID_PREFIX = "nvidia-campaign-v4"


def validate_v4_runtime_config(runtime_cfg: Mapping[str, Any] | None, campaign_dir: Path) -> None:
    """Refuse a production v4 runtime-config whose signed values are missing or differ (note D2).

    Applies to a runtime-config written by ``init-campaign`` (schema
    ``paper1-nvidia-runtime-config-v1``) for a campaign v4 id; fixtures that inject their own
    configuration are not affected. Raises ``ValueError`` with a reason code.
    """
    from paper1.nvidia_contract import load_campaign

    if not isinstance(runtime_cfg, Mapping):
        return
    if runtime_cfg.get("schema_version") != "paper1-nvidia-runtime-config-v1":
        return
    if not str(runtime_cfg.get("campaign_id", "")).startswith(V4_CAMPAIGN_ID_PREFIX):
        return
    cfg_raw = runtime_cfg.get("campaign_config_path")
    if not cfg_raw:
        raise ValueError("RUNTIME_CONFIG_NO_SIGNED_TOML: campaign_config_path missing")
    cfg_path = Path(str(cfg_raw))
    if not cfg_path.is_absolute():
        cfg_path = campaign_dir / cfg_path
    if not cfg_path.is_file() or cfg_path.is_symlink():
        raise ValueError(f"RUNTIME_CONFIG_NO_SIGNED_TOML: {cfg_path}")
    signed_cfg = load_campaign(cfg_path)
    expected = signed_runtime_values(signed_cfg)
    missing = sorted(k for k in expected if k not in runtime_cfg)
    cap_missing = [k for k in missing if k in CAPACITY_QUALIFICATION_RUNTIME_KEYS]
    if cap_missing:
        raise ValueError(f"CAPACITY_QUALIFICATION_CONFIG_MISSING: runtime config lacks {cap_missing}")
    if missing:
        raise ValueError(f"RUNTIME_CONFIG_KEY_MISSING: {missing}")
    differs = sorted(k for k, v in expected.items() if runtime_cfg[k] != v)
    if differs:
        raise ValueError(
            "RUNTIME_CONFIG_DIVERGES_FROM_SIGNED: "
            + ", ".join(f"{k}={runtime_cfg[k]!r} (signed {expected[k]!r})" for k in differs)
        )
    optional_differs = _signed_optional_mismatches(runtime_cfg, signed_cfg)
    if optional_differs:
        raise ValueError("RUNTIME_CONFIG_DIVERGES_FROM_SIGNED: " + ", ".join(optional_differs))
    overrides = sorted(k for k in _V4_REFUSED_DRAIN_OVERRIDES if k in runtime_cfg)
    if overrides:
        raise ValueError(f"RUNTIME_CONFIG_DRAIN_OVERRIDE_REFUSED: {overrides}")
    second_source = _second_source_mismatches(runtime_cfg)
    if second_source:
        raise ValueError("RUNTIME_CONFIG_SECOND_SOURCE_DIVERGES: " + ", ".join(second_source))
    non_default = sorted(
        f"{k}={runtime_cfg[k]!r}" for k, want in V4_DEFAULT_ONLY_KEYS.items()
        if k in runtime_cfg and not _equals_default(runtime_cfg[k], want)
    )
    if non_default:
        raise ValueError("RUNTIME_CONFIG_MEASUREMENT_KEY_NOT_DEFAULT: " + ", ".join(non_default))
    # D7 (reviewer ruling 2026-12-11 item 49): name-dev-scenario-freezes writes the two DEV scenario-freeze
    # keys, and only for the campaigns of DEV_FREEZE_TARGETS; anywhere else they are refused by name.
    campaign_id = str(runtime_cfg.get("campaign_id", ""))
    dev_freeze_keys = sorted(k for k in DEV_FREEZE_RUNTIME_KEYS if k in runtime_cfg)
    if dev_freeze_keys and campaign_id not in DEV_FREEZE_TARGETS:
        raise ValueError(
            f"RUNTIME_CONFIG_DEV_FREEZE_KEY_OUTSIDE_TARGETS: {dev_freeze_keys} in {campaign_id}; only "
            f"{sorted(DEV_FREEZE_TARGETS)} read the DEV scenario freezes"
        )
    # Last, so that the specific reason codes above keep precedence.
    allowed = (
        V4_INIT_WRITTEN_KEYS | V4_REHEARSAL_INIT_KEYS | set(expected) | set(second_source_values())
        | set(V4_DEFAULT_ONLY_KEYS) | set(V4_SIGNED_OPTIONAL_KEYS) | set(dev_freeze_keys)
    )
    not_allowed = sorted(k for k in runtime_cfg if k not in allowed)
    if not_allowed:
        raise ValueError(f"RUNTIME_CONFIG_KEY_NOT_ALLOWED: {not_allowed}")


# Measurement-affecting keys with no second source (decision of 2026-11-21): in a real v4 campaign
# each must be absent or equal to the code default, else refused. init writes none of them.
#   deadline_cal_time_scale / allow_compressed_calibration_time: DEADLINE-CAL paced in real time
#   r0_max_requests: no truncation of the R0 window
#   poisson_probe_requests: the probe's arrivals are built from the workload
#   seed / server_seed: no --seed (greedy decoding at temperature 0)
#   e0_requests / state_probe_requests: qualify's E0 and state probes at their default counts
#   r0_warmup_s / r0_window_s: R0 closed loop at R0_WARMUP_SECONDS / R0_WINDOW_SECONDS (the T3
#     overlay that shortened them was dropped, decision of 2026-11-21; no shortened key remains)
_MUST_BE_ABSENT = object()  # the code tests presence (``key in runtime_cfg``), so any value changes it


def _equals_default(value: Any, want: Any) -> bool:
    if want is _MUST_BE_ABSENT:
        return False
    if want is None or isinstance(want, bool):
        return value is want
    return type(value) in {int, float} and float(value) == float(want)


V4_DEFAULT_ONLY_KEYS: dict[str, Any] = {
    "r0_warmup_s": 30.0,
    "r0_window_s": 120.0,
    "deadline_cal_time_scale": 1.0,
    "allow_compressed_calibration_time": False,
    "r0_max_requests": None,
    "poisson_probe_requests": _MUST_BE_ABSENT,
    "seed": None,
    "server_seed": None,
    "e0_requests": 4,
    "state_probe_requests": 2,
}


# Lifecycle manager default (nvidia_runtime.LIFECYCLE_DEFAULT_PORT, one constant) and the probes' fallback URL.
from paper1.nvidia_runtime import LIFECYCLE_DEFAULT_PORT as _LIFECYCLE_DEFAULT_PORT

_LIFECYCLE_DEFAULT_BASE_URL = f"http://127.0.0.1:{_LIFECYCLE_DEFAULT_PORT}/v1"


def second_source_values() -> dict[str, Any]:
    """Runtime-config keys whose number also lives in a second source, with that source's value.

    One number, one source (decisions of 2026-11-21, T3 stage 3 and the INTENDED_DEFAULT audit in
    ``docs/plans/2026-11-21-paper1-pass2e-t3-chain-test-plan.md`` section 9). Each key is read by one
    piece of code while another piece uses the second source, so a runtime-config value that differs
    would make them disagree; ``validate_v4_runtime_config`` refuses it. Absent keys, or keys equal
    to the second source, pass; no measured value changes.
    """
    import dataclasses

    from paper1.nvidia_calibration import (
        CHECK_PROBE_SUBWINDOW_S,
        CHECK_PROBE_WINDOW_S,
        R0_CLOSED_LOOP_CONCURRENCY,
    )
    from paper1.nvidia_qualification import (
        MEASURED_REQUESTS_PER_CONDITION,
        SETUP_REQUESTS_PER_CONDITION,
    )
    from paper1.vllm_admission import AdmissionConfig

    adm = {f.name: f.default for f in dataclasses.fields(AdmissionConfig) if f.default is not dataclasses.MISSING}
    # Signed uniform-cap amendment X1 (2026-11-25): the only v4 Poisson probe is the check probe,
    # judged by evaluate_check_probe on 480 s / 120 s. (v1-v3 CAP-CAL probes keep CalibrationConfig's
    # 120 s / 30 s; this function judges v4 runtime-configs only.)
    window = float(CHECK_PROBE_WINDOW_S)
    return {
        # the probe reads these; evaluate_check_probe judges the check probe on the same window
        "poisson_window_duration_s": window,
        "poisson_window_seconds": window,
        "poisson_subwindow_seconds": float(CHECK_PROBE_SUBWINDOW_S),
        "poisson_dispatch_duration_s": window,
        "poisson_telemetry_samples": int(window),  # the pass rule needs int(window_seconds) samples
        # qualify sends these; run_qualification requires exactly the module constants
        "overhead_setup_attempts": SETUP_REQUESTS_PER_CONDITION,
        "overhead_measured_attempts": MEASURED_REQUESTS_PER_CONDITION,
        # AdmissionConfig default = the signed metric-names note (parity tolerance 1e-3 ms)
        "parity_tolerance_ms": float(adm["parity_tolerance_ms"]),
        # R0 closed loop at the signed max_num_seqs (16), the module constant
        "r0_concurrency": R0_CLOSED_LOOP_CONCURRENCY,
        # the lifecycle serves this port; qualify's probes fall back to this URL
        "port": _LIFECYCLE_DEFAULT_PORT,
        "base_url": _LIFECYCLE_DEFAULT_BASE_URL,
        # the signed [generation] section is the source; the backend's defaults equal it
        "generation_contract": {},
    }


def _second_source_mismatches(runtime_cfg: Mapping[str, Any]) -> list[str]:
    out = []
    for key, want in second_source_values().items():
        if key not in runtime_cfg:
            continue
        raw = runtime_cfg[key]
        if isinstance(want, (int, float)) and not isinstance(want, bool):
            ok = type(raw) in {int, float} and float(raw) == float(want)
            if isinstance(want, int) and ok:
                ok = float(raw).is_integer()
        else:
            ok = raw == want
        if not ok:
            out.append(f"{key}={raw!r} (second source {want!r})")
    return out


def _refuse(command: str, code: str, detail: object = "") -> int:
    """Print why a CLI command refuses (one line on stderr) and return exit code 2.

    Pass 2e, T11 (Category A, 2026-11-21): no refusal of a paper1ctl command is silent. Stage C
    attempt 2 lost a round to a preflight rc 2 with no reason, and a dry-run flake of the same
    kind went through the silent branches of estimate and collect.
    """
    text = " ".join(str(detail).split())[:500]
    print(f"{command} refused: {code}" + (f": {text}" if text else ""), file=sys.stderr)
    return 2


def _load_production_runtime_config(campaign_dir: Path | None = None) -> dict[str, Any] | None:
    import os

    candidates: list[Path] = []
    if campaign_dir is not None:
        candidates.append(campaign_dir / "manifest" / "runtime-config.json")
    env_cfg = os.environ.get("PAPER1_NVIDIA_RUNTIME_CONFIG", "").strip()
    if env_cfg:
        candidates.append(Path(env_cfg))
    for path in candidates:
        if path.is_file() and not path.is_symlink():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            if isinstance(loaded, dict):
                return loaded
            return None
    env_url = os.environ.get("PAPER1_NVIDIA_BASE_URL", "").strip()
    if env_url:
        return {"base_url": env_url}
    return None


def _resolve_model_base_url(
    runtime_cfg: Mapping[str, Any],
    model_id: str | None = None,
    condition: str | None = None,
) -> str | None:
    for switcher_key in ("condition_switch_hook", "server_switcher", "lifecycle_manager"):
        switcher = runtime_cfg.get(switcher_key)
        if switcher is not None and model_id is not None:
            if condition is not None:
                if hasattr(switcher, "switch_condition"):
                    switched = switcher.switch_condition(condition, model_id=model_id)
                elif callable(switcher):
                    switched = switcher(model_id, condition)
                else:
                    switched = None
            else:
                if hasattr(switcher, "switch_model"):
                    switched = switcher.switch_model(model_id)
                elif callable(switcher):
                    switched = switcher(model_id, "C")
                else:
                    switched = None
            if type(switched) is str and switched.strip():
                return switched.strip()
    if condition is not None and isinstance(runtime_cfg.get("condition_urls"), Mapping):
        cond_urls = runtime_cfg["condition_urls"]
        if model_id is not None:
            by_model_cond = cond_urls.get(model_id)
            if isinstance(by_model_cond, Mapping):
                u = by_model_cond.get(condition)
                if type(u) is str and u.strip():
                    return u.strip()
            composite = cond_urls.get(f"{model_id}:{condition}") or cond_urls.get(
                f"{model_id}_{condition}"
            )
            if type(composite) is str and composite.strip():
                return composite.strip()
        by_cond = cond_urls.get(condition)
        if type(by_cond) is str and by_cond.strip():
            return by_cond.strip()
    if model_id is not None:
        for map_key in ("model_base_urls", "base_urls"):
            url_map = runtime_cfg.get(map_key)
            if isinstance(url_map, Mapping):
                by_model = url_map.get(model_id)
                if type(by_model) is str and by_model.strip():
                    return by_model.strip()
    raw_url = runtime_cfg.get("base_url")
    if type(raw_url) is str and raw_url.strip():
        return raw_url.strip()
    for switcher_key in ("condition_switch_hook", "server_switcher", "lifecycle_manager"):
        switcher = runtime_cfg.get(switcher_key)
        if switcher is not None and hasattr(switcher, "get_base_url"):
            passive_url = switcher.get_base_url()
            if type(passive_url) is str and passive_url.strip():
                return passive_url.strip()
    return None


def _ensure_cli_lifecycle_manager(
    runtime_cfg: dict[str, Any],
    campaign_dir: Path,
    *,
    watchdog: Any = None,
    runtime: Any = None,
    owned_out: list[Any] | None = None,
) -> Any | None:
    """Instantiate and wire SingleGpuServerLifecycleManager in CLI production paths when not already injected.

    A manager created here (not an injected one) is appended to ``owned_out``: the command that
    created it stops its servers on every exit (``_stop_owned_cli_servers``).
    """
    from paper1.nvidia_runtime import SingleGpuServerLifecycleManager

    for sw_key in ("server_switcher", "lifecycle_manager", "condition_switch_hook"):
        existing = runtime_cfg.get(sw_key)
        if existing is not None and (
            callable(existing)
            or hasattr(existing, "switch_condition")
            or hasattr(existing, "switch_model")
        ):
            return existing

    if runtime_cfg.get("single_gpu_lifecycle") is False:
        return None

    has_multi_endpoint_urls = any(
        isinstance(runtime_cfg.get(k), Mapping) and bool(runtime_cfg.get(k))
        for k in ("condition_urls", "model_base_urls", "base_urls")
    )
    if has_multi_endpoint_urls and not runtime_cfg.get("single_gpu_lifecycle", False):
        return None

    if "base_url" in runtime_cfg and not runtime_cfg.get("single_gpu_lifecycle", False):
        return None

    _attach_preflight_serving_evidence(runtime_cfg, campaign_dir)
    mgr = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg=runtime_cfg,
        watchdog=watchdog,
        runtime=runtime,
    )
    runtime_cfg["lifecycle_manager"] = mgr
    runtime_cfg["server_switcher"] = mgr
    runtime_cfg["condition_switch_hook"] = mgr
    if owned_out is not None:
        owned_out.append(mgr)
    return mgr


def _attach_preflight_serving_evidence(runtime_cfg: dict[str, Any], campaign_dir: Path) -> None:
    """Note D3 (signed 2026-11-20): every server a v4 command starts must have the serving
    configuration preflight saw. The lifecycle compares the started command's canonical hash with
    ``preflight_report.evidence.effective_serving_config_sha256``; this loads that report for an
    init-written v4 runtime-config and fails closed when it is missing or carries no hash."""
    if runtime_cfg.get("schema_version") != "paper1-nvidia-runtime-config-v1":
        return
    if not str(runtime_cfg.get("campaign_id", "")).startswith("nvidia-campaign-v4"):
        return
    if isinstance(runtime_cfg.get("preflight_report"), Mapping) or runtime_cfg.get("expected_serving_config_sha256"):
        return
    for candidate in (campaign_dir / "qualification" / "preflight-report.json", campaign_dir / "preflight.json"):
        if candidate.is_file() and not candidate.is_symlink():
            report = json.loads(candidate.read_text(encoding="utf-8"))
            break
    else:
        raise ValueError("SERVING_HASH_PREFLIGHT_REPORT_MISSING: no qualification/preflight-report.json")
    evidence = report.get("evidence") if isinstance(report, Mapping) else None
    expected = evidence.get("effective_serving_config_sha256") if isinstance(evidence, Mapping) else None
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("SERVING_HASH_PREFLIGHT_EVIDENCE_MISSING: no effective_serving_config_sha256")
    runtime_cfg["preflight_report"] = report


def authorized_hourly_rate(auth: Mapping[str, Any], campaign_id: str) -> float:
    """Note D4 (signed 2026-11-20): the hourly rate is the pod's listed price at creation, declared
    at ``stage`` and signed with the authorization. A v4 authorization without it is refused; older
    campaigns keep the historical planning default."""
    import math

    raw = auth.get("hourly_rate_usd")
    if raw is None:
        if str(campaign_id).startswith("nvidia-campaign-v4"):
            raise ValueError("AUTHORIZATION_HOURLY_RATE_MISSING: declare --hourly-rate-usd at stage (note D4)")
        return 1.99
    if type(raw) not in {int, float} or not math.isfinite(float(raw)) or float(raw) <= 0.0:
        raise ValueError(f"AUTHORIZATION_HOURLY_RATE_INVALID: {raw!r}")
    return float(raw)


def _with_terminating_signals(cmd: str, run: Callable[[], int]) -> int:
    """D-1 (T9 on image 2g, 2026-11-23): run a server-owning command with SIGTERM and SIGHUP turned into
    a controlled stop. The signal raises SignalTerminated in the main thread; the command's ``finally``
    blocks stop its servers on the way out (``_stop_owned_cli_servers``), and in ``collect`` the run in
    progress becomes PARTIAL with reason SIGNAL_TERMINATED. Exit status 128 + the signal number.
    Nothing here kills a process on a later start: recovery from a SIGKILL stays ``stop-owned``."""
    import signal as _signal

    from paper1.nvidia_runtime import SignalTerminated, terminating_signals_raise

    with terminating_signals_raise() as received:
        rc = 2
        try:
            rc = run()
        except SignalTerminated:
            pass  # the handler recorded the signal; every finally on the way here has run
    if received:
        name = _signal.Signals(received[0]).name
        sys.stderr.write(
            f"{cmd} stopped: SIGNAL_TERMINATED ({name}); its servers were stopped on the way out. "
            f"If a server still holds the port, run: paper1ctl stop-owned\n"
        )
        return 128 + int(received[0])
    return rc


def _budget_checked(runner: Any, watchdog: Any) -> Any:
    """Run-limits record L8.2: ``runner`` with a budget check before each call.

    A stage checks its budget during the stage, at the top of every measurement, not only at its start
    and end. A cap reached there raises BudgetExceededError: the stage stops and writes no result. The
    wrapper keeps the runner's signature (``functools.wraps``), which ``run_runtime_qualification``
    inspects. ``None`` stays ``None``."""
    import functools

    if not callable(runner):
        return runner

    @functools.wraps(runner)
    def checked(*args: Any, **kwargs: Any) -> Any:
        watchdog.check_and_advance("stage_boundary")
        return runner(*args, **kwargs)

    return checked


def _stage_end_budget_check(watchdog: Any, stage: str) -> dict[str, float] | None:
    """Run-limits record L8.3: the final budget check of a stage whose work has finished.

    Within the caps it advances and persists as before and returns None. Over a cap the finished result
    is kept: the overrun is recorded under the authorization in budget-usage.json and returned, for
    the result to carry as ``budget_overrun``. The next stage's authorization must cover it."""
    from paper1.nvidia_runtime import BudgetExceededError

    try:
        watchdog.check_and_advance("stage_boundary")
    except BudgetExceededError:
        return watchdog.record_budget_overrun(stage)
    watchdog.persist()
    return None


def _report_budget_overrun_kept(stage: str, overrun: Mapping[str, float]) -> None:
    sys.stderr.write(
        f"{stage}: BUDGET_OVERRUN_KEPT: the stage finished over its cap and keeps its result "
        f"(elapsed {overrun['elapsed_seconds']:.1f} s of {overrun['max_seconds']:.1f} s, "
        f"{overrun['estimated_usd']:.4f} of {overrun['max_usd']:.4f} USD); "
        "the next stage's authorization must cover the overrun (run-limits record L8.3)\n"
    )


def _bill_interrupted_stage(watchdog: Any) -> None:
    """Run-limits record L8.4: a stage stopped by a signal (or Ctrl-C) is billed at its elapsed time.

    Before, nothing persisted the clock after the start check, and budget-usage.json kept the start-time
    elapsed (rental 1). Mirrors collect's interrupt path. A failure here never hides the interrupt."""
    if watchdog is None:
        return
    try:
        watchdog.sync_clock()
        watchdog.persist()
    except Exception as exc:  # noqa: BLE001
        print(f"budget persist on interrupt failed: {type(exc).__name__}: {str(exc)[:500]}", file=sys.stderr)


def _close_watchdogs(*candidates: Any) -> None:
    """D4 §3.4: the final flush of the budget record, on the unwinding path (never from a signal handler).

    ``close()`` is a last ``persist_now()`` that waits for a write in flight, then stops the writer. It
    is idempotent; each distinct watchdog is closed once. A failure here is reported and never replaces
    the command's own result or interrupt. Call it only for watchdogs this command owns."""
    seen: set[int] = set()
    for wd in candidates:
        close = getattr(wd, "close", None)
        if wd is None or id(wd) in seen or not callable(close):
            continue
        seen.add(id(wd))
        sync = getattr(wd, "sync_clock", None)
        try:
            if callable(sync):
                sync()  # the record carries the elapsed time up to the stop
        except Exception as exc:  # noqa: BLE001
            # a clock that cannot advance (backwards reading) must not lose the dirty record
            print(f"budget clock sync before the final flush failed: {type(exc).__name__}: {str(exc)[:500]}",
                  file=sys.stderr)
        try:
            close()
        except Exception as exc:  # noqa: BLE001
            print(f"budget record final flush failed: {type(exc).__name__}: {str(exc)[:500]}", file=sys.stderr)


def _stop_owned_cli_servers(owned: list[Any]) -> None:
    """Stop every server of the lifecycle managers this command created, on any exit.

    Stage C attempt 3 (2026-11-20): qualify failed with an exception and left vLLM running and
    holding the GPU, because the stop ran only on the success path. ``drain_and_stop`` is a no-op
    when nothing runs, so a second call after a successful stop is harmless. A failure to stop is
    reported on stderr and never replaces the command's own result.
    """
    while owned:
        mgr = owned.pop()
        stop = getattr(mgr, "drain_and_stop", None)
        if not callable(stop):
            continue
        try:
            stop()
        except Exception as exc:  # noqa: BLE001
            print(
                f"server stop on exit failed: {type(exc).__name__}: {str(exc)[:500]}",
                file=sys.stderr,
            )


def _resolve_explicit_client_clock_domain_id(runtime_cfg: Mapping[str, Any]) -> str | None:
    """Return client_clock_domain_id only when explicitly configured; never spoof from engine clock_domain_id."""
    raw = runtime_cfg.get("client_clock_domain_id")
    if type(raw) is str and raw.strip():
        return raw.strip()
    return None



def _server_root_url(base_url: str) -> str:
    stripped = base_url.rstrip("/")
    if stripped.endswith("/v1"):
        return stripped[:-3]
    return stripped


def _check_http_health(base_url: str | None, timeout_s: float = 3.0) -> bool:
    import urllib.error
    import urllib.request

    if not base_url:
        return False
    health_url = _server_root_url(base_url) + "/health"
    try:
        req = urllib.request.Request(health_url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return int(getattr(resp, "status", 200)) == 200
    except (OSError, urllib.error.URLError, ValueError):
        return False


def _fetch_prometheus_metrics(base_url: str, timeout_s: float = 5.0) -> dict[str, Any]:
    import math
    import re
    import urllib.request

    metrics_url = _server_root_url(base_url) + "/metrics"
    req = urllib.request.Request(metrics_url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = resp.read().decode("utf-8", errors="replace").strip()
    if body.startswith("{"):
        parsed_json = json.loads(body)
        if not isinstance(parsed_json, dict):
            raise ValueError("invalid /metrics JSON response: expected object")
        raw_run = next(
            (
                parsed_json[k]
                for k in (
                    "running",
                    "active_after_drain",
                    "vllm:num_requests_running",
                    "vllm_num_requests_running",
                )
                if k in parsed_json and parsed_json[k] is not None
            ),
            None,
        )
        raw_wait = next(
            (
                parsed_json[k]
                for k in (
                    "waiting",
                    "waiting_after_drain",
                    "vllm:num_requests_waiting",
                    "vllm_num_requests_waiting",
                )
                if k in parsed_json and parsed_json[k] is not None
            ),
            None,
        )
        if (
            raw_run is None
            or raw_wait is None
            or isinstance(raw_run, bool)
            or isinstance(raw_wait, bool)
            or not isinstance(raw_run, (int, float))
            or not isinstance(raw_wait, (int, float))
            or not math.isfinite(float(raw_run))
            or not math.isfinite(float(raw_wait))
            or abs(float(raw_run) - round(float(raw_run))) > 1e-6
            or abs(float(raw_wait) - round(float(raw_wait))) > 1e-6
        ):
            raise ValueError(
                "missing required or non-integer running/waiting gauges in /metrics JSON response"
            )
        running = round(float(raw_run))
        waiting = round(float(raw_wait))
        if running < 0 or waiting < 0:
            raise ValueError("negative running/waiting gauges in /metrics JSON response")
        return {
            **parsed_json,
            "running": running,
            "waiting": waiting,
            "active_after_drain": running,
            "waiting_after_drain": waiting,
            "drained": bool(running == 0 and waiting == 0),
        }
    running_val: int | None = None
    waiting_val: int | None = None
    parsed_metrics: dict[str, Any] = {}
    running_names = {"vllm:num_requests_running", "vllm_num_requests_running"}
    waiting_names = {"vllm:num_requests_waiting", "vllm_num_requests_waiting"}
    target_names = running_names | waiting_names
    line_re = re.compile(
        r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{[^}]*\})?\s+([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)(?:\s+[-+]?[0-9]+(?:\.[0-9]+)?)?$"
    )
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        m = line_re.match(line)
        if not m:
            prefix_token = re.split(r"[\s\{]", line, maxsplit=1)[0]
            if prefix_token in target_names:
                raise ValueError(f"malformed Prometheus gauge line for {prefix_token}: {line!r}")
            continue
        m_name, m_val_str = m.group(1), m.group(2)
        f_val = float(m_val_str)
        if not math.isfinite(f_val):
            if m_name in target_names:
                raise ValueError(f"non-finite Prometheus gauge {m_name}={m_val_str!r}")
            continue
        parsed_metrics[m_name] = f_val
        if m_name in running_names:
            if abs(f_val - round(f_val)) > 1e-6 or round(f_val) < 0:
                raise ValueError(f"invalid running gauge value {m_name}={m_val_str!r}")
            running_val = (running_val or 0) + round(f_val)
        elif m_name in waiting_names:
            if abs(f_val - round(f_val)) > 1e-6 or round(f_val) < 0:
                raise ValueError(f"invalid waiting gauge value {m_name}={m_val_str!r}")
            waiting_val = (waiting_val or 0) + round(f_val)
    if running_val is None or waiting_val is None or running_val < 0 or waiting_val < 0:
        raise ValueError(
            "missing required vllm:num_requests_running or vllm:num_requests_waiting in /metrics response"
        )
    return {
        **parsed_metrics,
        "running": running_val,
        "waiting": waiting_val,
        "active_after_drain": running_val,
        "waiting_after_drain": waiting_val,
        "drained": bool(running_val == 0 and waiting_val == 0),
    }


def _resolve_source_manifests_from_cfg(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    def _hash_dir_files(dir_path: Path) -> dict[str, str] | None:
        manifest: dict[str, str] = {}
        for f in sorted(dir_path.rglob("*")):
            if not f.is_file() or f.is_symlink():
                continue
            rel = f.relative_to(dir_path).as_posix()
            if "__pycache__" in rel.split("/") or ".git" in rel.split("/"):
                continue
            manifest[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
        return manifest if manifest else None

    def _load_one(raw_val: Any, path_key: str, dir_key: str = "") -> dict[str, str] | None:
        cand = raw_val if raw_val is not None else runtime_cfg.get(path_key)
        if cand is None and dir_key:
            cand = runtime_cfg.get(dir_key)
        if isinstance(cand, Mapping) and cand:
            return {str(k): str(v) for k, v in cand.items()}
        if isinstance(cand, (str, Path)) and str(cand).strip():
            p = Path(str(cand))
            if not p.is_absolute() and campaign_dir is not None and (campaign_dir / p).exists():
                p = campaign_dir / p
            if p.is_dir() and not p.is_symlink():
                return _hash_dir_files(p)
            if p.is_file() and not p.is_symlink():
                try:
                    loaded = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(loaded, Mapping) and loaded:
                        return {str(k): str(v) for k, v in loaded.items()}
                except (ValueError, OSError):
                    pass
                return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()}
        return None

    a_m = _load_one(
        runtime_cfg.get("a_source_manifest"),
        "a_source_manifest_path",
        "condition_a_source_dir",
    )
    b_m = _load_one(
        runtime_cfg.get("b_source_manifest"),
        "b_source_manifest_path",
        "condition_b_source_dir",
    )
    c_m = _load_one(
        runtime_cfg.get("c_source_manifest"),
        "c_source_manifest_path",
        "condition_c_source_dir",
    )
    if (a_m is None or b_m is None or c_m is None) and campaign_dir is not None:
        sm_file = campaign_dir / "manifest" / "source-manifests.json"
        sm_cfg_path = runtime_cfg.get("source_manifests_path")
        if sm_cfg_path:
            p_cand = Path(str(sm_cfg_path))
            if not p_cand.is_absolute():
                p_cand = campaign_dir / p_cand
            if p_cand.is_file() and not p_cand.is_symlink():
                sm_file = p_cand
        if sm_file.is_file() and not sm_file.is_symlink():
            loaded_sm = json.loads(sm_file.read_text(encoding="utf-8"))
            if isinstance(loaded_sm, Mapping):
                a_m = a_m or _load_one(loaded_sm.get("a_source_manifest"), "")
                b_m = b_m or _load_one(loaded_sm.get("b_source_manifest"), "")
                c_m = c_m or _load_one(loaded_sm.get("c_source_manifest"), "")
    if not a_m or not b_m or not c_m:
        raise ValueError(
            "missing a_source_manifest, b_source_manifest, or c_source_manifest for qualification; "
            "refusing to fabricate default source manifests"
        )
    return a_m, b_m, c_m


def _build_admission_config_from_cfg(
    runtime_cfg: Mapping[str, Any],
    clock_domain_id: str,
    campaign_dir: Path | None = None,
) -> Any:
    from paper1.nvidia_qualification import _sha_json
    from paper1.vllm_admission import AdmissionConfig

    a_m, b_m, c_m = _resolve_source_manifests_from_cfg(runtime_cfg, campaign_dir)
    a_sha = a_m["tree_sha256"] if set(a_m) == {"tree_sha256"} else _sha_json(a_m)
    b_sha = b_m["tree_sha256"] if set(b_m) == {"tree_sha256"} else _sha_json(b_m)
    c_sha = c_m["tree_sha256"] if set(c_m) == {"tree_sha256"} else _sha_json(c_m)
    raw_cfg = (
        dict(runtime_cfg["admission_config"])
        if isinstance(runtime_cfg.get("admission_config"), Mapping)
        else {}
    )
    eff_clock = str(raw_cfg.get("clock_domain_id") or clock_domain_id).strip()
    if not eff_clock:
        raise ValueError("missing clock_domain_id for AdmissionConfig")
    return AdmissionConfig(
        clock_domain_id=eff_clock,
        max_num_seqs=int(raw_cfg.get("max_num_seqs", runtime_cfg.get("max_num_seqs", 256))),
        parity_tolerance_ms=float(
            raw_cfg.get("parity_tolerance_ms", runtime_cfg.get("parity_tolerance_ms", 1e-3))
        ),
        upstream_tree_sha256=str(raw_cfg.get("upstream_tree_sha256") or a_sha),
        patched_b_tree_sha256=str(raw_cfg.get("patched_b_tree_sha256") or b_sha),
        patched_c_tree_sha256=str(raw_cfg.get("patched_c_tree_sha256") or c_sha),
        require_bc_source_identity=bool(raw_cfg.get("require_bc_source_identity", True)),
    )


def _active_lifecycle_admission_log_path(
    runtime_cfg: Mapping[str, Any], model_id: str | None
) -> Path | None:
    """Trace path the running server writes, as recorded by the CLI lifecycle manager.

    ``SingleGpuServerLifecycleManager`` picks a fresh Condition C trace file per server start
    and records it as ``active_admission_log_path`` (None for conditions that write none).  When
    ``model_id`` is given it must match the manager's ``active_model``.
    """
    for key in ("lifecycle_manager", "server_switcher", "condition_switch_hook"):
        mgr = runtime_cfg.get(key)
        raw = getattr(mgr, "active_admission_log_path", None)
        if not isinstance(raw, (str, Path)) or not str(raw).strip():
            continue
        active_model = getattr(mgr, "active_model", None)
        if model_id is not None and active_model is not None and str(active_model) != model_id:
            continue
        return Path(raw)
    return None


def _resolve_admission_log_path(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
    *,
    model_id: str | None = None,
    run_id: str | None = None,
    candidate_names: Sequence[str] = (),
) -> Path:
    # The running server's own trace file comes first: it is the only file that server writes
    # (I-1, v13).  The name search below serves injected configs without a lifecycle manager.
    active_path = _active_lifecycle_admission_log_path(runtime_cfg, model_id)
    if active_path is not None:
        return active_path
    dir_candidates: list[Path] = []
    for dir_key in ("c_admission_log_dir", "admission_log_dir"):
        raw_dir = runtime_cfg.get(dir_key)
        if isinstance(raw_dir, (str, Path)) and str(raw_dir).strip():
            dir_candidates.append(Path(raw_dir))
    if campaign_dir is not None:
        dir_candidates.append(campaign_dir / "logs" / "admission")

    names_to_try: list[str] = list(candidate_names)
    if run_id:
        names_to_try.extend([f"{run_id}.jsonl", f"admission-{run_id}.jsonl"])
    if model_id:
        names_to_try.extend([f"{model_id}.jsonl", f"admission-{model_id}.jsonl"])
    names_to_try.extend(["condition-c.jsonl", "admission.jsonl"])

    for d_path in dir_candidates:
        if d_path.is_dir():
            for name in names_to_try:
                cand_file = d_path / name
                if cand_file.is_file():
                    return cand_file

    if model_id:
        for map_key in ("c_admission_log_path_by_model", "admission_log_path_by_model"):
            by_model = runtime_cfg.get(map_key)
            if isinstance(by_model, Mapping) and model_id in by_model and by_model[model_id]:
                return Path(str(by_model[model_id]))

    for path_key in ("c_admission_log_path", "admission_log_path", "state_admission_log_path"):
        raw_p = runtime_cfg.get(path_key)
        if isinstance(raw_p, (str, Path)) and str(raw_p).strip():
            return Path(raw_p)

    if campaign_dir is not None:
        fallback = campaign_dir / "logs" / "admission.jsonl"
        if fallback.is_file():
            return fallback
        if (campaign_dir / "logs" / "admission" / "admission.jsonl").is_file():
            return campaign_dir / "logs" / "admission" / "admission.jsonl"

    from paper1.vllm_admission import AdmissionTraceMissingError

    raise AdmissionTraceMissingError(
        "missing Condition C admission JSONL trace path in runtime config or campaign logs directory"
    )


def _admission_receipt_is_final(receipt_bytes: bytes | None) -> bool:
    """Interpret receipt bytes: a healthy IN_PROGRESS receipt (or none) means the trace may still grow."""
    if receipt_bytes is None:
        return False
    try:
        rec_obj = json.loads(receipt_bytes.decode("utf-8", errors="strict"))
    except Exception:  # noqa: BLE001
        return True
    if not isinstance(rec_obj, Mapping):
        return True
    is_live_in_progress = (
        rec_obj.get("flush_status") == "IN_PROGRESS"
        and rec_obj.get("healthy") is True
        and rec_obj.get("overflowed") is False
        and rec_obj.get("complete") is False
        and rec_obj.get("write_error") is None
    )
    return not is_live_in_progress


def parse_admission_trace_bytes(
    trace_bytes: bytes,
    receipt_bytes: bytes | None,
    *,
    request_id_prefix: str | None = None,
    target_request_ids: set[str] | None = None,
    client_requests: list[Any] | None = None,
    source_label: str = "<bytes>",
    first_event_seq: int = 0,
) -> tuple[Any, ...]:
    """Pure parse of captured admission trace bytes (and optional receipt bytes) into events.

    Holds the logic that ``_read_admission_events_from_disk`` applies after reading the files:
    receipt interpretation, strict UTF-8 decode, JSONL validation, event parsing, reconcile
    (mutating ``client_requests`` in place), request-ID resolution, the probe filter and
    ``event_seq`` renumbering.  With ``request_id_prefix`` and no matching event it raises (the
    pre-v13 reader fell back to all non-probe events).  ``first_event_seq`` is the ``event_seq``
    of the first line when ``trace_bytes`` is a run's segment of a longer trace (spec addendum
    2026-11-11); 0 is the whole-trace path.  ``source_label`` is only used in error messages.
    """
    from dataclasses import replace

    from paper1.nvidia_runtime import (
        _canonical_request_id_candidates,
        reconcile_admission_events_and_requests,
    )
    from paper1.vllm_admission import (
        VllmAdmissionCollector,
        verify_collector_trace_bytes,
        verify_collector_trace_segment_bytes,
    )

    has_final_receipt = _admission_receipt_is_final(receipt_bytes)

    raw_text = trace_bytes.decode("utf-8", errors="strict")
    if not has_final_receipt:
        for line_no, raw_line in enumerate(raw_text.splitlines(), start=1):
            if not raw_line.strip():
                continue
            parsed_line = json.loads(raw_line)
            if not isinstance(parsed_line, Mapping):
                raise ValueError(f"Invalid JSONL object at line {line_no} in {source_label}")  # noqa: TRY004

    if has_final_receipt:
        if first_event_seq:
            # a run's segment: the whole-file SHA-256 was verified on disk at capture
            receipt = verify_collector_trace_segment_bytes(
                trace_bytes,
                receipt_bytes if receipt_bytes is not None else b"",
                first_event_seq=first_event_seq,
                trace_label=source_label,
            )
        else:
            receipt = verify_collector_trace_bytes(
                trace_bytes,
                receipt_bytes if receipt_bytes is not None else b"",
                trace_label=source_label,
            )
        if not receipt.success:
            raise ValueError(
                f"Admission trace {source_label} is not complete/healthy "
                f"(flush_status={receipt.flush_status}, write_error={receipt.write_error!r})"
            )
        all_events = VllmAdmissionCollector.read_jsonl_events_from_text(
            raw_text, allow_incomplete=False, receipt=receipt, first_event_seq=first_event_seq
        )
    else:
        all_events = VllmAdmissionCollector.read_jsonl_events_from_text(
            raw_text, allow_incomplete=True, first_event_seq=first_event_seq
        )
    if client_requests is not None:
        all_events, updated_reqs = reconcile_admission_events_and_requests(
            all_events, client_requests
        )
        client_requests[:] = updated_reqs

    resolved_events: list[Any] = []
    for ev in all_events:
        if getattr(ev, "request_id", None) is None:
            cands = (
                *_canonical_request_id_candidates(getattr(ev, "external_request_id", None)),
                *_canonical_request_id_candidates(getattr(ev, "engine_request_id", None)),
            )
            if target_request_ids is not None:
                for c in cands:
                    if c in target_request_ids:
                        ev = replace(ev, request_id=c)
                        break
            elif request_id_prefix is not None:
                for c in cands:
                    if c.startswith(request_id_prefix):
                        ev = replace(ev, request_id=c)
                        break
        resolved_events.append(ev)
    all_events = tuple(resolved_events)

    probe_prefixes = ("warmup-", "qual-", "ovh-", "e0-", "state-", "r0-", "cap-", "dlcal-")

    def _event_is_probe(ev_obj: Any) -> bool:
        for id_str in (
            str(getattr(ev_obj, "request_id", "") or ""),
            *_canonical_request_id_candidates(getattr(ev_obj, "external_request_id", None)),
            *_canonical_request_id_candidates(getattr(ev_obj, "engine_request_id", None)),
        ):
            if id_str and (id_str.startswith(probe_prefixes) or "-warmup-" in id_str):
                return True
        return False

    if target_request_ids is not None:
        filtered = [ev for ev in all_events if str(ev.request_id or "") in target_request_ids]
    elif request_id_prefix is not None:
        filtered = [
            ev
            for ev in all_events
            if str(ev.request_id or "").startswith(request_id_prefix) and not _event_is_probe(ev)
        ]
        # No fallback to all non-probe events: a server-start trace holds several runs, so
        # that would attach other runs' events; no match raises below (I-1 follow-up, v13).
    else:
        filtered = [ev for ev in all_events if not _event_is_probe(ev)]

    if not filtered:
        raise ValueError(
            f"no matching Condition C admission events found in {source_label} "
            f"(total events={len(all_events)})"
        )
    return tuple(replace(ev, event_seq=idx) for idx, ev in enumerate(filtered))


def _read_admission_events_from_disk(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
    *,
    model_id: str | None = None,
    run_id: str | None = None,
    candidate_names: Sequence[str] = (),
    target_request_ids: set[str] | None = None,
    request_id_prefix: str | None = None,
    client_requests: list[Any] | None = None,
) -> tuple[Any, ...]:
    events, _raw_capture = _capture_admission_events_from_disk(
        runtime_cfg,
        campaign_dir,
        model_id=model_id,
        run_id=run_id,
        candidate_names=candidate_names,
        target_request_ids=target_request_ids,
        request_id_prefix=request_id_prefix,
        client_requests=client_requests,
    )
    return events


class AdmissionParseError(ValueError):
    """The production collector read the admission bytes, then parsing them raised.

    ``str(exc)`` is exactly the parser's message (so ``admission_errors`` are unchanged), and
    ``raw_capture`` holds exactly the bytes that were read and parsed, so the run can still
    persist them as raw evidence. ``admission_config`` is the config the collector would have
    returned. Errors raised before any read (abort marker, symlinks, disk receipt verification)
    are never wrapped and carry no capture.
    """

    def __init__(self, message: str, *, raw_capture: dict[str, Any], admission_config: Any) -> None:
        super().__init__(message)
        self.raw_capture = raw_capture
        self.admission_config = admission_config


def _make_production_admission_collector(
    rt_cfg: Mapping[str, Any],
    campaign_dir: Path,
    adm_cfg: Any,
    model_by_run: Mapping[str, str],
) -> Callable[..., tuple[tuple[Any, ...], Any, dict[str, Any]]]:
    """The ``collect`` admission hook: resolve the run's trace, read it once, parse those bytes.

    ``model_by_run`` maps run_id to the run's model, so the trace resolves to the file the
    running Condition C server of that model writes (I-1, v13).  The hook's ``mark_run_start``
    (called by ``execute_run`` before the first request) records where the run's segment of
    that trace starts; the capture then reads and parses only that segment (spec addendum
    2026-11-11).  Without a mark the whole trace is read.  Capture, then parse: the
    returned raw_capture holds exactly the bytes the events were parsed from (spec 2026-11-09
    section 5.2).  A parse failure keeps those bytes on the exception (AdmissionParseError, same
    message) so the run still persists them as raw evidence.
    """

    marks: dict[str, dict[str, Any]] = {}

    def _mark_run_start(run_id: str) -> None:
        """Record where ``run_id``'s segment of the trace starts (spec addendum 2026-11-11).

        A stale mark (left by an early return) is dropped first, so a failing mark always means
        a whole-file read.  ``live_server`` says the path is the running server's own trace
        (lifecycle manager): only then does a different path at capture mean the run spanned two
        server starts; for name-resolved paths (e.g. per-run files that do not exist yet at mark
        time) a different path just means the whole file is read.
        """
        marks.pop(run_id, None)
        model_id = model_by_run.get(run_id)
        live = _active_lifecycle_admission_log_path(rt_cfg, model_id)
        path = live or _resolve_admission_log_path(
            rt_cfg, campaign_dir, model_id=model_id, run_id=run_id
        )
        marks[run_id] = {
            "source_path": str(path),
            "live_server": live is not None,
            **_trace_segment_start(path),
        }

    def _prod_admission_collector(
        run_id: str, client_requests: Sequence[Any] | None = None
    ) -> tuple[tuple[Any, ...], Any, dict[str, Any]]:
        from paper1.nvidia_runtime import ADMISSION_JOIN_EXCEPTIONS

        raw_capture = _read_admission_capture(
            rt_cfg,
            campaign_dir,
            model_id=model_by_run.get(run_id),
            run_id=run_id,
            segment_start=marks.pop(run_id, None),
        )
        segment = raw_capture.get("segment")
        try:
            ev_tuple = parse_admission_trace_bytes(
                raw_capture["trace_bytes"],
                raw_capture["receipt_bytes"],
                request_id_prefix=f"{run_id}-",
                client_requests=client_requests,
                source_label=raw_capture["source_path"],
                first_event_seq=int(segment["first_event_seq"]) if segment else 0,
            )
        except ADMISSION_JOIN_EXCEPTIONS as exc:
            raise AdmissionParseError(
                str(exc), raw_capture=raw_capture, admission_config=adm_cfg
            ) from exc
        return ev_tuple, adm_cfg, raw_capture

    def _segment_mark(run_id: str) -> dict[str, Any] | None:
        """The run's segment mark while it is held (B2: the live D16 reader of the qualification)."""
        mark = marks.get(run_id)
        return dict(mark) if mark is not None else None

    _prod_admission_collector.mark_run_start = _mark_run_start  # type: ignore[attr-defined]
    _prod_admission_collector.segment_mark = _segment_mark  # type: ignore[attr-defined]
    return _prod_admission_collector


def _read_admission_capture(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
    *,
    model_id: str | None = None,
    run_id: str | None = None,
    candidate_names: Sequence[str] = (),
    segment_start: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve the admission trace, run the on-disk-only checks and read the bytes exactly once.

    Returns ``{"trace_bytes": bytes, "receipt_bytes": bytes | None, "source_path": str,
    "segment": {"byte_offset": int, "first_event_seq": int} | None}``.  The abort marker,
    symlink chain and confirmation marker (via ``verify_collector_trace``) are checked before
    the read, because the byte parser cannot see them.  With ``segment_start`` (a mark from
    ``_trace_segment_start`` plus its ``source_path``) only the bytes from ``byte_offset`` to
    EOF are read; the trace must be the marked file and the offset a line boundary (spec
    addendum 2026-11-11).  A mark with ``live_server: False`` on another file is ignored (whole
    file read).
    """
    from paper1.vllm_admission import (
        _assert_no_symlink_chain,
        _read_regular,
        collector_abort_marker_path,
        collector_confirm_marker_path,
        collector_receipt_path,
        verify_collector_trace,
    )

    trace_path = _resolve_admission_log_path(
        runtime_cfg,
        campaign_dir,
        model_id=model_id,
        run_id=run_id,
        candidate_names=candidate_names,
    )
    if collector_abort_marker_path(trace_path).exists():
        raise ValueError(f"Admission trace {trace_path} has abort marker")
    receipt_file = collector_receipt_path(trace_path)
    receipt_bytes: bytes | None = None
    if receipt_file.is_file() and not receipt_file.is_symlink():
        try:
            receipt_bytes = receipt_file.read_bytes()
        except OSError:
            receipt_bytes = b""  # unreadable receipt is treated as a (failing) final receipt
    has_final_receipt = _admission_receipt_is_final(receipt_bytes)

    # On-disk preconditions (symlinks, existence, abort/confirmation markers) are checked here;
    # everything after the read is delegated to the pure byte parser.
    try:
        _assert_no_symlink_chain(trace_path)
        _assert_no_symlink_chain(receipt_file)
        _assert_no_symlink_chain(collector_abort_marker_path(trace_path))
        _assert_no_symlink_chain(collector_confirm_marker_path(trace_path))
    except OSError as exc:
        raise ValueError(f"Symlink rejected for admission trace: {exc}") from exc
    if not trace_path.is_file():
        from paper1.vllm_admission import AdmissionTraceMissingError

        raise AdmissionTraceMissingError(f"Admission trace file does not exist: {trace_path}")
    if has_final_receipt:
        disk_receipt = verify_collector_trace(trace_path)
        if not disk_receipt.success:
            raise ValueError(
                f"Admission trace {trace_path} is not complete/healthy "
                f"(flush_status={disk_receipt.flush_status}, write_error={disk_receipt.write_error!r})"
            )
    segment: dict[str, int] | None = None
    if segment_start is None:
        trace_bytes = _read_regular(trace_path)
    elif str(segment_start.get("source_path")) != str(trace_path) and (
        segment_start.get("live_server") is False
    ):
        # a name-resolved mark on another file (e.g. a per-run file created after the mark)
        trace_bytes = _read_regular(trace_path)
    else:
        if str(segment_start.get("source_path")) != str(trace_path):
            raise ValueError(
                f"Admission trace {trace_path} is not the marked segment trace "
                f"{segment_start.get('source_path')!r} (the run spans two server starts)"
            )
        offset = segment_start.get("byte_offset")
        first_seq = segment_start.get("first_event_seq")
        if type(offset) is not int or offset < 0 or type(first_seq) is not int or first_seq < 0:
            raise ValueError(f"malformed admission trace segment mark: {dict(segment_start)!r}")
        trace_bytes = _read_regular_from(trace_path, offset)
        segment = {"byte_offset": offset, "first_event_seq": first_seq}
    return {
        "trace_bytes": trace_bytes,
        "receipt_bytes": receipt_bytes,
        "source_path": str(trace_path),
        "segment": segment,
    }


def _read_regular_from(path: Path, offset: int) -> bytes:
    """Bytes of the single-link regular file ``path`` from ``offset`` (a line boundary) to EOF."""
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"Expected single-link regular file: {path}")
        if info.st_size < offset:
            raise ValueError(
                f"Admission trace {path} is shorter than its segment mark ({info.st_size} < {offset})"
            )
        with os.fdopen(fd, "rb", closefd=False) as handle:
            if offset > 0:
                handle.seek(offset - 1)
                if handle.read(1) != b"\n":
                    raise ValueError(
                        f"Admission trace segment mark {offset} in {path} is not a line boundary"
                    )
            return handle.read()
    finally:
        os.close(fd)


def _trace_segment_start(path: Path, *, window: int = 1 << 20) -> dict[str, int]:
    """Where the next run's segment of ``path`` starts: after the last complete line.

    ``first_event_seq`` is that line's ``event_seq`` + 1 (0 for no complete line).  Only the tail
    window is read; when it holds no whole line the file is scanned from the start instead (the
    line count is then the next ``event_seq``).
    """
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Expected regular file: {path}")
        size = info.st_size
        with os.fdopen(fd, "rb", closefd=False) as handle:
            start = max(0, size - window)
            handle.seek(start)
            tail = handle.read(size - start)
            last_nl = tail.rfind(b"\n")
            if last_nl < 0 and start == 0:
                return {"byte_offset": 0, "first_event_seq": 0}
            prev_nl = tail.rfind(b"\n", 0, last_nl) if last_nl >= 0 else -1
            if last_nl >= 0 and (prev_nl >= 0 or start == 0):
                last_line = json.loads(tail[prev_nl + 1 : last_nl].decode("utf-8"))
                seq = last_line.get("event_seq") if isinstance(last_line, dict) else None
                if type(seq) is not int or seq < 0:
                    raise ValueError(f"last complete line of {path} has no valid event_seq")
                return {"byte_offset": start + last_nl + 1, "first_event_seq": seq + 1}
            # the tail window holds no whole line: count non-blank lines from the start (the
            # reader skips blank lines, so this is the next event_seq)
            handle.seek(0)
            data = handle.read(size)
            end = data.rfind(b"\n") + 1
            lines = sum(1 for ln in data[:end].splitlines() if ln.strip())
            return {"byte_offset": end, "first_event_seq": lines}
    finally:
        os.close(fd)


def _capture_admission_events_from_disk(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
    *,
    model_id: str | None = None,
    run_id: str | None = None,
    candidate_names: Sequence[str] = (),
    target_request_ids: set[str] | None = None,
    request_id_prefix: str | None = None,
    client_requests: list[Any] | None = None,
) -> tuple[tuple[Any, ...], dict[str, Any]]:
    """Capture, then parse: read the trace (and receipt) bytes once and parse exactly those bytes.

    Returns ``(events, raw_capture)`` where ``raw_capture`` (see ``_read_admission_capture``)
    holds the very bytes handed to ``parse_admission_trace_bytes``. Parser exceptions propagate
    unchanged (type and message).
    """
    raw_capture = _read_admission_capture(
        runtime_cfg,
        campaign_dir,
        model_id=model_id,
        run_id=run_id,
        candidate_names=candidate_names,
    )
    events = parse_admission_trace_bytes(
        raw_capture["trace_bytes"],
        raw_capture["receipt_bytes"],
        request_id_prefix=request_id_prefix,
        target_request_ids=target_request_ids,
        client_requests=client_requests,
        source_label=raw_capture["source_path"],
    )
    return events, raw_capture


def _load_workload_bundles_from_cfg(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
    *,
    runtime_hooks: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    bundles, _ = _load_workload_bundles_and_dir_from_cfg(
        runtime_cfg, campaign_dir, runtime_hooks=runtime_hooks
    )
    return bundles


def _load_workload_bundles_and_dir_from_cfg(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
    *,
    runtime_hooks: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], Path | None]:
    """Load the prepared workload bundles and return the directory they were read from.

    The directory is None when the bundles came from an inline mapping or a JSON file, i.e.
    from no workload asset tree; ``_load_mix1_weights`` then has nothing to read.
    """
    import os

    from paper1.nvidia_workload import load_workload_bundles_from_dir

    wb_raw = runtime_cfg.get("workload_bundles")
    if isinstance(wb_raw, Mapping) and wb_raw:
        return dict(wb_raw), None
    for key in ("workload_bundles", "workload_bundles_path", "workload_dir", "asset_root"):
        val = runtime_cfg.get(key)
        if isinstance(val, (str, Path)) and str(val).strip():
            if campaign_dir is not None:
                p, _ = _resolve_campaign_confined_path(campaign_dir, val, label=key)
            else:
                p = Path(val)
            if p.is_dir():
                if os.path.lexists(p / "manifest.json"):
                    _load_verified_asset_manifest(p, runtime_hooks=runtime_hooks)
                loaded_dir = dict(load_workload_bundles_from_dir(p))
                if loaded_dir:
                    return loaded_dir, p
                prompts_jsonl = p / "prompts.jsonl"
                if prompts_jsonl.is_file() and not prompts_jsonl.is_symlink():
                    rows = [
                        json.loads(line)
                        for line in prompts_jsonl.read_text(encoding="utf-8").splitlines()
                        if line.strip()
                    ]
                    if rows:
                        return {"default": rows}, p
            elif p.is_file() and not p.is_symlink():
                loaded_json = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(loaded_json, Mapping) and loaded_json:
                    return dict(loaded_json), None
    if campaign_dir is not None and (
        (campaign_dir / "workload").is_dir() or (campaign_dir / "workload").is_symlink()
    ):
        default_wdir, _ = _resolve_campaign_confined_path(
            campaign_dir, "workload", label="workload_dir"
        )
        if os.path.lexists(default_wdir / "manifest.json"):
            _load_verified_asset_manifest(default_wdir, runtime_hooks=runtime_hooks)
        loaded_default = dict(load_workload_bundles_from_dir(default_wdir))
        if loaded_default:
            return loaded_default, default_wdir
        default_prompts_jsonl = default_wdir / "prompts.jsonl"
        if default_prompts_jsonl.is_file() and not default_prompts_jsonl.is_symlink():
            rows = [
                json.loads(line)
                for line in default_prompts_jsonl.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if rows:
                return {"default": rows}, default_wdir
    raise ValueError(
        "missing prepared workload_bundles in runtime config or campaign workload directory; "
        "refusing to fabricate synthetic prompts"
    )


def _load_bank_split(root: Path) -> dict[str, str] | None:
    """Prompt id -> split from ``<workloads dir>/prompt-bank-v2.jsonl`` (None when absent).

    Used by the campaign v4 CAP-CAL pool to cross-check the split label of each inventory row
    against the prompt bank (signed CAP-CAL decision C6).
    """
    root = Path(root)
    workloads_dir = root / "workloads"
    if not workloads_dir.is_dir():
        if (root / "workload" / "workloads").is_dir():
            workloads_dir = root / "workload" / "workloads"
        elif (root / "workload").is_dir():
            workloads_dir = root / "workload"
        else:
            workloads_dir = root
    bank = workloads_dir / "prompt-bank-v2.jsonl"
    if not bank.is_file() or bank.is_symlink():
        return None
    result: dict[str, str] = {}
    # Split on "\n" only: prompt texts are written raw (not ASCII-escaped) and may contain
    # U+2028, U+0085 and other characters that str.splitlines() treats as line ends.
    for line in bank.read_text(encoding="utf-8").split("\n"):
        if line.strip():
            row = json.loads(line)
            result[str(row["prompt_id"])] = str(row["split"])
    return result


def _load_mix1_weights(root: Path) -> dict[str, Any] | None:
    """Return the frozen MIX1 weights ``<workloads dir>/slice/mix1-weights.json`` or None.

    The workloads dir is resolved exactly as ``load_workload_bundles_from_dir`` does. The schema,
    the exact four MIX1 mark keys and per-mark sums (1 +/- 1e-9) are checked here; the bindings
    are cross-checked when the slice assets are built and verified.
    """
    import os

    root = Path(root)
    workloads_dir = root / "workloads"
    if not workloads_dir.is_dir():
        if (root / "workload" / "workloads").is_dir():
            workloads_dir = root / "workload" / "workloads"
        elif (root / "workload").is_dir():
            workloads_dir = root / "workload"
        else:
            workloads_dir = root
    path = workloads_dir / "slice" / "mix1-weights.json"
    if not os.path.lexists(path):
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path} must be a regular file")
    import math

    from paper1.nvidia_contract import V3_MIX1_MARKS  # a v3 slice artifact (ruling P4)

    body = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(body, dict)
        or body.get("schema_version") != "p1a-mix1-weights-v1"
        or not isinstance(body.get("marks"), dict)
    ):
        raise ValueError(f"{path}: expected a 'p1a-mix1-weights-v1' body with a 'marks' mapping")
    marks = body["marks"]
    expected = {f"{a}|{b}" for a, b in V3_MIX1_MARKS}
    if set(marks) != expected:
        raise ValueError(f"{path}: marks must be exactly {sorted(expected)}, got {sorted(marks)}")
    for key in sorted(expected):
        weights = marks[key]
        if not isinstance(weights, dict) or not weights or not all(
            isinstance(w, (int, float)) and not isinstance(w, bool) and math.isfinite(w) and w >= 0
            for w in weights.values()
        ):
            raise ValueError(f"{path}: mark {key} weights must be finite numbers >= 0")
        total = math.fsum(weights.values())
        if abs(total - 1.0) > 1e-9:
            raise ValueError(f"{path}: mark {key} weights sum to {total!r}, not 1 +/- 1e-9")
    return body


def _qualify_prompt_bundles(
    runtime_cfg: Mapping[str, Any], campaign_dir: Path | None = None
) -> dict[str, Any]:
    """The bundles qualify draws its prompts from: the run bundles, plus the labelled capacity-measurement
    bundles of a FINAL-only campaign v4 tree (record 1 of 2026-12-07 §9.1-9.2), keyed ``capacity:<run>``.

    ``_select_prompt_item`` then takes only the labelled bundles; the run bundles are unchanged, so no
    capacity prompt can enter a run.
    """
    from paper1.nvidia_workload import load_capacity_measurement_bundles

    bundles = _load_workload_bundles_from_cfg(runtime_cfg, campaign_dir)
    splits = {
        str(getattr(p, "split", "") or "").upper()
        for b in bundles.values() for p in (getattr(b, "prompts", None) or ())
    }
    if splits != {"FINAL"}:
        return bundles  # only a FINAL-only tree carries the labelled set
    _bundles, root = _load_workload_bundles_and_dir_from_cfg(runtime_cfg, campaign_dir)
    if root is None:
        return bundles
    capacity = load_capacity_measurement_bundles(root)
    if not capacity:
        return bundles
    return {**bundles, **{f"capacity:{run_id}": bundle for run_id, bundle in capacity.items()}}


def _select_prompt_item(
    bundles: Mapping[str, Any],
    *keys: str,
    idx: int = 0,
    default_in_tok: int = 64,
    default_out_max: int = 16,
    default_mode: str = "FIXED_LENGTH",
) -> dict[str, Any]:
    def _field(obj: Any, *names: str, default: Any = None) -> Any:
        if isinstance(obj, Mapping):
            for n in names:
                if n in obj and obj[n] is not None:
                    return obj[n]
            return default
        for n in names:
            val = getattr(obj, n, None)
            if val is not None:
                return val
        return default

    def _split_upper(obj: Any) -> str:
        return str(_field(obj, "split", default="") or "").strip().upper()

    saw_final = False

    def _non_final_seq(cand: Any) -> list[Any]:
        nonlocal saw_final
        if _split_upper(cand) == "FINAL":
            saw_final = True
            return []
        raw_seq: Sequence[Any] = ()
        if hasattr(cand, "prompts") and getattr(cand, "prompts", ()):
            raw_seq = getattr(cand, "prompts", ())
        elif isinstance(cand, Mapping):
            seq = cand.get("prompts")
            if isinstance(seq, Sequence) and not isinstance(seq, (str, bytes)) and len(seq) > 0:
                raw_seq = seq
            elif "prompt_text" in cand or "prompt" in cand:
                raw_seq = (cand,)
        elif isinstance(cand, Sequence) and not isinstance(cand, (str, bytes)) and len(cand) > 0:
            raw_seq = cand
        out: list[Any] = []
        for item in raw_seq:
            if _split_upper(item) == "FINAL":
                saw_final = True
                continue
            out.append(item)
        return out

    explicit_candidates: list[Any] = []
    for k in (*keys, "*", "default"):
        if k and k in bundles:
            explicit_candidates.append(bundles[k])
    if "prompts" in bundles or "warmup_prompts" in bundles:
        explicit_candidates.append(bundles)

    key_set = {str(k).strip() for k in keys if str(k).strip()}

    def _bundle_split_upper(cand: Any) -> str:
        sp = _split_upper(cand)
        if sp:
            return sp
        if hasattr(cand, "prompts") and getattr(cand, "prompts", ()):
            return _split_upper(getattr(cand, "prompts", ())[0])
        if isinstance(cand, Mapping):
            seq = cand.get("prompts")
            if isinstance(seq, Sequence) and not isinstance(seq, (str, bytes)) and len(seq) > 0:
                return _split_upper(seq[0])
        return ""

    def _bundle_sort_key(cand: Any) -> tuple[int, int, str]:
        cand_model = str(_field(cand, "model_id", default="") or "").strip()
        model_rank = 0 if (cand_model and cand_model in key_set) else 1
        sp = _bundle_split_upper(cand)
        split_rank = {"TRAIN": 0, "SELECTION": 1, "PILOT": 2, "": 2}.get(sp, 3)
        run_id = str(_field(cand, "run_id", default="") or "")
        return (model_rank, split_rank, run_id)

    fallback_candidates = sorted(bundles.values(), key=_bundle_sort_key)
    all_candidates = [*explicit_candidates, *fallback_candidates]
    # Record 1 of 2026-12-07 §9.2: when the bundles hold FINAL's labelled capacity-measurement set (a
    # FINAL-only campaign v4), qualify takes its prompts from that set only; FINAL rows stay refused below.
    from paper1.nvidia_workload import CAPACITY_MEASUREMENT_LABEL

    labelled = [c for c in all_candidates if _field(c, "label") == CAPACITY_MEASUREMENT_LABEL]
    if labelled:
        all_candidates = labelled

    target_in = int(default_in_tok)
    target_out = int(default_out_max)
    chosen: Any = None

    for cand in all_candidates:
        seq = _non_final_seq(cand)
        if not seq:
            continue
        in_matched = [
            it
            for it in seq
            if int(_field(it, "input_tokens", "expected_input_tokens", default=-1)) == target_in
        ]
        if in_matched:
            both_matched = [
                it
                for it in in_matched
                if int(
                    _field(
                        it,
                        "output_tokens_max",
                        "output_max_tokens",
                        "max_tokens",
                        default=-1,
                    )
                )
                == target_out
            ]
            pool = both_matched if both_matched else in_matched
            chosen = pool[idx % len(pool)]
            break

    if chosen is None:
        for cand in all_candidates:
            seq = _non_final_seq(cand)
            if seq:
                chosen = seq[idx % len(seq)]
                break

    if chosen is None:
        if saw_final:
            raise ValueError(
                "prepared workload_bundles only contain FINAL split prompts; "
                "refusing FINAL prompt selection"
            )
        raise ValueError("no prompt records found in prepared workload_bundles")

    prompt_text = _field(chosen, "prompt_text", "prompt")
    prompt_id = _field(chosen, "prompt_id", "id", default=f"bundle-prompt-{idx}")
    in_tok = _field(chosen, "input_tokens", "expected_input_tokens", default=default_in_tok)
    # The caller's (regime's) cap, never the chosen prompt's own cap: the A/B/C qualification
    # regimes keep their caps under the uniform-cap amendment A1 (ruling P4, 2026-11-25).
    out_max = target_out
    gen_mode = _field(chosen, "generation_mode", "length_mode", default=default_mode)
    if not isinstance(prompt_text, str) or not prompt_text.strip():
        raise ValueError("prepared workload prompt item has empty prompt_text")
    return {
        "prompt_id": str(prompt_id).strip(),
        "prompt_text": prompt_text,
        "input_tokens": int(in_tok),
        "output_tokens_max": int(out_max),
        "generation_mode": str(getattr(gen_mode, "value", gen_mode)),
    }


def _read_condition_b_events_from_disk(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
    *,
    model_id: str,
    regime_id: str,
    block_index: int,
    target_request_ids: set[str],
    client_requests: Sequence[Any] | None = None,
) -> tuple[Any, ...]:
    from paper1.nvidia_runtime import (
        _canonical_request_id_candidates,
        reconcile_admission_events_and_requests,
    )
    from paper1.vllm_admission import VllmAdmissionCollector

    def _match_b_events(evs: Sequence[Any]) -> tuple[Any, ...]:
        reconciled, _ = reconcile_admission_events_and_requests(evs, client_requests)
        matched_list: list[Any] = []
        for ev in reconciled:
            cands = (
                str(getattr(ev, "request_id", "") or ""),
                *_canonical_request_id_candidates(getattr(ev, "external_request_id", None)),
                *_canonical_request_id_candidates(getattr(ev, "engine_request_id", None)),
            )
            if any(c in target_request_ids for c in cands if c):
                matched_list.append(ev)
        return tuple(matched_list)

    b_candidates: list[Path] = []
    raw_b_path = runtime_cfg.get("b_admission_log_path")
    if isinstance(raw_b_path, (str, Path)) and str(raw_b_path).strip():
        b_candidates.append(Path(raw_b_path))
    for dir_key in ("b_admission_log_dir", "c_admission_log_dir", "admission_log_dir"):
        raw_dir = runtime_cfg.get(dir_key)
        if isinstance(raw_dir, (str, Path)) and str(raw_dir).strip():
            d_path = Path(raw_dir)
            for name in (
                f"overhead-{model_id}-{regime_id}-b{block_index}-B.jsonl",
                f"qual-{model_id}-{regime_id}-B-b{block_index}.jsonl",
                "condition-b.jsonl",
            ):
                b_candidates.append(d_path / name)
    if campaign_dir is not None:
        d_path = campaign_dir / "logs" / "admission"
        for name in (
            f"overhead-{model_id}-{regime_id}-b{block_index}-B.jsonl",
            f"qual-{model_id}-{regime_id}-B-b{block_index}.jsonl",
            "condition-b.jsonl",
        ):
            b_candidates.append(d_path / name)

    for cand in b_candidates:
        if cand.is_file() and not cand.is_symlink():
            evs = VllmAdmissionCollector.read_jsonl_events(cand, allow_incomplete=True)
            matched = _match_b_events(evs)
            if matched or evs:
                return matched if matched else tuple(evs)
            non_empty_lines = [
                ln for ln in cand.read_text(encoding="utf-8").splitlines() if ln.strip()
            ]
            if non_empty_lines:
                return tuple(non_empty_lines)

    try:
        shared_path = _resolve_admission_log_path(runtime_cfg, campaign_dir, model_id=model_id)
        if shared_path.is_file() and not shared_path.is_symlink():
            evs = VllmAdmissionCollector.read_jsonl_events(shared_path, allow_incomplete=True)
            return _match_b_events(evs)
    except ValueError:
        pass
    return ()


def _build_production_qualify_probes(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
) -> tuple[Any, Any, Any] | None:
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import suppress

    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.nvidia_qualification import (
        MEASURED_REQUESTS_PER_CONDITION,
        OVERHEAD_REGIMES,
        SETUP_REQUESTS_PER_CONDITION,
        ProbeMeasurement,
    )
    from paper1.nvidia_runtime import _extract_api_durations
    from paper1.records import GenerationMode, RequestStatus
    from paper1.vllm_admission import (
        GenerationMode as AdmGenerationMode,
    )
    from paper1.vllm_admission import (
        RequestRow,
    )
    from paper1.vllm_admission import (
        RequestStatus as AdmRequestStatus,
    )
    from paper1.workload import RequestSpec

    # Up-front health checks removed to support sequential single-GPU execution.
    # Health is verified dynamically in _overhead_probe upon condition activation.

    regime_table = {r_id: (in_t, out_t, conc) for r_id, in_t, out_t, conc in OVERHEAD_REGIMES}
    shared_pool = ThreadPoolExecutor(max_workers=32)

    def _run_spec(
        backend: OpenAIStreamingBackend,
        spec: RequestSpec,
        barrier: threading.Barrier | None = None,
        released_evt: threading.Event | None = None,
    ) -> Any:
        if barrier is not None:
            with suppress(threading.BrokenBarrierError):
                barrier.wait()

        async def _coro() -> Any:
            task = asyncio.create_task(backend.generate(spec))
            await asyncio.sleep(0)
            if released_evt is not None:
                released_evt.set()
            return await task

        return asyncio.run(_coro())

    def _overhead_probe(
        model_id: str,
        regime_id: str,
        block_index: int,
        condition: str,
    ) -> ProbeMeasurement:
        b_url = _resolve_model_base_url(runtime_cfg, model_id, condition=condition)
        if not b_url:
            raise ValueError(f"missing base_url for {model_id} condition {condition}")
        if not _check_http_health(b_url):
            raise RuntimeError(f"Server at {b_url} for {model_id} condition {condition} is not healthy")
        a_manifest, b_manifest, c_manifest = _resolve_source_manifests_from_cfg(
            runtime_cfg, campaign_dir
        )
        bundles = _qualify_prompt_bundles(runtime_cfg, campaign_dir)
        reg_in_tok, reg_out_max, _reg_conc = regime_table.get(
            regime_id, (256, 128, 4)
        )
        setup_count = int(
            runtime_cfg.get("overhead_setup_attempts", SETUP_REQUESTS_PER_CONDITION)
        )
        measured_count = int(
            runtime_cfg.get("overhead_measured_attempts", MEASURED_REQUESTS_PER_CONDITION)
        )
        seed = 11 + int(block_index)
        clock_domain_id = str(runtime_cfg.get("clock_domain_id") or "").strip()
        if not clock_domain_id:
            raise ValueError("missing clock_domain_id in qualification probe")
        client_clock_id = _resolve_explicit_client_clock_domain_id(runtime_cfg)

        backend = OpenAIStreamingBackend.from_generation_contract(
            base_url=b_url,
            model=model_id,
            contract=runtime_cfg.get("generation_contract", {}),
            seed=seed,
            use_http_sse=True,
            timeout_s=float(runtime_cfg.get("request_timeout_s", 15.0)),
        )

        setup_reqs: list[dict[str, Any]] = []
        setup_specs_and_meta: list[tuple[RequestSpec, dict[str, Any], float]] = []
        for i in range(setup_count):
            p_item = _select_prompt_item(
                bundles,
                f"qual-{model_id}-{regime_id}",
                model_id,
                idx=i,
                default_in_tok=reg_in_tok,
                default_out_max=reg_out_max,
                default_mode="FIXED_LENGTH",
            )
            sched_off = round(i * 0.01, 6)
            spec = RequestSpec(
                request_id=f"qual-{model_id}-{regime_id}-{condition}-b{block_index}-s{i}",
                prompt=str(p_item["prompt_text"]),
                expected_input_tokens=int(reg_in_tok),
                output_tokens_max=int(reg_out_max),
                generation_mode=GenerationMode.FIXED_LENGTH,
                temperature=0.0,
                deadline_ms=15000.0,
            )
            setup_specs_and_meta.append((spec, p_item, sched_off))

        setup_results = [
            _run_spec(backend, item[0]) for item in setup_specs_and_meta
        ]
        for (spec, p_item, sched_off), b_res in zip(
            setup_specs_and_meta, setup_results, strict=True
        ):
            if b_res.request_status is not RequestStatus.COMPLETED:
                raise ValueError(
                    f"live qualification setup stream failed for {spec.request_id}: "
                    f"{b_res.request_status} ({b_res.error_type})"
                )
            setup_reqs.append(
                {
                    "request_id": spec.request_id,
                    "prompt_id": f"{p_item['prompt_id']}-{regime_id}-b{block_index}-s{len(setup_reqs)}",
                    "input_tokens": int(reg_in_tok),
                    "generation_mode": "FIXED_LENGTH",
                    "scheduled_offset_s": sched_off,
                    "status": "ok",
                    "completed": True,
                    "output_tokens_max": int(reg_out_max),
                    "output_tokens_actual": (
                        int(b_res.output_tokens_actual)
                        if b_res.output_tokens_actual is not None
                        else None
                    ),
                    "finish_reason": (
                        str(b_res.finish_reason)
                        if b_res.finish_reason is not None
                        else None
                    ),
                }
            )

        prom_after_setup = _fetch_prometheus_metrics(b_url)
        if not prom_after_setup["drained"]:
            raise ValueError(
                f"server not drained after qualification setup for {model_id} {regime_id} b{block_index}"
            )

        measured_specs_and_meta: list[tuple[RequestSpec, dict[str, Any], float]] = []
        schedule_offsets: list[float] = []
        for i in range(measured_count):
            p_item = _select_prompt_item(
                bundles,
                f"qual-{model_id}-{regime_id}",
                model_id,
                idx=setup_count + i,
                default_in_tok=reg_in_tok,
                default_out_max=reg_out_max,
                default_mode="FIXED_LENGTH",
            )
            sched_off = round((i // max(1, _reg_conc)) * 0.05, 6)
            schedule_offsets.append(sched_off)
            spec = RequestSpec(
                request_id=f"qual-{model_id}-{regime_id}-{condition}-b{block_index}-m{i}",
                prompt=str(p_item["prompt_text"]),
                expected_input_tokens=int(reg_in_tok),
                output_tokens_max=int(reg_out_max),
                generation_mode=GenerationMode.FIXED_LENGTH,
                temperature=0.0,
                deadline_ms=15000.0,
            )
            measured_specs_and_meta.append((spec, p_item, sched_off))

        measured_results: list[Any] = []
        metrics_queued_active = False
        wave_step = max(1, int(_reg_conc))
        for w_start in range(0, len(measured_specs_and_meta), wave_step):
            if w_start > 0:
                prom_between = _fetch_prometheus_metrics(b_url)
                if not prom_between["drained"]:
                    raise ValueError(
                        f"server not drained between measured bursts for {model_id} {regime_id} b{block_index}"
                    )
            wave_items = measured_specs_and_meta[w_start : w_start + wave_step]
            wave_size = len(wave_items)
            wave_barrier = (
                threading.Barrier(wave_size, timeout=0.5) if wave_size > 1 else None
            )
            released_evt = threading.Event() if w_start == 0 else None
            wave_futs = [
                shared_pool.submit(
                    _run_spec,
                    backend,
                    item[0],
                    wave_barrier,
                    released_evt if idx == 0 else None,
                )
                for idx, item in enumerate(wave_items)
            ]
            if released_evt is not None:
                released_evt.wait(timeout=0.5)
                for _poll_try in range(3):
                    prom_mid = _fetch_prometheus_metrics(b_url)
                    if int(prom_mid.get("waiting", 0)) > 0 and int(prom_mid.get("running", 0)) > 0:
                        metrics_queued_active = True
                        break
                    if wave_size <= 1 or all(f.done() for f in wave_futs):
                        break
                    time.sleep(0.002)
            measured_results.extend(f.result() for f in wave_futs)

        measured_reqs: list[dict[str, Any]] = []
        for i, ((spec, p_item, sched_off), b_res) in enumerate(
            zip(measured_specs_and_meta, measured_results, strict=True)
        ):
            if b_res.request_status is not RequestStatus.COMPLETED:
                raise ValueError(
                    f"live qualification measured stream failed for {spec.request_id}: "
                    f"{b_res.request_status} ({b_res.error_type})"
                )
            raw_m = dict(b_res.raw_metrics) if isinstance(b_res.raw_metrics, Mapping) else {}
            send_ns = int(b_res.client_send_ns)
            recv_ns = max(send_ns + 1000, int(b_res.client_received_ns or (send_ns + 1000)))
            api_q, api_ttft, api_dec, e2e_ms = _extract_api_durations(
                {"raw_metrics": raw_m},
                client_send_ns=send_ns,
                client_received_ns=recv_ns,
            )
            # vLLM 0.25.0 metrics carry no end-to-end time and no ids (T12, note M2): the response id is
            # the observed chunk id, the engine id a placeholder the admission join replaces, and the
            # makespan comes from client timestamps (nvidia_qualification live-probe evaluation).
            resp_id = backend.get_observed_response_id(spec.request_id) or f"chatcmpl-{spec.request_id}"
            eng_id = f"eng-{spec.request_id}"
            measured_reqs.append(
                {
                    "request_id": spec.request_id,
                    "response_id": resp_id,
                    "engine_request_id": eng_id,
                    "prompt_id": f"{p_item['prompt_id']}-{regime_id}-b{block_index}-m{i}",
                    "input_tokens": int(reg_in_tok),
                    "generation_mode": "FIXED_LENGTH",
                    "scheduled_offset_s": sched_off,
                    "status": "ok",
                    "completed": True,
                    "output_tokens_max": int(reg_out_max),
                    "output_tokens_actual": (
                        int(b_res.output_tokens_actual)
                        if b_res.output_tokens_actual is not None
                        else None
                    ),
                    "finish_reason": (
                        str(b_res.finish_reason)
                        if b_res.finish_reason is not None
                        else None
                    ),
                    "send_start_ns": send_ns,
                    "client_send_ns": send_ns,
                    "client_received_ns": recv_ns,
                    "client_clock_domain_id": client_clock_id,
                    "client_latency_ms": float(
                        e2e_ms if e2e_ms is not None else (recv_ns - send_ns) / 1_000_000.0
                    ),
                    "api_queue_ms": api_q,
                    "api_ttft_after_schedule_ms": api_ttft,
                    "api_decode_ms": api_dec,
                    "frontend_e2e_wall_ms": e2e_ms,
                }
            )

        prom = _fetch_prometheus_metrics(b_url)
        if not prom["drained"]:
            raise ValueError(f"server not drained after qualification probe {model_id} {regime_id}")

        makespan_ms: float | None = None  # from client timestamps downstream (note M2)

        target_ids = {str(r["request_id"]) for r in measured_reqs}
        if condition == "C":
            adm_events = _read_admission_events_from_disk(
                runtime_cfg,
                campaign_dir,
                model_id=model_id,
                candidate_names=(
                    f"overhead-{model_id}-{regime_id}-b{block_index}-C.jsonl",
                    f"qual-{model_id}-{regime_id}-C-b{block_index}.jsonl",
                ),
                target_request_ids=target_ids,
                client_requests=measured_reqs,
            )
            adm_cfg = _build_admission_config_from_cfg(
                runtime_cfg, clock_domain_id, campaign_dir
            )
        elif condition == "B":
            adm_events = _read_condition_b_events_from_disk(
                runtime_cfg,
                campaign_dir,
                model_id=model_id,
                regime_id=regime_id,
                block_index=block_index,
                target_request_ids=target_ids | {str(r["request_id"]) for r in setup_reqs},
                client_requests=[*setup_reqs, *measured_reqs],
            )
            adm_cfg = None
        else:
            adm_events, adm_cfg = (), None

        return ProbeMeasurement(
            model_id=model_id,
            regime_id=regime_id,
            block_index=block_index,
            condition=condition,
            setup_requests=setup_reqs,
            measured_requests=measured_reqs,
            admission_events=adm_events,
            admission_config=adm_cfg,
            a_source_manifest=a_manifest,
            b_source_manifest=b_manifest,
            c_source_manifest=c_manifest,
            measured_makespan_ms=makespan_ms,
            overlap_observed=None,
            queued_while_active_observed=(
                metrics_queued_active
                if condition != "C"
                else (True if metrics_queued_active else None)
            ),
            seed=seed,
            schedule_offsets_s=tuple(schedule_offsets),
        )

    def _e0_probe(model_id: str) -> list[dict[str, Any]]:
        b_url = _resolve_model_base_url(runtime_cfg, model_id)
        if not b_url:
            raise ValueError(f"missing base_url for {model_id}")
        _resolve_source_manifests_from_cfg(runtime_cfg, campaign_dir)
        bundles = _qualify_prompt_bundles(runtime_cfg, campaign_dir)
        e0_count = max(2, int(runtime_cfg.get("e0_requests", 4)))
        backend = OpenAIStreamingBackend.from_generation_contract(
            base_url=b_url,
            model=model_id,
            contract=runtime_cfg.get("generation_contract", {}),
            seed=11,
            use_http_sse=True,
            timeout_s=float(runtime_cfg.get("request_timeout_s", 15.0)),
        )
        e0_results: list[dict[str, Any]] = []
        for idx in range(e0_count):
            is_fixed = idx % 2 == 0
            out_max = 16 if is_fixed else 32
            mode_enum = GenerationMode.FIXED_LENGTH if is_fixed else GenerationMode.NATURAL_EOS
            p_item = _select_prompt_item(
                bundles,
                f"e0-{model_id}",
                model_id,
                idx=idx,
                default_in_tok=64,
                default_out_max=out_max,
                default_mode=mode_enum.value,
            )
            spec = RequestSpec(
                request_id=f"e0-{'fixed' if is_fixed else 'nat'}-{model_id}-{idx}",
                prompt=str(p_item["prompt_text"]),
                expected_input_tokens=int(p_item["input_tokens"]),
                output_tokens_max=out_max,
                generation_mode=mode_enum,
                temperature=0.0,
                deadline_ms=15000.0,
            )
            res = asyncio.run(backend.generate(spec))
            if res.request_status is not RequestStatus.COMPLETED:
                raise ValueError(f"E0 live probe failed for {model_id} on {spec.request_id}")
            e0_results.append(
                {
                    "request_id": spec.request_id,
                    "completed": True,
                    "http_error": False,
                    "output_tokens_actual": int(res.output_tokens_actual or 0),
                    "finish_reason": res.finish_reason,
                }
            )
        prom = _fetch_prometheus_metrics(b_url)
        if not prom["drained"]:
            raise ValueError(f"server not drained after E0 probe for {model_id}")
        return e0_results

    def _state_probe(model_id: str) -> tuple[tuple[Any, ...], tuple[RequestRow, ...], Any]:
        b_url = _resolve_model_base_url(runtime_cfg, model_id, condition="C")
        if not b_url:
            raise ValueError(f"missing base_url for {model_id}")
        clock_domain_id = str(runtime_cfg.get("clock_domain_id") or "").strip()
        if not clock_domain_id:
            raise ValueError("missing clock_domain_id for state_probe")
        adm_cfg = _build_admission_config_from_cfg(
            runtime_cfg, clock_domain_id, campaign_dir
        )
        bundles = _qualify_prompt_bundles(runtime_cfg, campaign_dir)
        state_count = max(2, int(runtime_cfg.get("state_probe_requests", 2)))
        backend = OpenAIStreamingBackend.from_generation_contract(
            base_url=b_url,
            model=model_id,
            contract=runtime_cfg.get("generation_contract", {}),
            seed=11,
            use_http_sse=True,
            timeout_s=float(runtime_cfg.get("request_timeout_s", 15.0)),
        )
        specs: list[RequestSpec] = []
        for idx in range(state_count):
            p_item = _select_prompt_item(
                bundles,
                f"state-{model_id}",
                model_id,
                idx=idx,
                default_in_tok=64,
                default_out_max=16,
            )
            specs.append(
                RequestSpec(
                    request_id=f"state-req-{model_id}-{idx}",
                    prompt=str(p_item["prompt_text"]),
                    expected_input_tokens=int(p_item["input_tokens"]),
                    output_tokens_max=16,
                    generation_mode=GenerationMode.FIXED_LENGTH,
                    temperature=0.0,
                    deadline_ms=15000.0,
                )
            )
        results: list[Any] = []
        for s_start in range(0, len(specs), 32):
            s_wave = specs[s_start : s_start + 32]
            s_barrier = (
                threading.Barrier(len(s_wave), timeout=0.5) if len(s_wave) > 1 else None
            )
            s_futs = [
                shared_pool.submit(_run_spec, backend, s_spec, s_barrier)
                for s_spec in s_wave
            ]
            results.extend(sf.result() for sf in s_futs)

        prom = _fetch_prometheus_metrics(b_url)
        if not prom["drained"]:
            raise ValueError("server not drained during state_probe")
        client_clock_id = _resolve_explicit_client_clock_domain_id(runtime_cfg)
        built_rows: list[RequestRow] = []
        for spec, res in zip(specs, results, strict=True):
            if res.request_status is not RequestStatus.COMPLETED:
                raise ValueError(f"state probe failed for {model_id} on {spec.request_id}")
            raw_m = dict(res.raw_metrics) if isinstance(res.raw_metrics, Mapping) else {}
            send_ns = int(res.client_send_ns)
            recv_ns = max(send_ns + 1000, int(res.client_received_ns or (send_ns + 1000)))
            api_q, api_ttft, api_dec, e2e_ms = _extract_api_durations(
                {"raw_metrics": raw_m},
                client_send_ns=send_ns,
                client_received_ns=recv_ns,
            )
            resp_id = backend.get_observed_response_id(spec.request_id) or f"state-chatcmpl-{spec.request_id}"
            eng_id = f"eng-{spec.request_id}"  # replaced from the trace by the admission join (note M2)
            built_rows.append(
                RequestRow(
                    request_id=spec.request_id,
                    response_id=resp_id,
                    engine_request_id=eng_id,
                    generation_mode=AdmGenerationMode.FIXED_LENGTH,
                    output_tokens_max=16,
                    output_tokens_actual=(
                        int(res.output_tokens_actual)
                        if res.output_tokens_actual is not None
                        else None
                    ),
                    request_status=AdmRequestStatus.COMPLETED,
                    finish_reason=(
                        str(res.finish_reason)
                        if res.finish_reason is not None
                        else None
                    ),
                    client_send_ns=send_ns,
                    client_clock_domain_id=client_clock_id,
                    api_queue_ms=api_q,
                    api_ttft_after_schedule_ms=api_ttft,
                    api_decode_ms=api_dec,
                    frontend_e2e_wall_ms=e2e_ms,
                )
            )
        events = _read_admission_events_from_disk(
            runtime_cfg,
            campaign_dir,
            model_id=model_id,
            candidate_names=(f"state-{model_id}.jsonl",),
            target_request_ids={s.request_id for s in specs},
            client_requests=built_rows,
        )
        return events, tuple(built_rows), adm_cfg

    return _overhead_probe, _e0_probe, _state_probe


class _LiveCapProbe:
    """Live CAP-CAL runner: closed-loop C16 R0 and open-loop Poisson window probes.

    All calibration traffic uses the construct-valid MIX1 / NATURAL_EOS / non-FINAL prompt
    pool resolved by ``select_cap_cal_prompt_pool`` so that ``lambda_cap_hat`` normalises the
    same workload that the open-loop cells execute.
    """

    def __init__(
        self,
        model_name: str,
        base_url: str,
        *,
        runtime_cfg: Mapping[str, Any] | None = None,
        campaign_dir: Path | None = None,
        tokenizer_equivalent: Any = None,
        label_free_campaign_id: str | None = None,
        poisson_window_s: float = 120.0,
        poisson_subwindow_s: float = 30.0,
    ) -> None:
        self._model = model_name
        # Window of run_poisson_probe when the runtime-config does not set it: the v1-v3 CAP-CAL
        # 120 s / 30 s, or the v4 check probe's 480 s / 120 s (X1), given by the builder.
        self.poisson_window_s = float(poisson_window_s)
        self.poisson_subwindow_s = float(poisson_subwindow_s)
        self._base_url = base_url
        self._runtime_cfg = dict(runtime_cfg) if runtime_cfg is not None else {}
        self._campaign_dir = campaign_dir
        self._tokenizer_equivalent = tokenizer_equivalent
        # Campaign v4 (schema 1.3.0): the label-free pool rule of the signed CAP-CAL decisions.
        self._label_free_campaign_id = label_free_campaign_id
        # Realised mark counts of every replayed segment (R0, each probe, DEADLINE-CAL); C3.
        self.replayed_segments: list[dict[str, Any]] = []
        self._measured_r0: float | None = None
        self._prompt_pool: tuple[dict[str, Any], ...] | None = None
        self.workload_fingerprint: dict[str, Any] | None = None
        self.last_r0_evidence: dict[str, Any] | None = None
        self.last_scheduled_offsets_s: tuple[float, ...] = ()
        self.last_dispatch_offsets_s: tuple[float | None, ...] = ()
        self.last_submit_offsets_s: tuple[float | None, ...] = ()
        self.last_peak_in_flight: int = 0
        # Ruling P19: the observation of the last probe, set before its drain wait, so that a probe
        # that then raises (server not drained) is still recorded with what it measured.
        self.last_probe_observation: ProbeObservation | None = None

    def set_base_url(self, base_url: str) -> None:
        self._base_url = str(base_url)

    def prompt_pool(self) -> tuple[dict[str, Any], ...]:
        """Resolve (once) the CAP-CAL prompt pool and record its workload fingerprint."""
        from paper1.nvidia_calibration import (
            select_cap_cal_prompt_pool,
            select_cap_cal_prompt_pool_label_free,
        )

        if self._prompt_pool is None and self._label_free_campaign_id is not None:
            bundles, root = _load_workload_bundles_and_dir_from_cfg(
                self._runtime_cfg, self._campaign_dir
            )
            pool, fingerprint = select_cap_cal_prompt_pool_label_free(
                bundles,
                self._model,
                campaign_id=self._label_free_campaign_id,
                bank_split=_load_bank_split(root) if root is not None else None,
            )
            self._prompt_pool = pool
            self.workload_fingerprint = fingerprint
        if self._prompt_pool is None:
            bundles, root = _load_workload_bundles_and_dir_from_cfg(
                self._runtime_cfg, self._campaign_dir
            )
            pool, fingerprint = select_cap_cal_prompt_pool(
                bundles,
                self._model,
                tokenizer_equivalent=self._tokenizer_equivalent,
                mix1_weights=_load_mix1_weights(root) if root is not None else None,
            )
            self._prompt_pool = pool
            self.workload_fingerprint = fingerprint
        return self._prompt_pool

    def record_replayed_segment(self, kind: str, requests: int, **extra: Any) -> None:
        """Record the mark counts of the first ``requests`` rows of the pool (label-free only)."""
        from paper1.nvidia_calibration import replayed_mark_counts

        if self._label_free_campaign_id is None:
            return
        self.replayed_segments.append(
            {
                "kind": kind,
                "requests": int(requests),
                "mark_counts": replayed_mark_counts(self.prompt_pool(), int(requests)),
                **extra,
            }
        )

    def _request_spec(self, request_id: str, idx: int) -> Any:
        from paper1.nvidia_calibration import resolve_calibration_request_timeout_s
        from paper1.records import GenerationMode
        from paper1.workload import RequestSpec

        pool = self.prompt_pool()
        item = pool[idx % len(pool)]
        return RequestSpec(
            request_id=request_id,
            prompt=str(item["prompt_text"]),
            expected_input_tokens=int(item["input_tokens"]),
            output_tokens_max=int(item["output_tokens_max"]),
            generation_mode=GenerationMode.NATURAL_EOS,
            temperature=0.0,
            deadline_ms=1000.0 * resolve_calibration_request_timeout_s(self._runtime_cfg),
        )

    def _backend(self, seed: int) -> Any:
        from paper1.backends.openai_stream import OpenAIStreamingBackend
        from paper1.nvidia_calibration import resolve_calibration_request_timeout_s

        return OpenAIStreamingBackend.from_generation_contract(
            base_url=self._base_url,
            model=self._model,
            contract=self._runtime_cfg.get("generation_contract", {}),
            seed=seed,
            use_http_sse=True,
            timeout_s=resolve_calibration_request_timeout_s(self._runtime_cfg),
        )

    def measure_closed_loop_r0(self) -> float:
        """Measure R0 as closed-loop C16 completions/s after warm-up (runbook section 9)."""
        import asyncio
        import math
        import time

        from paper1.nvidia_calibration import (
            R0_CLOSED_LOOP_CONCURRENCY,
            R0_WARMUP_SECONDS,
            R0_WINDOW_SECONDS,
            measure_closed_loop_throughput,
        )
        from paper1.records import RequestStatus

        runtime_cfg = self._runtime_cfg
        concurrency = int(runtime_cfg.get("r0_concurrency", R0_CLOSED_LOOP_CONCURRENCY))
        warmup_s = float(runtime_cfg.get("r0_warmup_s", R0_WARMUP_SECONDS))
        window_s = float(runtime_cfg.get("r0_window_s", R0_WINDOW_SECONDS))
        # Only an explicit smoke-test ceiling may truncate the closed-loop window; legacy
        # sequential-R0 keys (r0_requests, r0_probe_requests, r0_attempts) are ignored.
        raw_cap = (
            int(runtime_cfg["r0_max_requests"])
            if runtime_cfg.get("r0_max_requests") is not None
            else None
        )
        self.prompt_pool()
        backend = self._backend(seed=101)

        def _run_one(idx: int) -> bool:
            spec = self._request_spec(f"r0-{self._model}-{idx}", idx)
            res = asyncio.run(backend.generate(spec))
            if res.request_status is not RequestStatus.COMPLETED:
                raise ValueError(f"R0 live stream probe failed for {self._model}")
            return True

        thr = measure_closed_loop_throughput(
            _run_one,
            concurrency=concurrency,
            warmup_seconds=warmup_s,
            window_seconds=window_s,
            max_requests=raw_cap,
        )

        drained = False
        drain_timeout_s = float(runtime_cfg.get("r0_drain_timeout_s", runtime_cfg.get("drain_timeout_s", 10.0)))
        max_drain_attempts = max(1, math.ceil(drain_timeout_s / 0.5))
        for attempt in range(max_drain_attempts):
            prom = _fetch_prometheus_metrics(self._base_url)
            if prom.get("drained", False):
                drained = True
                break
            if attempt + 1 < max_drain_attempts:
                time.sleep(0.5)
        if not drained:
            raise ValueError(f"server not drained after R0 probe for {self._model}")

        self.last_r0_evidence = {
            "method": "CLOSED_LOOP",
            "concurrency": thr.concurrency,
            "warmup_seconds": thr.warmup_seconds,
            "window_seconds": thr.window_seconds,
            "issued_requests": thr.issued_requests,
            "completed_requests": thr.completed_requests,
            "completed_in_window": thr.completed_in_window,
            "measured_seconds": thr.measured_seconds,
            "peak_in_flight": thr.peak_in_flight,
            "truncated_by_max_requests": thr.truncated_by_max_requests,
            "r0_rps": thr.throughput_rps,
        }
        self.record_replayed_segment("R0", int(thr.issued_requests))
        self._measured_r0 = float(thr.throughput_rps)
        return self._measured_r0

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        import asyncio
        import math
        import random
        import threading
        import time

        from paper1.nvidia_calibration import (
            PilotRunEvidence,
            _probe_observation_from_raw_evidence,
            dispatch_scheduled_requests,
            resolve_calibration_outstanding_cap,
        )
        from paper1.records import RequestStatus

        self.last_probe_observation = None
        runtime_cfg = self._runtime_cfg
        window_s = float(
            runtime_cfg.get(
                "poisson_window_duration_s",
                runtime_cfg.get("poisson_window_seconds", self.poisson_window_s),
            )
        )
        eff_window_s = window_s if window_s > 0.0 else self.poisson_window_s
        subwindow_s = float(runtime_cfg.get("poisson_subwindow_seconds", self.poisson_subwindow_s))
        probe_seed = int(runtime_cfg.get("poisson_probe_seed", 101))
        rng = random.Random(probe_seed)
        eff_rate = float(rate_rps)

        scheduled_offsets_s: list[float] = []
        if "poisson_probe_requests" in runtime_cfg:
            probe_req_count = max(0, int(runtime_cfg["poisson_probe_requests"]))
            dispatch_duration_s = float(
                runtime_cfg.get("poisson_dispatch_duration_s", 0.0)
            )
            if probe_req_count > 0:
                draw_rate = eff_rate if eff_rate > 0.0 else (probe_req_count / eff_window_s)
                acc = 0.0
                for _ in range(probe_req_count):
                    acc += rng.expovariate(draw_rate)
                    scheduled_offsets_s.append(acc)
        else:
            dispatch_duration_s = float(
                runtime_cfg.get(
                    "poisson_dispatch_duration_s",
                    eff_window_s,
                )
            )
            if eff_rate > 0.0:
                t_cum = 0.0
                while True:
                    dt = rng.expovariate(eff_rate)
                    t_cum += dt
                    if t_cum >= eff_window_s:
                        break
                    scheduled_offsets_s.append(t_cum)

        self.last_scheduled_offsets_s = tuple(scheduled_offsets_s)
        if scheduled_offsets_s:
            self.prompt_pool()
        self.record_replayed_segment("PROBE", len(scheduled_offsets_s), rate_rps=float(rate_rps))
        backend = self._backend(seed=probe_seed)
        specs_and_sched = [
            (self._request_spec(f"cap-{self._model}-{rate_rps:.3f}-{idx}", idx), sched_s)
            for idx, sched_s in enumerate(scheduled_offsets_s)
        ]

        time_scale = (
            (dispatch_duration_s / eff_window_s)
            if dispatch_duration_s > 0.0 and eff_window_s > 0.0
            else 0.0
        )
        t0 = time.perf_counter()

        sample_count = max(
            int(window_s),
            int(runtime_cfg.get("poisson_telemetry_samples", int(window_s))),
        )
        telemetry_samples: list[dict[str, Any]] = []
        sample_interval_s = (
            dispatch_duration_s / float(sample_count)
            if dispatch_duration_s > 0.0
            else 0.0
        )

        def _sample_metrics_loop() -> None:
            for s_idx in range(sample_count):
                if sample_interval_s > 0.0:
                    target_t = t0 + (s_idx + 0.5) * sample_interval_s
                    sleep_s = target_t - time.perf_counter()
                    if sleep_s > 0.0:
                        time.sleep(sleep_s)
                m_snap = _fetch_prometheus_metrics(self._base_url)
                t_s = (s_idx + 0.5) * (window_s / float(sample_count))
                q_val = float(m_snap.get("waiting", 0.0))
                r_val = float(m_snap.get("running", 0.0))
                kv_raw = m_snap.get(VLLM_KV_CACHE_USAGE_METRIC)
                kv_val = None if kv_raw is None else float(kv_raw)
                telemetry_samples.append(
                    {
                        "elapsed_s": t_s,
                        "waiting": q_val,
                        "running": r_val,
                        "queue_depth": q_val,
                        "kv_cache_usage_perc": kv_val,
                    }
                )

        sampler_thread = threading.Thread(target=_sample_metrics_loop, daemon=True)
        sampler_thread.start()

        outcome = dispatch_scheduled_requests(
            lambda spec: asyncio.run(backend.generate(spec)),
            specs_and_sched,
            time_scale=time_scale,
            outstanding_cap=resolve_calibration_outstanding_cap(runtime_cfg),
        )
        sampler_thread.join(timeout=max(5.0, dispatch_duration_s + 5.0))
        self.last_dispatch_offsets_s = outcome.raw_wall_offsets_s
        self.last_submit_offsets_s = outcome.submit_wall_offsets_s
        self.last_peak_in_flight = outcome.peak_in_flight

        submit_offsets = outcome.submit_wall_offsets_s or (None,) * len(specs_and_sched)
        req_records: list[dict[str, Any]] = []
        for (spec, sched_s), res, actual_send_s, submit_wall_s in zip(
            specs_and_sched,
            outcome.results,
            outcome.actual_send_offsets_s,
            submit_offsets,
            strict=True,
        ):
            if res is None:
                req_records.append(
                    {
                        "request_id": spec.request_id,
                        "completed": False,
                        "http_error": False,
                        "status": "unsent_generator_cap",
                        "scheduled_offset_s": sched_s,
                    }
                )
                continue
            ok = res.request_status is RequestStatus.COMPLETED
            req_records.append(
                {
                    "request_id": spec.request_id,
                    "completed": ok,
                    "http_error": res.request_status is RequestStatus.HTTP_ERROR,
                    "status": "ok" if ok else "error",
                    "scheduled_offset_s": sched_s,
                    "send_start_s": actual_send_s,
                    "submit_wall_s": submit_wall_s,
                }
            )

        evidence = PilotRunEvidence(
            stage="CAP-CAL",
            model_id=self._model,
            requests=req_records,
            telemetry_samples=telemetry_samples,
            elapsed_seconds=window_s,
            rate_rps=float(rate_rps),
            seed=probe_seed,
            safety_cap_reached=outcome.safety_cap_reached,
        )
        observation = _probe_observation_from_raw_evidence(
            rate_rps=float(rate_rps),
            raw=evidence,
            window_seconds=window_s,
            subwindow_seconds=subwindow_s,
        )
        self.last_probe_observation = observation

        drained = False
        drain_timeout_s = float(runtime_cfg.get("poisson_drain_timeout_s", runtime_cfg.get("drain_timeout_s", 10.0)))
        max_drain_attempts = max(1, math.ceil(drain_timeout_s / 0.5))
        for attempt in range(max_drain_attempts):
            prom = _fetch_prometheus_metrics(self._base_url)
            if prom.get("drained", False):
                drained = True
                break
            if attempt + 1 < max_drain_attempts:
                time.sleep(0.5)
        if not drained:
            raise ValueError(
                f"server not drained after capacity probe for {self._model} at {rate_rps:.3f} rps"
            )
        return observation


class _LiveDeadlineProbe:
    """DEADLINE-CAL runner: MIX1 / NATURAL_EOS Poisson arrivals at rho=0.40 of lambda_cap_hat.

    Requires ``set_lambda_cap`` (called after CAP-CAL resolves) and reuses the CAP-CAL prompt
    pool of the corresponding capacity probe, so both calibrations share one workload identity.
    """

    def __init__(self, cap_probe: _LiveCapProbe) -> None:
        self._cap_probe = cap_probe
        self._lambda_cap: float | None = None
        self.last_rate_rps: float | None = None
        self.last_peak_in_flight: int = 0

    def set_lambda_cap(self, lambda_cap_rps: float) -> None:
        import math

        lam = float(lambda_cap_rps)
        if not math.isfinite(lam) or lam <= 0.0:
            raise ValueError(f"lambda_cap must be finite and > 0, got {lambda_cap_rps!r}")
        self._lambda_cap = lam

    def __call__(
        self,
        target_model_id: str,
        seed: int = 101,
        attempted_requests: int = 1100,
    ) -> Any:
        import asyncio
        import math
        import random
        import time

        from paper1.nvidia_calibration import (
            DEADLINE_CAL_RHO,
            PilotRunEvidence,
            dispatch_scheduled_requests,
            resolve_calibration_outstanding_cap,
        )
        from paper1.nvidia_runtime import _extract_api_durations
        from paper1.records import RequestStatus

        probe = self._cap_probe
        if str(target_model_id) != probe._model:
            raise ValueError(
                f"DEADLINE-CAL probe for {probe._model!r} cannot run model {target_model_id!r}"
            )
        if self._lambda_cap is None:
            raise ValueError(
                f"DEADLINE-CAL for {target_model_id!r} requires a resolved lambda_cap (run CAP-CAL first)"
            )
        runtime_cfg = probe._runtime_cfg
        rate_rps = DEADLINE_CAL_RHO * self._lambda_cap
        self.last_rate_rps = rate_rps
        rng = random.Random(int(seed))
        offsets: list[float] = []
        acc = 0.0
        for _ in range(int(attempted_requests)):
            acc += rng.expovariate(rate_rps)
            offsets.append(acc)

        active_b_url = _resolve_model_base_url(runtime_cfg, target_model_id) or probe._base_url
        probe.set_base_url(active_b_url)
        probe.prompt_pool()
        probe.record_replayed_segment(
            "DEADLINE_CAL", int(attempted_requests), rate_rps=float(rate_rps)
        )
        backend = probe._backend(seed=int(seed))
        specs = [
            probe._request_spec(f"dlcal-{target_model_id}-{idx}", idx)
            for idx in range(int(attempted_requests))
        ]
        time_scale = float(runtime_cfg.get("deadline_cal_time_scale", 1.0))
        if time_scale != 1.0 and runtime_cfg.get("allow_compressed_calibration_time") is not True:
            raise ValueError(
                "DEADLINE-CAL must pace Poisson arrivals in real time (deadline_cal_time_scale=1); "
                "compressed time is only allowed for offline fixtures"
            )
        outcome = dispatch_scheduled_requests(
            lambda spec: asyncio.run(backend.generate(spec)),
            list(zip(specs, offsets, strict=True)),
            time_scale=time_scale,
            outstanding_cap=resolve_calibration_outstanding_cap(runtime_cfg),
        )
        self.last_peak_in_flight = outcome.peak_in_flight

        drained = False
        drain_timeout_s = float(runtime_cfg.get("deadline_cal_drain_timeout_s", runtime_cfg.get("drain_timeout_s", 10.0)))
        for attempt in range(max(1, math.ceil(drain_timeout_s / 0.5))):
            prom = _fetch_prometheus_metrics(active_b_url)
            if prom.get("drained", False):
                drained = True
                break
            if (attempt + 1) * 0.5 < drain_timeout_s:
                time.sleep(0.5)
        if not drained:
            raise ValueError(
                f"server not drained after deadline calibration for {target_model_id}"
            )

        req_rows: list[dict[str, Any]] = []
        for idx, (spec, res) in enumerate(zip(specs, outcome.results, strict=True)):
            if res is None:
                req_rows.append(
                    {
                        "request_id": spec.request_id,
                        "request_index": idx,
                        "completed": False,
                        "http_error": False,
                        "engine_total_ms": None,
                        "status": "unsent_generator_cap",
                    }
                )
                continue
            ok = res.request_status is RequestStatus.COMPLETED
            raw_m = dict(res.raw_metrics) if isinstance(res.raw_metrics, Mapping) else {}
            send_ns = int(res.client_send_ns)
            recv_ns = int(res.client_received_ns or send_ns)
            api_q, api_ttft, api_dec, e2e_ms = _extract_api_durations(
                {"raw_metrics": raw_m},
                client_send_ns=send_ns,
                client_received_ns=recv_ns,
            )
            client_e2e_ms = (
                float(e2e_ms)
                if e2e_ms is not None and math.isfinite(float(e2e_ms)) and float(e2e_ms) > 0.0
                else max(0.001, (recv_ns - send_ns) / 1_000_000.0)
            )
            has_valid_engine_phases = (
                api_q is not None
                and api_ttft is not None
                and api_dec is not None
                and math.isfinite(float(api_q))
                and math.isfinite(float(api_ttft))
                and math.isfinite(float(api_dec))
                and float(api_q) >= 0.0
                and float(api_ttft) >= 0.0
                and float(api_dec) >= 0.0
                and (float(api_q) + float(api_ttft) + float(api_dec)) > 0.0
            )
            engine_tot_ms = (
                float(api_q) + float(api_ttft) + float(api_dec)
                if (ok and has_valid_engine_phases)
                else None
            )
            row_status = (
                ("ok" if has_valid_engine_phases else "missing_engine_telemetry")
                if ok
                else "error"
            )
            req_rows.append(
                {
                    "request_id": spec.request_id,
                    "request_index": idx,
                    "completed": ok,
                    "http_error": res.request_status is RequestStatus.HTTP_ERROR,
                    "status": row_status,
                    "engine_total_ms": engine_tot_ms,
                    "client_e2e_ms": client_e2e_ms if ok else None,
                    "api_queue_ms": api_q,
                    "api_ttft_after_schedule_ms": api_ttft,
                    "api_decode_ms": api_dec,
                }
            )
        return PilotRunEvidence(
            stage="DEADLINE-CAL",
            model_id=target_model_id,
            requests=req_rows,
            rate_rps=rate_rps,
            seed=int(seed),
            safety_cap_reached=outcome.safety_cap_reached,
        )


def _load_cap_cal_tokenizer_receipt(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Locate the prepared-asset tokenizer-input receipt used to prove tokenizer equivalence.

    Paths are confined to the campaign directory (same rule as workload bundle loading); a
    receipt outside it is never used to authorise cross-model prompt reuse.
    """
    roots: list[Path] = []
    for key in ("workload_dir", "workload_bundles_path", "asset_root"):
        val = runtime_cfg.get(key)
        if isinstance(val, (str, Path)) and str(val).strip():
            if campaign_dir is not None:
                try:
                    p, _ = _resolve_campaign_confined_path(campaign_dir, val, label=key)
                except ValueError:
                    continue
            else:
                p = Path(str(val))
            roots.append(p)
    if campaign_dir is not None and os.path.lexists(campaign_dir / "workload"):
        try:
            default_root, _ = _resolve_campaign_confined_path(
                campaign_dir, "workload", label="workload_dir"
            )
            roots.append(default_root)
        except ValueError:
            pass
    for root in roots:
        for cand in (
            root / "workloads" / "tokenizer-input-receipt.json",
            root / "workload" / "workloads" / "tokenizer-input-receipt.json",
            root / "tokenizer-input-receipt.json",
        ):
            if cand.is_file() and not cand.is_symlink():
                loaded = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return loaded
    return None


def _build_production_estimate_probes(
    runtime_cfg: Mapping[str, Any],
    campaign_dir: Path | None = None,
    *,
    models: Sequence[str] = ("main7b", "external3b"),
    label_free_campaign_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    from paper1.nvidia_calibration import (
        CHECK_PROBE_SUBWINDOW_S,
        CHECK_PROBE_WINDOW_S,
        tokenizers_equivalent_by_receipt,
    )

    cap_runners: dict[str, Any] = {}
    dl_probes: dict[str, Any] = {}
    # v4 (label-free pool): the only Poisson probe is the X1 check probe, on 480 s / 120 s
    check_window: dict[str, float] = (
        {"poisson_window_s": CHECK_PROBE_WINDOW_S, "poisson_subwindow_s": CHECK_PROBE_SUBWINDOW_S}
        if label_free_campaign_id is not None
        else {}
    )

    receipt = _load_cap_cal_tokenizer_receipt(runtime_cfg, campaign_dir)

    def _tokenizer_equivalent(source_model_id: str, target_model_id: str) -> bool:
        if receipt is None:
            return False
        return tokenizers_equivalent_by_receipt(receipt, source_model_id, target_model_id)

    has_switcher = any(
        runtime_cfg.get(k) is not None
        for k in ("condition_switch_hook", "server_switcher", "lifecycle_manager")
    )
    for m_id in models:
        if has_switcher:
            b_url = (
                _resolve_model_base_url(runtime_cfg)
                or runtime_cfg.get("base_url")
                or "http://127.0.0.1:8000/v1"
            )
        else:
            b_url = (
                _resolve_model_base_url(runtime_cfg, m_id)
                or runtime_cfg.get("base_url")
                or "http://127.0.0.1:8000/v1"
            )

        cap_probe = _LiveCapProbe(
            m_id,
            b_url,
            runtime_cfg=runtime_cfg,
            campaign_dir=campaign_dir,
            tokenizer_equivalent=_tokenizer_equivalent,
            label_free_campaign_id=label_free_campaign_id,
            **check_window,
        )
        cap_runners[m_id] = cap_probe
        dl_probes[m_id] = _LiveDeadlineProbe(cap_probe)

    return cap_runners, dl_probes


PREFLIGHT_FAILURE_NAME = "preflight-failure.json"


# Review of 7526678 (2026-11-22, Category A): environment variables that loosen preflight's GPU and
# driver check (nvidia_qualification.check_runtime). The signed records require an A100-SXM4-80GB and
# driver >= 550, so a v4 preflight refuses when any of them is set. Every preflight record carries
# the PAPER1_* environment it ran with (values of names that look secret are masked).
V4_REFUSED_GPU_ENV: tuple[str, ...] = (
    "PAPER1_ALLOW_H100", "PAPER1_ALLOW_DRIVER_535", "PAPER1_MIN_DRIVER_MAJOR", "PAPER1_ALLOWED_GPUS",
)
_SECRET_NAME = re.compile(r"TOKEN|KEY|SECRET|PASSWORD|CREDENTIAL", re.IGNORECASE)


def paper1_environment() -> dict[str, str]:
    """The PAPER1_* environment of this process, for the preflight record."""
    return {
        k: ("<masked>" if _SECRET_NAME.search(k) else v)
        for k, v in sorted(os.environ.items())
        if k.startswith("PAPER1_")
    }


def _write_preflight_failure(
    campaign_dir: Path | None,
    reasons: Sequence[str],
    *,
    report: Any = None,
) -> None:
    """Record why ``preflight`` refused (decision 2026-11-20-paper1-v4-preflight-probes-note.md, §7).

    Earlier ``preflight.json`` / ``qualification/preflight-report.json`` files are renamed so that no
    later command reads an old OK report as current. When probes ran, the full report (with
    ``preflight_ok`` false and every probe status) is written to ``preflight.json`` as well.
    The reasons and probe statuses are echoed on stderr.
    """
    from datetime import UTC, datetime

    from paper1.nvidia_qualification import preflight_report_to_dict

    report_dict: dict[str, Any] | None = None
    if report is not None and getattr(report, "evidence", None) is not None:
        with suppress(ValueError, TypeError):
            report_dict = preflight_report_to_dict(report)
    superseded: list[str] = []
    if campaign_dir is not None and campaign_dir.is_dir():
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        for old in (campaign_dir / "preflight.json", campaign_dir / "qualification" / "preflight-report.json"):
            if old.exists():
                try:
                    target = old.with_name(f"{old.name}.superseded-{stamp}")
                    old.rename(target)
                    superseded.append(str(target.relative_to(campaign_dir)))
                except OSError:
                    superseded.append("RENAME_FAILED:" + old.name)
        body = {
            "schema_version": "paper1-nvidia-preflight-failure-v1",
            "status": "FAILED",
            "reasons": [str(r) for r in reasons],
            "superseded_reports": superseded,
            "preflight_report": report_dict,
            "paper1_environment": paper1_environment(),
        }
        try:
            qual_dir = campaign_dir / "qualification"
            qual_dir.mkdir(parents=True, exist_ok=True)
            (qual_dir / PREFLIGHT_FAILURE_NAME).write_text(
                json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            if report_dict is not None:
                (campaign_dir / "preflight.json").write_text(
                    json.dumps(report_dict, indent=2, sort_keys=True) + "\n", encoding="utf-8"
                )
        except OSError:
            pass
    sys.stderr.write("preflight refused: " + ", ".join([str(r) for r in reasons] or ["UNKNOWN"]) + "\n")
    if report_dict is not None:
        ev = report_dict.get("evidence") or {}
        for name, state in sorted((ev.get("probe_status") or {}).items()):
            sys.stderr.write(f"  probe {name}: {state}\n")
        for code in ev.get("probe_errors") or []:
            sys.stderr.write(f"  probe error: {code}\n")


def _run_preflight_cmd(
    args: argparse.Namespace,
    runtime_hooks: Mapping[str, Any],
) -> int:
    from paper1.nvidia_qualification import (
        capture_runtime,
        check_runtime,
        preflight_report_to_dict,
        release_expectation_from_dict,
    )

    campaign_dir: Path | None = None
    with suppress(KeyError, TypeError, ValueError, OSError):
        campaign_dir = resolve_campaign_dir(args.root, args.campaign)

    def refuse(*reasons: str, report: Any = None) -> int:
        _write_preflight_failure(campaign_dir, reasons, report=report)
        return 2

    if not args.release.is_file():
        return refuse("PREFLIGHT_RELEASE_MISSING")
    try:
        rel_payload = json.loads(args.release.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return refuse("PREFLIGHT_RELEASE_UNREADABLE")
    if not isinstance(rel_payload, dict) or not _verify_release_digests(args.release, rel_payload):
        return refuse("PREFLIGHT_RELEASE_DIGEST_MISMATCH")
    try:
        if campaign_dir is None:
            campaign_dir = resolve_campaign_dir(args.root, args.campaign)
        rt_cfg = _load_production_runtime_config(campaign_dir)
        if _contains_forbidden_probe_overrides(rt_cfg):
            return refuse("PREFLIGHT_FORBIDDEN_PROBE_OVERRIDES")
        # Sweep of 2026-11-22: preflight reads hardware_expectations / hardware_overrides from the
        # runtime-config, so the v4 key and value checks run here too, not only from qualify on.
        try:
            validate_v4_runtime_config(rt_cfg, campaign_dir)
        except ValueError as exc:
            print(f"preflight refused: {exc}", file=sys.stderr)
            return refuse("PREFLIGHT_RUNTIME_CONFIG_REFUSED")
        gpu_env = [k for k in V4_REFUSED_GPU_ENV if os.environ.get(k, "").strip()]
        if campaign_dir.name.startswith(V4_CAMPAIGN_ID_PREFIX) and gpu_env:
            print(f"preflight refused: v4 does not allow GPU/driver overrides: {gpu_env}", file=sys.stderr)
            return refuse("PREFLIGHT_V4_GPU_ENV_OVERRIDE")
        if not _verify_execution_assets_ready(
            campaign_dir,
            runtime_hooks,
            rt_cfg if isinstance(rt_cfg, Mapping) else None,
            release_path=args.release,
        ):
            return refuse("PREFLIGHT_ASSETS_NOT_READY")
        rel_file_sha = hashlib.sha256(args.release.read_bytes()).hexdigest()
        expectation = release_expectation_from_dict(
            rel_payload,
            release_descriptor_sha256=rel_file_sha,
        )
        probe_runner = runtime_hooks.get("probe_runner")
        if probe_runner is None and isinstance(rt_cfg, Mapping):
            b_url = _resolve_model_base_url(rt_cfg)
            if b_url is not None and not _check_http_health(b_url):
                return refuse("PREFLIGHT_MODEL_ENDPOINT_UNHEALTHY")
        if probe_runner is None:
            from paper1.nvidia_qualification import make_system_probe_runner

            probe_runner = make_system_probe_runner(
                campaign_dir=campaign_dir,
                runtime_cfg=rt_cfg if isinstance(rt_cfg, Mapping) else None,
                release=expectation,
            )
        evidence = capture_runtime(
            probe_runner=probe_runner,
            campaign_dir=campaign_dir,
            runtime_cfg=rt_cfg if isinstance(rt_cfg, Mapping) else None,
            release=expectation,
        )
        report = check_runtime(expectation, evidence, runtime_cfg=rt_cfg if isinstance(rt_cfg, Mapping) else None)
        if not report.preflight_ok:
            return refuse(*(report.errors or ("PREFLIGHT_NOT_OK",)), report=report)
        qual_dir = campaign_dir / "qualification"
        qual_dir.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            {**preflight_report_to_dict(report), "paper1_environment": paper1_environment()},
            indent=2, sort_keys=True,
        ) + "\n"
        (qual_dir / "preflight-report.json").write_text(serialized, encoding="utf-8")
        (campaign_dir / "preflight.json").write_text(serialized, encoding="utf-8")
        with suppress(OSError):
            (qual_dir / PREFLIGHT_FAILURE_NAME).unlink(missing_ok=True)
        rel_copy = campaign_dir / "manifest" / "release.json"
        rel_copy.parent.mkdir(parents=True, exist_ok=True)
        if not rel_copy.exists():
            rel_copy.write_text(
                json.dumps(rel_payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        return refuse(f"PREFLIGHT_EXCEPTION:{type(exc).__name__}")
    return 0


def _run_qualify_cmd(
    args: argparse.Namespace,
    runtime_hooks: Mapping[str, Any],
) -> int:
    import time

    from paper1.nvidia_qualification import (
        preflight_report_from_dict,
        qualification_report_to_dict,
        run_live_qualification_probes,
        run_qualification,
        run_runtime_qualification,
    )
    from paper1.nvidia_runtime import BudgetExceededError, BudgetWatchdog
    from paper1.vllm_admission import AdmissionTraceMissingError

    campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    rt_cfg_qual = _load_production_runtime_config(campaign_dir)
    if not _verify_execution_assets_ready(
        campaign_dir,
        runtime_hooks,
        rt_cfg_qual if isinstance(rt_cfg_qual, Mapping) else None,
    ):
        _write_qualification_failure(campaign_dir, ("QUALIFY_ASSETS_NOT_READY",), invalidate=False)
        return 2
    auth = _require_valid_manifest_authorization(
        args.authorization,
        expected_scope=args.campaign,
        campaign_dir=campaign_dir,
        stage_scope="qualify",
    )
    if auth is None:
        _write_qualification_failure(
            campaign_dir, ("QUALIFY_AUTHORIZATION_INVALID",), invalidate=False
        )
        return 2
    preflight_path = campaign_dir / "qualification" / "preflight-report.json"
    if not preflight_path.is_file():
        preflight_path = campaign_dir / "preflight.json"
    if not preflight_path.is_file():
        _write_qualification_failure(
            campaign_dir, ("QUALIFY_PREFLIGHT_REPORT_MISSING",), invalidate=False
        )
        return 2
    # Set once a probe stage starts: only a failed *attempt* invalidates an earlier QUALIFIED
    # report; a refusal before any probe ran says nothing about the machine.
    attempt_started = False
    owned_servers: list[Any] = []
    watchdog: Any = None
    try:
        validate_v4_runtime_config(_load_production_runtime_config(campaign_dir), campaign_dir)
        watchdog = BudgetWatchdog(
            campaign_id=args.campaign,
            campaign_dir=campaign_dir,
            authorization_sha256=str(auth["authorization_sha256"]),
            max_seconds=float(auth["max_seconds"]),
            max_usd=float(auth["max_usd"]),
            hourly_rate_usd=authorized_hourly_rate(auth, args.campaign),
            clock=runtime_hooks.get("watchdog_clock") or time.monotonic,
        )
        watchdog.check_and_advance("stage_boundary")

        pre_dict = json.loads(preflight_path.read_text(encoding="utf-8"))
        pre_rep = preflight_report_from_dict(pre_dict)
        if not pre_rep.preflight_ok:
            _write_qualification_failure(
                campaign_dir, ("QUALIFY_PREFLIGHT_NOT_OK",), invalidate=False
            )
            return 2
        stage_manifest_path = campaign_dir / "manifest" / "stage-manifest.json"
        stage_meta: dict[str, Any] = {}
        if stage_manifest_path.is_file():
            loaded_stage = json.loads(stage_manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded_stage, dict):
                stage_meta = loaded_stage
        elif args.authorization is not None and args.authorization.is_file():
            loaded_auth = json.loads(args.authorization.read_text(encoding="utf-8"))
            if isinstance(loaded_auth, dict):
                stage_meta = loaded_auth

        src_sha = str(runtime_hooks.get("source_sha256") or stage_meta.get("source_sha256") or "")
        cfg_sha = str(runtime_hooks.get("config_sha256") or stage_meta.get("config_sha256") or "")
        rt_sha = str(
            runtime_hooks.get("runtime_sha256")
            or stage_meta.get("runtime_sha256")
            or pre_rep.evidence_sha256
        )
        raw_inv = runtime_hooks.get("raw_file_inventory") or stage_meta.get("raw_file_inventory") or {
            "qualification/overhead-raw.jsonl": pre_rep.evidence_sha256,
        }

        qual_backend = runtime_hooks.get("qualify_backend") or runtime_hooks.get(
            "qualification_backend"
        )
        block_runner = runtime_hooks.get("qualify_block_runner") or runtime_hooks.get(
            "block_runner"
        )
        live_probe_runner = runtime_hooks.get("live_probe_runner") or runtime_hooks.get(
            "overhead_probe_runner"
        )
        e0_probe_runner = runtime_hooks.get("e0_probe_runner")
        state_probe_runner = runtime_hooks.get("state_probe_runner")
        cli_lifecycle: Any = None
        if not callable(qual_backend) and not callable(block_runner) and not callable(live_probe_runner):
            rt_cfg_qual_loaded = _load_production_runtime_config(campaign_dir)
            rt_cfg_qual: dict[str, Any] = dict(rt_cfg_qual_loaded) if isinstance(rt_cfg_qual_loaded, Mapping) else {}
            if isinstance(runtime_hooks.get("runtime_config"), Mapping):
                rt_cfg_qual.update(runtime_hooks["runtime_config"])
            for sw_key in ("server_switcher", "lifecycle_manager", "condition_switch_hook"):
                if sw_key in runtime_hooks and sw_key not in rt_cfg_qual:
                    rt_cfg_qual[sw_key] = runtime_hooks[sw_key]
            if rt_cfg_qual:
                cli_lifecycle = _ensure_cli_lifecycle_manager(
                    rt_cfg_qual,
                    campaign_dir,
                    watchdog=watchdog,
                    owned_out=owned_servers,
                )
                built_probes = _build_production_qualify_probes(rt_cfg_qual, campaign_dir)
                if built_probes is not None:
                    live_probe_runner, e0_probe_runner, state_probe_runner = built_probes
        attempt_started = True
        # L8.2: a budget check at the top of every measurement (and every E0 and state probe)
        block_runner = _budget_checked(block_runner, watchdog)
        live_probe_runner = _budget_checked(live_probe_runner, watchdog)
        e0_probe_runner = _budget_checked(e0_probe_runner, watchdog)
        state_probe_runner = _budget_checked(state_probe_runner, watchdog)
        if callable(qual_backend):
            q_rep = run_qualification(
                {
                    "models": ("main7b", "external3b"),
                    "source_sha256": src_sha,
                    "config_sha256": cfg_sha,
                    "runtime_sha256": rt_sha,
                    "raw_file_inventory": dict(raw_inv),
                },
                qual_backend,
            )
        elif callable(block_runner):
            q_rep = run_runtime_qualification(
                block_runner=block_runner,
                source_sha256=src_sha,
                config_sha256=cfg_sha,
                runtime_sha256=rt_sha,
                raw_file_inventory=dict(raw_inv),
            )
        elif callable(live_probe_runner):
            q_rep = run_live_qualification_probes(
                overhead_probe_runner=live_probe_runner,
                e0_probe_runner=e0_probe_runner,
                state_probe_runner=state_probe_runner,
                source_sha256=src_sha,
                config_sha256=cfg_sha,
                runtime_sha256=rt_sha,
                raw_file_inventory=dict(raw_inv),
            )
        else:
            _write_qualification_failure(
                campaign_dir, ("QUALIFY_NO_PROBE_RUNNER",), invalidate=False
            )
            return 2

        if cli_lifecycle is not None and hasattr(cli_lifecycle, "drain_and_stop"):
            cli_lifecycle.drain_and_stop()

        budget_overrun = _stage_end_budget_check(watchdog, "qualify")

        if cli_lifecycle is not None and hasattr(cli_lifecycle, "drain_and_stop"):
            # Sample-size record §6D.5 F3 and 6D.12 item 3: every Condition C session must be final or
            # sealed after the first server stop; otherwise the campaign stops here, before DEV. A
            # failed overhead gate keeps its reasons and numbers in the same record (review m4).
            unsealed = _qualify_post_stop_admission_check(campaign_dir)
            if unsealed:
                gate_failed = q_rep.status != "QUALIFIED" or not q_rep.main_allowed
                _write_qualification_failure(
                    campaign_dir,
                    ("ADMISSION_SESSION_UNSEALED", *(q_rep.reasons if gate_failed else ())),
                    status=str(q_rep.status) if gate_failed else "FAILED",
                    detail="; ".join(unsealed),
                    invalidate=attempt_started,
                    report=q_rep,
                )
                return 2

        if q_rep.status != "QUALIFIED" or not q_rep.main_allowed:
            _write_qualification_failure(campaign_dir, q_rep.reasons, status=str(q_rep.status), report=q_rep)
            return 2
        qual_dir = campaign_dir / "qualification"
        qual_dir.mkdir(parents=True, exist_ok=True)
        stale_failure = qual_dir / QUALIFICATION_FAILURE_NAME
        if stale_failure.is_file():
            # this attempt qualified: the failure record of an earlier attempt is history
            stale_failure.replace(_superseded_name(stale_failure))
        report_body = qualification_report_to_dict(q_rep)
        if budget_overrun is not None:
            # L8.3: readers parse named fields and the evidence digest covers the measurements, so an
            # extra key leaves both stable; a report within its caps is byte-identical to before.
            report_body["budget_overrun"] = budget_overrun
        serialized = json.dumps(report_body, indent=2, sort_keys=True) + "\n"
        (qual_dir / "qualification-report.json").write_text(serialized, encoding="utf-8")
        (campaign_dir / "qualification.json").write_text(serialized, encoding="utf-8")
        if budget_overrun is not None:
            _report_budget_overrun_kept("qualify", budget_overrun)
    except AdmissionTraceMissingError as exc:
        # No admission trace: the patch is absent or the collector is off. Fail closed with a
        # record, never with a bare exit code.
        _write_qualification_failure(
            campaign_dir, ("TRACE_MISSING",), detail=str(exc), invalidate=attempt_started
        )
        return 2
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, BudgetExceededError) as exc:
        # Every failure of qualify leaves a record with a reason (decision of 2026-11-16): the
        # exception type is the reason, its message the detail.
        _write_qualification_failure(
            campaign_dir,
            (f"QUALIFY_EXCEPTION_{type(exc).__name__}",),
            detail=str(exc)[:2000],
            invalidate=attempt_started,
        )
        return 2
    except KeyboardInterrupt:  # SignalTerminated included (L8.4)
        _bill_interrupted_stage(watchdog)
        raise
    finally:
        _stop_owned_cli_servers(owned_servers)
        _close_watchdogs(watchdog)
    return 0


def _qualify_post_stop_admission_check(campaign_dir: Path) -> tuple[str, ...]:
    """``"<campaign-relative trace path>:<status>"`` for each session neither COLLECTOR_FINAL nor SEALED."""
    from paper1.nvidia_raw_evidence import (
        admission_session_label,
        admission_session_status,
        admission_session_traces,
    )

    found: list[str] = []
    for trace in admission_session_traces(Path(campaign_dir)):
        status = admission_session_status(trace)
        if status not in {"COLLECTOR_FINAL", "SEALED"}:
            found.append(f"{admission_session_label(campaign_dir, trace)}:{status}")
    return tuple(found)


QUALIFICATION_FAILURE_NAME = "qualification-failure.json"
_QUALIFIED_REPORT_NAMES = ("qualification/qualification-report.json", "qualification.json")


def _superseded_name(path: Path) -> Path:
    """A free sibling name ``<stem>.superseded-<k><suffix>`` (nothing is ever overwritten)."""
    index = 1
    while True:
        candidate = path.with_name(f"{path.stem}.superseded-{index}{path.suffix}")
        if not os.path.lexists(candidate):
            return candidate
        index += 1


def _invalidate_earlier_qualified_reports(campaign_dir: Path) -> list[str]:
    """Rename the QUALIFIED reports of an earlier attempt after a failed one.

    Later commands read ``qualification-report.json`` (or ``qualification.json``) and proceed
    when it says QUALIFIED; after a failed ``qualify`` in the same directory that file would
    describe a machine state that no longer holds. The files are renamed, not deleted.
    """
    renamed: list[str] = []
    for relative in _QUALIFIED_REPORT_NAMES:
        path = campaign_dir / relative
        if path.is_file() and not path.is_symlink():
            target = _superseded_name(path)
            path.replace(target)
            renamed.append(f"{relative} -> {target.name}")
    return renamed


def _write_qualification_failure(
    campaign_dir: Path,
    reasons: Sequence[str],
    *,
    status: str = "FAILED",
    detail: str | None = None,
    invalidate: bool = True,
    report: Any | None = None,
) -> None:
    """Record why ``qualify`` did not qualify the campaign (status FAILED, main not allowed).

    With the evaluated ``report`` (the overhead gate ran), the record also carries the gate's
    numbers: ``overhead_bounds`` (C/B and B/A interval ends and point ratios per model and regime,
    the signed thresholds beside them) and the measured ``measurements`` rows. Diagnostic only
    (decision of 2026-11-21): the verdict and the reasons are unchanged.

    With ``invalidate`` (a failed attempt: probes ran, or an error occurred while they ran) the
    QUALIFIED reports of an earlier attempt in the same directory are renamed, so that no later
    command reads the machine as qualified. A refusal before any probe ran passes
    ``invalidate=False``: it leaves earlier reports alone.

    Written to ``qualification/qualification-failure.json`` and echoed on stderr. It never
    replaces ``qualification-report.json``: only a QUALIFIED report is written there, and
    every later command requires that file with status QUALIFIED.
    """
    superseded: list[str] = []
    if invalidate:
        try:
            superseded = _invalidate_earlier_qualified_reports(campaign_dir)
        except OSError:
            superseded = ["RENAME_FAILED"]
    body = {
        "schema_version": "paper1-nvidia-qualification-failure-v1",
        "status": "FAILED",
        "reported_status": status,
        "main_allowed": False,
        "reasons": [str(reason) for reason in reasons],
        "detail": detail,
        "superseded_reports": superseded,
    }
    bounds_lines: list[str] = []
    measurements = getattr(report, "measurements", None) if report is not None else None
    if measurements:
        from paper1.nvidia_qualification import (
            measurement_rows_for_record,
            overhead_bounds_diagnostics,
        )

        bounds = overhead_bounds_diagnostics(measurements)
        body["overhead_thresholds"] = {"cb_upper_below": 1.05, "ba_lower_at_least": 0.95, "ba_upper_at_most": 1.05}
        body["overhead_bounds"] = bounds
        body["measurements"] = measurement_rows_for_record(measurements)
        for entry in bounds:
            if not entry.get("complete"):
                bounds_lines.append(f"  {entry['model_id']}/{entry['regime_id']}: incomplete blocks")
                continue

            def _fmt(x: Any) -> str:
                return "nan" if x is None else f"{x:.4f}"

            cb_l, cb_m = entry["cb_latency"], entry["cb_makespan"]
            ba_l, ba_m = entry["ba_latency"], entry["ba_makespan"]
            bounds_lines.append(
                f"  {entry['model_id']}/{entry['regime_id']}: C/B upper latency {_fmt(cb_l['upper'])} "
                f"makespan {_fmt(cb_m['upper'])}; B/A latency [{_fmt(ba_l['lower'])}, {_fmt(ba_l['upper'])}] "
                f"makespan [{_fmt(ba_m['lower'])}, {_fmt(ba_m['upper'])}]"
            )
    try:
        qual_dir = campaign_dir / "qualification"
        qual_dir.mkdir(parents=True, exist_ok=True)
        (qual_dir / QUALIFICATION_FAILURE_NAME).write_text(
            json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except OSError:
        pass
    sys.stderr.write("qualify failed: " + ", ".join(body["reasons"] or ["UNKNOWN"]) + "\n")
    if bounds_lines:
        sys.stderr.write("qualify overhead bounds (gate: C/B upper < 1.05; B/A in [0.95, 1.05]):\n")
        sys.stderr.write("\n".join(bounds_lines) + "\n")


def _load_open_loop_skeletons_from_workload(
    campaign_dir: Path,
    *,
    rt_cfg: Mapping[str, Any] | None = None,
    as_records: bool = True,
) -> list[Any] | None:
    """Extract open-loop arrival skeletons from measurement-open-skeleton.jsonl in prepared workload assets."""
    from paper1.nvidia_calibration import SkeletonSchedule
    from paper1.nvidia_evidence import canonical_sha256
    from paper1.nvidia_workload import _open_regular

    cfg = rt_cfg if isinstance(rt_cfg, Mapping) else {}
    workload_candidates: list[Path] = []
    if "workload_dir" in cfg:
        wp = Path(str(cfg["workload_dir"]))
        workload_candidates.append(wp if wp.is_absolute() else campaign_dir / wp)
    workload_candidates.extend(
        [
            campaign_dir / "workload",
            campaign_dir / "workloads",
            campaign_dir,
        ]
    )
    repo_root = _release_tree_or_none()  # X3: was the installed module's parents[2]
    workload_candidates.extend(
        []
        if repo_root is None
        else [
            repo_root / "environment" / "nvidia" / "release-assets-v1" / "workloads",
            repo_root / "environment" / "nvidia" / "release-assets-v1",
        ]
    )

    skel_path: Path | None = None
    camp_path: Path | None = None
    for cand in workload_candidates:
        if not cand.is_dir():
            continue
        for sub in (cand / "workloads", cand):
            c_skel = sub / "measurement-open-skeleton.jsonl"
            if c_skel.is_file() and not c_skel.is_symlink():
                skel_path = c_skel
                c_camp = sub / "campaign.json"
                if c_camp.is_file() and not c_camp.is_symlink():
                    camp_path = c_camp
                break
        if skel_path is not None:
            break

    if skel_path is None:
        return None

    if camp_path is None:
        for cand in workload_candidates:
            if not cand.is_dir():
                continue
            for sub in (cand / "workloads", cand):
                c_camp = sub / "campaign.json"
                if c_camp.is_file() and not c_camp.is_symlink():
                    camp_path = c_camp
                    break
            if camp_path is not None:
                break

    run_meta: dict[str, tuple[str, str, float | None]] = {}
    if camp_path is not None:
        try:
            from paper1.nvidia_contract import expand_runs
            from paper1.nvidia_workload import _campaign_from_json

            camp_obj = _campaign_from_json(json.loads(camp_path.read_text(encoding="utf-8")))
            for r in expand_runs(camp_obj):
                run_meta[r.run_id] = (
                    str(r.model_id),
                    str(getattr(r.stage, "value", r.stage)),
                    float(r.rho_nominal) if r.rho_nominal is not None else None,
                )
        except (KeyError, TypeError, ValueError, OSError):
            run_meta = {}

    runs_data: dict[str, list[tuple[int, float]]] = {}
    row_meta: dict[str, tuple[str, str, float | None]] = {}
    has_attempt_index = False
    with _open_regular(skel_path, "r") as f:
        for line in f:
            s_line = line.strip()
            if not s_line:
                continue
            row = json.loads(s_line)
            rid = str(row["run_id"])
            if "attempt_index" in row:
                has_attempt_index = True
            att_idx = int(row.get("attempt_index", len(runs_data.get(rid, []))))
            u_val = float(row["integrated_intensity_draw"])
            runs_data.setdefault(rid, []).append((att_idx, u_val))
            if "model_id" in row and rid not in row_meta:
                row_meta[rid] = (
                    str(row["model_id"]),
                    str(row.get("stage", "OPEN-DEV")),
                    float(row["rho_nominal"]) if row.get("rho_nominal") is not None else None,
                )

    if not runs_data:
        return None

    result_skeletons: list[Any] = []
    for rid, pairs in sorted(runs_data.items()):
        pairs.sort(key=lambda p: p[0])
        unit_offsets = tuple(float(p[1]) for p in pairs)
        if rid in run_meta:
            m_id, stg, rho_nom = run_meta[rid]
        elif rid in row_meta:
            m_id, stg, rho_nom = row_meta[rid]
        else:
            if "nvidia-campaign-v4" in rid:
                # Campaign v4 has stages (OPEN-DEV-3B, E6) that the name-based guess below would
                # resolve to the wrong stage or load; refuse instead of guessing.
                raise ValueError(
                    f"{rid}: stage and nominal load of a campaign v4 run must come from campaign.json"
                )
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

        skel_dict = {
            "model_id": m_id,
            "rho_nominal": rho_nom,
            "run_id": rid,
            "stage": stg,
            "unit_arrival_offsets_s": list(unit_offsets),
        }
        if has_attempt_index or bool(run_meta):
            skel_sha = canonical_sha256(skel_dict)
        else:
            skel_sha = hashlib.sha256(
                json.dumps(list(unit_offsets)).encode("utf-8")
            ).hexdigest()
        if as_records:
            result_skeletons.append(
                SkeletonSchedule(
                    run_id=rid,
                    model_id=m_id,
                    stage=stg,
                    rho_nominal=rho_nom,
                    unit_arrival_offsets_s=unit_offsets,
                    skeleton_sha256=skel_sha,
                )
            )
        else:
            skel_dict["skeleton_sha256"] = skel_sha
            result_skeletons.append(skel_dict)

    is_release_assets = (
        campaign_dir is not None
        and (campaign_dir / "manifest.json").is_file()
        and not (campaign_dir / "manifest" / "runtime-config.json").is_file()
    )
    if campaign_dir is not None and not is_release_assets:
        qual_path = campaign_dir / "qualification" / "skeletons.json"
        man_path = campaign_dir / "manifest" / "skeletons.json"
        raw_dicts = [
            dict(s)
            if isinstance(s, Mapping)
            else {
                "model_id": s.model_id,
                "rho_nominal": s.rho_nominal,
                "run_id": s.run_id,
                "stage": s.stage,
                "unit_arrival_offsets_s": list(s.unit_arrival_offsets_s),
                "skeleton_sha256": s.skeleton_sha256,
            }
            for s in result_skeletons
        ]
        if not qual_path.is_file() or qual_path.stat().st_size == 0:
            qual_path.parent.mkdir(parents=True, exist_ok=True)
            qual_path.write_text(
                json.dumps(raw_dicts, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        if not man_path.is_file() or man_path.stat().st_size == 0:
            man_path.parent.mkdir(parents=True, exist_ok=True)
            man_path.write_text(
                json.dumps(raw_dicts, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )

    return result_skeletons


load_open_loop_skeletons_from_workload = _load_open_loop_skeletons_from_workload


# ---- closed-loop mu_hat(16) capacity qualification (signed uniform-cap amendment B2) ------------


def _poll_drained(base_url: str, timeout_s: float) -> dict[str, Any]:
    """Poll /metrics until running and waiting are 0 or ``timeout_s`` passes (drain evidence)."""
    import math
    import time

    last: dict[str, Any] = {}
    attempts = max(1, math.ceil(float(timeout_s) / 0.5))
    for attempt in range(attempts):
        last = _fetch_prometheus_metrics(base_url)
        if last.get("drained", False):
            break
        if attempt + 1 < attempts:
            time.sleep(0.5)
    return {
        "drained": bool(last.get("drained", False)),
        "active_after_drain": int(float(last.get("running", -1))),
        "waiting_after_drain": int(float(last.get("waiting", -1))),
        "source": "prometheus",
    }


def _release_qualification_lock(runtime: Any) -> None:
    """Free the launcher lock the qualification runtime took, when its stop was clean."""
    import os

    lock_path = getattr(runtime, "lock_path", None)
    watchdog = getattr(runtime, "watchdog", None)
    if lock_path is None or not lock_path.is_file() or lock_path.is_symlink():
        return
    if watchdog is not None and (watchdog.unsafe_unconfirmed_stop or not watchdog.stop_confirmed):
        return
    try:
        existing = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(existing, dict) and int(existing.get("pid", -1)) == os.getpid() and not existing.get(
        "owned_processes"
    ):
        lock_path.unlink()


def _qualification_server_lifecycle(rt_cfg: Mapping[str, Any] | None) -> Any:
    """The server lifecycle manager collect gives its runtime: ``server_switcher`` or
    ``lifecycle_manager`` when it has a stop (``stop_without_drain`` or ``drain_and_stop``), else None."""
    if not isinstance(rt_cfg, Mapping):
        return None
    lm = rt_cfg.get("server_switcher") or rt_cfg.get("lifecycle_manager")
    if lm is None:
        return None
    has_stop = callable(getattr(lm, "stop_without_drain", None)) or callable(getattr(lm, "drain_and_stop", None))
    return lm if has_stop else None


def _make_qualification_runner(
    *,
    campaign_id: str,
    campaign_dir: Path,
    release: Any,
    authorization: Path,
    rt_cfg: Mapping[str, Any],
    runtime_hooks: Mapping[str, Any],
    watchdog: Any,
    model_id: str,
    base_url: str | None,
    limits: Mapping[str, Any],
    stage_scope: str = "estimate",
) -> Callable[[Any], Any]:
    """The production runner of one qualification replicate: the real ``NvidiaRuntime`` closed
    loop (``stage_scope`` estimate, or closing for the S6 closing check of sample-size record §5;
    the stage's watchdog), the production admission collector and the bundle writer of ``collect``.
    Hooks replace only the boundaries (engine backend, drain probe, release manifest, collector,
    client clock probe)."""
    from paper1 import nvidia_capacity_qualification as cq
    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.nvidia_runtime import NvidiaRuntime, resolve_lifecycle_port

    def _runner(request: Any) -> Any:
        run_plan = cq.qualification_run_plan(request, limits=limits)
        run_id = str(run_plan.run_id)
        backends = runtime_hooks.get("capacity_qualification_backends")
        backend = backends.get(model_id) if isinstance(backends, Mapping) else None
        if backend is None:
            if not base_url:
                raise ValueError(f"CAPACITY_QUALIFICATION_NO_SERVER: no base URL for {model_id}")
            backend = OpenAIStreamingBackend.from_generation_contract(
                base_url=base_url, model=model_id, contract=rt_cfg.get("generation_contract", {}),
                seed=int(request.seed), use_http_sse=True,
                timeout_s=float(limits["request_timeout_s"]),
            )
        drain = runtime_hooks.get("drain_runner")
        if drain is None:
            if not base_url:
                raise ValueError(f"CAPACITY_QUALIFICATION_NO_SERVER: no base URL for {model_id}")
            drain = lambda _run_id, _t, _u=base_url, _d=float(limits["drain_timeout_s"]): _poll_drained(_u, _d)
        collector = runtime_hooks.get("admission_collector")
        if collector is None:
            adm_cfg = _build_admission_config_from_cfg(
                rt_cfg, str(rt_cfg.get("clock_domain_id") or "").strip(), campaign_dir
            )
            collector = _make_production_admission_collector(rt_cfg, campaign_dir, adm_cfg, {run_id: model_id})
        clock_probe = runtime_hooks.get("client_clock_domain_probe")
        explicit_clock = _resolve_explicit_client_clock_domain_id(rt_cfg)
        if clock_probe is None and explicit_clock is not None:
            clock_probe = lambda _c=explicit_clock: _c
        runtime = NvidiaRuntime(
            campaign_id=campaign_id,
            campaign_dir=campaign_dir,
            release_manifest=release,  # resolved once by resolve_stage_release, as collect (X1)
            authorization=authorization,
            stage_scope=stage_scope,
            stream_backend=backend,
            drain_runner=drain,
            workload_bundles={run_id: {"prompts": list(request.prompts), "generation_mode": "NATURAL_EOS"}},
            admission_collector=collector,
            client_clock_domain_probe=clock_probe,
            fingerprint_probe=runtime_hooks.get("fingerprint_probe"),
            max_outstanding_requests=int(limits["outstanding_cap"]),
            lifecycle_port=resolve_lifecycle_port(rt_cfg),
            # final review item 3: the L4 stop of a local run failure goes through the manager, as in collect
            server_lifecycle=_qualification_server_lifecycle(rt_cfg),
        )
        runtime.watchdog = watchdog  # one budget for the whole estimate stage
        try:
            return cq.run_qualification_replicate(
                request, runtime=runtime, run_plan=run_plan,
                segment_mark=getattr(collector, "segment_mark", None),
            )
        finally:
            _release_qualification_lock(runtime)

    return _runner


def _v4_capacity_qualification(
    *,
    campaign_id: str,
    campaign_dir: Path,
    model_id: str,
    runner_obj: Any,
    replicates: int,
    qualification_completions: int,
    qualification_runner: Callable[[Any], Any],
    provenance: Mapping[str, Any],
) -> Any:
    """Run the replicates of one model and return its ``paper1-nvidia-capacity-v3`` report."""
    from paper1 import nvidia_capacity_qualification as cq

    pool_resolver = getattr(runner_obj, "prompt_pool", None)
    if not callable(pool_resolver):
        raise ValueError(f"CAPACITY_QUALIFICATION_NO_POOL: no CAP-CAL TRAIN pool for {model_id}")  # noqa: TRY004 (estimate refuses on ValueError)
    qual_dir = campaign_dir / "qualification"
    model_dir = qual_dir / cq.QUALIFICATION_DIRNAME / model_id
    if os.path.lexists(model_dir):
        # an earlier estimate attempt: its evidence is kept, never overwritten
        model_dir.replace(_superseded_name(model_dir))
    try:
        entries, aggregate = cq.run_qualification(
            campaign_id=campaign_id, model_id=model_id, pool=pool_resolver(), replicates=replicates,
            qualification_completions=qualification_completions, qual_dir=qual_dir, runner=qualification_runner,
        )
    except cq.QualificationStopped as stopped:
        # Final review item 2: a replicate ended on the budget ceiling or with an unconfirmed stop.
        # Evidence first (the UNRESOLVED v3 file, no estimate.json), then the stop signal reaches
        # estimate's outer handler and the L8/L9 stop handling.
        report = _capacity_report_v3_of(
            model_id, stopped.entries, stopped.aggregate, qualification_completions, provenance
        )
        _write_capacity_v3(qual_dir, model_id, report)
        last = stopped.entries[-1]
        print(
            f"CAPACITY_QUALIFICATION_STOPPED ({model_id}, replicate {last.get('replicate')}): "
            f"{last.get('reason')}; capacity-{model_id}.json written UNRESOLVED",
            file=sys.stderr,
        )
        raise stopped.signal from None
    return _capacity_report_v3_of(model_id, entries, aggregate, qualification_completions, provenance)


def _capacity_report_v3_of(
    model_id: str,
    entries: Sequence[Mapping[str, Any]],
    aggregate: Mapping[str, Any],
    qualification_completions: int,
    provenance: Mapping[str, Any],
) -> Any:
    from paper1 import nvidia_capacity_qualification as cq

    inventory = dict(provenance.get("raw_file_inventory") or {})
    for entry in entries:
        sha = entry.get("evidence_sha256")
        if isinstance(sha, str) and len(sha) == 64:
            inventory[f"qualification/{cq.QUALIFICATION_DIRNAME}/{model_id}/rep{entry['replicate']}/bundle.json"] = sha
    return cq.build_capacity_report_v3(
        model_id=model_id, entries=entries, aggregate=aggregate,
        qualification_completions=qualification_completions,
        source_sha256=str(provenance["source_sha256"]), config_sha256=str(provenance["config_sha256"]),
        runtime_sha256=str(provenance["runtime_sha256"]), raw_file_inventory=inventory,
    )


def _write_capacity_v3(qual_dir: Path, model_id: str, report: Any) -> None:
    """``qualification/capacity-<model>.json``, strict JSON, whatever the status."""
    from paper1.nvidia_calibration import capacity_report_to_dict

    qual_dir.mkdir(parents=True, exist_ok=True)
    (qual_dir / f"capacity-{model_id}.json").write_text(
        json.dumps(capacity_report_to_dict(report), indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _v4_check_probe(
    runner: Any, cap_rep: Any, *, model_id: str, qual_dir: Path
) -> tuple[Any, bool, str | None]:
    """Run the X1 check probe on a RESOLVED v3 report, rewrite ``capacity-<model>.json`` with it,
    print the outcome, and return the new report, whether the stage must stop, and the exception
    text when the probe raised (ruling P19: recorded as ``CHECK_PROBE_EXCEPTION: <type>``, a hard stop)."""
    from paper1 import nvidia_capacity_qualification as cq
    from paper1.nvidia_calibration import (
        CHECK_PROBE_RATE_FRACTION,
        ProbeObservation,
        capacity_report_to_dict,
        check_probe_exception_evaluation,
        check_probe_hard_reasons,
        check_probe_outcome,
        evaluate_check_probe,
    )
    from paper1.nvidia_runtime import BudgetExceededError, OwnershipError, ProcessStopError

    rate = CHECK_PROBE_RATE_FRACTION * float(cap_rep.lambda_cap_hat)
    detail: str | None = None
    try:
        evaluation = evaluate_check_probe(runner.run_poisson_probe(rate))
    except (BudgetExceededError, OwnershipError, ProcessStopError):
        # Stop and ownership signals (UnconfirmedStopError included) are not probe outcomes: they
        # reach estimate's outer handler and the L4/L8/L9 stop handling, as from any other step.
        raise
    except Exception as exc:  # noqa: BLE001 - X1: a fail is always recorded (ruling P19)
        detail = f"{type(exc).__name__}: {str(exc)[:2000]}"
        partial = getattr(runner, "last_probe_observation", None)
        evaluation = check_probe_exception_evaluation(
            rate, exc, partial if isinstance(partial, ProbeObservation) else None
        )
    cap_rep = cq.with_check_probe(cap_rep, evaluation)
    # evidence first: the capacity file carries the probe before any verdict is acted on
    (qual_dir / f"capacity-{model_id}.json").write_text(
        json.dumps(capacity_report_to_dict(cap_rep), indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    outcome = check_probe_outcome(evaluation)
    where = f"({model_id}, check probe at {rate:.4f} rps = {CHECK_PROBE_RATE_FRACTION:.2f} x lambda_cap_hat)"
    if outcome == "HARD_OVERLOAD":
        print(f"CHECK_PROBE_HARD_OVERLOAD: {', '.join(check_probe_hard_reasons(evaluation))} {where}", file=sys.stderr)
        if detail is not None:
            print(f"  check probe exception: {detail}", file=sys.stderr)
        return cap_rep, True, detail
    if outcome == "FAIL_RECORDED":
        print(f"CHECK_PROBE_FAIL_RECORDED: {', '.join(evaluation.reasons)} {where}", file=sys.stderr)
    return cap_rep, False, None


def _run_estimate_cmd(
    args: argparse.Namespace,
    runtime_hooks: Mapping[str, Any],
) -> int:
    import time

    from paper1.nvidia_calibration import (
        DEADLINE_CAL_RHO,
        CalibrationConfig,
        capacity_report_to_dict,
        capacity_search,
        deadline_calibration_to_dict,
        estimate_campaign_eta_from_probes,
        run_deadline_calibration,
    )
    from paper1.nvidia_qualification import (
        preflight_report_from_dict,
        qualification_report_from_dict,
    )
    from paper1.nvidia_runtime import BudgetExceededError, BudgetWatchdog

    campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    rt_cfg_est = _load_production_runtime_config(campaign_dir)
    if not _verify_execution_assets_ready(
        campaign_dir,
        runtime_hooks,
        rt_cfg_est if isinstance(rt_cfg_est, Mapping) else None,
        release_path=getattr(args, "release", None),  # as collect
    ):
        return _refuse('estimate', 'NOT_VERIFY_EXECUTION_ASSETS_READY_CAMPAIGN_DIR_RUNTIME_HOOKS', 'condition: not _verify_execution_assets_ready( campaign_dir, runtime_hooks, rt_cfg_est if isinstance(rt_cfg_est, Mapping) else None, )')
    est_refusal = v4_estimate_refusal(campaign_dir, args.campaign)
    if est_refusal is not None:
        print(est_refusal, file=sys.stderr)
        return 2
    auth = _require_valid_manifest_authorization(
        args.authorization,
        expected_scope=args.campaign,
        campaign_dir=campaign_dir,
        stage_scope="estimate",
    )
    if auth is None:
        return _refuse('estimate', 'AUTH_IS_NONE', 'condition: auth is None')
    qual_dir = campaign_dir / "qualification"
    pre_path = qual_dir / "preflight-report.json"
    if not pre_path.is_file():
        pre_path = campaign_dir / "preflight.json"
    qual_path = qual_dir / "qualification-report.json"
    if not qual_path.is_file():
        qual_path = campaign_dir / "qualification.json"
    if not pre_path.is_file() or not qual_path.is_file():
        return _refuse('estimate', 'NOT_PRE_PATH_IS_FILE_OR_NOT_QUAL_PATH_IS_FILE', 'condition: not pre_path.is_file() or not qual_path.is_file()')
    owned_servers: list[Any] = []
    watchdog: Any = None
    try:
        validate_v4_runtime_config(_load_production_runtime_config(campaign_dir), campaign_dir)
        watchdog = BudgetWatchdog(
            campaign_id=args.campaign,
            campaign_dir=campaign_dir,
            authorization_sha256=str(auth["authorization_sha256"]),
            max_seconds=float(auth["max_seconds"]),
            max_usd=float(auth["max_usd"]),
            hourly_rate_usd=authorized_hourly_rate(auth, args.campaign),
            clock=runtime_hooks.get("watchdog_clock") or time.monotonic,
        )
        watchdog.check_and_advance("stage_boundary")

        pre_rep = preflight_report_from_dict(json.loads(pre_path.read_text(encoding="utf-8")))
        q_rep = qualification_report_from_dict(json.loads(qual_path.read_text(encoding="utf-8")))
        if not pre_rep.preflight_ok or not q_rep.main_allowed or q_rep.status != "QUALIFIED":
            return _refuse('estimate', 'NOT_PRE_REP_PREFLIGHT_OK_OR_NOT_Q_REP_MAIN_ALLOWED_OR_Q_REP', 'condition: not pre_rep.preflight_ok or not q_rep.main_allowed or q_rep.status != "QUALIFIED"')
        capacity_runners = runtime_hooks.get("capacity_runners") or runtime_hooks.get(
            "capacity_probes"
        )
        # Campaign v4 (signed CAP-CAL decision C4): only the models that have runs in this
        # campaign are calibrated; a campaign with FINAL runs is never calibrated.
        v4_cfg, _ = _resolve_campaign_toml_and_config(
            campaign_dir,
            args.campaign,
            hooks=runtime_hooks,
            rt_cfg=rt_cfg_est if isinstance(rt_cfg_est, Mapping) else None,
        )
        v4_models: tuple[str, ...] | None = None
        if is_v4_campaign(args.campaign, v4_cfg):
            v4_refusal, v4_models = v4_estimate_models(args.campaign, v4_cfg)
            if v4_refusal is not None:
                print(v4_refusal, file=sys.stderr)
                return 2
        deadline_probes = runtime_hooks.get("deadline_probes")
        deadline_runner = runtime_hooks.get("deadline_runner")
        deadline_runs = runtime_hooks.get("deadline_calibrations")
        rt_cfg_loaded = _load_production_runtime_config(campaign_dir)
        rt_cfg: dict[str, Any] = dict(rt_cfg_loaded) if isinstance(rt_cfg_loaded, Mapping) else {}
        if isinstance(runtime_hooks.get("runtime_config"), Mapping):
            rt_cfg.update(runtime_hooks["runtime_config"])
        for sw_key in ("server_switcher", "lifecycle_manager", "condition_switch_hook"):
            if sw_key in runtime_hooks and sw_key not in rt_cfg:
                rt_cfg[sw_key] = runtime_hooks[sw_key]
        cap_q_settings: tuple[int, int] | None = None
        if v4_models is not None:
            # Signed uniform-cap amendment B2 / R5: the closed-loop qualification takes its replicate
            # count and D16 target from the signed table only; refused before any server work.
            from paper1.nvidia_capacity_qualification import (
                CapacityQualificationConfigError,
                capacity_qualification_from_runtime_config,
            )

            try:
                cap_q_settings = capacity_qualification_from_runtime_config(rt_cfg)
            except CapacityQualificationConfigError as exc:
                print(f"estimate refused: {exc}", file=sys.stderr)
                return 2
        # Reviewer ruling X1 (2026-11-27): one release resolver for estimate and collect, after the
        # campaign's own refusals and before any server work. Only a v4 estimate runs a release-bound
        # runtime (the closed-loop qualification); older estimates never read a release.
        est_release = ResolvedRelease(None, None)
        if v4_models is not None:
            try:
                est_release = resolve_stage_release(
                    "estimate", campaign_dir, args.campaign, runtime_hooks, getattr(args, "release", None)
                )
            except StageReleaseRefused as refused:
                return _refuse("estimate", refused.code, refused.detail)
        if not isinstance(capacity_runners, Mapping) and rt_cfg:
            _ensure_cli_lifecycle_manager(
                rt_cfg, campaign_dir, watchdog=watchdog, owned_out=owned_servers
            )
            # Calibration traffic obeys the campaign [limits] (request timeout, outstanding cap).
            camp_limits_cfg, _ = _resolve_campaign_toml_and_config(
                campaign_dir, args.campaign, hooks=runtime_hooks, rt_cfg=rt_cfg
            )
            camp_limits = getattr(camp_limits_cfg, "limits", None)
            if camp_limits is not None:
                rt_cfg.setdefault("request_timeout_s", float(camp_limits.request_timeout_s))
                rt_cfg.setdefault("outstanding_cap", int(camp_limits.outstanding_cap))
            if v4_models is not None:
                built_est = _build_production_estimate_probes(
                    rt_cfg,
                    campaign_dir,
                    models=v4_models,
                    label_free_campaign_id=args.campaign,
                )
            else:
                built_est = _build_production_estimate_probes(rt_cfg, campaign_dir)
            if built_est is not None:
                capacity_runners, deadline_probes = built_est
        if not isinstance(capacity_runners, Mapping):
            return _refuse('estimate', 'NOT_ISINSTANCE_CAPACITY_RUNNERS_MAPPING', 'condition: not isinstance(capacity_runners, Mapping)')
        src_sha = q_rep.source_sha256
        cfg_sha = q_rep.config_sha256
        rt_sha = q_rep.runtime_sha256
        raw_inv = dict(runtime_hooks.get("raw_file_inventory") or q_rep.raw_file_inventory or {})
        if "operator_cost_approved" in runtime_hooks:
            op_approved = runtime_hooks["operator_cost_approved"] is True
        else:
            op_approved = auth.get("operator_cost_approved", True) is True

        qual_dir.mkdir(parents=True, exist_ok=True)
        estimate_summary: dict[str, Any] = {
            "schema_version": "paper1-nvidia-estimate-v2",
            "campaign_id": args.campaign,
            "capacities": {},
            "deadline_calibrations": {},
        }
        from paper1.nvidia_contract import ArrivalMode, expand_runs

        camp_obj_eta, _ = _resolve_campaign_toml_and_config(
            campaign_dir,
            args.campaign,
            hooks=runtime_hooks,
            rt_cfg=rt_cfg if isinstance(rt_cfg, Mapping) else None,
        )
        active_est_models = (
            {r.model_id for r in expand_runs(camp_obj_eta)}
            if camp_obj_eta is not None and camp_obj_eta.schema_version != "1.0.0"
            else {"main7b", "external3b"}
        )

        estimate_models = v4_models if v4_models is not None else ("main7b", "external3b")
        # Signed CAP-CAL decision C5: resolve and validate every prompt pool before a model
        # server is started, and say why when the workload is refused.
        from paper1.nvidia_calibration import CapCalWorkloadError

        for model_id in estimate_models:
            pool_resolver = getattr(capacity_runners.get(model_id), "prompt_pool", None)
            if callable(pool_resolver):
                try:
                    pool_resolver()
                except CapCalWorkloadError as exc:
                    print(f"estimate refused: {exc}", file=sys.stderr)
                    return 2

        resolved_probe_rates: dict[str, float] = {}
        for model_id in estimate_models:
            watchdog.check_and_advance("stage_boundary")
            runner = capacity_runners.get(model_id)
            if runner is None:
                if model_id not in active_est_models:
                    continue
                return _refuse('estimate', 'RUNNER_IS_NONE', 'condition: runner is None')

            switcher = (
                rt_cfg.get("server_switcher")
                or rt_cfg.get("lifecycle_manager")
                or rt_cfg.get("condition_switch_hook")
            )
            if switcher is not None:
                if hasattr(switcher, "switch_model"):
                    b_url = switcher.switch_model(model_id)
                elif callable(switcher):
                    b_url = switcher(model_id, "C")
                else:
                    b_url = _resolve_model_base_url(rt_cfg, model_id)
            else:
                b_url = _resolve_model_base_url(rt_cfg, model_id)

            if b_url and not _check_http_health(b_url):
                return _refuse('estimate', 'B_URL_AND_NOT_CHECK_HTTP_HEALTH_B_URL', 'condition: b_url and not _check_http_health(b_url)')
            if b_url and hasattr(runner, "set_base_url"):
                runner.set_base_url(b_url)
            model_inv = dict(raw_inv)
            model_inv.setdefault(f"qualification/capacity-{model_id}.jsonl", pre_rep.evidence_sha256)
            if cap_q_settings is not None:
                # Signed uniform-cap amendment B2 (2026-11-25): lambda_cap_hat := mu_hat(16) of a
                # closed-loop k = 16 qualification; the CAP-CAL bisection and R0 are not run in v4.
                q_runner = runtime_hooks.get("capacity_qualification_runner")
                if not callable(q_runner):
                    q_runner = _make_qualification_runner(
                        campaign_id=args.campaign, campaign_dir=campaign_dir, release=est_release.release,
                        authorization=Path(args.authorization), rt_cfg=rt_cfg, runtime_hooks=runtime_hooks,
                        watchdog=watchdog, model_id=model_id, base_url=b_url or None,
                        limits={
                            "request_timeout_s": int(v4_cfg.limits.request_timeout_s),
                            "drain_timeout_s": int(v4_cfg.limits.drain_timeout_s),
                            "outstanding_cap": int(v4_cfg.limits.outstanding_cap),
                        },
                    )
                cap_rep = _v4_capacity_qualification(
                    campaign_id=args.campaign, campaign_dir=campaign_dir, model_id=model_id,
                    runner_obj=runner, replicates=cap_q_settings[0],
                    qualification_completions=cap_q_settings[1], qualification_runner=q_runner,
                    provenance={"source_sha256": src_sha, "config_sha256": cfg_sha,
                                "runtime_sha256": rt_sha, "raw_file_inventory": model_inv},
                )
                # evidence first: the capacity file is written whatever the status
                _write_capacity_v3(qual_dir, model_id, cap_rep)
            else:
                cap_cfg = CalibrationConfig(
                    model_id=model_id,
                    operator_cost_approved=op_approved,
                    source_sha256=src_sha,
                    config_sha256=cfg_sha,
                    runtime_sha256=rt_sha,
                    raw_file_inventory=model_inv,
                )
                cap_rep = capacity_search(runner, cap_cfg)
            if cap_rep.status != "RESOLVED" or cap_rep.lambda_cap_hat is None:
                failure_reason = (
                    "CAPACITY_REPLICATES_DISAGREE"
                    if cap_rep.status == "CAPACITY_REPLICATES_DISAGREE"
                    else "CAPACITY_UNRESOLVED"
                )
                _write_estimate_failure(
                    campaign_dir, failure_reason, model_id=model_id, capacity_report=cap_rep,
                    r0_evidence=getattr(runner, "last_r0_evidence", None), estimate_summary=estimate_summary,
                )
                return _refuse('estimate', 'CAP_REP_STATUS_RESOLVED_OR_CAP_REP_LAMBDA_CAP_HAT_IS_NONE', 'condition: cap_rep.status != "RESOLVED" or cap_rep.lambda_cap_hat is None')
            if cap_q_settings is not None:
                # Signed uniform-cap amendment X1 (2026-11-25): one check probe at 0.80 x
                # lambda_cap_hat (480 s / 120 s) before DEADLINE-CAL. Recorded whatever its outcome;
                # it stops the stage only on HARD_OVERLOAD and never changes the RESOLVED status.
                watchdog.check_and_advance("stage_boundary")
                cap_rep, hard_stop, probe_exc = _v4_check_probe(
                    runner, cap_rep, model_id=model_id, qual_dir=qual_dir
                )
                if hard_stop:
                    _write_estimate_failure(
                        campaign_dir, "CHECK_PROBE_HARD_OVERLOAD", model_id=model_id, capacity_report=cap_rep,
                        estimate_summary=estimate_summary, detail=probe_exc,
                    )
                    return _refuse('estimate', 'CHECK_PROBE_HARD_OVERLOAD', f'model {model_id}: see the CHECK_PROBE_HARD_OVERLOAD line above and capacity-{model_id}.json')
            resolved_probe_rates[model_id] = float(cap_rep.lambda_cap_hat)
            cap_dict = capacity_report_to_dict(cap_rep)
            if cap_q_settings is None:  # the v3 file was written above, before the status check
                (qual_dir / f"capacity-{model_id}.json").write_text(
                    json.dumps(cap_dict, indent=2, sort_keys=True, allow_nan=False) + "\n",
                    encoding="utf-8",
                )
            estimate_summary["capacities"][model_id] = cap_dict

            dl_probe_obj = (
                deadline_probes.get(model_id) if isinstance(deadline_probes, Mapping) else None
            )
            if hasattr(dl_probe_obj, "set_lambda_cap"):
                dl_probe_obj.set_lambda_cap(float(cap_rep.lambda_cap_hat))

            if isinstance(deadline_runs, Mapping) and model_id in deadline_runs:
                dl_run = deadline_runs[model_id]
            elif isinstance(deadline_probes, Mapping) and callable(deadline_probes.get(model_id)):
                dl_run = run_deadline_calibration(
                    model_id=model_id,
                    probe_runner=deadline_probes[model_id],
                    source_sha256=src_sha,
                )
            elif callable(deadline_runner):
                dl_run = run_deadline_calibration(
                    model_id=model_id,
                    runner=deadline_runner,
                    source_sha256=src_sha,
                )
            else:
                return _refuse('estimate', 'NOT_CALLABLE_DEADLINE_RUNNER', 'else of: callable(deadline_runner)')
            dl_dict = deadline_calibration_to_dict(dl_run)
            (qual_dir / f"deadline-cal-{model_id}.json").write_text(
                json.dumps(dl_dict, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            estimate_summary["deadline_calibrations"][model_id] = dl_dict

            cap_workload = getattr(runner, "workload_fingerprint", None)
            if isinstance(cap_workload, Mapping):
                cap_cal_evidence = {
                    "schema_version": "paper1-cap-cal-evidence-v1",
                    "model_id": model_id,
                    "workload": dict(cap_workload),
                    "r0": getattr(runner, "last_r0_evidence", None),
                    "lambda_cap_hat_rps": float(cap_rep.lambda_cap_hat),
                    "bracket_rps": list(cap_rep.bracket) if cap_rep.bracket else None,
                    "deadline_cal_rho": DEADLINE_CAL_RHO,
                    "deadline_cal_rate_rps": getattr(dl_probe_obj, "last_rate_rps", None),
                }
                if v4_models is not None:
                    # C3: realised mark counts of R0, of every probe and of DEADLINE-CAL.
                    cap_cal_evidence["schema_version"] = "paper1-cap-cal-evidence-v2"
                    # B2: no R0 and no bisection; the replicates' orders are recorded instead.
                    cap_cal_evidence["capacity_method"] = cap_rep.method or "CAP_CAL_BISECTION"
                    cap_cal_evidence["qualification_replicates"] = [
                        {k: r.get(k) for k in ("replicate", "seed", "run_id", "reuse_factor", "attempted_requests")}
                        for r in cap_rep.replicates
                    ]
                    cap_cal_evidence["replayed_segments"] = list(
                        getattr(runner, "replayed_segments", ())
                    )
                (qual_dir / f"capacity-workload-{model_id}.json").write_text(
                    json.dumps(cap_cal_evidence, indent=2, sort_keys=True, allow_nan=False) + "\n",
                    encoding="utf-8",
                )
                estimate_summary.setdefault("capacity_workloads", {})[model_id] = cap_cal_evidence

        switcher = (
            rt_cfg.get("server_switcher")
            or rt_cfg.get("lifecycle_manager")
            or rt_cfg.get("condition_switch_hook")
        )
        if switcher is not None and hasattr(switcher, "drain_and_stop"):
            switcher.drain_and_stop()

        skeletons_source = runtime_hooks.get("skeletons")
        if skeletons_source is None and isinstance(rt_cfg, Mapping):
            skeletons_source = rt_cfg.get("skeletons")
            if skeletons_source is None:
                skel_path_raw = rt_cfg.get("skeletons_path")
                if skel_path_raw:
                    skel_path = Path(str(skel_path_raw))
                    if not skel_path.is_absolute():
                        skel_path = campaign_dir / skel_path
                else:
                    skel_path = campaign_dir / "manifest" / "skeletons.json"
                if skel_path.is_file() and not skel_path.is_symlink():
                    loaded_skel = json.loads(skel_path.read_text(encoding="utf-8"))
                    if isinstance(loaded_skel, list) and len(loaded_skel) > 0:
                        skeletons_source = loaded_skel
                    elif (
                        isinstance(loaded_skel, Mapping)
                        and isinstance(loaded_skel.get("skeletons"), list)
                        and len(loaded_skel["skeletons"]) > 0
                    ):
                        skeletons_source = loaded_skel["skeletons"]

        if skeletons_source is None:
            qual_skel_path = campaign_dir / "qualification" / "skeletons.json"
            if qual_skel_path.is_file() and not qual_skel_path.is_symlink():
                loaded_skel = json.loads(qual_skel_path.read_text(encoding="utf-8"))
                if isinstance(loaded_skel, list) and len(loaded_skel) > 0:
                    skeletons_source = loaded_skel
                elif (
                    isinstance(loaded_skel, Mapping)
                    and isinstance(loaded_skel.get("skeletons"), list)
                    and len(loaded_skel["skeletons"]) > 0
                ):
                    skeletons_source = loaded_skel["skeletons"]

        if skeletons_source is None:
            skeletons_source = _load_open_loop_skeletons_from_workload(
                campaign_dir, rt_cfg=rt_cfg
            )

        if skeletons_source is None:
            return _refuse('estimate', 'SKELETONS_SOURCE_IS_NONE', 'condition: skeletons_source is None')

        skel_list = [
            dict(s)
            if isinstance(s, Mapping)
            else {
                "run_id": s.run_id,
                "model_id": s.model_id,
                "stage": s.stage,
                "rho_nominal": s.rho_nominal,
                "unit_arrival_offsets_s": list(s.unit_arrival_offsets_s),
                "skeleton_sha256": s.skeleton_sha256,
            }
            for s in skeletons_source
        ]

        speed_probes_raw = runtime_hooks.get("speed_probes")
        if isinstance(speed_probes_raw, Mapping):
            probe_rates_rps = {str(k): float(v) for k, v in speed_probes_raw.items()}
        else:
            probe_rates_rps = resolved_probe_rates

        eta_attempt_budgets: Mapping[str, int] | None = None
        eta_open_loop_offsets: Mapping[str, float] | None = None
        raw_budgets_hook = runtime_hooks.get("attempt_budgets") or (
            rt_cfg.get("attempt_budgets") if isinstance(rt_cfg, Mapping) else None
        )
        if isinstance(raw_budgets_hook, Mapping):
            eta_attempt_budgets = {str(k): int(v) for k, v in raw_budgets_hook.items()}
        else:
            if camp_obj_eta is not None:
                closed_budgets: dict[str, int] = {}
                for r in expand_runs(camp_obj_eta):
                    if r.model_id not in probe_rates_rps:
                        continue
                    if r.arrival_mode not in {
                        ArrivalMode.POISSON_RHO, ArrivalMode.PERIODIC_POISSON, ArrivalMode.GAMMA_RENEWAL
                    }:
                        closed_budgets[r.model_id] = (
                            closed_budgets.get(r.model_id, 0) + int(r.attempt_budget)
                        )
                if closed_budgets:
                    eta_attempt_budgets = closed_budgets
                from paper1.nvidia_workload import map_e4_integrated_intensity

                ol_offsets: dict[str, float] = {}
                for s in skel_list:
                    m_id = str(s.get("model_id", ""))
                    if m_id not in probe_rates_rps:
                        continue
                    u_offs = s.get("unit_arrival_offsets_s")
                    if not isinstance(u_offs, list) or not u_offs:
                        continue
                    last_u = float(u_offs[-1])
                    lam_cap = float(probe_rates_rps[m_id])
                    if str(s.get("stage", "")) == "E4":
                        ol_offsets[str(s["run_id"])] = map_e4_integrated_intensity(
                            last_u, lambda_cap=lam_cap
                        )
                    else:
                        rho_v = float(s.get("rho_nominal") or 0.4)
                        ol_offsets[str(s["run_id"])] = last_u / (rho_v * lam_cap)
                eta_open_loop_offsets = ol_offsets

        eta_estimate = estimate_campaign_eta_from_probes(
            probe_rates_rps,
            attempt_budgets=eta_attempt_budgets,
            open_loop_last_offsets_s=eta_open_loop_offsets,
            max_seconds=float(auth["max_seconds"]),
            max_usd=float(auth["max_usd"]),
            hourly_rate_usd=authorized_hourly_rate(auth, args.campaign),
        )
        estimate_summary["eta_estimate"] = eta_estimate
        if runtime_hooks.get("enforce_eta_budget") is True and not eta_estimate.get("within_budget", False):
            return _refuse('estimate', 'RUNTIME_HOOKS_GET_ENFORCE_ETA_BUDGET_IS_TRUE_AND_NOT_ETA_EST', 'condition: runtime_hooks.get("enforce_eta_budget") is True and not eta_estimate.get("within_budget", False)')

        qual_dir.mkdir(parents=True, exist_ok=True)
        (qual_dir / "skeletons.json").write_text(
            json.dumps(skel_list, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        man_dir = campaign_dir / "manifest"
        man_dir.mkdir(parents=True, exist_ok=True)
        man_skel = man_dir / "skeletons.json"
        if not man_skel.exists() or man_skel.stat().st_size == 0:
            man_skel.write_text(
                json.dumps(skel_list, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        estimate_summary["skeletons"] = skel_list

        budget_overrun = _stage_end_budget_check(watchdog, "estimate")
        if budget_overrun is not None:
            estimate_summary["budget_overrun"] = budget_overrun  # L8.3; within caps the file is unchanged

        (campaign_dir / "estimate.json").write_text(
            # final review item 6: strict JSON, a non-finite value written as null (never a crash
            # after the paid work); allow_nan=False only together with _json_safe
            json.dumps(_json_safe(estimate_summary), indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        if budget_overrun is not None:
            _report_budget_overrun_kept("estimate", budget_overrun)
        stale_failure = qual_dir / ESTIMATE_FAILURE_NAME
        if stale_failure.is_file():
            # this attempt succeeded: the failure record of an earlier attempt is history
            stale_failure.replace(_superseded_name(stale_failure))
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, BudgetExceededError) as exc:
        partial = locals().get("estimate_summary")
        _write_estimate_failure(
            campaign_dir, f"ESTIMATE_EXCEPTION_{type(exc).__name__}", detail=str(exc)[:2000],
            estimate_summary=partial if isinstance(partial, Mapping) else None,
        )
        print(f"estimate failed: {type(exc).__name__}: {str(exc)[:2000]}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # SignalTerminated included (L8.4)
        _bill_interrupted_stage(watchdog)
        raise
    finally:
        _stop_owned_cli_servers(owned_servers)
        _close_watchdogs(watchdog)
    return 0


_CLOSING_TERMINAL_RUN_STATUSES = frozenset({"COMPLETE", "PARTIAL", "FAILED"})


def _closing_check_preconditions(
    campaign_dir: Path, campaign_id: str, cfg: Any, models: Sequence[str]
) -> tuple[str, str] | None:
    """S6 step 4: every ledger entry of each model is terminal and no launcher lock is held.

    Returns ``(code, detail)`` of the refusal, or None."""
    lock = campaign_dir / "manifest" / "launcher.lock.json"
    if os.path.lexists(lock):
        return "CLOSING_BEFORE_LAST_FINAL_RUN", f"{lock} exists: a launcher may still be running"
    ledger_path = campaign_dir / "manifest" / "campaign-ledger.json"
    if ledger_path.is_symlink() or not ledger_path.is_file():
        return "CLOSING_BEFORE_LAST_FINAL_RUN", f"no campaign ledger at {ledger_path}"
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return "CLOSING_BEFORE_LAST_FINAL_RUN", f"{ledger_path}: {type(exc).__name__}"
    runs = ledger.get("runs") if isinstance(ledger, dict) else None
    if not isinstance(runs, Mapping) or ledger.get("campaign_id") != campaign_id:
        return "CLOSING_BEFORE_LAST_FINAL_RUN", f"{ledger_path} is not the ledger of {campaign_id}"
    from paper1.nvidia_contract import expand_runs

    for model_id in models:
        planned = [r.run_id for r in expand_runs(cfg) if r.model_id == model_id]
        for run_id in planned:
            entry = runs.get(run_id)
            status = entry.get("status") if isinstance(entry, Mapping) else None
            if status not in _CLOSING_TERMINAL_RUN_STATUSES:
                return "CLOSING_BEFORE_LAST_FINAL_RUN", f"{model_id}: run {run_id} is {status!r}, not terminal"
        for run_id, entry in runs.items():
            if isinstance(entry, Mapping) and entry.get("model_id") == model_id and (
                entry.get("status") not in _CLOSING_TERMINAL_RUN_STATUSES
            ):
                return "CLOSING_BEFORE_LAST_FINAL_RUN", f"{model_id}: run {run_id} is {entry.get('status')!r}"
    return None


def _closing_opening(qual_dir: Path, model_id: str, completions: int) -> tuple[dict[str, Any], str] | str:
    """S6 step 5: the opening capacity report (the verbatim DEV copy bound by C8) and its file SHA-256,
    or the refusal detail."""
    from paper1 import nvidia_capacity_qualification as cq
    from paper1.nvidia_calibration import CAPACITY_SCHEMA_V3, capacity_report_from_dict

    path = qual_dir / f"capacity-{model_id}.json"
    if path.is_symlink() or not path.is_file():
        return f"no opening report {path}"
    raw = path.read_bytes()
    try:
        opening = json.loads(raw)
        capacity_report_from_dict(opening)  # the evidence digest of the opening is verified
    except (KeyError, TypeError, ValueError) as exc:
        return f"{path}: {type(exc).__name__}: {str(exc)[:300]}"
    if not isinstance(opening, dict) or opening.get("schema_version") != CAPACITY_SCHEMA_V3:
        return f"{path}: not a {CAPACITY_SCHEMA_V3} report"
    if opening.get("status") != cq.STATUS_RESOLVED:
        return f"{path}: status {opening.get('status')!r}, not RESOLVED"
    if opening.get("qualification_completions") != completions:
        return (
            f"{path}: qualification_completions {opening.get('qualification_completions')!r} "
            f"differs from the closing check's {completions}"
        )
    return opening, hashlib.sha256(raw).hexdigest()


def _write_closing_report(closing_dir: Path, model_id: str, report: Mapping[str, Any]) -> str:
    """``closing/capacity-closing-<model>.json``, strict JSON, sorted keys; returns its relative path."""
    closing_dir.mkdir(parents=True, exist_ok=True)
    name = f"capacity-closing-{model_id}.json"
    (closing_dir / name).write_text(
        json.dumps(_json_safe(dict(report)), indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    return f"{closing_dir.name}/{name}"


def _run_closing_check_cmd(
    args: argparse.Namespace,
    runtime_hooks: Mapping[str, Any],
) -> int:
    """``paper1ctl closing-check``: the S6 closing capacity check (signed sample-size record 2026-12-04 §5).

    Form (i): after the last FINAL run of each model, two closed-loop k = 16 replicates (seeds 1101 and
    1102) on the label-free CAP-CAL TRAIN pool of the opening (DEV) campaign, in the mark-balanced
    order, with the qualification runner of estimate under the stage scope ``closing``. Everything is
    written under ``closing/``; the qualification files are never touched. The report compares the
    closing value with the opening value; a difference above 5 % is reported, never acted on (exit 0).

    Every model of the campaign must have finished its FINAL runs (and every model's server must be
    healthy) before either model's closing runs start. This is stricter than §5's per-model wording
    ("after that model's last FINAL run") and follows the §6A order: S6 runs once, at the end of FINAL.
    """
    import time

    from paper1 import nvidia_capacity_qualification as cq
    from paper1.nvidia_contract import ContractMode, expand_runs
    from paper1.nvidia_evidence import canonical_sha256
    from paper1.nvidia_runtime import BudgetExceededError, BudgetWatchdog

    campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    rt_loaded = _load_production_runtime_config(campaign_dir)
    rt_cfg: dict[str, Any] = dict(rt_loaded) if isinstance(rt_loaded, Mapping) else {}
    cfg, _ = _resolve_campaign_toml_and_config(campaign_dir, args.campaign, hooks=runtime_hooks, rt_cfg=rt_cfg)
    # 1. a campaign v4 with the FINAL contract mode
    if cfg is None or not is_v4_campaign(args.campaign, cfg) or cfg.contract_mode is not ContractMode.FINAL:
        return _refuse(
            "closing-check", "CLOSING_NOT_V4_FINAL",
            f"{args.campaign}: the closing check runs in a campaign v4 with contract mode FINAL "
            f"(got {getattr(cfg, 'contract_mode', None)!r})",
        )
    # 2. a stage authorization with stage_scope closing
    auth = _require_valid_manifest_authorization(
        args.authorization, expected_scope=args.campaign, campaign_dir=campaign_dir, stage_scope="closing"
    )
    if auth is None:
        return _refuse("closing-check", "AUTH_IS_NONE", "no valid stage authorization with stage_scope 'closing'")
    # 3. the signed [capacity_qualification] table of the FINAL campaign: two replicates
    try:
        replicates, completions = cq.capacity_qualification_from_runtime_config(rt_cfg)
    except cq.CapacityQualificationConfigError as exc:
        return _refuse("closing-check", "CLOSING_REPLICATES_NOT_2", str(exc))
    if replicates != cq.CLOSING_REPLICATES:
        return _refuse(
            "closing-check", "CLOSING_REPLICATES_NOT_2",
            f"capacity_qualification_replicates is {replicates}, the closing check takes {cq.CLOSING_REPLICATES}",
        )
    models = tuple(m for m in ("main7b", "external3b") if any(r.model_id == m for r in expand_runs(cfg)))
    # 4. after the model's last FINAL run
    refusal = _closing_check_preconditions(campaign_dir, args.campaign, cfg, models)
    if refusal is not None:
        return _refuse("closing-check", *refusal)
    # 5. the opening value
    qual_dir = campaign_dir / "qualification"
    openings: dict[str, tuple[dict[str, Any], str]] = {}
    for model_id in models:
        opened = _closing_opening(qual_dir, model_id, completions)
        if isinstance(opened, str):
            return _refuse("closing-check", "CLOSING_OPENING_INVALID", f"{model_id}: {opened}")
        openings[model_id] = opened
    # 6. the TRAIN pool of the opening campaign, the one the opening value was measured on
    capacity_runners = runtime_hooks.get("capacity_runners")
    pools: dict[str, tuple[Any, tuple[dict[str, Any], ...]]] = {}
    for model_id in models:
        if isinstance(capacity_runners, Mapping) and model_id in capacity_runners:
            probe = capacity_runners[model_id]
        else:
            opening_id = cq.S6_OPENING_CAMPAIGN[model_id]
            opening_dir = resolve_campaign_dir(args.root, opening_id)
            # Review M1 (batch 2): the opening campaign's own runtime config only; never the environment
            # variable fallback of _load_production_runtime_config, never None.
            opening_rt_path = opening_dir / "manifest" / "runtime-config.json"
            try:
                if opening_rt_path.is_symlink() or not opening_rt_path.is_file():
                    raise ValueError(f"no runtime config {opening_rt_path}")
                opening_rt = json.loads(opening_rt_path.read_text(encoding="utf-8"))
                if not isinstance(opening_rt, dict):
                    raise ValueError(f"{opening_rt_path} is not a JSON object")  # noqa: TRY004
            except (OSError, ValueError) as exc:
                return _refuse("closing-check", "CLOSING_POOL_MISMATCH", f"{model_id}: opening campaign: {exc}")
            probe = _LiveCapProbe(
                model_id, "", runtime_cfg=opening_rt, campaign_dir=opening_dir, label_free_campaign_id=opening_id,
            )
        try:
            pool = tuple(probe.prompt_pool())
            workload_path = qual_dir / f"capacity-workload-{model_id}.json"
            opening_workload = json.loads(workload_path.read_text(encoding="utf-8"))["workload"]
            matches = canonical_sha256(dict(probe.workload_fingerprint)) == canonical_sha256(opening_workload)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            return _refuse("closing-check", "CLOSING_POOL_MISMATCH", f"{model_id}: {type(exc).__name__}: {str(exc)[:300]}")
        if not matches:
            return _refuse(
                "closing-check", "CLOSING_POOL_MISMATCH",
                f"{model_id}: the pool's workload fingerprint differs from qualification/capacity-workload-{model_id}.json",
            )
        if any(str(row.get("split")) != "TRAIN" for row in pool):
            return _refuse("closing-check", "CLOSING_POOL_MISMATCH", f"{model_id}: a pool row is not TRAIN")
        pools[model_id] = (probe, pool)

    try:
        est_release = resolve_stage_release(
            "closing-check", campaign_dir, args.campaign, runtime_hooks, getattr(args, "release", None)
        )
    except StageReleaseRefused as refused:
        return _refuse("closing-check", refused.code, refused.detail)

    closing_dir = campaign_dir / cq.CLOSING_DIRNAME
    owned_servers: list[Any] = []
    watchdog: Any = None
    try:
        validate_v4_runtime_config(rt_cfg, campaign_dir)
        watchdog = BudgetWatchdog(
            campaign_id=args.campaign,
            campaign_dir=campaign_dir,
            authorization_sha256=str(auth["authorization_sha256"]),
            max_seconds=float(auth["max_seconds"]),
            max_usd=float(auth["max_usd"]),
            hourly_rate_usd=authorized_hourly_rate(auth, args.campaign),
            clock=runtime_hooks.get("watchdog_clock") or time.monotonic,
        )
        watchdog.check_and_advance("stage_boundary")
        if isinstance(runtime_hooks.get("runtime_config"), Mapping):
            rt_cfg.update(runtime_hooks["runtime_config"])
        for sw_key in ("server_switcher", "lifecycle_manager", "condition_switch_hook"):
            if sw_key in runtime_hooks and sw_key not in rt_cfg:
                rt_cfg[sw_key] = runtime_hooks[sw_key]
        if not isinstance(capacity_runners, Mapping) and rt_cfg:
            _ensure_cli_lifecycle_manager(rt_cfg, campaign_dir, watchdog=watchdog, owned_out=owned_servers)
        limits = {
            "request_timeout_s": int(cfg.limits.request_timeout_s),
            "drain_timeout_s": int(cfg.limits.drain_timeout_s),
            "outstanding_cap": int(cfg.limits.outstanding_cap),
        }
        switcher = (
            rt_cfg.get("server_switcher") or rt_cfg.get("lifecycle_manager") or rt_cfg.get("condition_switch_hook")
        )

        def _server_url(model_id: str) -> Any:
            if switcher is not None and hasattr(switcher, "switch_model"):
                return switcher.switch_model(model_id)
            if callable(switcher):
                return switcher(model_id, "C")
            return _resolve_model_base_url(rt_cfg, model_id)

        # Review I1 (batch 2): every model's server is health-checked before the first replicate of any
        # model, so that a refusal writes nothing. Checked in reverse order: with a single-GPU switcher
        # the last server started is the first model's, which the loop below then reuses.
        for model_id in reversed(models):
            b_url = _server_url(model_id)
            if b_url and not _check_http_health(b_url):
                return _refuse("closing-check", "SERVER_NOT_HEALTHY", f"{model_id}: {b_url} (before any replicate)")
        written: list[str] = []
        for model_id in models:
            watchdog.check_and_advance("stage_boundary")
            _probe, pool = pools[model_id]
            b_url = _server_url(model_id)
            if b_url and not _check_http_health(b_url):
                # lost after the pre-check: a stage failure (servers stopped in finally), not a refusal
                raise RuntimeError(f"SERVER_NOT_HEALTHY: {model_id}: {b_url} (after the pre-check)")
            q_runner = runtime_hooks.get("capacity_qualification_runner")
            if not callable(q_runner):
                q_runner = _make_qualification_runner(
                    campaign_id=args.campaign, campaign_dir=campaign_dir, release=est_release.release,
                    authorization=Path(args.authorization), rt_cfg=rt_cfg, runtime_hooks=runtime_hooks,
                    watchdog=watchdog, model_id=model_id, base_url=b_url or None, limits=limits,
                    stage_scope="closing",
                )
            model_dir = closing_dir / cq.QUALIFICATION_DIRNAME / model_id
            if os.path.lexists(model_dir):
                # an earlier closing-check attempt: its evidence is kept, never overwritten
                model_dir.replace(_superseded_name(model_dir))
            opening, opening_sha = openings[model_id]
            try:
                entries, aggregate = cq.run_qualification(
                    campaign_id=args.campaign, model_id=model_id, pool=pool, replicates=cq.CLOSING_REPLICATES,
                    qualification_completions=completions, qual_dir=closing_dir, runner=q_runner,
                )
            except cq.QualificationStopped as stopped:
                # evidence first: the UNRESOLVED closing report, then the stop signal reaches the handler
                rel = _write_closing_report(closing_dir, model_id, cq.build_closing_check_report(
                    model_id=model_id, opening=opening, opening_sha256=opening_sha, entries=stopped.entries,
                    aggregate=stopped.aggregate, qualification_completions=completions,
                ))
                print(f"CLOSING_CHECK_STOPPED ({model_id}): {rel} written UNRESOLVED", file=sys.stderr)
                raise stopped.signal from None
            report = cq.build_closing_check_report(
                model_id=model_id, opening=opening, opening_sha256=opening_sha, entries=entries,
                aggregate=aggregate, qualification_completions=completions,
            )
            written.append(_write_closing_report(closing_dir, model_id, report))
        if switcher is not None and hasattr(switcher, "drain_and_stop"):
            switcher.drain_and_stop()
        budget_overrun = _stage_end_budget_check(watchdog, "closing-check")
        if budget_overrun is not None:
            _report_budget_overrun_kept("closing-check", budget_overrun)
        for rel in written:
            print(f"CLOSING_CHECK_WRITTEN {rel}")
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, BudgetExceededError) as exc:
        print(f"closing-check failed: {type(exc).__name__}: {str(exc)[:2000]}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # SignalTerminated included (L8.4)
        _bill_interrupted_stage(watchdog)
        raise
    finally:
        _stop_owned_cli_servers(owned_servers)
        _close_watchdogs(watchdog)
    return 0


def _start_check_pool(
    role: str,
    model_id: str,
    campaign_dir: Path,
    root: Path,
    rt_cfg: Mapping[str, Any],
    runtime_hooks: Mapping[str, Any],
) -> tuple[tuple[dict[str, Any], ...], dict[str, Any]]:
    """(pool, workload fingerprint) of the per-model start check: the DEV opening's CAP-CAL workload.

    FINAL (record 1 §9.1-9.2): the labelled CAPACITY_MEASUREMENT set of FINAL's own assets, selected label-free
    under the DEV opening campaign id (the selection that gave the DEV opening value). TOPUP (ruling Q22 d): the
    DEV opening campaign's own workload, read as the S6 closing check reads it. The ``capacity_runners`` hook
    replaces the pool source in tests. Raises on any problem (the caller refuses)."""
    from paper1 import nvidia_capacity_qualification as cq

    opening_id = cq.S6_OPENING_CAMPAIGN[model_id]
    capacity_runners = runtime_hooks.get("capacity_runners")
    if isinstance(capacity_runners, Mapping) and model_id in capacity_runners:
        probe = capacity_runners[model_id]
        return tuple(probe.prompt_pool()), dict(probe.workload_fingerprint)
    if role == "FINAL":
        from paper1.nvidia_calibration import select_cap_cal_prompt_pool_label_free
        from paper1.nvidia_workload import load_capacity_measurement_bundles

        _bundles, tree = _load_workload_bundles_and_dir_from_cfg(rt_cfg, campaign_dir)
        if tree is None:
            raise ValueError("no workload asset tree: the labelled capacity-measurement set is read from it")
        capacity = load_capacity_measurement_bundles(tree)
        if not capacity:
            raise ValueError(f"no labelled CAPACITY_MEASUREMENT set in {tree} (record 1 §9.1; rebuild the assets)")
        pool, fingerprint = select_cap_cal_prompt_pool_label_free(
            capacity, model_id, campaign_id=opening_id, bank_split=_load_bank_split(tree))
        return tuple(pool), dict(fingerprint)
    opening_dir = resolve_campaign_dir(root, opening_id)
    opening_rt_path = opening_dir / "manifest" / "runtime-config.json"
    if opening_rt_path.is_symlink() or not opening_rt_path.is_file():
        raise ValueError(f"no runtime config {opening_rt_path} of the DEV opening campaign")
    opening_rt = json.loads(opening_rt_path.read_text(encoding="utf-8"))
    if not isinstance(opening_rt, dict):
        raise ValueError(f"{opening_rt_path} is not a JSON object")  # noqa: TRY004
    probe = _LiveCapProbe(model_id, "", runtime_cfg=opening_rt, campaign_dir=opening_dir,
                          label_free_campaign_id=opening_id)
    return tuple(probe.prompt_pool()), dict(probe.workload_fingerprint or {})


def _run_qualify_model_cmd(
    args: argparse.Namespace,
    runtime_hooks: Mapping[str, Any],
) -> int:
    """``paper1ctl qualify --model <id>``: the per-model start check of FINAL v4 and of the top-up.

    Record 1 of 2026-12-07 §9 (FINAL qualifies on itself), reviewer ruling 2026-12-08 (second) Q17, Q19 and
    Q22 d. Right before one model's block (after the server restart): the two closed-loop k = 16 replicates
    of the DEV opening (seeds 1101, 1102) on the DEV opening's workload, the ratio against the DEV opening
    capacity (the verbatim copy ``qualification/capacity-<model>.json``, only read) with the 5 % rule, and
    ``qualification/final-start-capacity-<model>.json`` (FINAL) or ``topup-start-capacity-<model>.json``
    (top-up). No rate is re-derived and no DEV report is copied. The replicate evidence goes under
    ``qualification/start-check/``. Exit 0 when the block may start; 2 when it may not (reported) or on any
    refusal. In the top-up only a model with topped-up cells in ``manifest/topup-selection.json`` qualifies.

    The A/B/C overhead blocks are not run here: the campaign's two-model A/B/C report is written by the plain
    ``qualify`` before candidate-main (see the I1b report: the placement of FINAL's A/B/C awaits a ruling).
    """
    import time

    from paper1 import nvidia_capacity_qualification as cq
    from paper1.nvidia_contract import expand_runs
    from paper1.nvidia_evidence import canonical_sha256
    from paper1.nvidia_qualification import preflight_report_from_dict
    from paper1.nvidia_runtime import BudgetExceededError, BudgetWatchdog

    model_id = str(args.model)
    campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    rt_loaded = _load_production_runtime_config(campaign_dir)
    rt_cfg: dict[str, Any] = dict(rt_loaded) if isinstance(rt_loaded, Mapping) else {}
    cfg, _ = _resolve_campaign_toml_and_config(campaign_dir, args.campaign, hooks=runtime_hooks, rt_cfg=rt_cfg)
    role = per_model_start_role(args.campaign, cfg)
    if role is None or not is_v4_campaign(args.campaign, cfg):
        return _refuse("qualify", "QUALIFY_MODEL_NOT_APPLICABLE",
                       f"{args.campaign}: --model qualifies one model of the FINAL v4 or top-up campaign; other "
                       "campaigns run `qualify` without it")
    if model_id not in PER_MODEL_MODELS:
        return _refuse("qualify", "QUALIFY_MODEL_UNKNOWN", f"{model_id!r} is not one of {list(PER_MODEL_MODELS)}")
    if cfg is None:
        return _refuse("qualify", "QUALIFY_MODEL_CONFIG_UNRESOLVED", f"the config of {args.campaign} is not resolved")
    model_runs = [r for r in expand_runs(cfg) if str(r.model_id) == model_id]
    gates: list[dict[str, str]] = []
    replacements: list[dict[str, Any]] = []
    if role == "TOPUP":
        topup_refusal, selected = v4_topup_selection(campaign_dir, list(expand_runs(cfg)), None)
        if topup_refusal is not None:
            return _refuse("qualify", "TOPUP_SELECTION_REFUSED", topup_refusal)
        cells = {(str(r.stage), str(r.cell_id)) for r in selected if str(r.model_id) == model_id}
        if not cells:
            return _refuse("qualify", "TOPUP_MODEL_HAS_NO_CELLS",
                           f"{model_id} has no topped-up cell in {TOPUP_SELECTION_NAME}; only a model with topped-up "
                           "cells qualifies (reviewer ruling 2026-12-08 Q22 d)")
        body = json.loads((campaign_dir / TOPUP_SELECTION_NAME).read_text(encoding="utf-8"))
        gates = [dict(e) for e in body["cells"] if (e["stage"], e["cell_id"]) in cells]
    elif role == "REPLACEMENT":
        # batch plan I3: the named replacements (all main7b) must pass the selection rules before qualifying
        repl_refusal, selected = v4_replacement_selection(campaign_dir, list(expand_runs(cfg)), None)
        if repl_refusal is not None:
            return _refuse("qualify", "REPLACEMENT_SELECTION_REFUSED", repl_refusal)
        if not any(str(r.model_id) == model_id for r in selected):
            return _refuse("qualify", "REPLACEMENT_MODEL_HAS_NO_RUN",
                           f"{model_id} has no named replacement run in {REPLACEMENT_SELECTION_NAME}")
        replacements = [dict(e) for e in _read_replacement_selection(campaign_dir)]  # type: ignore[union-attr]
    elif not model_runs:
        return _refuse("qualify", "QUALIFY_MODEL_HAS_NO_BLOCK", f"{args.campaign} has no run of {model_id}")
    auth = _require_valid_manifest_authorization(
        args.authorization, expected_scope=args.campaign, campaign_dir=campaign_dir, stage_scope="qualify"
    )
    if auth is None:
        return _refuse("qualify", "AUTH_IS_NONE", "no valid stage authorization with stage_scope 'qualify'")
    qual_dir = campaign_dir / "qualification"
    pre_path = qual_dir / "preflight-report.json"
    try:
        if pre_path.is_symlink() or not pre_path.is_file():
            raise ValueError(f"no {pre_path}")
        if not preflight_report_from_dict(json.loads(pre_path.read_text(encoding="utf-8"))).preflight_ok:
            raise ValueError(f"{pre_path} is not passing")
    except (KeyError, TypeError, ValueError, OSError) as exc:
        return _refuse("qualify", "START_CHECK_PREFLIGHT_NOT_OK", f"the campaign's own preflight: {exc}")
    try:
        replicates, completions = cq.capacity_qualification_from_runtime_config(rt_cfg)
    except cq.CapacityQualificationConfigError as exc:
        return _refuse("qualify", "START_CHECK_REPLICATES_NOT_2", str(exc))
    if replicates != len(cq.CLOSING_PAIRED_SEEDS):
        return _refuse("qualify", "START_CHECK_REPLICATES_NOT_2",
                       f"capacity_qualification_replicates is {replicates}; the start check pairs seeds "
                       f"{list(cq.CLOSING_PAIRED_SEEDS)} with the DEV opening (record 1 §2)")
    opened = _closing_opening(qual_dir, model_id, completions)
    if isinstance(opened, str):
        return _refuse("qualify", "START_CHECK_OPENING_INVALID", f"{model_id}: {opened}")
    opening, opening_sha = opened
    try:
        pool, fingerprint = _start_check_pool(role, model_id, campaign_dir, args.root, rt_cfg, runtime_hooks)
        opening_workload = json.loads(
            (qual_dir / f"capacity-workload-{model_id}.json").read_text(encoding="utf-8"))["workload"]
        matches = canonical_sha256(dict(fingerprint)) == canonical_sha256(opening_workload)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        return _refuse("qualify", "START_CHECK_POOL_MISMATCH", f"{model_id}: {type(exc).__name__}: {str(exc)[:300]}")
    if not matches:
        return _refuse("qualify", "START_CHECK_POOL_MISMATCH",
                       f"{model_id}: the pool's workload fingerprint differs from the DEV opening's "
                       f"qualification/capacity-workload-{model_id}.json")
    if not pool or any(str(row.get("split")) != "TRAIN" for row in pool):
        return _refuse("qualify", "START_CHECK_POOL_MISMATCH", f"{model_id}: an empty pool or a row that is not TRAIN")
    try:
        release = resolve_stage_release("qualify --model", campaign_dir, args.campaign, runtime_hooks,
                                        getattr(args, "release", None))
    except StageReleaseRefused as refused:
        return _refuse("qualify", refused.code, refused.detail)

    name = cq.start_check_report_name(role, model_id)
    start_dir = qual_dir / cq.START_CHECK_DIRNAME
    owned_servers: list[Any] = []
    watchdog: Any = None
    try:
        validate_v4_runtime_config(rt_cfg, campaign_dir)
        watchdog = BudgetWatchdog(
            campaign_id=args.campaign,
            campaign_dir=campaign_dir,
            authorization_sha256=str(auth["authorization_sha256"]),
            max_seconds=float(auth["max_seconds"]),
            max_usd=float(auth["max_usd"]),
            hourly_rate_usd=authorized_hourly_rate(auth, args.campaign),
            clock=runtime_hooks.get("watchdog_clock") or time.monotonic,
        )
        watchdog.check_and_advance("stage_boundary")
        if isinstance(runtime_hooks.get("runtime_config"), Mapping):
            rt_cfg.update(runtime_hooks["runtime_config"])
        for sw_key in ("server_switcher", "lifecycle_manager", "condition_switch_hook"):
            if sw_key in runtime_hooks and sw_key not in rt_cfg:
                rt_cfg[sw_key] = runtime_hooks[sw_key]
        q_runner = runtime_hooks.get("capacity_qualification_runner")
        if not callable(q_runner) and rt_cfg:
            _ensure_cli_lifecycle_manager(rt_cfg, campaign_dir, watchdog=watchdog, owned_out=owned_servers)
        limits = {
            "request_timeout_s": int(cfg.limits.request_timeout_s),
            "drain_timeout_s": int(cfg.limits.drain_timeout_s),
            "outstanding_cap": int(cfg.limits.outstanding_cap),
        }
        switcher = (
            rt_cfg.get("server_switcher") or rt_cfg.get("lifecycle_manager") or rt_cfg.get("condition_switch_hook")
        )
        # the restart this check follows: recorded before the server starts (ruling Q19)
        append_server_session(campaign_dir, command="qualify --model", model_ids=[model_id])
        if switcher is not None and hasattr(switcher, "switch_model"):
            b_url = switcher.switch_model(model_id)
        elif callable(switcher):
            b_url = switcher(model_id, "C")
        else:
            b_url = _resolve_model_base_url(rt_cfg, model_id)
        if b_url and not _check_http_health(b_url):
            raise RuntimeError(f"SERVER_NOT_HEALTHY: {model_id}: {b_url}")
        if not callable(q_runner):
            q_runner = _make_qualification_runner(
                campaign_id=args.campaign, campaign_dir=campaign_dir, release=release.release,
                authorization=Path(args.authorization), rt_cfg=rt_cfg, runtime_hooks=runtime_hooks,
                watchdog=watchdog, model_id=model_id, base_url=b_url or None, limits=limits,
                stage_scope="qualify",
            )
        model_dir = start_dir / cq.QUALIFICATION_DIRNAME / model_id
        if os.path.lexists(model_dir):
            # an earlier attempt: its evidence is kept, never overwritten
            model_dir.replace(_superseded_name(model_dir))

        def _build(entries: Sequence[Mapping[str, Any]], aggregate: Mapping[str, Any]) -> dict[str, Any]:
            common = {"model_id": model_id, "opening": opening, "opening_sha256": opening_sha, "entries": entries,
                      "aggregate": aggregate, "qualification_completions": completions}
            if role == "TOPUP":
                return cq.build_topup_start_check_report(**common, gates=gates)
            if role == "REPLACEMENT":
                return cq.build_replacement_start_check_report(**common, replacements=replacements)
            return cq.build_final_start_check_report(**common)

        def _write(report: Mapping[str, Any]) -> str:
            text = json.dumps(_json_safe(dict(report)), indent=2, sort_keys=True, allow_nan=False) + "\n"
            (qual_dir / name).write_text(text, encoding="utf-8")
            return hashlib.sha256(text.encode("utf-8")).hexdigest()

        try:
            entries, aggregate = cq.run_qualification(
                campaign_id=args.campaign, model_id=model_id, pool=pool, replicates=replicates,
                qualification_completions=completions, qual_dir=start_dir, runner=q_runner,
            )
        except cq.QualificationStopped as stopped:
            # evidence first (no START_CHECK_REPORT event: the block gate refuses), then the stop signal
            _write(_build(stopped.entries, stopped.aggregate))
            print(f"START_CHECK_STOPPED ({model_id}): qualification/{name} written, the block may not start",
                  file=sys.stderr)
            raise stopped.signal from None
        report = _build(entries, aggregate)
        sha = _write(report)
        append_server_session(campaign_dir, command="qualify --model", model_ids=[model_id],
                              event=START_CHECK_REPORT_EVENT, report=name, report_sha256=sha)
        if switcher is not None and hasattr(switcher, "drain_and_stop"):
            switcher.drain_and_stop()
        budget_overrun = _stage_end_budget_check(watchdog, "qualify")
        if budget_overrun is not None:
            _report_budget_overrun_kept("qualify", budget_overrun)
        label = f"{role}_START_CHECK_WRITTEN"
        print(f"{label} qualification/{name} ratio {report['ratio']!r} decision {report['decision']}")
        may_key = {"FINAL": "final_block_may_start", "TOPUP": "topup_collect_may_start",
                   "REPLACEMENT": "replacement_collect_may_start"}[role]
        may_start = report[may_key]
        if not may_start:
            code = {"FINAL": "FINAL_START_STOP", "TOPUP": "TOPUP_START_NOT_COLLECTED",
                    "REPLACEMENT": "REPLACEMENT_START_NOT_COLLECTED"}[role]
            tail = f"; gate status {report['gate_status']}" if role == "TOPUP" else ""
            if role == "REPLACEMENT":
                tail = "; each lost run stays lost, its cell accepted with fewer runs (record 1 §6.1 a)"
            print(f"qualify refused: {code}: {model_id}: {report['decision']} ({report['reason']}); the block "
                  f"is not collected and the stop is reported (record 1 §9.4){tail}", file=sys.stderr)
            return 2
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, BudgetExceededError) as exc:
        print(f"qualify --model failed: {type(exc).__name__}: {str(exc)[:2000]}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # SignalTerminated included (L8.4)
        _bill_interrupted_stage(watchdog)
        raise
    finally:
        _stop_owned_cli_servers(owned_servers)
        _close_watchdogs(watchdog)
    return 0


ESTIMATE_FAILURE_NAME = "estimate-failure.json"


def _json_safe(value: Any) -> Any:
    """A JSON value with every non-finite float as null (the record stays strict JSON)."""
    import math

    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _write_estimate_failure(
    campaign_dir: Path,
    reason: str,
    *,
    model_id: str | None = None,
    capacity_report: Any | None = None,
    r0_evidence: Any | None = None,
    estimate_summary: Mapping[str, Any] | None = None,
    detail: str | None = None,
) -> None:
    """Record why ``estimate`` failed, with the numbers (Category A, decision of 2026-11-21).

    Diagnostic only: the verdict is unchanged. With a capacity search that did not resolve, the record
    carries its report (R0 and every probe evaluation with its observation and reasons) and the
    R0 evidence. Models that resolved before the failure keep their capacity and DEADLINE-CAL
    dictionaries. Written to ``qualification/estimate-failure.json``; a later successful estimate
    renames it. Each probe is summarised on stderr.
    """
    from paper1.nvidia_calibration import capacity_report_to_dict

    body: dict[str, Any] = {
        "schema_version": "paper1-nvidia-estimate-failure-v1",
        "status": "FAILED",
        "reason": reason,
        "detail": detail,
        "model_id": model_id,
    }
    lines: list[str] = []
    if capacity_report is not None:
        cap = _json_safe(capacity_report_to_dict(capacity_report))  # no digest: NaN allowed, then nulled
        body["capacity_report"] = cap
        r0_text = (
            "" if cap.get("method") == "CLOSED_LOOP_MU16"  # v3 (B2): no R0 step
            else f", r0 {cap.get('initial_r0_rps', cap.get('initial_r0'))} rps"
        )
        lines.append(f"  {model_id}: capacity {cap.get('status')}{r0_text}, {cap.get('probe_count')} probe(s)")
        for rep_entry in cap.get("replicates") or []:
            lines.append(
                f"    replicate {rep_entry.get('replicate')} (seed {rep_entry.get('seed')}): "
                f"{rep_entry.get('status')} {rep_entry.get('reason') or ''}, D16 {rep_entry.get('d16')}, "
                f"mu16 {rep_entry.get('mu16_rps')} rps, completed {rep_entry.get('completed_requests')}/"
                f"{rep_entry.get('attempted_requests')}"
            )
        for probe in cap.get("probes") or []:
            obs = probe.get("observation") or {}
            lines.append(
                f"    rate {probe.get('rate_rps')} rps: passed {probe.get('passed')}, reasons {probe.get('reasons')}, "
                f"completed {obs.get('completed_requests')}/{obs.get('attempted_requests')}, "
                f"lag p99 {obs.get('dispatch_lag_p99_s')} s, samples {obs.get('resource_samples_count')}, "
                f"queue {obs.get('window_mean_q')}"
            )
    if r0_evidence is not None:
        body["r0_evidence"] = _json_safe(r0_evidence)
    if estimate_summary is not None:
        body["completed_models"] = {
            "capacities": _json_safe(dict(estimate_summary.get("capacities") or {})),
            "deadline_calibrations": _json_safe(dict(estimate_summary.get("deadline_calibrations") or {})),
        }
    try:
        qual_dir = campaign_dir / "qualification"
        qual_dir.mkdir(parents=True, exist_ok=True)
        (qual_dir / ESTIMATE_FAILURE_NAME).write_text(
            json.dumps(body, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
        )
    except (OSError, TypeError, ValueError):
        pass
    if lines:
        sys.stderr.write("estimate capacity search:\n" + "\n".join(lines) + "\n")


def _resolve_campaign_confined_path(
    campaign_dir: Path,
    raw_path: object,
    *,
    label: str,
) -> tuple[Path, str]:
    import os
    import stat

    if not isinstance(raw_path, (str, Path)):
        raise ValueError(f"{label} path must be a string or Path")  # noqa: TRY004
    raw_str = str(raw_path).strip()
    if not raw_str or "\\" in raw_str:
        raise ValueError(f"{label} path is empty or contains invalid separators")
    if campaign_dir.is_symlink():
        raise ValueError("campaign_dir cannot be a symlink")
    raw_p = Path(raw_str)
    if ".." in raw_p.parts:
        raise ValueError(f"{label} path cannot contain '..' traversal")
    if raw_p.is_absolute():
        try:
            rel_p = raw_p.relative_to(campaign_dir)
        except ValueError as exc:
            raise ValueError(f"{label} path must be confined within campaign_dir") from exc
    else:
        rel_p = raw_p
    if rel_p.is_absolute() or rel_p.as_posix() in {"", "."} or ".." in rel_p.parts:
        raise ValueError(f"{label} relative path is invalid or escapes campaign_dir")
    cur = campaign_dir
    for part in rel_p.parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"symlink forbidden in {label} path: {rel_p.as_posix()}")
    if os.path.lexists(cur):
        cur_mode = cur.lstat().st_mode
        if stat.S_ISLNK(cur_mode):
            raise ValueError(f"symlink forbidden in {label} path: {rel_p.as_posix()}")
        if cur.is_dir():
            for root_str, dirs, files in os.walk(cur, followlinks=False):
                parent = Path(root_str)
                for name in (*dirs, *files):
                    entry = parent / name
                    mode = entry.lstat().st_mode
                    if stat.S_ISLNK(mode):
                        raise ValueError(
                            f"symlink forbidden inside {label}: {entry.relative_to(campaign_dir).as_posix()}"
                        )
                for name in files:
                    entry = parent / name
                    if not stat.S_ISREG(entry.lstat().st_mode):
                        raise ValueError(
                            f"non-regular file forbidden inside {label}: {entry.relative_to(campaign_dir).as_posix()}"
                        )
        elif not stat.S_ISREG(cur_mode):
            raise ValueError(f"non-regular file forbidden in {label} path: {rel_p.as_posix()}")
    return cur, rel_p.as_posix()


def _normalize_confined_schedule_dir(
    campaign_dir: Path,
    raw_loc: object,
) -> tuple[Path, str]:
    resolved_p, rel_posix = _resolve_campaign_confined_path(
        campaign_dir, raw_loc, label="warmup_schedule"
    )
    if resolved_p.name == "manifest.json":
        sched_dir_rel = Path(rel_posix).parent.as_posix()
        if sched_dir_rel in {"", "."}:
            raise ValueError("warmup_schedule manifest.json must reside in a subdirectory")
        return _resolve_campaign_confined_path(
            campaign_dir, sched_dir_rel, label="warmup_schedule_dir"
        )
    if resolved_p.suffix in {".json", ".jsonl"}:
        raise ValueError("warmup_schedule must be a schedule directory or manifest.json")
    return resolved_p, rel_posix


def _extract_schedule_dir_config(
    campaign_dir: Path,
    runtime_hooks: Mapping[str, Any],
    rt_cfg: Mapping[str, Any],
) -> tuple[Path, str, bool, str | None]:
    resolved_dirs: list[tuple[Path, str]] = []
    explicit_shas: list[str] = []
    sched_keys = (
        "warmup_schedule_dir",
        "schedule_dir",
        "frozen_schedule_dir",
        "warmup_schedule_manifest_path",
        "schedule_manifest_path",
    )
    for source in (runtime_hooks, rt_cfg):
        if not isinstance(source, Mapping):
            continue
        for key in sched_keys:
            if key in source and source[key] is not None:
                norm_dir, norm_rel = _normalize_confined_schedule_dir(campaign_dir, source[key])
                if (
                    key == "warmup_schedule_dir"
                    and source.get("workload_dir") is not None
                    and str(source.get("warmup_schedule_dir")) == str(source.get("workload_dir"))
                    and (norm_dir / "workloads").is_dir()
                    and not (norm_dir / "concrete-open-loop-schedules.jsonl").exists()
                ):
                    continue
                resolved_dirs.append((norm_dir, norm_rel))
        cs = source.get("concrete_schedules")
        if isinstance(cs, Mapping) and "WARMUP" in cs and cs["WARMUP"] is not None:
            wu_entry = cs["WARMUP"]
            if isinstance(wu_entry, Mapping):
                if "manifest_path" in wu_entry and wu_entry["manifest_path"] is not None:
                    resolved_dirs.append(
                        _normalize_confined_schedule_dir(campaign_dir, wu_entry["manifest_path"])
                    )
                else:
                    raise ValueError("concrete_schedules['WARMUP'] must specify manifest_path")
                if "manifest_sha256" in wu_entry and wu_entry["manifest_sha256"] is not None:
                    explicit_shas.append(str(wu_entry["manifest_sha256"]))
            elif isinstance(wu_entry, (str, Path)):
                resolved_dirs.append(_normalize_confined_schedule_dir(campaign_dir, wu_entry))
            else:
                raise ValueError("invalid concrete_schedules['WARMUP'] entry")
        for sha_key in ("warmup_schedule_manifest_sha256", "schedule_manifest_sha256"):
            if sha_key in source and source[sha_key] is not None:
                explicit_shas.append(str(source[sha_key]))

    unique_shas = {s for s in explicit_shas}
    if len(unique_shas) > 1:
        raise ValueError("conflicting warmup_schedule manifest_sha256 values in configuration")
    explicit_sha = explicit_shas[0] if explicit_shas else None

    if resolved_dirs:
        unique_rels = {rel for _, rel in resolved_dirs}
        if len(unique_rels) > 1:
            raise ValueError(
                f"conflicting warmup_schedule directory locations configured: {sorted(unique_rels)!r}"
            )
        sched_dir, sched_dir_rel = resolved_dirs[0]
        return sched_dir, sched_dir_rel, True, explicit_sha

    sched_dir, sched_dir_rel = _resolve_campaign_confined_path(
        campaign_dir, "qualification/frozen-schedules", label="warmup_schedule_dir"
    )
    return sched_dir, sched_dir_rel, bool(explicit_sha is not None), explicit_sha


def _load_verified_asset_manifest(
    asset_root: Path,
    *,
    runtime_hooks: Mapping[str, Any] | None = None,
) -> Any:
    from paper1.nvidia_workload import (
        _load_manifest,
        _read_json,
        _valid_sha256,
        _verify_file_inventory,
        _verify_tokenizer_receipt,
    )

    manifest = _load_manifest(asset_root)
    raw = _read_json(asset_root / "manifest.json")
    if not isinstance(raw, Mapping):
        raise ValueError("workload asset manifest must be a JSON object")  # noqa: TRY004
    allow_synthetic = isinstance(runtime_hooks, Mapping) and isinstance(
        runtime_hooks.get("synthetic_tokenizers"), Mapping
    )
    if not allow_synthetic:
        if raw.get("tokenizer_validation") != "LOCAL_TOKENIZER_INPUTS_CHECKED":
            raise ValueError(
                "production workload asset manifest requires tokenizer_validation='LOCAL_TOKENIZER_INPUTS_CHECKED' "
                "(synthetic fixture assets require explicit synthetic_tokenizers in runtime_hooks)"
            )
        snap_inputs = raw.get("snapshot_inputs")
        if not isinstance(snap_inputs, Mapping) or not snap_inputs:
            raise ValueError("workload asset manifest missing snapshot_inputs")
        for model_id, row in snap_inputs.items():
            if not isinstance(row, Mapping) or row.get("provenance_kind") != "LOCAL_TOKENIZER_SNAPSHOT":
                raise ValueError(
                    f"production workload asset snapshot for {model_id!r} requires "
                    "provenance_kind='LOCAL_TOKENIZER_SNAPSHOT'"
                )
            adapter_prov = row.get("adapter_provenance")
            if (
                not isinstance(adapter_prov, Mapping)
                or adapter_prov.get("loader") != "AutoTokenizer.from_pretrained"
                or adapter_prov.get("library") != "transformers"
                or adapter_prov.get("local_files_only") is not True
                or adapter_prov.get("trust_remote_code") is not False
                or not _valid_sha256(adapter_prov.get("chat_template_sha256"))
            ):
                raise ValueError(
                    f"production workload asset snapshot for {model_id!r} has invalid local "
                    "tokenizer adapter_provenance"
                )
    # Reviewer ruling 2026-12-10 Q46 (D5): the one shared field-set check of nvidia_workload, for 2.1.0 and 2.2.0
    # (2.2.0: FINAL-only trees carry capacity_measurement, every other tree must not).
    from paper1 import nvidia_workload as _nw

    field_set_errors = _nw.manifest_field_set_errors_for_tree(asset_root, raw)
    if field_set_errors:
        schema = raw.get("schema_version")
        label = "v2" if schema == "2.1.0" else "v4"
        raise ValueError(
            f"workload asset manifest schema {schema} must carry exactly the {label} field set: "
            f"{'; '.join(field_set_errors)}"
        )
    _verify_tokenizer_receipt(asset_root, raw)
    inv_errors: list[str] = []
    _verify_file_inventory(asset_root, dict(manifest.file_hashes), inv_errors)
    if inv_errors:
        raise ValueError(
            f"workload asset file inventory verification failed: {'; '.join(inv_errors)}"
        )
    return manifest


# ---------------------------------------------------------------------------------------------
# Campaign v4 execution gates (spec v4 S6; decisions of 2026-11-15). They only refuse: nothing
# on the request path changes. Order of work they enforce (order (e), sample-size record
# 2026-12-04 §6A.1, replacing order A): every calibration precedes the one FINAL scenario
# freeze, which precedes every FINAL run. The model freezes are no longer an input of the FINAL
# scenario freeze or of its main manifest (C1, C2, C4); the 7B and 3B model-freeze receipts are
# bound to the sealed inventory on the analysis side when FINAL is opened.
# ---------------------------------------------------------------------------------------------

V4_CAMPAIGN_ID_PREFIX = "nvidia-campaign-v4"
EXTERNAL3B_RECEIPT_PATH_KEY = "model_freeze_receipt_path_external3b"
EXTERNAL3B_RECEIPT_SHA256_KEY = "model_freeze_receipt_sha256_external3b"


def is_v4_campaign(campaign_id: object, cfg: Any | None = None) -> bool:
    """True for a campaign v4 directory: by its id, or by the schema of its resolved config."""
    return str(campaign_id).startswith(V4_CAMPAIGN_ID_PREFIX) or (
        getattr(cfg, "schema_version", None) == "1.3.0"
    )


def _v4_final_no_model_freeze() -> str:
    """The refusal text of a v4 FINAL that carries a model freeze: the manifest check's text
    (``nvidia_evidence.V4_FINAL_NO_MODEL_FREEZE``) plus the operator's remedy."""
    from paper1.nvidia_evidence import V4_FINAL_NO_MODEL_FREEZE

    return f"{V4_FINAL_NO_MODEL_FREEZE}; remove model_freeze_receipt_sha256 from the runtime config and approvals"


def v4_final_contract(contract_mode: object, campaign_id: object, cfg: Any | None = None) -> bool:
    """The one v4 FINAL condition of the manifest build and the collect path (reviewer round-16 ruling item 55 (1)):
    ``nvidia_evidence.v4_final_contract``, which the main-manifest check and build use too."""
    from paper1.nvidia_evidence import v4_final_contract as shared

    return shared(contract_mode, campaign_id, cfg)


def external3b_receipt_path(
    campaign_dir: Path,
    runtime_hooks: Mapping[str, Any] | None,
    rt_cfg: Mapping[str, Any] | None,
) -> Path | None:
    """Campaign-confined path of the 3B model-freeze receipt named by the runtime config."""
    merged = {
        **(dict(rt_cfg) if isinstance(rt_cfg, Mapping) else {}),
        **(dict(runtime_hooks) if isinstance(runtime_hooks, Mapping) else {}),
    }
    raw = merged.get(EXTERNAL3B_RECEIPT_PATH_KEY)
    if not raw:
        return None
    path, _rel = _resolve_campaign_confined_path(campaign_dir, raw, label=EXTERNAL3B_RECEIPT_PATH_KEY)
    return path


def v4_estimate_refusal(campaign_dir: Path, campaign_id: str, cfg: Any | None = None) -> str | None:
    """estimate may not rewrite calibration files once the scenario freeze exists."""
    if not is_v4_campaign(campaign_id, cfg):
        return None
    frozen = campaign_dir / "qualification" / "scenario-freeze.json"
    if os.path.lexists(frozen):
        return (
            "estimate refused: qualification/scenario-freeze.json exists; calibration files of a "
            "frozen campaign v4 directory are not rewritten (use a new campaign directory)"
        )
    return None


def v4_estimate_models(
    campaign_id: str, cfg: Any | None
) -> tuple[str | None, tuple[str, ...] | None]:
    """(refusal, models) for ``estimate`` in a campaign v4 directory (CAP-CAL decision C4).

    ``nvidia-campaign-v4-dev`` calibrates 7B, ``nvidia-campaign-v4-dev-3b`` calibrates 3B (the
    7B files there are verbatim copies and are not touched). A campaign with FINAL runs
    (``-final``, ``-main``) is refused: FINAL uses the DEV calibration unchanged. Without a
    resolved config nothing can be decided, so estimate is refused.
    """
    from paper1.nvidia_contract import Split, expand_runs

    if is_v4_topup_campaign(campaign_id, cfg):
        # Plan A1 Task 10 (DR-4 §5): a top-up re-uses the DEV calibration unchanged
        return (
            f"estimate refused: {campaign_id!r} is a top-up; a top-up campaign uses the DEV calibration "
            "(verbatim copies of the DEV files), it is never calibrated itself"
        ), None
    if is_v4_replacement_campaign(campaign_id, cfg):
        # batch plan I3 (record 1 §6.1 a: same cell, same size): a replacement runs on the DEV calibration
        return (
            f"estimate refused: {campaign_id!r} holds replacement runs; it uses the DEV calibration "
            "(verbatim copies of the DEV files), it is never calibrated itself"
        ), None
    if cfg is None:
        reason = (
            f"estimate refused: the config of campaign v4 {campaign_id!r} cannot be resolved; "
            "the models to calibrate are taken from it"
        )
        return reason, None
    runs = expand_runs(cfg)
    if any(run.split is Split.FINAL for run in runs):
        reason = (
            f"estimate refused: {campaign_id!r} has FINAL runs; FINAL uses the DEV calibration "
            "(verbatim copies of the DEV files), it is never calibrated itself"
        )
        return reason, None
    models = tuple(m for m in ("main7b", "external3b") if any(r.model_id == m for r in runs))
    if not models:
        return f"estimate refused: {campaign_id!r} has no runs", None
    return None, models


CAPACITY_WORKLOAD_INVENTORY_KEY = "qualification/capacity-workload-{model_id}.json"


def v4_capacity_workload_inventory(qual_dir: Path, model_ids: Sequence[str]) -> dict[str, str]:
    """SHA-256 of ``capacity-workload-<model>.json`` per frozen model (CAP-CAL decision C7).

    The file states on which workload lambda_cap was measured (source run, mark counts of every
    replayed segment). The scenario freeze of a campaign v4 binds it; a missing file refuses.
    """
    import hashlib

    inventory: dict[str, str] = {}
    for model_id in model_ids:
        path = qual_dir / f"capacity-workload-{model_id}.json"
        if path.is_symlink() or not path.is_file():
            raise ValueError(
                f"freeze refused: qualification/capacity-workload-{model_id}.json is missing; a "
                "campaign v4 scenario freeze binds the CAP-CAL workload evidence of every model"
            )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        inventory[CAPACITY_WORKLOAD_INVENTORY_KEY.format(model_id=model_id)] = digest
    return inventory


def v4_freeze_refusal(campaign_dir: Path, campaign_id: str, cfg: Any | None = None) -> str | None:
    """freeze may not run once any FINAL run artifact exists in the campaign directory."""
    if not is_v4_campaign(campaign_id, cfg):
        return None
    sealed = campaign_dir / "sealed-final"
    if sealed.is_symlink():
        return "freeze refused: sealed-final is a symlink"
    if sealed.is_dir():
        for entry in sealed.rglob("*"):
            if entry.is_symlink() or not entry.is_dir():
                return (
                    "freeze refused: FINAL run artifacts exist under sealed-final/ "
                    f"({entry.relative_to(campaign_dir).as_posix()}); the scenario freeze precedes "
                    "every FINAL run"
                )
    return None


# ---------------------------------------------------------------------------------------------
# DR-4 §5 top-up campaign (Plan A1 Task 10; cell table by reviewer ruling 2026-12-08 Q4). The cells that
# run are named in a selection file; at most one per gate and cell (MAX_TOP_UPS_PER_GATE_AND_CELL); the
# DEV calibration only (estimate refused, the freeze equals both DEV freezes); never after FINAL
# collection (sample-size record 2026-12-04 §6A.4-§6A.5: "after FINAL collection there are none").
# ---------------------------------------------------------------------------------------------

TOPUP_SELECTION_NAME = "manifest/topup-selection.json"
TOPUP_SELECTION_SCHEMA = "paper1-v4-topup-selection-v1"


def is_v4_topup_campaign(campaign_id: object, cfg: Any | None = None) -> bool:
    """True for the DR-4 §5 top-up campaign, by its id or by the id of its resolved config."""
    from paper1.nvidia_contract import V4_TOPUP_CAMPAIGN_ID

    return str(campaign_id) == V4_TOPUP_CAMPAIGN_ID or getattr(cfg, "campaign_id", None) == V4_TOPUP_CAMPAIGN_ID


def v4_topup_selection(
    campaign_dir: Path, ordered_runs: Sequence[Any], ledger_run_ids: set[str] | None
) -> tuple[str | None, list[Any]]:
    """(refusal, selected runs in schedule order) from ``manifest/topup-selection.json``.

    Schema ``{"schema": TOPUP_SELECTION_SCHEMA, "cells": [{"stage", "cell_id", "gate"}]}``. Each entry is a
    cell of ``v4_topup_cell_table()`` whose gate is ``V4_TOPUP_GATE_BY_STAGE[stage]``; no (gate, cell) more
    than ``MAX_TOP_UPS_PER_GATE_AND_CELL`` times; non-empty. When a campaign ledger exists, its run ids must
    equal the selected ones (one top-up round; a resume keeps the same selection).
    """
    from paper1.nvidia_contract import (
        MAX_TOP_UPS_PER_GATE_AND_CELL,
        V4_TOPUP_GATE_BY_STAGE,
        v4_topup_cell_table,
    )

    path = Path(campaign_dir) / TOPUP_SELECTION_NAME
    if path.is_symlink() or not path.is_file():
        return (
            f"collect refused: TOPUP_SELECTION_MISSING: {TOPUP_SELECTION_NAME} names the top-up cells to run "
            "(DR-4 §5: a top-up runs only the cells whose gate failed)"
        ), []
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"collect refused: TOPUP_SELECTION_INVALID: {TOPUP_SELECTION_NAME} is not JSON ({exc})", []
    entries = body.get("cells") if isinstance(body, dict) else None
    if (
        not isinstance(body, dict)
        or body.get("schema") != TOPUP_SELECTION_SCHEMA
        or set(body) != {"schema", "cells"}
        or not isinstance(entries, list)
        or any(
            not isinstance(e, dict)
            or set(e) != {"stage", "cell_id", "gate"}
            or not all(type(e[k]) is str for k in e)
            for e in entries
        )
    ):
        return (
            f"collect refused: TOPUP_SELECTION_INVALID: {TOPUP_SELECTION_NAME} must be "
            f'{{"schema": "{TOPUP_SELECTION_SCHEMA}", "cells": [{{"stage", "cell_id", "gate"}}]}}'
        ), []
    if not entries:
        return f"collect refused: TOPUP_SELECTION_EMPTY: {TOPUP_SELECTION_NAME} names no cell", []
    table = v4_topup_cell_table()
    counts: dict[tuple[str, str, str], int] = {}
    for entry in entries:
        key = (entry["stage"], entry["cell_id"])
        if key not in table:
            return (
                f"collect refused: TOPUP_CELL_UNKNOWN: {key[0]}/{key[1]} is not a cell of the top-up table"
            ), []
        if entry["gate"] != V4_TOPUP_GATE_BY_STAGE[key[0]]:
            return (
                f"collect refused: TOPUP_GATE_MISMATCH: {key[0]}/{key[1]} feeds gate "
                f"{V4_TOPUP_GATE_BY_STAGE[key[0]]}, not {entry['gate']}"
            ), []
        gate_cell = (entry["gate"], *key)
        counts[gate_cell] = counts.get(gate_cell, 0) + 1
        if counts[gate_cell] > MAX_TOP_UPS_PER_GATE_AND_CELL:
            return (
                f"collect refused: MAX_TOP_UPS_PER_GATE_AND_CELL: {entry['gate']} {key[0]}/{key[1]} is named more "
                f"than {MAX_TOP_UPS_PER_GATE_AND_CELL} time(s) (DR-4 §5: one extra seed per gate and cell)"
            ), []
    wanted = {(stage, cell_id) for _gate, stage, cell_id in counts}
    selected = [r for r in ordered_runs if (str(r.stage), str(r.cell_id)) in wanted]
    if ledger_run_ids is not None and {str(r.run_id) for r in selected} != set(ledger_run_ids):
        return (
            "collect refused: TOPUP_SELECTION_CHANGED: the campaign ledger holds other runs than the selection; "
            "a top-up campaign runs one round and resumes only with the same selection"
        ), []
    return None, selected


def v4_topup_before_final_refusal(campaign_dir: Path) -> str | None:
    """A top-up runs before FINAL collection only: refused once the sibling FINAL campaign directory has a
    FINAL artefact (the rule of :func:`v4_freeze_refusal`)."""
    final_dir = Path(campaign_dir).parent / V4_FINAL_CAMPAIGN_ID
    if not os.path.lexists(final_dir):
        return None
    reason = v4_freeze_refusal(final_dir, V4_FINAL_CAMPAIGN_ID)
    if reason is None:
        return None
    return (
        "top-up refused: TOPUP_AFTER_FINAL: the FINAL campaign has run artefacts; top-ups run before FINAL "
        f"collection and never after it (DR-4 §5, sample-size record §6A.5) [{reason}]"
    )


def v4_topup_ledger_run_ids(campaign_dir: Path) -> set[str] | None:
    """Run ids of the campaign ledger, or None when there is no ledger yet."""
    ledger_path = Path(campaign_dir) / "manifest" / "campaign-ledger.json"
    if not os.path.lexists(ledger_path):
        return None
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    runs = ledger.get("runs") if isinstance(ledger, dict) else None
    return {str(k) for k in runs} if isinstance(runs, dict) else set()


# ---------------------------------------------------------------------------------------------
# Replacement runs of lost OPEN-DEV SELECTION runs (signed record 1 of 2026-12-07 §6.1 (a); signed
# clarification note of 2026-12-08 line 1; reviewer ruling 2026-12-08; post-signature batch plan I3).
# A DEV OPEN-DEV SELECTION run lost to a client timeout (PARTIAL CLIENT_TIMEOUT_CONFIRMED_STOP) is replaced by
# one run of the campaign nvidia-campaign-v4-dev-replacement in the same cell and of the same size, seeds in
# the order 127, 131, 137, at most one per lost run, after DEV is complete and before the pre-FINAL gate. A
# lost replacement is accepted (never replaced) and reported. A run lost before measurement is the L5 rerun's,
# not a replacement's; TRAIN takes the top-up (§6.1 b); FINAL is never replaced (§6.1 c).
# ---------------------------------------------------------------------------------------------

REPLACEMENT_SELECTION_NAME = "manifest/replacement-selection.json"
REPLACEMENT_SELECTION_SCHEMA = "paper1-v4-replacement-selection-v1"
REPLACEMENT_REPORT_SCHEMA = "paper1-v4-replacement-report-v1"
V4_TOPUP_CAMPAIGN_DIR_ID = "nvidia-campaign-v4-dev-topup"
REPLACEMENT_COMPLETE = "REPLACEMENT_COMPLETE"
REPLACEMENT_NOT_YET_RUN = "REPLACEMENT_NOT_YET_RUN"
_REPLACEMENT_ENTRY_KEYS = frozenset({"lost_run_id", "lost_reason", "stage", "cell_id", "seed", "replacement_run_id"})


def is_v4_dev_contingent_campaign(campaign_id: object, cfg: Any | None = None) -> bool:
    """The top-up or the replacement: contingent DEV campaigns that use the DEV calibration unchanged (both DEV
    calibrations seated, the freeze equal to both DEV freezes; estimate refused)."""
    return is_v4_topup_campaign(campaign_id, cfg) or is_v4_replacement_campaign(campaign_id, cfg)


def _replacement_run_id(cell_id: str, seed: int) -> str:
    from paper1.nvidia_contract import V4_REPLACEMENT_CAMPAIGN_ID, V4_REPLACEMENT_STAGE

    return f"{V4_REPLACEMENT_CAMPAIGN_ID}-main7b-{V4_REPLACEMENT_STAGE}-{cell_id}-NATURAL_EOS-seed{seed}"


def _read_json_object(path: Path, label: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{label}: {path} is missing")
    body = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(body, dict):
        raise ValueError(f"{label}: {path} is not a JSON object")  # noqa: TRY004
    return body


def _dev_ledger_runs(root: Path) -> dict[str, Any]:
    """The run entries of the 7B DEV campaign ledger; raises ValueError(REPLACEMENT_BEFORE_DEV_COMPLETE) when
    there is none."""
    path = resolve_campaign_dir(root, V4_DEV_CAMPAIGN_ID) / "manifest" / "campaign-ledger.json"
    try:
        ledger = _read_json_object(path, "DEV ledger")
    except ValueError as exc:
        raise ValueError(f"REPLACEMENT_BEFORE_DEV_COMPLETE: no DEV campaign ledger ({exc}); a replacement runs "
                         "after DEV (record 1 of 2026-12-07 §6.1 a)") from None
    runs = ledger.get("runs")
    if not isinstance(runs, dict):
        raise ValueError(f"REPLACEMENT_BEFORE_DEV_COMPLETE: {path} has no runs")  # noqa: TRY004
    return runs


def v4_replacement_window_refusal(campaign_dir: Path) -> str | None:
    """A replacement runs before the pre-FINAL gate (record 1 §6.1 a). The gate runs off the pod and leaves no
    file there, so its observable successors close the window: the top-up campaign has a selection or a ledger
    (top-ups follow the gate, sample-size record §6A.4), or the FINAL campaign has a scenario freeze or a FINAL
    run artefact. None while the window is open."""
    root = Path(campaign_dir).parent
    topup = root / V4_TOPUP_CAMPAIGN_DIR_ID
    final = root / V4_FINAL_CAMPAIGN_ID
    markers = [topup / TOPUP_SELECTION_NAME, topup / "manifest" / "campaign-ledger.json",
               final / "qualification" / "scenario-freeze.json"]
    seen = [p for p in markers if os.path.lexists(p)]
    final_artefact = v4_freeze_refusal(final, V4_FINAL_CAMPAIGN_ID) if os.path.lexists(final) else None
    if not seen and final_artefact is None:
        return None
    named = [p.relative_to(root).as_posix() for p in seen] + ([final_artefact] if final_artefact else [])
    return ("REPLACEMENT_AFTER_PRE_FINAL_GATE: a replacement runs during DEV, before the pre-FINAL gate (record 1 "
            f"of 2026-12-07 §6.1 a); found {named}")


def _read_replacement_selection(campaign_dir: Path) -> list[dict[str, Any]] | str:
    path = Path(campaign_dir) / REPLACEMENT_SELECTION_NAME
    if path.is_symlink() or not path.is_file():
        return (f"collect refused: REPLACEMENT_SELECTION_MISSING: {REPLACEMENT_SELECTION_NAME} names the runs to "
                "replace (written by `prepare-operator-inputs.py name-replacement`)")
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"collect refused: REPLACEMENT_SELECTION_INVALID: {REPLACEMENT_SELECTION_NAME} is not JSON ({exc})"
    entries = body.get("replacements") if isinstance(body, dict) else None
    if (
        not isinstance(body, dict) or set(body) != {"schema", "replacements"}
        or body.get("schema") != REPLACEMENT_SELECTION_SCHEMA or not isinstance(entries, list)
        or any(not isinstance(e, dict) or set(e) != _REPLACEMENT_ENTRY_KEYS or type(e.get("seed")) is not int
               or not all(type(e[k]) is str for k in _REPLACEMENT_ENTRY_KEYS - {"seed"}) for e in entries)
    ):
        return (f"collect refused: REPLACEMENT_SELECTION_INVALID: {REPLACEMENT_SELECTION_NAME} must be "
                f'{{"schema": "{REPLACEMENT_SELECTION_SCHEMA}", "replacements": [{sorted(_REPLACEMENT_ENTRY_KEYS)}]}}')
    return [dict(e) for e in entries]


def replacement_selection_refusal(
    entries: Sequence[Mapping[str, Any]], dev_runs: Mapping[str, Any], *, complete: bool = False
) -> str | None:
    """The rules of record 1 §6.1 (a) on a selection: non-empty; the k-th entry takes the k-th seed of
    127, 131, 137; one replacement per lost run; the replacement's cell is the lost run's; each lost run is a
    DEV OPEN-DEV SELECTION run lost to a client timeout after measurement. Reviewer ruling 2026-12-09 Q35: the
    lost runs are the first ones in DEV run-table order (REPLACEMENT_ORDER); with ``complete`` (collect,
    qualify) every one of the first three lost runs is named (REPLACEMENT_SELECTION_INCOMPLETE)."""
    from paper1.nvidia_contract import (
        MAX_REPLACEMENTS_PER_LOST_RUN,
        V4_REPLACEMENT_SEEDS,
        V4_REPLACEMENT_STAGE,
    )

    if not entries:
        return f"REPLACEMENT_SELECTION_EMPTY: {REPLACEMENT_SELECTION_NAME} names no replacement"
    if len(entries) > len(V4_REPLACEMENT_SEEDS):
        return f"REPLACEMENT_SEEDS_EXHAUSTED: at most {len(V4_REPLACEMENT_SEEDS)} replacements (seeds {list(V4_REPLACEMENT_SEEDS)})"
    replaceable = replaceable_dev_runs()
    counts: dict[str, int] = {}
    for k, entry in enumerate(entries):
        lost = str(entry["lost_run_id"])
        counts[lost] = counts.get(lost, 0) + 1
        if counts[lost] > MAX_REPLACEMENTS_PER_LOST_RUN:
            return (f"MAX_REPLACEMENTS_PER_LOST_RUN: {lost} is named more than {MAX_REPLACEMENTS_PER_LOST_RUN} "
                    "time(s) (record 1 §6.1 a: at most one replacement per lost run)")
        if entry["seed"] != V4_REPLACEMENT_SEEDS[k]:
            return (f"REPLACEMENT_SEED_ORDER: replacement {k + 1} takes seed {V4_REPLACEMENT_SEEDS[k]}, not "
                    f"{entry['seed']} (record 1 §6.1 a: seeds in the order {list(V4_REPLACEMENT_SEEDS)})")
        refusal = _replacement_eligibility_refusal(lost, dev_runs)
        if refusal is not None:
            return refusal
        cell_id = replaceable[lost][0]
        if (entry["stage"] != V4_REPLACEMENT_STAGE or entry["cell_id"] != cell_id
                or entry["replacement_run_id"] != _replacement_run_id(cell_id, entry["seed"])):
            return (f"REPLACEMENT_CELL_MISMATCH: the replacement of {lost} runs in {V4_REPLACEMENT_STAGE}/{cell_id} "
                    f"as {_replacement_run_id(cell_id, entry['seed'])} (same cell, same size, record 1 §6.1 a)")
        if entry["lost_reason"] != REPLACEMENT_LOSS_REASON:
            return f"REPLACEMENT_NOT_A_CLIENT_TIMEOUT_LOSS: {lost}: lost_reason {entry['lost_reason']!r}"
    to_replace, _not_replaced = replacement_plan(dev_runs)
    named = [str(e["lost_run_id"]) for e in entries]
    if named != to_replace[: len(named)]:
        return (f"REPLACEMENT_ORDER: the lost runs are replaced in DEV run-table order, {to_replace}, not {named} "
                "(reviewer ruling 2026-12-09 Q35)")
    if complete and len(named) != len(to_replace):
        return (f"REPLACEMENT_SELECTION_INCOMPLETE: {to_replace[len(named):]} are lost and not yet named; the first "
                f"{len(to_replace)} lost run(s) in DEV run-table order are all replaced (record 1 §6.1 a; reviewer "
                "ruling 2026-12-09 Q35)")
    return None


def v4_replacement_selection(
    campaign_dir: Path, ordered_runs: Sequence[Any], ledger_run_ids: set[str] | None
) -> tuple[str | None, list[Any]]:
    """(refusal, the named replacement runs in schedule order) from ``manifest/replacement-selection.json``,
    re-checked against the DEV ledger of the sibling DEV campaign; when the campaign ledger exists, its run ids
    must equal the named ones (one round; a resume keeps the same selection)."""
    entries = _read_replacement_selection(campaign_dir)
    if isinstance(entries, str):
        return entries, []
    try:
        dev_runs = _dev_ledger_runs(Path(campaign_dir).parent)
    except ValueError as exc:
        return f"collect refused: {exc}", []
    refusal = v4_dev_complete_refusal(dev_runs) or replacement_selection_refusal(entries, dev_runs, complete=True)
    if refusal is not None:
        return f"collect refused: {refusal}", []
    wanted = {str(e["replacement_run_id"]) for e in entries}
    selected = [r for r in ordered_runs if str(r.run_id) in wanted]
    if len(selected) != len(wanted):
        return "collect refused: REPLACEMENT_RUN_UNKNOWN: a named replacement run is not a run of the campaign", []
    if ledger_run_ids is not None and {str(r.run_id) for r in selected} != set(ledger_run_ids):
        return ("collect refused: REPLACEMENT_SELECTION_CHANGED: the campaign ledger holds other runs than the "
                "selection; the replacement campaign runs one round and resumes only with the same selection"), []
    return None, selected


def name_next_replacement(root: Path, lost_run_id: str | None = None) -> dict[str, Any]:
    """The run-limits tool: name the replacement of the next lost run, in DEV run-table order (reviewer ruling
    2026-12-09 Q35), with the next seed of 127, 131, 137 and append it to
    ``<root>/nvidia-campaign-v4-dev-replacement/manifest/replacement-selection.json``.

    The lost runs are read from the DEV ledger; ``lost_run_id``, when given, must be the run the table order
    names next (REPLACEMENT_ORDER otherwise). With more than three lost runs the first three in that order are
    replaced; naming a later one is refused (REPLACEMENT_NOT_REPLACED, reported by ``replacement-report``).
    Refused (ValueError, nothing written) before DEV is complete, after the pre-FINAL gate, once the
    replacement collect has started (its ledger exists), for a run that is not a DEV OPEN-DEV SELECTION run
    lost to a client timeout (FINAL never; a lost replacement never; a run lost before measurement follows
    L5), for a lost run already replaced, and when the three seeds are used. Returns the new entry."""
    from paper1.nvidia_contract import (
        MAX_REPLACEMENTS_PER_LOST_RUN,
        V4_REPLACEMENT_CAMPAIGN_ID,
        V4_REPLACEMENT_SEEDS,
    )

    root = Path(root)
    campaign_dir = resolve_campaign_dir(root, V4_REPLACEMENT_CAMPAIGN_ID)
    dev_runs = _dev_ledger_runs(root)
    refusal = v4_dev_complete_refusal(dev_runs) or v4_replacement_window_refusal(campaign_dir)
    if refusal is None and lost_run_id is not None:
        refusal = _replacement_eligibility_refusal(str(lost_run_id), dev_runs)
    if refusal is None and v4_topup_ledger_run_ids(campaign_dir) is not None:
        refusal = ("REPLACEMENT_SELECTION_CLOSED: the replacement campaign ledger exists; every lost run is known "
                   "once DEV is complete, so all replacements are named before the replacement collect starts")
    if refusal is not None:
        raise ValueError(refusal)
    path = campaign_dir / REPLACEMENT_SELECTION_NAME
    entries: list[dict[str, Any]] = []
    if os.path.lexists(path):
        current = _read_replacement_selection(campaign_dir)
        if isinstance(current, str):
            raise ValueError(current.removeprefix("collect refused: "))
        entries = current
    to_replace, not_replaced = replacement_plan(dev_runs)
    named = [str(e["lost_run_id"]) for e in entries]
    if lost_run_id is not None and sum(1 for x in named if x == lost_run_id) >= MAX_REPLACEMENTS_PER_LOST_RUN:
        raise ValueError(f"MAX_REPLACEMENTS_PER_LOST_RUN: {lost_run_id} already has its replacement (record 1 "
                         "§6.1 a: at most one replacement per lost run)")
    if lost_run_id is not None and lost_run_id in not_replaced:
        raise ValueError(f"REPLACEMENT_NOT_REPLACED: {lost_run_id} is lost run {len(to_replace) + 1 + not_replaced.index(lost_run_id)} "
                         f"in DEV run-table order; only the first {len(V4_REPLACEMENT_SEEDS)} ({to_replace}) are "
                         "replaced, the rest are reported as not replaced (reviewer ruling 2026-12-09 Q35)")
    pending = [rid for rid in to_replace if rid not in named]
    if not pending:
        if len(entries) >= len(V4_REPLACEMENT_SEEDS):
            raise ValueError(f"REPLACEMENT_SEEDS_EXHAUSTED: seeds {list(V4_REPLACEMENT_SEEDS)} are used; the cell is "
                             "accepted with fewer runs and reported")
        raise ValueError("REPLACEMENT_NOTHING_TO_NAME: no DEV OPEN-DEV SELECTION run lost to a client timeout is "
                         "left without its replacement")
    next_lost = pending[0]
    if lost_run_id is not None and lost_run_id != next_lost:
        raise ValueError(f"REPLACEMENT_ORDER: {next_lost} is replaced next (DEV run-table order {to_replace}), not "
                         f"{lost_run_id} (reviewer ruling 2026-12-09 Q35)")
    cell_id = replaceable_dev_runs()[next_lost][0]
    seed = V4_REPLACEMENT_SEEDS[len(entries)]
    entry = {"lost_run_id": next_lost, "lost_reason": REPLACEMENT_LOSS_REASON, "stage": "OPEN-DEV",
             "cell_id": cell_id, "seed": seed, "replacement_run_id": _replacement_run_id(cell_id, seed)}
    entries.append(entry)
    refusal = replacement_selection_refusal(entries, dev_runs)
    if refusal is not None:
        raise ValueError(refusal)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"schema": REPLACEMENT_SELECTION_SCHEMA, "replacements": entries}, indent=2,
                              sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return entry


def v4_replacement_report(root: Path) -> dict[str, Any]:
    """Each named replacement with its outcome from the replacement ledger: complete (it takes the lost run's
    place, ``replacement_of``), lost (accepted: the cell has fewer runs, reported; never replaced), or not yet
    run. ``replacement_of`` maps only COMPLETE replacements to the run they replace (note of 2026-12-08 line 1)."""
    from paper1.nvidia_contract import V4_REPLACEMENT_CAMPAIGN_ID

    campaign_dir = resolve_campaign_dir(Path(root), V4_REPLACEMENT_CAMPAIGN_ID)
    entries = _read_replacement_selection(campaign_dir)
    if isinstance(entries, str):
        raise ValueError(entries.removeprefix("collect refused: "))  # noqa: TRY004
    ledger_path = campaign_dir / "manifest" / "campaign-ledger.json"
    runs = _read_json_object(ledger_path, "replacement ledger").get("runs", {}) if os.path.lexists(ledger_path) else {}
    replaceable = replaceable_dev_runs()
    out: list[dict[str, Any]] = []
    for e in entries:
        rec = runs.get(e["replacement_run_id"]) if isinstance(runs, Mapping) else None
        status = rec.get("status") if isinstance(rec, Mapping) else None
        if status == "COMPLETE":
            outcome = REPLACEMENT_COMPLETE
        elif status in {"PARTIAL", "FAILED"}:
            outcome = REPLACEMENT_LOST_ACCEPTED
        else:
            outcome = REPLACEMENT_NOT_YET_RUN
        cell_lost = sum(1 for x in entries if x["cell_id"] == e["cell_id"])
        cell_repl_ok = sum(
            1 for x in entries if x["cell_id"] == e["cell_id"] and isinstance(runs, Mapping)
            and isinstance(runs.get(x["replacement_run_id"]), Mapping)
            and runs[x["replacement_run_id"]].get("status") == "COMPLETE"
        )
        planned = sum(1 for cell_id, _seed in replaceable.values() if cell_id == e["cell_id"])
        out.append({**e, "replacement_status": status, "replacement_reason": None if rec is None else rec.get("reason"),
                    "outcome": outcome, "cell_runs_planned": planned,
                    "cell_runs_present": planned - cell_lost + cell_repl_ok})
    ordered = lost_runs_in_dev_table_order(_dev_ledger_runs(Path(root)))
    _to_replace, not_replaced = replacement_plan(_dev_ledger_runs(Path(root)))
    return {
        "schema": REPLACEMENT_REPORT_SCHEMA,
        "replacements": out,
        "lost_runs_in_dev_table_order": ordered,
        "not_replaced": [{"lost_run_id": rid, "cell_id": replaceable[rid][0], "reason": REPLACEMENT_NOT_REPLACED_REASON}
                         for rid in not_replaced],
        "replacement_of": {e["replacement_run_id"]: e["lost_run_id"] for e in out if e["outcome"] == REPLACEMENT_COMPLETE},
    }


# ---- per-model start check (record 1 of 2026-12-07 §9; reviewer ruling 2026-12-08 (second) Q17, Q19, Q22 d) -------
#
# FINAL v4 and the DEV top-up qualify each model on themselves immediately before its block: ``qualify --model``
# runs the two closed-loop k = 16 replicates of the DEV opening and writes the start-check report; ``collect``
# runs one model's block only after that model's qualify, with no server restart in between.
#
# Restart record (no record existed: every server-using command starts and stops its own vLLM servers; the
# runtime's ``server_restarts`` list lives in memory only). ``manifest/server-sessions.jsonl`` is
# append-only, one JSON line per event, in FINAL v4 and top-up campaigns only:
#   SERVER_SESSION     - a command that (re)starts a server began: preflight, qualify (both forms),
#                        closing-check, collect (written just before its runner starts);
#   START_CHECK_REPORT - ``qualify --model`` wrote its report (with the report's SHA-256).
# Each line carries ``seq`` (1, 2, ...), ``command``, ``model_ids``, the kernel ``boot_id`` and ``utc``. The
# "latest server restart" before a block is the latest SERVER_SESSION line, or a reboot (boot id change).

SERVER_SESSIONS_NAME = "server-sessions.jsonl"
SERVER_SESSIONS_SCHEMA = "paper1-nvidia-server-sessions-v1"
SERVER_SESSION_EVENT = "SERVER_SESSION"
START_CHECK_REPORT_EVENT = "START_CHECK_REPORT"
PER_MODEL_MODELS: tuple[str, ...] = ("main7b", "external3b")


def per_model_start_role(campaign_id: object, cfg: Any | None = None) -> str | None:
    """``"FINAL"`` for the FINAL v4 campaign, ``"TOPUP"`` for the top-up, else None (other campaigns unchanged)."""
    if is_v4_topup_campaign(campaign_id, cfg):
        return "TOPUP"
    if is_v4_replacement_campaign(campaign_id, cfg):
        return "REPLACEMENT"  # batch plan I3: the top-up rule (note of 2026-12-08 line 7 by analogy)
    if str(campaign_id) == V4_FINAL_CAMPAIGN_ID or getattr(cfg, "campaign_id", None) == V4_FINAL_CAMPAIGN_ID:
        return "FINAL"
    return None


def _current_boot_id() -> str | None:
    from paper1.nvidia_runtime import read_boot_id

    return read_boot_id()


def _server_sessions_path(campaign_dir: Path) -> Path:
    # manifest/, not qualification/: the S6 closing check never writes under qualification/
    return Path(campaign_dir) / "manifest" / SERVER_SESSIONS_NAME


def read_server_sessions(campaign_dir: Path) -> list[dict[str, Any]]:
    """The lines of ``manifest/server-sessions.jsonl`` ([] when absent). Raises ValueError on a symlink,
    a line that is not a JSON object of this schema, or a broken ``seq`` sequence."""
    path = _server_sessions_path(campaign_dir)
    if path.is_symlink():
        raise ValueError(f"{path} is a symlink")
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or row.get("schema") != SERVER_SESSIONS_SCHEMA or row.get("seq") != len(rows) + 1:
            raise ValueError(f"{path} line {number} is not entry {len(rows) + 1} of {SERVER_SESSIONS_SCHEMA}")
        rows.append(row)
    return rows


def append_server_session(
    campaign_dir: Path,
    *,
    command: str,
    model_ids: Sequence[str],
    event: str = SERVER_SESSION_EVENT,
    report: str | None = None,
    report_sha256: str | None = None,
) -> dict[str, Any]:
    """Append one line to ``manifest/server-sessions.jsonl`` and return it."""
    import time

    rows = read_server_sessions(campaign_dir)
    row: dict[str, Any] = {
        "schema": SERVER_SESSIONS_SCHEMA, "seq": len(rows) + 1, "event": event, "command": str(command),
        "model_ids": [str(m) for m in model_ids], "boot_id": _current_boot_id(),
        "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if report is not None:
        row["report"] = str(report)
        row["report_sha256"] = str(report_sha256)
    path = _server_sessions_path(campaign_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def record_server_session_if_per_model(campaign_dir: Path, campaign_id: str, command: str) -> None:
    """A SERVER_SESSION line (both models) for a server-using command of a FINAL v4 or top-up campaign; a
    no-op elsewhere. Written before the command's servers start, so a refused command also counts as a
    restart (conservative: the next block then needs a new ``qualify --model``)."""
    if per_model_start_role(campaign_id) is None or not Path(campaign_dir).is_dir():
        return
    append_server_session(campaign_dir, command=command, model_ids=PER_MODEL_MODELS)


def per_model_block_selection(
    role: str | None, runs: Sequence[Any], model_id: str | None
) -> tuple[str | None, list[Any]]:
    """(refusal, runs of one model's block) for ``collect``.

    FINAL v4 / top-up: ``--model`` keeps that model's runs; without it the runs must belong to one model
    (record 1 §9.5: each model's block follows its own qualify). Other campaigns: unchanged, ``--model``
    refused.
    """
    if role is None:
        if model_id is not None:
            return ("collect refused: COLLECT_MODEL_NOT_APPLICABLE: --model selects a per-model block of the FINAL "
                    "v4 or top-up campaign only"), []
        return None, list(runs)
    picked = [r for r in runs if model_id is None or str(r.model_id) == model_id]
    if not picked:
        return (f"collect refused: PER_MODEL_BLOCK_EMPTY: no run of {model_id} in this collect "
                "(record 1 §9.5: one model's block per collect)"), []
    models = sorted({str(r.model_id) for r in picked})
    if len(models) > 1:
        return (f"collect refused: PER_MODEL_BLOCK_REQUIRED: the runs span {models}; pass --model <id> and run "
                "one model's block after that model's `qualify --model` (record 1 §9.5; reviewer ruling "
                "2026-12-08 Q19)"), []
    return None, picked


def per_model_block_refusal(campaign_dir: Path, role: str, model_id: str) -> str | None:
    """None when ``model_id``'s block may start: its start-check report says so, and that model's
    ``qualify --model`` is the latest event of the server-session record, in this boot, with the report
    unchanged since. Otherwise the refusal line (record 1 §9.4-9.5; ruling 2026-12-08 Q17, Q19, Q22 d)."""
    from paper1 import nvidia_capacity_qualification as cq

    name = cq.start_check_report_name(role, model_id)
    path = Path(campaign_dir) / "qualification" / name
    if path.is_symlink() or not path.is_file():
        return (f"collect refused: START_CHECK_REPORT_MISSING: no qualification/{name}; run `qualify --model "
                f"{model_id}` right before this model's block (record 1 §9.5)")
    raw = path.read_bytes()
    try:
        report = json.loads(raw)
    except ValueError as exc:
        return f"collect refused: START_CHECK_REPORT_INVALID: qualification/{name}: {exc}"
    if role == "FINAL":
        schema, key, stop = cq.FINAL_START_REPORT_SCHEMA, "final_block_may_start", "FINAL_START_STOP"
    elif role == "REPLACEMENT":
        schema, key, stop = (cq.REPLACEMENT_START_REPORT_SCHEMA, "replacement_collect_may_start",
                             "REPLACEMENT_START_NOT_COLLECTED")
    else:
        schema, key, stop = cq.TOPUP_START_REPORT_SCHEMA, "topup_collect_may_start", "TOPUP_START_NOT_COLLECTED"
    if not isinstance(report, dict) or report.get("schema") != schema or report.get("model_id") != model_id:
        return f"collect refused: START_CHECK_REPORT_INVALID: qualification/{name} is not the {schema} of {model_id}"
    if report.get(key) is not True:
        tail = f"; gate status {cq.TOPUP_GATE_STAYS_FAILED}" if role == "TOPUP" else ""
        if role == "REPLACEMENT":
            tail = "; each lost run stays lost, its cell accepted with fewer runs and reported (record 1 §6.1 a)"
        return (f"collect refused: {stop}: qualification/{name} has {key} = {report.get(key)!r} "
                f"(ratio {report.get('ratio')!r}, threshold 5 %, record 1 §9.4){tail}")
    try:
        sessions = read_server_sessions(campaign_dir)
    except (OSError, ValueError) as exc:
        return f"collect refused: SERVER_SESSIONS_INVALID: {exc}"
    last = sessions[-1] if sessions else None
    sha = hashlib.sha256(raw).hexdigest()
    if (
        last is None
        or last.get("event") != START_CHECK_REPORT_EVENT
        or last.get("model_ids") != [model_id]
        or last.get("report") != name
    ):
        seen = None if last is None else f"{last.get('event')} {last.get('command')} {last.get('model_ids')}"
        return (f"collect refused: QUALIFY_NOT_AFTER_LATEST_RESTART: the latest server-session event is {seen}, "
                f"not the `qualify --model {model_id}` report; run it again right before this block "
                "(reviewer ruling 2026-12-08 Q19)")
    if last.get("report_sha256") != sha:
        return (f"collect refused: START_CHECK_REPORT_CHANGED: qualification/{name} differs from the report "
                "its qualify recorded")
    boot = _current_boot_id()
    if last.get("boot_id") != boot:
        return (f"collect refused: QUALIFY_NOT_AFTER_LATEST_RESTART: boot id {last.get('boot_id')!r} at qualify, "
                f"{boot!r} now (a reboot restarts the server); run `qualify --model {model_id}` again")
    return None


def per_model_block_open_runs(campaign_dir: Path, model_id: str) -> list[str]:
    """Run ids of ``model_id`` that are not COMPLETE in the campaign ledger, plus the ids of other models' runs
    that left PLANNED_NOT_STARTED (a block runs one model only). [] when the block is complete."""
    ledger_path = Path(campaign_dir) / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    runs = ledger.get("runs") if isinstance(ledger, dict) else None
    if not isinstance(runs, Mapping) or not runs:
        return ["<no ledger runs>"]
    open_ids: list[str] = []
    for run_id, entry in runs.items():
        status = entry.get("status") if isinstance(entry, Mapping) else None
        mine = isinstance(entry, Mapping) and entry.get("model_id") == model_id
        if (mine and status != "COMPLETE") or (not mine and status != "PLANNED_NOT_STARTED"
                                                and status != "COMPLETE"):
            open_ids.append(f"{run_id}={status}")
    return open_ids


def v4_final_session_paths(campaign_dir: Path) -> dict[str, str]:
    """The server-session log dirs of a v4 FINAL collect, under the seal (sample-size record 2026-12-04
    §6A.9, 6D.3): written there from the start, so nothing is moved after a stop or a crash."""
    from paper1.nvidia_campaign import (
        SEALED_FINAL_ADMISSION_LOG_SUBDIR,
        SEALED_FINAL_VLLM_LOG_SUBDIR,
    )

    return {
        "admission_log_dir": str(Path(campaign_dir) / SEALED_FINAL_ADMISSION_LOG_SUBDIR),
        "vllm_log_dir": str(Path(campaign_dir) / SEALED_FINAL_VLLM_LOG_SUBDIR),
    }


def v4_collect_session_refusal(
    campaign_id: str, contract_mode: str | None, owned_lifecycle: bool, hooks_injected: bool
) -> str | None:
    """Sample-size record 2026-12-04 §6A.9, 6D.3: no server session mixes FINAL with other runs.

    The v4 FULL_STUDY campaign is never collected (DEV and FINAL are separate campaigns), and a v4 FINAL
    collect starts its own server: it must own its lifecycle manager (stopped on exit by
    ``_stop_owned_cli_servers``), unless a test backend is injected.
    """
    if not is_v4_campaign(campaign_id):
        return None
    if str(campaign_id) == "nvidia-campaign-v4-main":
        return (
            "collect refused: campaign v4 FULL_STUDY is never collected; DEV and FINAL run in separate "
            "campaigns so that no server session mixes them (sample-size record 6A.9)"
        )
    if contract_mode == "FINAL" and not owned_lifecycle and not hooks_injected:
        return "collect refused: a v4 FINAL collect starts its own server (sample-size record 6A.9, 6D.3)"
    return None


DEV_SCENARIO_FREEZE_PATH_KEY = "dev_scenario_freeze_path"
DEV3B_SCENARIO_FREEZE_PATH_KEY = "dev3b_scenario_freeze_path"
DEV_FREEZE_RUNTIME_KEYS: frozenset[str] = frozenset({DEV_SCENARIO_FREEZE_PATH_KEY, DEV3B_SCENARIO_FREEZE_PATH_KEY})
# Campaigns whose freeze is compared with both DEV scenario freezes (v4_final_freeze_equals_dev_refusal): the
# targets of prepare-operator-inputs.py name-dev-scenario-freezes, and the only campaigns whose runtime config
# may carry DEV_FREEZE_RUNTIME_KEYS (validate_v4_runtime_config; D7, reviewer ruling 2026-12-11 item 49).
# The one list: the script imports it.
DEV_FREEZE_TARGETS: frozenset[str] = frozenset(
    {"nvidia-campaign-v4-final", "nvidia-campaign-v4-dev-topup", "nvidia-campaign-v4-dev-replacement"}
)
# the DEV campaign whose sealed main manifest binds the copy each key names (D7 point 2)
DEV_FREEZE_SOURCE_CAMPAIGNS: tuple[tuple[str, str], ...] = (
    (DEV_SCENARIO_FREEZE_PATH_KEY, "nvidia-campaign-v4-dev"),
    (DEV3B_SCENARIO_FREEZE_PATH_KEY, "nvidia-campaign-v4-dev-3b"),
)
_PER_MODEL_FREEZE_KEYS = (
    "capacities_rps",
    "capacity_evidence_sha256",
    "deadline_grids_ms",
    "deadline_source_sha256",
    "deadline_quantiles_ms",
)


def _model_freeze_part(payload: Mapping[str, Any], model_id: str) -> dict[str, object] | str:
    """The entries of one model in a scenario freeze payload; the name of a missing block otherwise."""
    part: dict[str, object] = {}
    for name in _PER_MODEL_FREEZE_KEYS:
        block = payload.get(name)
        if name == "deadline_quantiles_ms" and block is None:
            continue
        if not isinstance(block, Mapping) or model_id not in block:
            return name
        part[name] = block[model_id]
    inventory = payload.get("raw_file_inventory")
    workload_key = CAPACITY_WORKLOAD_INVENTORY_KEY.format(model_id=model_id)
    if isinstance(inventory, Mapping) and workload_key in inventory:
        part["capacity_workload_sha256"] = inventory[workload_key]
    return part


def v4_final_freeze_equals_dev_refusal(
    campaign_dir: Path,
    runtime_hooks: Mapping[str, Any] | None,
    rt_cfg: Mapping[str, Any] | None,
    final_payload: Mapping[str, Any],
    models: Sequence[tuple[str, str]] = (
        (DEV_SCENARIO_FREEZE_PATH_KEY, "main7b"),
        (DEV3B_SCENARIO_FREEZE_PATH_KEY, "external3b"),
    ),
) -> str | None:
    """The FINAL scenario freeze of a campaign v4 must carry the DEV calibration unchanged.

    ``models`` names the (runtime-config key, model) pairs compared; the default is both models. The
    DR-4 §5 top-up freeze is compared the same way (Plan A1 Task 10).

    lambda_cap (which defines rho_nom and every arrival schedule) and the deadline grid with d0
    are DEV quantities, frozen with the models that were fitted against them. The 7B entries of
    the FINAL freeze must therefore be identical to those of the 7B DEV freeze, and the 3B
    entries to those of the 3B calibration freeze (capacity, capacity evidence digest, deadline
    grid, deadline source digest, quantile labels). The calibration files in the FINAL directory
    may only be verbatim copies of the DEV ones. A CAP-CAL run on a new host (DR-4 R4.12) is
    separate qualification evidence (:func:`paper1.nvidia_calibration.host_identity_evidence`)
    and never enters a freeze.
    """
    from paper1.nvidia_evidence import canonical_sha256

    merged = {
        **(dict(rt_cfg) if isinstance(rt_cfg, Mapping) else {}),
        **(dict(runtime_hooks) if isinstance(runtime_hooks, Mapping) else {}),
    }
    for key, model_id in models:
        try:
            path, _rel = _resolve_campaign_confined_path(campaign_dir, merged.get(key), label=key)
            dev_payload = json.loads(path.read_text(encoding="utf-8"))
        except (KeyError, TypeError, ValueError, OSError) as exc:
            return f"freeze refused: {key} cannot be read ({exc})"
        dev_part = _model_freeze_part(dev_payload, model_id)
        final_part = _model_freeze_part(final_payload, model_id)
        if isinstance(dev_part, str) or isinstance(final_part, str):
            return f"freeze refused: no {model_id} entry to compare with {key}"
        if canonical_sha256(dev_part) != canonical_sha256(final_part):
            differing = sorted(
                name for name in set(dev_part) | set(final_part) if dev_part.get(name) != final_part.get(name)
            )
            return (
                f"freeze refused: the {model_id} calibration of the FINAL freeze differs from the DEV "
                f"freeze named by {key} ({', '.join(differing)}); calibration files in the FINAL "
                "directory may only be verbatim copies of the DEV ones"
            )
    return None


def v4_dev_freeze_copy_binding_refusal(
    campaign_dir: Path,
    runtime_hooks: Mapping[str, Any] | None,
    rt_cfg: Mapping[str, Any] | None,
) -> str | None:
    """Each named DEV scenario-freeze copy must be the freeze its source DEV campaign sealed (D7 point 2).

    The runtime config binds only the PATH of each copy; the freeze-time checks verify that the copy
    recomputes its own ``freeze_sha256``, that the two 7B parts agree and that the campaign's own freeze
    equals them. None of these ties the copy to the DEV campaign: the DEV-3B freeze in the DEV slot
    passed all of them. Here the copy's recomputed ``freeze_sha256`` must equal the
    ``scenario_freeze_sha256`` recorded in the source campaign's main manifest
    (``<root>/<source>/manifest/main-manifest.json``, verified by ``verify_manifest_integrity``), the
    manifest the source's approvals sign. Refused when that manifest is missing or does not verify.
    """
    from paper1.nvidia_calibration import scenario_freeze_from_dict
    from paper1.nvidia_evidence import verify_manifest_integrity

    merged = {
        **(dict(rt_cfg) if isinstance(rt_cfg, Mapping) else {}),
        **(dict(runtime_hooks) if isinstance(runtime_hooks, Mapping) else {}),
    }
    for key, source_cid in DEV_FREEZE_SOURCE_CAMPAIGNS:
        try:
            path, _rel = _resolve_campaign_confined_path(campaign_dir, merged.get(key), label=key)
            copy_sha = str(scenario_freeze_from_dict(json.loads(path.read_text(encoding="utf-8"))).freeze_sha256)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            return f"freeze refused: {key} is not a verified scenario freeze ({exc})"
        source_main = Path(campaign_dir).parent / source_cid / "manifest" / "main-manifest.json"
        try:
            if source_main.is_symlink() or not source_main.is_file():
                raise FileNotFoundError(f"{source_main} is missing")
            manifest = json.loads(source_main.read_text(encoding="utf-8"))
            verify_manifest_integrity(manifest, campaign_id=source_cid, require_main_schema=True)
            recorded = str(manifest["scenario_freeze_sha256"])
        except (KeyError, TypeError, ValueError, OSError) as exc:
            return (
                f"freeze refused: DEV_SCENARIO_FREEZE_COPY_UNBOUND: {key} has no verified main manifest of "
                f"{source_cid} to bind it ({exc})"
            )
        if copy_sha != recorded:
            return (
                f"freeze refused: DEV_SCENARIO_FREEZE_COPY_DIGEST_MISMATCH: {key} ({path.name}, freeze_sha256 "
                f"{copy_sha}) is not the scenario freeze {source_cid}'s main manifest seals ({recorded})"
            )
    return None


def v4_dev_7b_copy_refusal(
    campaign_dir: Path,
    runtime_hooks: Mapping[str, Any] | None,
    rt_cfg: Mapping[str, Any] | None,
) -> str | None:
    """The 7B values copied into the 3B calibration freeze must equal the 7B DEV freeze exactly.

    The freeze command has no 3B-only mode, so the scenario freeze of ``nvidia-campaign-v4-dev-3b``
    carries a copy of the 7B capacity and deadline calibration. Before the FINAL scenario freeze
    of a campaign v4 the operator copies both DEV scenario freezes into the FINAL campaign
    directory and names them in the runtime config; each file is verified against its own
    ``freeze_sha256`` and the 7B part of the two must be byte-identical in canonical JSON.
    The FINAL freeze itself is compared with both DEV freezes by
    :func:`v4_final_freeze_equals_dev_refusal`.
    """
    from paper1.nvidia_calibration import scenario_freeze_from_dict
    from paper1.nvidia_evidence import canonical_sha256

    merged = {
        **(dict(rt_cfg) if isinstance(rt_cfg, Mapping) else {}),
        **(dict(runtime_hooks) if isinstance(runtime_hooks, Mapping) else {}),
    }
    parts: dict[str, dict[str, object]] = {}
    for key in (DEV_SCENARIO_FREEZE_PATH_KEY, DEV3B_SCENARIO_FREEZE_PATH_KEY):
        raw = merged.get(key)
        if not raw:
            return f"freeze refused: campaign v4 FINAL freeze needs {key} (copy of the DEV scenario freeze)"
        try:
            path, _rel = _resolve_campaign_confined_path(campaign_dir, raw, label=key)
            payload = json.loads(path.read_text(encoding="utf-8"))
            scenario_freeze_from_dict(payload)  # recomputes and checks freeze_sha256
        except (KeyError, TypeError, ValueError, OSError) as exc:
            return f"freeze refused: {key} is not a verified scenario freeze ({exc})"
        seven_b = _model_freeze_part(payload, "main7b")
        if isinstance(seven_b, str):
            return f"freeze refused: {key} has no main7b entry in {seven_b}"
        parts[key] = seven_b
    dev, dev3b = parts[DEV_SCENARIO_FREEZE_PATH_KEY], parts[DEV3B_SCENARIO_FREEZE_PATH_KEY]
    if canonical_sha256(dev) != canonical_sha256(dev3b):
        differing = sorted(
            name for name in set(dev) | set(dev3b) if dev.get(name) != dev3b.get(name)
        )
        return (
            "freeze refused: the 7B values copied into the 3B calibration freeze differ from the 7B "
            f"DEV freeze ({', '.join(differing)})"
        )
    return None


def v4_final_config_refusal(campaign_dir: Path, campaign_id: str, cfg: Any | None) -> str | None:
    """Gate (i): a PROVISIONAL final config, or one that differs from the signed record, is refused."""
    if cfg is None or not is_v4_campaign(campaign_id, cfg):
        return None
    from paper1.nvidia_contract import require_final_executable

    try:
        require_final_executable(cfg, campaign_dir)
    except (ValueError, OSError) as exc:
        return f"collect refused: {exc}"
    return None


def v4_e5_receipt_refusal(
    campaign_dir: Path,
    campaign_id: str,
    cfg: Any | None,
    runs: Sequence[Any],
    runtime_hooks: Mapping[str, Any],
    rt_cfg: Mapping[str, Any],
    main_manifest: Mapping[str, Any],
) -> str | None:
    """Gate (ii): E5 runs need the 3B model-freeze receipt whose digest the main manifest seals.

    Not for a v4 FINAL (FINAL-branch table P10, 2026-12-15; Category A, decided overnight by the controller under the
    researcher's delegation, for reviewer re-check): its main manifest carries no model-freeze key (sample-size record
    2026-12-04 §6A.1 C2/C4) and its 3B freeze is bound at the sealed gate (campaign_rows.open_sealed_final_gate)."""
    if not is_v4_campaign(campaign_id, cfg):
        return None
    mode = main_manifest.get("contract_mode") if isinstance(main_manifest, Mapping) else None
    if mode is None and cfg is not None:
        mode = getattr(cfg, "contract_mode", None)
    if v4_final_contract(mode, campaign_id, cfg):
        return None
    e5_runs = [r for r in runs if str(getattr(r, "stage", "")) == "E5"]
    if not e5_runs:
        return None
    from paper1.nvidia_contract import require_3b_freeze_receipt

    listed = ", ".join(sorted(str(r.run_id) for r in e5_runs))
    sealed = main_manifest.get(EXTERNAL3B_RECEIPT_SHA256_KEY)
    if not sealed:
        return (
            f"collect refused: the main manifest does not seal {EXTERNAL3B_RECEIPT_SHA256_KEY}; "
            f"E5 runs need the 3B model freeze before the scenario freeze (runs: {listed})"
        )
    try:
        path = external3b_receipt_path(campaign_dir, runtime_hooks, rt_cfg)
        require_3b_freeze_receipt(e5_runs[0], path, str(sealed))
    except (ValueError, OSError) as exc:
        return f"collect refused: {exc} (runs: {listed})"
    return None


def v4_measurement_schedule_refusal(
    campaign_id: str,
    cfg: Any | None,
    open_loop_runs: Sequence[Any],
    scenario_freeze: Mapping[str, Any],
) -> str | None:
    """Decision D2 (2026-11-16): every open-loop run of a campaign v4 has a frozen measurement
    schedule that covers its attempt budget. Without it the runtime would space the requests
    10 ms apart; such a run is refused before anything is sent."""
    if not is_v4_campaign(campaign_id, cfg):
        return None
    schedules = scenario_freeze.get("schedules") if isinstance(scenario_freeze, Mapping) else None
    schedules = schedules if isinstance(schedules, Mapping) else {}
    problems: list[str] = []
    for run in open_loop_runs:
        entry = schedules.get(str(run.run_id))
        offsets = entry.get("arrival_offsets_s") if isinstance(entry, Mapping) else None
        budget = int(run.attempt_budget)
        if not isinstance(offsets, list) or not offsets:
            problems.append(f"{run.run_id}: no schedule")
        elif len(offsets) < budget:
            problems.append(f"{run.run_id}: {len(offsets)} offsets for {budget} attempts")
    if not problems:
        return None
    shown = "; ".join(problems[:5]) + (f"; and {len(problems) - 5} more" if len(problems) > 5 else "")
    return (
        "collect refused: open-loop runs without a frozen measurement schedule covering their "
        f"attempt budget ({shown}). The scenario freeze was built from skeletons that are not "
        "those of this campaign's asset tree; run estimate and freeze again"
    )


def v4_freeze_schedule_agreement_refusal(
    campaign_dir: Path,
    campaign_id: str,
    cfg: Any | None,
    schedule_inventory: Mapping[str, str],
    scenario_schedules: Mapping[str, Any],
) -> str | None:
    """Decision D2 (2026-11-16): the measurement schedules of the scenario freeze (built from
    ``skeletons.json``) must be the MEASUREMENT rows of the frozen-schedule directory (built
    from the asset tree), run for run and offset for offset. Nothing is compared when the
    campaign has no frozen-schedule directory (no asset tree)."""
    if not is_v4_campaign(campaign_id, cfg):
        return None
    suffix = "/concrete-open-loop-schedules.jsonl"
    rels = [str(k) for k in schedule_inventory if str(k).endswith(suffix)]
    if not rels:
        return None
    frozen: dict[str, dict[int, float]] = {}
    with (Path(campaign_dir) / rels[0]).open("rb") as handle:
        for raw_line in handle:
            if not raw_line.strip():
                continue
            row = json.loads(raw_line)
            if row.get("phase") == "MEASUREMENT":
                frozen.setdefault(str(row["run_id"]), {})[int(row["attempt_index"])] = float(
                    row["scheduled_offset_s"]
                )
    problems: list[str] = []
    for run_id in sorted(frozen):
        entry = scenario_schedules.get(run_id)
        offsets = entry.get("arrival_offsets_s") if isinstance(entry, Mapping) else None
        expected = [frozen[run_id][i] for i in sorted(frozen[run_id])]
        if not isinstance(offsets, list):
            problems.append(f"{run_id}: not in the scenario freeze")
        elif [float(x) for x in offsets] != expected:
            problems.append(f"{run_id}: offsets differ")
    extra = sorted(set(map(str, scenario_schedules)) - set(frozen))
    problems.extend(f"{run_id}: not in the frozen-schedule directory" for run_id in extra)
    if not problems:
        return None
    shown = "; ".join(problems[:5]) + (f"; and {len(problems) - 5} more" if len(problems) > 5 else "")
    return (
        "freeze refused: the measurement schedules of the scenario freeze disagree with "
        f"{rels[0]} ({shown}). skeletons.json is not the one of this campaign's asset tree; "
        "run estimate again"
    )


def mix2_blocked_collect_refusal(
    campaign_dir: Path,
    runs: Sequence[Any],
    runtime_hooks: Mapping[str, Any],
    rt_cfg: Mapping[str, Any],
) -> str | None:
    """Ruling R26 (spec section 2.4): the refusal message for runs that need MIX2 weights.

    Runs with ``weights_required`` may be collected only when the campaign's workload asset
    manifest is ``mix2_status == "ENABLED"`` and none of them is in ``mix2_blocked_run_ids``.
    Returns None when nothing is refused. Campaigns without such runs never read the manifest.
    """
    from paper1.nvidia_workload import (
        MIX2_BLOCKED,
        MIX2_ENABLED,
        MIX2_FREEZE_RECORD_HINT,
        _read_json,
    )

    needing = sorted(str(r.run_id) for r in runs if getattr(r, "weights_required", None))
    if not needing:
        return None
    asset_manifest, _, _ = _extract_asset_manifest_config(campaign_dir, runtime_hooks, rt_cfg)
    if asset_manifest is None:
        return (
            f"collect refused: MIX2 runs {needing} need a workload asset manifest with "
            f"mix2_status ENABLED; none is configured"
        )
    raw = _read_json(Path(asset_manifest.root) / "manifest.json")
    blocked_raw = raw.get("mix2_blocked_run_ids") if isinstance(raw, Mapping) else None
    status = raw.get("mix2_status") if isinstance(raw, Mapping) else None
    blocked = (
        {str(item) for item in blocked_raw} if isinstance(blocked_raw, list) else set(needing)
    )
    hit = sorted(set(needing) & blocked) if status == MIX2_ENABLED else needing
    if hit:
        return (
            f"collect refused: MIX2 runs {hit} are {MIX2_BLOCKED} (workload mix2_status "
            f"{status!r}); {MIX2_FREEZE_RECORD_HINT}"
        )
    return None


def _extract_asset_manifest_config(
    campaign_dir: Path,
    runtime_hooks: Mapping[str, Any],
    rt_cfg: Mapping[str, Any],
) -> tuple[Any | None, str | None, bool]:
    import os

    hook_am = runtime_hooks.get("asset_manifest")
    if hook_am is not None:
        am_root = getattr(hook_am, "root", None)
        if am_root is None:
            raise ValueError("invalid asset_manifest object")
        resolved_root, rel_posix = _resolve_campaign_confined_path(
            campaign_dir, am_root, label="asset_manifest.root"
        )
        return (
            _load_verified_asset_manifest(resolved_root, runtime_hooks=runtime_hooks),
            rel_posix,
            True,
        )

    raw_assets: list[object] = []
    asset_keys = ("asset_root", "workload_dir", "asset_manifest_path")
    for source in (runtime_hooks, rt_cfg):
        if not isinstance(source, Mapping):
            continue
        for key in asset_keys:
            if key in source and source[key] is not None:
                raw_assets.append(source[key])
    if not raw_assets and isinstance(rt_cfg, Mapping):
        for wb_key in ("workload_bundles", "workload_bundles_path"):
            cand = rt_cfg.get(wb_key)
            if isinstance(cand, (str, Path)) and str(cand).strip():
                resolved_cand, _ = _resolve_campaign_confined_path(
                    campaign_dir, cand, label=wb_key
                )
                if resolved_cand.is_dir() and (resolved_cand / "manifest.json").exists():
                    raw_assets.append(cand)
                    break

    if raw_assets:
        resolved_roots: list[tuple[Path, str]] = []
        for raw_asset in raw_assets:
            resolved_p, rel_posix = _resolve_campaign_confined_path(
                campaign_dir, raw_asset, label="workload_asset_root"
            )
            if resolved_p.name == "manifest.json":
                asset_rel = Path(rel_posix).parent.as_posix()
                if asset_rel in {"", "."}:
                    raise ValueError("workload asset manifest.json must reside in a subdirectory")
                asset_root, asset_rel = _resolve_campaign_confined_path(
                    campaign_dir, asset_rel, label="workload_asset_root"
                )
            else:
                asset_root, asset_rel = resolved_p, rel_posix
            resolved_roots.append((asset_root, asset_rel))
        if len({rel for _, rel in resolved_roots}) > 1:
            raise ValueError("conflicting workload asset directories configured")
        asset_root, asset_rel = resolved_roots[0]
        return (
            _load_verified_asset_manifest(asset_root, runtime_hooks=runtime_hooks),
            asset_rel,
            True,
        )

    default_workload = campaign_dir / "workload"
    if os.path.lexists(default_workload):
        asset_root, asset_rel = _resolve_campaign_confined_path(
            campaign_dir, "workload", label="workload_asset_root"
        )
        return (
            _load_verified_asset_manifest(asset_root, runtime_hooks=runtime_hooks),
            asset_rel,
            True,
        )

    return None, None, False


def _verify_existing_frozen_schedule_dir(
    sched_dir: Path,
    *,
    caps: Mapping[str, float],
    asset_manifest: Any | None = None,
    expected_source_asset_sha: str | None = None,
    synthetic_tokenizers: Mapping[str, Any] | None = None,
    recompute_from_assets: bool = False,
    open_loop_runs: Sequence[Any] = (),
) -> tuple[str, str]:
    import math
    import tempfile

    from paper1.nvidia_evidence import require_sha256_hex
    from paper1.nvidia_workload import (
        _open_regular,
        _read_regular_bytes,
        _walk_regular_files,
        freeze_schedules,
    )
    from paper1.nvidia_workload import (
        canonical_json_bytes as workload_canonical_json_bytes,
    )

    if sched_dir.is_symlink() or not sched_dir.is_dir():
        raise ValueError(f"frozen schedule directory is missing or not a regular directory: {sched_dir}")
    regular_files = _walk_regular_files(sched_dir)
    rel_names = {p.relative_to(sched_dir).as_posix() for p in regular_files}
    if rel_names != {"manifest.json", "concrete-open-loop-schedules.jsonl"}:
        raise ValueError(
            f"frozen schedule directory must contain exactly manifest.json and "
            f"concrete-open-loop-schedules.jsonl, got {sorted(rel_names)!r}"
        )

    manifest_path = sched_dir / "manifest.json"
    schedule_path = sched_dir / "concrete-open-loop-schedules.jsonl"
    manifest_bytes = _read_regular_bytes(manifest_path)
    schedule_bytes = _read_regular_bytes(schedule_path)
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    schedule_sha = hashlib.sha256(schedule_bytes).hexdigest()

    sched_raw = json.loads(manifest_bytes)
    if not isinstance(sched_raw, dict):
        raise ValueError("schedule manifest.json must be a JSON object")  # noqa: TRY004
    if manifest_bytes != workload_canonical_json_bytes(sched_raw):
        raise ValueError("schedule manifest.json is not canonical JSON")
    if sched_raw.get("schema_version") != "1.0.0":
        raise ValueError(f"unsupported schedule manifest schema_version: {sched_raw.get('schema_version')!r}")
    if sched_raw.get("mapping_version") != "nvidia-absolute-schedule-v1":
        raise ValueError(f"unsupported schedule mapping_version: {sched_raw.get('mapping_version')!r}")
    if sched_raw.get("schedule_sha256") != schedule_sha:
        raise ValueError("schedule manifest schedule_sha256 does not match concrete-open-loop-schedules.jsonl")

    expected_caps = {str(k): float(caps[k]) for k in sorted(caps)}
    raw_caps = sched_raw.get("lambda_caps")
    if not isinstance(raw_caps, dict) or {str(k): float(v) for k, v in raw_caps.items()} != expected_caps:
        raise ValueError(
            f"frozen schedule lambda_caps {raw_caps!r} does not match campaign capacities {expected_caps!r}"
        )

    source_sha = require_sha256_hex(
        sched_raw.get("source_asset_manifest_sha256"),
        field_name="schedule_manifest.source_asset_manifest_sha256",
    )
    if expected_source_asset_sha is not None and source_sha != expected_source_asset_sha:
        raise ValueError(
            f"frozen schedule source_asset_manifest_sha256 mismatch: "
            f"expected {expected_source_asset_sha}, got {source_sha}"
        )
    if asset_manifest is not None:
        if source_sha != asset_manifest.manifest_sha256:
            raise ValueError(
                f"frozen schedule source_asset_manifest_sha256 {source_sha} does not match "
                f"asset manifest {asset_manifest.manifest_sha256}"
            )
        if recompute_from_assets:
            with tempfile.TemporaryDirectory(prefix=".verify-frozen-sched-", dir=sched_dir.parent) as tmp_d:
                ref_dir = Path(tmp_d) / "ref-schedules"
                freeze_schedules(
                    asset_manifest,
                    expected_caps,
                    ref_dir,
                    synthetic_tokenizers=synthetic_tokenizers,
                )
                ref_manifest_bytes = _read_regular_bytes(ref_dir / "manifest.json")
                ref_schedule_bytes = _read_regular_bytes(
                    ref_dir / "concrete-open-loop-schedules.jsonl"
                )
                if manifest_bytes != ref_manifest_bytes or schedule_bytes != ref_schedule_bytes:
                    raise ValueError(
                        "existing frozen schedule artifacts do not match deterministic derivation from source assets"
                    )

    ol_by_id = {str(r.run_id): r for r in open_loop_runs}
    warmup_idx_by_run: dict[str, int] = {}
    warmup_prev_off_by_run: dict[str, float] = {}
    warmup_tuples_by_run: dict[str, list[tuple[Any, ...]]] = {}
    expected_row_keys = frozenset(
        {
            "phase",
            "run_id",
            "attempt_index",
            "request_id",
            "model_id",
            "lambda_cap",
            "rho_nominal",
            "absolute_rate",
            "integrated_intensity_draw",
            "scheduled_offset_s",
            "schedule_mapping",
        }
    )

    row_count = 0
    phase_counts: dict[str, int] = {}
    run_digests: dict[str, dict[str, Any]] = {}
    for raw_line in schedule_bytes.splitlines(keepends=True):
        if not raw_line:
            continue
        row = json.loads(raw_line)
        if (
            not isinstance(row, dict)
            or set(row) != expected_row_keys
            or raw_line != workload_canonical_json_bytes(row)
        ):
            raise ValueError("schedule JSONL contains invalid or non-canonical row")
        phase = str(row.get("phase", ""))
        run_id = str(row.get("run_id", ""))
        if phase not in {"MEASUREMENT", "WARMUP"} or not run_id:
            raise ValueError(f"invalid phase or run_id in schedule row: {phase!r} / {run_id!r}")
        if phase == "WARMUP" and run_id in ol_by_id:
            ol_run = ol_by_id[run_id]
            exp_idx = warmup_idx_by_run.get(run_id, 0)
            if type(row.get("attempt_index")) is not int or row.get("attempt_index") != exp_idx:
                raise ValueError(f"non-contiguous WARMUP attempt_index for {run_id}")
            if str(row.get("model_id", "")) != str(ol_run.model_id) or row.get("rho_nominal") != ol_run.rho_nominal:
                raise ValueError(f"WARMUP row model_id/rho_nominal mismatch for {run_id}")
            mode_str = str(getattr(getattr(ol_run, "arrival_mode", None), "value", getattr(ol_run, "arrival_mode", "")))
            stage_str = str(getattr(getattr(ol_run, "stage", None), "value", getattr(ol_run, "stage", "")))
            is_e4 = stage_str == "E4" or mode_str == "PERIODIC_POISSON"
            exp_mapping = "E4_WARMUP_STEADY_0_6" if is_e4 else "RHO_LAMBDA_CAP"
            if str(row.get("schedule_mapping", "")) != exp_mapping:
                raise ValueError(f"WARMUP row schedule_mapping mismatch for {run_id}")
            exp_lcap = float(expected_caps[str(ol_run.model_id)])
            exp_rate = 0.6 * exp_lcap if is_e4 else float(ol_run.rho_nominal or 0.6) * exp_lcap
            row_lcap = float(row.get("lambda_cap", -1.0))
            row_rate = float(row.get("absolute_rate", -1.0))
            off_s = float(row.get("scheduled_offset_s", -1.0))
            u_draw = float(row.get("integrated_intensity_draw", -1.0))
            prev_off = warmup_prev_off_by_run.get(run_id, 0.0)
            if (
                not math.isfinite(off_s)
                or off_s < prev_off - 1e-12
                or abs(row_lcap - exp_lcap) > 1e-6
                or abs(row_rate - exp_rate) > 1e-6
                or (exp_rate > 0.0 and abs(off_s - (u_draw / exp_rate)) > 1e-6)
                or row.get("request_id") != f"{run_id}-warmup-{exp_idx:05d}"
            ):
                raise ValueError(f"invalid WARMUP schedule timing or rate fields for {run_id}")
            warmup_idx_by_run[run_id] = exp_idx + 1
            warmup_prev_off_by_run[run_id] = off_s
            warmup_tuples_by_run.setdefault(run_id, []).append(
                (
                    row.get("phase"),
                    row.get("run_id"),
                    row.get("attempt_index"),
                    row.get("request_id"),
                    row.get("schedule_mapping"),
                    round(u_draw, 9),
                )
            )
        phase_counts[phase] = phase_counts.get(phase, 0) + 1
        digest = run_digests.setdefault(phase, {}).setdefault(run_id, hashlib.sha256())
        digest.update(raw_line)
        row_count += 1

    recomputed_run_shas = {
        phase: {rid: dig.hexdigest() for rid, dig in sorted(digests.items())}
        for phase, digests in sorted(run_digests.items())
    }
    if sched_raw.get("row_count") != row_count:
        raise ValueError("schedule manifest row_count mismatch")
    if sched_raw.get("phase_counts") != dict(sorted(phase_counts.items())):
        raise ValueError("schedule manifest phase_counts mismatch")
    if sched_raw.get("run_schedule_sha256") != recomputed_run_shas:
        raise ValueError("schedule manifest run_schedule_sha256 mismatch")

    if ol_by_id:
        warmup_shas = recomputed_run_shas.get("WARMUP", {})
        for rid, ol_r in ol_by_id.items():
            req_warmup_min = max(100, int(getattr(ol_r, "warmup_min", 200) or 200))
            if rid not in warmup_shas or warmup_idx_by_run.get(rid, 0) < req_warmup_min:
                raise ValueError(f"missing or incomplete frozen WARMUP schedule rows for open-loop run {rid}")
        if asset_manifest is not None and not recompute_from_assets:
            skel_tuples_by_run: dict[str, list[tuple[Any, ...]]] = {}
            with _open_regular(asset_manifest.warmup_open_path, "r") as skel_f:
                for line in skel_f:
                    if not any(rid in line for rid in ol_by_id):
                        continue
                    srow = json.loads(line)
                    s_rid = str(srow.get("run_id", ""))
                    if s_rid in ol_by_id:
                        skel_tuples_by_run.setdefault(s_rid, []).append(
                            (
                                srow.get("phase"),
                                srow.get("run_id"),
                                srow.get("attempt_index"),
                                srow.get("request_id"),
                                srow.get("schedule_mapping"),
                                round(float(srow.get("integrated_intensity_draw", -1.0)), 9),
                            )
                        )
            if warmup_tuples_by_run != skel_tuples_by_run:
                raise ValueError(
                    "frozen WARMUP schedule rows do not match source warmup-open-skeleton.jsonl"
                )

    return manifest_sha, schedule_sha


def _freeze_or_verify_campaign_schedules(
    campaign_dir: Path,
    *,
    caps: Mapping[str, float],
    runtime_hooks: Mapping[str, Any],
    rt_cfg: Mapping[str, Any],
) -> tuple[dict[str, str], Path | None]:
    import os

    from paper1.nvidia_evidence import require_sha256_hex
    from paper1.nvidia_workload import freeze_schedules

    sched_dir, sched_dir_rel, sched_configured, explicit_sha = _extract_schedule_dir_config(
        campaign_dir, runtime_hooks, rt_cfg
    )
    asset_manifest, asset_rel, asset_configured = _extract_asset_manifest_config(
        campaign_dir, runtime_hooks, rt_cfg
    )
    expected_source_sha: str | None = None
    for source in (runtime_hooks, rt_cfg):
        if isinstance(source, Mapping) and source.get("source_asset_manifest_sha256") is not None:
            expected_source_sha = require_sha256_hex(
                source["source_asset_manifest_sha256"],
                field_name="source_asset_manifest_sha256",
            )
            break
    if asset_manifest is not None:
        if expected_source_sha is not None and expected_source_sha != asset_manifest.manifest_sha256:
            raise ValueError("configured source_asset_manifest_sha256 mismatches workload asset manifest")
        expected_source_sha = asset_manifest.manifest_sha256

    sched_exists = os.path.lexists(sched_dir)
    if not sched_exists and not sched_configured and not asset_configured and asset_manifest is None:
        return {}, None

    raw_syn_toks = (
        runtime_hooks.get("synthetic_tokenizers")
        if isinstance(runtime_hooks, Mapping)
        else None
    )
    synthetic_toks = raw_syn_toks if isinstance(raw_syn_toks, Mapping) else None

    created_sched_dir: Path | None = None
    if sched_exists:
        if asset_manifest is None and expected_source_sha is None:
            raise ValueError(
                "cannot verify existing frozen schedules without workload asset manifest or source_asset_manifest_sha256"
            )
        manifest_sha, schedule_sha = _verify_existing_frozen_schedule_dir(
            sched_dir,
            caps=caps,
            asset_manifest=asset_manifest,
            expected_source_asset_sha=expected_source_sha,
            synthetic_tokenizers=synthetic_toks,
            recompute_from_assets=asset_manifest is not None,
        )
    else:
        if asset_manifest is None:
            raise ValueError("cannot freeze warm-up schedules: missing workload asset manifest")
        freeze_schedules(
            asset_manifest,
            {str(k): float(caps[k]) for k in sorted(caps)},
            sched_dir,
            synthetic_tokenizers=synthetic_toks,
        )
        created_sched_dir = sched_dir
        manifest_sha, schedule_sha = _verify_existing_frozen_schedule_dir(
            sched_dir,
            caps=caps,
            asset_manifest=asset_manifest,
            expected_source_asset_sha=expected_source_sha,
            synthetic_tokenizers=synthetic_toks,
            recompute_from_assets=False,
        )

    if explicit_sha is not None and explicit_sha != manifest_sha:
        raise ValueError(
            f"configured schedule manifest_sha256 {explicit_sha!r} mismatches frozen schedule {manifest_sha!r}"
        )

    locked_entries: dict[str, str] = {
        f"{sched_dir_rel}/manifest.json": manifest_sha,
        f"{sched_dir_rel}/concrete-open-loop-schedules.jsonl": schedule_sha,
    }
    if asset_manifest is not None and asset_rel is not None:
        locked_entries[f"{asset_rel}/manifest.json"] = asset_manifest.manifest_sha256
    return locked_entries, created_sched_dir


def _resolve_and_verify_collect_warmup_schedule(
    campaign_dir: Path,
    *,
    main_manifest: Mapping[str, Any],
    scen: Mapping[str, Any],
    caps: Mapping[str, float],
    open_loop_runs: Sequence[Any],
    runtime_hooks: Mapping[str, Any],
    rt_cfg: Mapping[str, Any],
) -> dict[str, Any] | None:
    import os

    from paper1.nvidia_evidence import require_sha256_hex

    sched_dir, sched_dir_rel, sched_configured, explicit_sha = _extract_schedule_dir_config(
        campaign_dir, runtime_hooks, rt_cfg
    )
    asset_manifest, asset_rel, _ = _extract_asset_manifest_config(
        campaign_dir, runtime_hooks, rt_cfg
    )
    main_inv = main_manifest.get("raw_file_inventory")
    scen_inv = scen.get("raw_file_inventory")
    if not isinstance(main_inv, Mapping) or not isinstance(scen_inv, Mapping):
        if open_loop_runs or sched_configured:
            raise ValueError("main-manifest.json missing raw_file_inventory for open-loop schedule")
        return None

    manifest_rel_key = f"{sched_dir_rel}/manifest.json"
    jsonl_rel_key = f"{sched_dir_rel}/concrete-open-loop-schedules.jsonl"
    if not sched_configured and manifest_rel_key not in main_inv:
        locked_sched_dirs = [
            str(k)[: -len("/concrete-open-loop-schedules.jsonl")]
            for k in main_inv
            if str(k).endswith("/concrete-open-loop-schedules.jsonl")
        ]
        if len(locked_sched_dirs) == 1:
            sched_dir, sched_dir_rel = _resolve_campaign_confined_path(
                campaign_dir, locked_sched_dirs[0], label="warmup_schedule_dir"
            )
            manifest_rel_key = f"{sched_dir_rel}/manifest.json"
            jsonl_rel_key = f"{sched_dir_rel}/concrete-open-loop-schedules.jsonl"

    has_locked_keys = manifest_rel_key in main_inv or jsonl_rel_key in main_inv

    if not open_loop_runs and not sched_configured and not has_locked_keys:
        return None

    if (
        manifest_rel_key not in main_inv
        or jsonl_rel_key not in main_inv
        or manifest_rel_key not in scen_inv
        or jsonl_rel_key not in scen_inv
    ):
        raise ValueError(
            f"open-loop warm-up schedule hashes ({manifest_rel_key}, {jsonl_rel_key}) "
            "must be locked in main-manifest.json raw_file_inventory"
        )

    locked_manifest_sha = require_sha256_hex(
        main_inv.get(manifest_rel_key),
        field_name=f"raw_file_inventory[{manifest_rel_key!r}]",
    )
    locked_jsonl_sha = require_sha256_hex(
        main_inv.get(jsonl_rel_key),
        field_name=f"raw_file_inventory[{jsonl_rel_key!r}]",
    )
    if (
        scen_inv.get(manifest_rel_key) != locked_manifest_sha
        or scen_inv.get(jsonl_rel_key) != locked_jsonl_sha
    ):
        raise ValueError("scenario_freeze raw_file_inventory disagrees with main_manifest on schedule hashes")

    if explicit_sha is not None and explicit_sha != locked_manifest_sha:
        raise ValueError(
            f"configured warmup schedule manifest_sha256 {explicit_sha!r} mismatches "
            f"main-manifest.json locked hash {locked_manifest_sha!r}"
        )

    if not os.path.lexists(sched_dir):
        raise ValueError(f"frozen warm-up schedule directory missing at {sched_dir}")

    locked_asset_keys = [
        str(k)
        for k in main_inv
        if str(k).endswith("/manifest.json") and str(k) != manifest_rel_key
    ]
    expected_source_sha: str | None = None
    if asset_rel is not None and f"{asset_rel}/manifest.json" in main_inv:
        asset_inv_key = f"{asset_rel}/manifest.json"
        expected_source_sha = require_sha256_hex(
            main_inv[asset_inv_key],
            field_name=f"raw_file_inventory[{asset_inv_key!r}]",
        )
        if scen_inv.get(asset_inv_key) != expected_source_sha:
            raise ValueError(
                "scenario_freeze raw_file_inventory disagrees with main_manifest on asset manifest hash"
            )
    elif locked_asset_keys:
        if asset_rel is not None:
            raise ValueError(
                f"configured workload_dir {asset_rel!r} is not locked in main-manifest.json raw_file_inventory"
            )
        asset_inv_key = locked_asset_keys[0]
        expected_source_sha = require_sha256_hex(
            main_inv[asset_inv_key],
            field_name=f"raw_file_inventory[{asset_inv_key!r}]",
        )
        if scen_inv.get(asset_inv_key) != expected_source_sha:
            raise ValueError(
                "scenario_freeze raw_file_inventory disagrees with main_manifest on asset manifest hash"
            )

    if (locked_asset_keys or asset_manifest is not None) and isinstance(
        rt_cfg.get("workload_bundles"), Mapping
    ):
        raise ValueError(
            "cannot override locked workload asset manifest with inline runtime-config workload_bundles"
        )

    actual_manifest_sha, actual_jsonl_sha = _verify_existing_frozen_schedule_dir(
        sched_dir,
        caps=caps,
        asset_manifest=asset_manifest,
        expected_source_asset_sha=expected_source_sha,
        recompute_from_assets=False,
        open_loop_runs=open_loop_runs,
    )
    if actual_manifest_sha != locked_manifest_sha or actual_jsonl_sha != locked_jsonl_sha:
        raise ValueError("on-disk frozen warm-up schedule files do not match hashes locked in main-manifest.json")

    return {
        "manifest_path": str(sched_dir / "manifest.json"),
        "manifest_sha256": locked_manifest_sha,
    }


def _discover_config_dirs(
    campaign_dir: Path,
    hooks: Mapping[str, Any] | None = None,
    rt_cfg: Mapping[str, Any] | None = None,
) -> tuple[Path, ...]:
    """Discover active configs/ directories, preferring an enclosing bundle/release root over repo_root."""
    hk = hooks if isinstance(hooks, Mapping) else {}
    rc = rt_cfg if isinstance(rt_cfg, Mapping) else {}
    c_dir = Path(campaign_dir)
    found: list[Path] = []
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        if p.is_dir() and not p.is_symlink():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                found.append(p)

    _add(c_dir / "configs")
    _add(c_dir / "manifest")
    for raw_cfg in (hk.get("campaign_config_path"), rc.get("campaign_config_path")):
        if raw_cfg:
            cp = Path(str(raw_cfg))
            if not cp.is_absolute():
                cp = c_dir / cp
            _add(cp.parent)

    bundle_root_found = False
    for raw_rel in (hk.get("release_path"), hk.get("release_manifest"), rc.get("release_path")):
        if isinstance(raw_rel, (str, Path)):
            rel_p = Path(raw_rel)
            if rel_p.is_file() and len(rel_p.parents) >= 3:
                cand_root = rel_p.resolve().parents[2]
                if (cand_root / "configs").is_dir():
                    _add(cand_root / "configs")
                    bundle_root_found = True

    try:
        resolved_c = c_dir.resolve()
        for anc in (resolved_c, *resolved_c.parents):
            if (anc / "environment" / "nvidia" / "release.json").is_file() and (
                anc / "configs"
            ).is_dir():
                _add(anc / "configs")
                bundle_root_found = True
                break
    except OSError:
        pass

    cwd_configs = Path.cwd() / "configs"
    if cwd_configs.is_dir():
        _add(cwd_configs)
        if (Path.cwd() / "environment" / "nvidia" / "release.json").is_file():
            bundle_root_found = True

    if not bundle_root_found:
        tree = _release_tree_or_none()  # X3: was the installed module's parents[2]
        if tree is not None:
            _add(tree / "configs")

    return tuple(found)


def _resolve_campaign_toml_and_config(
    campaign_dir: Path,
    campaign_id: str,
    hooks: Mapping[str, Any] | None = None,
    rt_cfg: Mapping[str, Any] | None = None,
) -> tuple[Any | None, str | None]:
    """Resolve (CampaignConfig, toml_file_sha256) for campaign_id without leaking across isolated bundles."""
    from paper1.nvidia_contract import load_campaign

    hk = hooks if isinstance(hooks, Mapping) else {}
    rc = rt_cfg if isinstance(rt_cfg, Mapping) else {}
    phase_cfg = None
    phase_cfg_sha256: str | None = None

    cfg_path_raw = hk.get("campaign_config_path") or rc.get("campaign_config_path")
    if cfg_path_raw:
        cfg_p = Path(str(cfg_path_raw))
        if not cfg_p.is_absolute():
            cfg_p = campaign_dir / cfg_p
        if cfg_p.is_file() and not cfg_p.is_symlink():
            phase_cfg = load_campaign(cfg_p)
            phase_cfg_sha256 = hashlib.sha256(cfg_p.read_bytes()).hexdigest()

    for cfg_dir in _discover_config_dirs(campaign_dir, hk, rc):
        cand_toml = cfg_dir / f"{campaign_id}.toml"
        if cand_toml.is_file() and not cand_toml.is_symlink():
            if phase_cfg is None:
                phase_cfg = load_campaign(cand_toml)
            if phase_cfg_sha256 is None:
                phase_cfg_sha256 = hashlib.sha256(cand_toml.read_bytes()).hexdigest()
            break

    if phase_cfg is None:
        camp_json_p = campaign_dir / "workload" / "workloads" / "campaign.json"
        if camp_json_p.is_file() and not camp_json_p.is_symlink():
            from paper1.nvidia_workload import _campaign_from_json

            loaded_camp_json = json.loads(camp_json_p.read_text(encoding="utf-8"))
            if (
                isinstance(loaded_camp_json, Mapping)
                and str(loaded_camp_json.get("campaign_id") or campaign_id) == campaign_id
            ):
                phase_cfg = _campaign_from_json(loaded_camp_json)

    return phase_cfg, phase_cfg_sha256


def _resolve_source_qualification_config_by_sha256(
    expected_config_sha256: str,
    campaign_dir: Path,
    hooks: Mapping[str, Any] | None = None,
    rt_cfg: Mapping[str, Any] | None = None,
) -> Any | None:
    """Locate and load the CampaignConfig whose TOML file SHA-256 matches expected_config_sha256."""
    from paper1.nvidia_contract import load_campaign

    exp_sha = str(expected_config_sha256).strip().lower()
    for cfg_dir in _discover_config_dirs(campaign_dir, hooks, rt_cfg):
        for toml_path in sorted(cfg_dir.glob("*.toml")):
            if toml_path.is_file() and not toml_path.is_symlink():
                digest = hashlib.sha256(toml_path.read_bytes()).hexdigest()
                if digest == exp_sha:
                    return load_campaign(toml_path)
    return None


def _extract_calibration_fingerprint_dict(
    pre_obj: Mapping[str, Any],
    *,
    fallback_source_sha256: str,
    fallback_runtime_sha256: str,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    ev = (
        dict(pre_obj["evidence"])
        if isinstance(pre_obj.get("evidence"), Mapping)
        else dict(pre_obj)
    )
    gpu_uuid = str(ev.get("gpu_uuid") or pre_obj.get("gpu_uuid") or "GPU-1111").strip()
    image_digest = str(
        ev.get("container_image_digest")
        or ev.get("image_digest")
        or pre_obj.get("image_digest")
        or ("sha256:" + "a" * 64)
    ).strip()
    source_sha = str(
        pre_obj.get("source_sha256") or ev.get("source_sha256") or fallback_source_sha256
    ).strip()
    runtime_sha = str(
        pre_obj.get("evidence_sha256")
        or pre_obj.get("runtime_sha256")
        or ev.get("runtime_sha256")
        or fallback_runtime_sha256
    ).strip()
    fp: dict[str, Any] = {
        "gpu_uuid": gpu_uuid,
        "image_digest": image_digest,
        "source_sha256": source_sha,
        "runtime_sha256": runtime_sha,
    }
    opt_keys = (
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
    for k in opt_keys:
        val = ev.get(k) if k in ev else pre_obj.get(k)
        if val is not None and val != "PENDING_PREFLIGHT":
            fp[k] = val
    if isinstance(overrides, Mapping):
        for k in ("gpu_uuid", "image_digest", "source_sha256", "runtime_sha256", *opt_keys):
            raw_v = overrides.get(k)
            if k == "image_digest" and raw_v is None:
                raw_v = overrides.get("container_image_digest")
            if raw_v is not None and raw_v != "PENDING_PREFLIGHT":
                fp[k] = raw_v
    return fp


V4_DEV_3B_CAMPAIGN_ID = "nvidia-campaign-v4-dev-3b"


def v4_two_campaign_calibration(campaign_id: object, cfg: Any | None, contract_mode: str | None) -> bool:
    """True where the signed pod order seats capacity reports of two v4 DEV campaigns in one freeze:
    the DEV-3B scenario freeze and the FINAL scenario freeze (config-digest note option A')."""
    if not is_v4_campaign(campaign_id, cfg):
        return False
    cfg_id = getattr(cfg, "campaign_id", None)
    # Plan A1 Task 10: the DR-4 §5 top-up uses the DEV calibration, so its freeze seats both DEV reports
    return (
        contract_mode == "FINAL"
        or V4_DEV_3B_CAMPAIGN_ID in {str(campaign_id), cfg_id}
        or is_v4_dev_contingent_campaign(campaign_id, cfg)  # top-up; replacement (batch plan I3)
    )


def _v4_release_payload(
    campaign_dir: Path, hooks: Mapping[str, Any] | None, rt_cfg: Mapping[str, Any] | None
) -> Mapping[str, Any]:
    """The release descriptor whose ``phase_campaigns_v4`` names the two signed contract digests.

    The ``release_manifest`` hook (mapping or path), else ``release_path`` of the hooks or the
    runtime config, else the campaign's ``manifest/release.json`` (the copy preflight writes).
    The descriptor is bound to the reports by ``v4_calibration_config_digests`` (its file digests
    must hash to their ``source_sha256``). Raises ``ValueError`` when there is none.
    """
    hk = hooks if isinstance(hooks, Mapping) else {}
    rc = rt_cfg if isinstance(rt_cfg, Mapping) else {}
    raw: Any = hk.get("release_manifest") or hk.get("release_path") or rc.get("release_path")
    if isinstance(raw, Mapping):
        return raw
    path = Path(raw) if isinstance(raw, (str, Path)) and str(raw).strip() else campaign_dir / "manifest" / "release.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"config-digest note: no release descriptor to read phase_campaigns_v4 from ({path})")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, Mapping):
        raise ValueError(f"release descriptor {path} is not a JSON object")  # noqa: TRY004
    return loaded


def _verified_preflight_payload(payload: object, *, label: str) -> tuple[str, dict[str, object]]:
    """(evidence_sha256, canonical payload) of a preflight report whose digest verifies."""
    from paper1.nvidia_evidence import preflight_report_payload
    from paper1.nvidia_qualification import preflight_report_from_dict

    if not isinstance(payload, Mapping) or payload.get("preflight_ok") is not True:
        raise ValueError(f"{label} is not a passing preflight report")
    report = preflight_report_from_dict(payload)  # recomputes and checks evidence_sha256
    return str(report.evidence_sha256), preflight_report_payload(report)


def v4_calibration_provenance_check(
    campaign_dir: Path,
    campaign_id: str,
    *,
    pre_rep: Any,
    q_rep: Any,
    capacity_reports: Mapping[str, Any],
    hooks: Mapping[str, Any] | None = None,
    rt_cfg: Mapping[str, Any] | None = None,
) -> tuple[dict[str, str], dict[str, object]]:
    """Config-digest note option A' (signed 2026-12-07, §6.1): one freeze over two DEV campaigns.

    1. Config: each capacity report carries the signed contract digest of its calibrating campaign
       (``phase_campaigns_v4`` of the release descriptor; exactly two); ``source_sha256`` equal.
    2. Runtime: the verified preflight of each calibrating campaign (its own
       ``qualification/preflight-report.json`` when it is this campaign, else the copy
       ``qualification/source-preflight-report-<campaign>.json``) has ``evidence_sha256`` equal to
       that capacity report's ``runtime_sha256``; the STABLE fields of those preflights and of this
       campaign's preflight are equal (§6.2). A missing copy refuses; nothing falls back to this
       campaign's own preflight.
    3. Same host: a ``gpu_uuid``/``host_cpu`` difference needs the two R4.12 records
       ``qualification/host-identity-<model>.json``, checked with ``host_identity_evidence``.

    Returns (the two digests per model, the reuse verdict). Raises ``ValueError``.
    """
    from paper1.nvidia_calibration import (
        HOST_IDENTITY_RECORD_TEMPLATE,
        SOURCE_PREFLIGHT_COPY_TEMPLATE,
        V4_CALIBRATING_CAMPAIGNS,
        compare_preflight_stable_fields,
        v4_calibration_config_digests,
        verify_host_identity_records,
    )

    qual_dir = Path(campaign_dir) / "qualification"
    if set(capacity_reports) != set(V4_CALIBRATING_CAMPAIGNS):
        raise ValueError("config-digest note: the freeze needs the main7b and external3b capacity reports")
    source_sha = str(q_rep.source_sha256)
    for model_id, cap in capacity_reports.items():
        if str(cap.source_sha256) != source_sha:
            raise ValueError(
                f"conflicting source_sha256: {model_id} capacity report is not from this release"
            )
    digests = v4_calibration_config_digests(
        _v4_release_payload(Path(campaign_dir), hooks, rt_cfg), source_sha256=source_sha
    )
    for model_id, cap in capacity_reports.items():
        if str(cap.config_sha256) != digests[model_id]:
            raise ValueError(
                f"{model_id} capacity report config_sha256 is not the signed contract digest of "
                f"{V4_CALIBRATING_CAMPAIGNS[model_id]}"
            )

    own_sha, own_payload = _verified_preflight_payload(
        _preflight_report_dict(pre_rep), label=f"{campaign_id} preflight"
    )
    if str(q_rep.runtime_sha256) != own_sha:
        raise ValueError("qualification runtime_sha256 does not equal this campaign's preflight evidence_sha256")
    payloads: dict[str, dict[str, object]] = {str(campaign_id): own_payload}
    source_preflights: dict[str, str] = {}
    for model_id, source in V4_CALIBRATING_CAMPAIGNS.items():
        if source == str(campaign_id):
            pre_sha, payload = own_sha, own_payload
        else:
            name = SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=source)
            path = qual_dir / name
            if path.is_symlink() or not path.is_file():
                raise ValueError(
                    f"config-digest note: missing verified preflight copy qualification/{name} of {source}"
                )
            pre_sha, payload = _verified_preflight_payload(
                json.loads(path.read_text(encoding="utf-8")), label=f"qualification/{name}"
            )
        if pre_sha != str(capacity_reports[model_id].runtime_sha256):
            raise ValueError(
                f"the preflight of {source} (evidence_sha256 {pre_sha}) is not the one the {model_id} "
                "capacity report names (runtime_sha256)"
            )
        payloads[source] = payload
        source_preflights[source] = pre_sha

    comparison = compare_preflight_stable_fields(payloads)
    host_records: dict[str, dict[str, Any]] = {}
    if comparison.host_change:
        loaded: dict[str, Any] = {}
        for model_id in V4_CALIBRATING_CAMPAIGNS:
            path = qual_dir / HOST_IDENTITY_RECORD_TEMPLATE.format(model_id=model_id)
            if path.is_file() and not path.is_symlink():
                loaded[model_id] = json.loads(path.read_text(encoding="utf-8"))
        host_records = verify_host_identity_records(
            loaded,
            frozen_lambda_caps={m: float(c.lambda_cap_hat) for m, c in capacity_reports.items()},
        )
    verdict: dict[str, object] = {
        "reuse_mode": "SHARED_CALIBRATION_REUSED",
        "drifted_keys": list(comparison.differing),
        "target_gpu_uuid": str(own_payload.get("gpu_uuid") or ""),
        "rule": "config-digest-note-A-prime-2026-12-07",
        "source_preflight_sha256": source_preflights,
        "host_identity_models": sorted(host_records),
    }
    return digests, verdict


def _preflight_report_dict(pre_rep: Any) -> dict[str, Any]:
    from paper1.nvidia_qualification import preflight_report_to_dict

    return preflight_report_to_dict(pre_rep)


def _verify_cli_shared_calibration_reuse(
    campaign_dir: Path,
    *,
    pre_rep: Any,
    q_rep: Any,
    hooks: Mapping[str, Any] | None = None,
    rt_cfg: Mapping[str, Any] | None = None,
    campaign_id: str | None = None,
) -> dict[str, object]:
    """Build source & target calibration fingerprints from campaign artifacts and invoke verify_shared_calibration_reuse.

    A campaign v4 uses the rule of the config-digest note option A' instead
    (:func:`v4_calibration_provenance_check`), which fails closed.
    """
    if campaign_id is not None and is_v4_campaign(campaign_id):
        from paper1.nvidia_calibration import capacity_report_from_dict

        qual = Path(campaign_dir) / "qualification"
        caps: dict[str, Any] = {}
        for model_id in ("main7b", "external3b"):
            cap_path = qual / f"capacity-{model_id}.json"
            if cap_path.is_symlink() or not cap_path.is_file():
                raise ValueError(f"config-digest note: missing qualification/capacity-{model_id}.json")
            caps[model_id] = capacity_report_from_dict(json.loads(cap_path.read_text(encoding="utf-8")))
        _digests, verdict = v4_calibration_provenance_check(
            Path(campaign_dir), campaign_id, pre_rep=pre_rep, q_rep=q_rep, capacity_reports=caps,
            hooks=hooks, rt_cfg=rt_cfg,
        )
        return verdict
    from paper1.nvidia_evidence import (
        verify_qualification_report,
        verify_shared_calibration_reuse,
    )
    from paper1.nvidia_qualification import preflight_report_to_dict

    hk = hooks if isinstance(hooks, Mapping) else {}
    rc = rt_cfg if isinstance(rt_cfg, Mapping) else {}
    qual_dir = Path(campaign_dir) / "qualification"
    manifest_dir = Path(campaign_dir) / "manifest"

    pre_dict = preflight_report_to_dict(pre_rep)
    rt_fp_overrides: dict[str, Any] = {}
    rt_fp_path = manifest_dir / "runtime-fingerprint.json"
    if rt_fp_path.is_file() and not rt_fp_path.is_symlink():
        try:
            loaded_rt_fp = json.loads(rt_fp_path.read_text(encoding="utf-8"))
            if isinstance(loaded_rt_fp, Mapping):
                rt_fp_overrides.update(loaded_rt_fp)
        except (OSError, ValueError):
            pass
    for hk_key in ("hardware_fingerprint", "target_calibration_fingerprint"):
        if isinstance(hk.get(hk_key), Mapping):
            rt_fp_overrides.update(hk[hk_key])
        elif isinstance(rc.get(hk_key), Mapping):
            rt_fp_overrides.update(rc[hk_key])

    target_fp = _extract_calibration_fingerprint_dict(
        pre_dict,
        fallback_source_sha256=str(
            getattr(pre_rep, "source_sha256", None) or q_rep.source_sha256
        ),
        fallback_runtime_sha256=str(pre_rep.evidence_sha256),
        overrides=rt_fp_overrides,
    )

    src_fp_raw = hk.get("source_calibration_fingerprint") or rc.get(
        "source_calibration_fingerprint"
    )
    if isinstance(src_fp_raw, Mapping):
        source_fp = dict(src_fp_raw)
    else:
        src_fp_path = qual_dir / "source-calibration-fingerprint.json"
        src_pre_path = qual_dir / "source-preflight-report.json"
        if src_fp_path.is_file() and not src_fp_path.is_symlink():
            loaded_src = json.loads(src_fp_path.read_text(encoding="utf-8"))
            if not isinstance(loaded_src, Mapping):
                raise ValueError("source-calibration-fingerprint.json must be a JSON object")
            source_fp = _extract_calibration_fingerprint_dict(
                loaded_src,
                fallback_source_sha256=str(q_rep.source_sha256),
                fallback_runtime_sha256=str(q_rep.runtime_sha256),
            )
        elif src_pre_path.is_file() and not src_pre_path.is_symlink():
            loaded_src_pre = json.loads(src_pre_path.read_text(encoding="utf-8"))
            if not isinstance(loaded_src_pre, Mapping):
                raise ValueError("source-preflight-report.json must be a JSON object")
            source_fp = _extract_calibration_fingerprint_dict(
                loaded_src_pre,
                fallback_source_sha256=str(q_rep.source_sha256),
                fallback_runtime_sha256=str(q_rep.runtime_sha256),
            )
        else:
            source_fp = _extract_calibration_fingerprint_dict(
                pre_dict,
                fallback_source_sha256=str(q_rep.source_sha256),
                fallback_runtime_sha256=str(q_rep.runtime_sha256),
            )
            source_fp["source_sha256"] = str(q_rep.source_sha256)
            source_fp["runtime_sha256"] = str(q_rep.runtime_sha256)

    amendment_raw = hk.get("calibration_amendment_receipt") or rc.get(
        "calibration_amendment_receipt"
    )
    amendment_receipt: Mapping[str, object] | None = None
    if isinstance(amendment_raw, Mapping):
        amendment_receipt = dict(amendment_raw)
    elif isinstance(amendment_raw, (str, Path)):
        am_p = Path(amendment_raw)
        if not am_p.is_file() or am_p.is_symlink():
            raise ValueError(f"missing calibration_amendment_receipt file: {am_p}")
        loaded_am = json.loads(am_p.read_text(encoding="utf-8"))
        if not isinstance(loaded_am, Mapping):
            raise ValueError("calibration_amendment_receipt must be a JSON object")  # noqa: TRY004
        amendment_receipt = dict(loaded_am)
    else:
        for cand_am in (
            qual_dir / "calibration-amendment-receipt.json",
            manifest_dir / "calibration-amendment-receipt.json",
        ):
            if cand_am.is_file() and not cand_am.is_symlink():
                loaded_am = json.loads(cand_am.read_text(encoding="utf-8"))
                if not isinstance(loaded_am, Mapping):
                    raise ValueError(f"{cand_am} must be a JSON object")
                amendment_receipt = dict(loaded_am)
                break

    verdict = verify_shared_calibration_reuse(
        source_calibration_fingerprint=source_fp,
        target_fingerprint=target_fp,
        calibration_amendment_receipt=amendment_receipt,
    )
    if verdict.get("reuse_mode") == "AMENDED_RECALIBRATION" and amendment_receipt is not None:
        actual_qual_sha = verify_qualification_report(q_rep)
        if amendment_receipt.get("recalibrated_qualification_sha256") != actual_qual_sha:
            raise ValueError(
                "calibration_amendment_receipt.recalibrated_qualification_sha256 does not match active QualificationReport"
            )
    return verdict


def _require_resolved_capacity(report: Any, model_id: str) -> Any:
    """B2 (2026-11-25): a v3 report is read back whatever its status; only RESOLVED freezes
    (UNRESOLVED and CAPACITY_REPLICATES_DISAGREE are refused before any value is used)."""
    if report.status != "RESOLVED" or report.lambda_cap_hat is None:
        raise ValueError(f"freeze refused: capacity-{model_id}.json status {report.status} is not RESOLVED")
    return report


def prepare_candidate_main_manifest(
    campaign_dir: Path,
    *,
    campaign_id: str,
    max_seconds: float = 14400.0,
    max_usd: float = 25.0,
    operator_cost_approved: bool = True,
    runtime_hooks: Mapping[str, Any] | None = None,
    persist_schedules: bool = False,
    hourly_rate_usd: float | None = None,
    timing_prior_path: Path | None = None,
    feasibility_report_out: dict[str, Any] | None = None,
) -> tuple[dict[str, object], Any, Path | None]:
    """Build the candidate main manifest that ``freeze`` and ``candidate-main`` both sign.

    Run-limits record L6 (ruling R13): the feasibility report is computed here, so both paths
    produce the same report bytes and the same manifest digest. ``feasibility_report_out``, when
    given, is filled with the report (also on refusal, before the ``freeze refused:`` ValueError).
    """
    import shutil

    from paper1.nvidia_calibration import (
        capacity_report_from_dict,
        deadline_calibration_from_dict,
        freeze_rates_and_deadlines,
        skeleton_schedule_from_dict,
    )
    from paper1.nvidia_contract import compute_shared_calibration_config_sha256
    from paper1.nvidia_evidence import (
        build_main_manifest,
        resolve_final_model_freeze_paths,
        verify_final_model_freeze_bundle,
    )
    from paper1.nvidia_qualification import (
        preflight_report_from_dict,
        qualification_report_from_dict,
    )

    hooks: Mapping[str, Any] = runtime_hooks if isinstance(runtime_hooks, Mapping) else {}
    qual_dir = campaign_dir / "qualification"
    created_sched_dir: Path | None = None
    keep_sched_dir = False
    try:
        rt_cfg_loaded = _load_production_runtime_config(campaign_dir)
        rt_cfg: Mapping[str, Any] = rt_cfg_loaded if isinstance(rt_cfg_loaded, Mapping) else {}

        pre_path = qual_dir / "preflight-report.json"
        if not pre_path.is_file():
            pre_path = campaign_dir / "preflight.json"
        qual_path = qual_dir / "qualification-report.json"
        if not qual_path.is_file():
            qual_path = campaign_dir / "qualification.json"
        pre_dict = json.loads(pre_path.read_text(encoding="utf-8"))
        pre_rep = preflight_report_from_dict(pre_dict)
        q_rep = qualification_report_from_dict(
            json.loads(qual_path.read_text(encoding="utf-8"))
        )
        if not pre_rep.preflight_ok or not q_rep.main_allowed or q_rep.status != "QUALIFIED":
            raise ValueError("campaign is not qualified for freeze")

        phase_cfg, phase_cfg_sha256 = _resolve_campaign_toml_and_config(
            campaign_dir, campaign_id, hooks=hooks, rt_cfg=rt_cfg
        )

        explicit_contract_mode = hooks.get("contract_mode") or (
            rt_cfg.get("contract_mode") if isinstance(rt_cfg, Mapping) else None
        )
        if explicit_contract_mode is not None:
            contract_mode: str | None = str(explicit_contract_mode)
        elif phase_cfg is not None and phase_cfg.schema_version != "1.0.0":
            contract_mode = str(phase_cfg.resolved_contract_mode.value)
        else:
            contract_mode = None

        single_model_phase = contract_mode in {"PILOT_ONLY", "DEVELOPMENT"}
        cap_7b = _require_resolved_capacity(capacity_report_from_dict(
            json.loads((qual_dir / "capacity-main7b.json").read_text(encoding="utf-8"))
        ), "main7b")
        dl_7b = deadline_calibration_from_dict(
            json.loads((qual_dir / "deadline-cal-main7b.json").read_text(encoding="utf-8"))
        )
        cap_3b_path = qual_dir / "capacity-external3b.json"
        dl_3b_path = qual_dir / "deadline-cal-external3b.json"
        sched_dir_preview, _, _, _ = _extract_schedule_dir_config(campaign_dir, hooks, rt_cfg)
        sched_manifest_preview = sched_dir_preview / "manifest.json"
        sched_only_main7b = False
        if single_model_phase and sched_manifest_preview.is_file() and not sched_manifest_preview.is_symlink():
            try:
                loaded_sm = json.loads(sched_manifest_preview.read_text(encoding="utf-8"))
                if isinstance(loaded_sm, Mapping) and isinstance(loaded_sm.get("lambda_caps"), Mapping):
                    sched_only_main7b = set(loaded_sm["lambda_caps"].keys()) == {"main7b"}
            except (OSError, ValueError):
                sched_only_main7b = False

        if single_model_phase and (not cap_3b_path.is_file() or not dl_3b_path.is_file() or sched_only_main7b):
            cap_3b = None
            dl_3b = None
            cap_reports_map: dict[str, Any] = {"main7b": cap_7b}
            dl_reports_map: dict[str, Any] = {"main7b": dl_7b}
            caps_map: dict[str, float] = {"main7b": float(cap_7b.lambda_cap_hat)}  # type: ignore[arg-type]
        else:
            cap_3b = _require_resolved_capacity(capacity_report_from_dict(
                json.loads(cap_3b_path.read_text(encoding="utf-8"))
            ), "external3b")
            dl_3b = deadline_calibration_from_dict(
                json.loads(dl_3b_path.read_text(encoding="utf-8"))
            )
            cap_reports_map = {"main7b": cap_7b, "external3b": cap_3b}
            dl_reports_map = {"main7b": dl_7b, "external3b": dl_3b}
            caps_map = {
                "main7b": float(cap_7b.lambda_cap_hat),  # type: ignore[arg-type]
                "external3b": float(cap_3b.lambda_cap_hat),  # type: ignore[arg-type]
            }

        skeletons_raw = hooks.get("skeletons")
        if skeletons_raw is None and isinstance(rt_cfg, Mapping):
            skeletons_raw = rt_cfg.get("skeletons")
        if skeletons_raw is None:
            skel_path = qual_dir / "skeletons.json"
            if not skel_path.is_file():
                skel_path = qual_dir / "open-loop-skeletons.json"
            if not skel_path.is_file():
                skel_path = campaign_dir / "manifest" / "skeletons.json"
            if not skel_path.is_file():
                raise ValueError("missing skeletons.json for freeze")
            loaded_skels = json.loads(skel_path.read_text(encoding="utf-8"))
            if not isinstance(loaded_skels, list):
                raise ValueError("skeletons.json must contain a JSON list")
            skeletons = [skeleton_schedule_from_dict(s) for s in loaded_skels]
        else:
            skeletons = [
                skeleton_schedule_from_dict(s) if isinstance(s, Mapping) else s
                for s in skeletons_raw
            ]

        # Config-digest note option A' (signed 2026-12-07): the DEV-3B and the FINAL scenario freeze
        # of campaign v4 hold capacity reports of two DEV campaigns; their provenance is checked here
        # (two signed config digests, stable preflight fields, same host) before anything is frozen.
        v4_cal_digests: dict[str, str] | None = None
        v4_verdict: dict[str, object] | None = None
        cap_inventories: tuple[Mapping[str, str] | None, ...] = (
            cap_7b.raw_file_inventory,
            cap_3b.raw_file_inventory if cap_3b is not None else None,
        )
        if v4_two_campaign_calibration(campaign_id, phase_cfg, contract_mode):
            from paper1.nvidia_calibration import namespaced_capacity_inventory

            v4_cal_digests, v4_verdict = v4_calibration_provenance_check(
                campaign_dir, campaign_id, pre_rep=pre_rep, q_rep=q_rep,
                capacity_reports=cap_reports_map, hooks=hooks, rt_cfg=rt_cfg,
            )
            cap_inventories = tuple(
                namespaced_capacity_inventory(m, cap_reports_map[m].raw_file_inventory)
                for m in ("main7b", "external3b")
            )
        merged_inv: dict[str, str] = {}
        for inv in (
            q_rep.raw_file_inventory,
            *cap_inventories,
            rt_cfg.get("raw_file_inventory") if isinstance(rt_cfg, Mapping) else None,
            hooks.get("raw_file_inventory"),
        ):
            if isinstance(inv, Mapping):
                for k, v in inv.items():
                    ks, vs = str(k), str(v)
                    if ks in merged_inv and merged_inv[ks] != vs:
                        raise ValueError(f"conflicting raw_file_inventory digest for {ks!r}")
                    merged_inv[ks] = vs

        if phase_cfg is not None and phase_cfg.schema_version == "1.3.0":
            for k, v in v4_capacity_workload_inventory(qual_dir, sorted(caps_map)).items():
                if k in merged_inv and merged_inv[k] != v:
                    raise ValueError(f"conflicting raw_file_inventory digest for {k!r}")
                merged_inv[k] = v

        sched_inv, created_sched_dir = _freeze_or_verify_campaign_schedules(
            campaign_dir,
            caps=caps_map,
            runtime_hooks=hooks,
            rt_cfg=rt_cfg,
        )
        for k, v in sched_inv.items():
            if k in merged_inv and merged_inv[k] != v:
                raise ValueError(f"conflicting schedule digest in raw_file_inventory for {k!r}")
            merged_inv[k] = v

        explicit_cfg_sha = hooks.get("config_sha256") or (
            rt_cfg.get("config_sha256") if isinstance(rt_cfg, Mapping) else None
        )
        if explicit_cfg_sha is not None:
            target_config_sha256 = str(explicit_cfg_sha)
        elif (
            contract_mode in {"DEVELOPMENT", "FINAL"}
            and phase_cfg_sha256 is not None
            and phase_cfg_sha256 != q_rep.config_sha256
        ):
            target_config_sha256 = str(phase_cfg_sha256)
        else:
            target_config_sha256 = str(q_rep.config_sha256)

        shared_cal_raw = hooks.get("shared_calibration_config_sha256") or (
            rt_cfg.get("shared_calibration_config_sha256") if isinstance(rt_cfg, Mapping) else None
        )
        target_shared_cal_sha: str | None = (
            compute_shared_calibration_config_sha256(phase_cfg)
            if phase_cfg is not None
            else None
        )
        source_qualification_config_sha256: str | None = None
        calibration_reuse_verdict: dict[str, object] | None = None

        if target_config_sha256 != str(q_rep.config_sha256):
            if contract_mode == "PILOT_ONLY":
                raise ValueError("PILOT_ONLY cannot reuse calibration from another campaign config")
            if phase_cfg is None or target_shared_cal_sha is None:
                raise ValueError(
                    "cannot verify shared calibration reuse: target phase CampaignConfig could not be resolved"
                )
            source_qual_cfg = _resolve_source_qualification_config_by_sha256(
                str(q_rep.config_sha256), campaign_dir, hooks=hooks, rt_cfg=rt_cfg
            )
            if source_qual_cfg is None:
                raise ValueError(
                    f"cannot verify shared calibration reuse: qualification config_sha256 {q_rep.config_sha256!r} "
                    "does not match any known campaign contract"
                )
            if str(source_qual_cfg.resolved_contract_mode.value) == "PILOT_ONLY":
                raise ValueError(
                    "cannot reuse PILOT_ONLY qualification/calibration for DEVELOPMENT or FINAL"
                )
            source_shared_cal_sha = compute_shared_calibration_config_sha256(source_qual_cfg)
            if source_shared_cal_sha != target_shared_cal_sha:
                raise ValueError(
                    f"shared calibration contract drift between source qualification config ({source_shared_cal_sha}) "
                    f"and target phase config ({target_shared_cal_sha})"
                )
            if shared_cal_raw is not None and str(shared_cal_raw) != target_shared_cal_sha:
                raise ValueError(
                    "explicit shared_calibration_config_sha256 does not match computed shared calibration contract hash"
                )
            shared_calibration_config_sha256: str | None = target_shared_cal_sha
            source_qualification_config_sha256 = str(q_rep.config_sha256)
            calibration_reuse_verdict = v4_verdict if v4_verdict is not None else _verify_cli_shared_calibration_reuse(
                campaign_dir, pre_rep=pre_rep, q_rep=q_rep, hooks=hooks, rt_cfg=rt_cfg, campaign_id=campaign_id
            )
        elif contract_mode == "FINAL":
            if phase_cfg is None or target_shared_cal_sha is None:
                raise ValueError("FINAL phase requires a resolvable CampaignConfig")
            if shared_cal_raw is not None and str(shared_cal_raw) != target_shared_cal_sha:
                raise ValueError(
                    "explicit shared_calibration_config_sha256 does not match FINAL campaign contract"
                )
            shared_calibration_config_sha256 = target_shared_cal_sha
            source_qualification_config_sha256 = str(q_rep.config_sha256)
            calibration_reuse_verdict = v4_verdict if v4_verdict is not None else _verify_cli_shared_calibration_reuse(
                campaign_dir, pre_rep=pre_rep, q_rep=q_rep, hooks=hooks, rt_cfg=rt_cfg, campaign_id=campaign_id
            )
        elif (
            (qual_dir / "source-calibration-fingerprint.json").is_file()
            or hooks.get("source_calibration_fingerprint") is not None
            or (isinstance(rt_cfg, Mapping) and rt_cfg.get("source_calibration_fingerprint") is not None)
        ):
            calibration_reuse_verdict = v4_verdict if v4_verdict is not None else _verify_cli_shared_calibration_reuse(
                campaign_dir, pre_rep=pre_rep, q_rep=q_rep, hooks=hooks, rt_cfg=rt_cfg, campaign_id=campaign_id
            )
            shared_calibration_config_sha256 = (
                str(shared_cal_raw) if shared_cal_raw is not None else target_shared_cal_sha
            )
        elif shared_cal_raw is not None:
            if target_shared_cal_sha is not None and str(shared_cal_raw) != target_shared_cal_sha:
                raise ValueError(
                    "explicit shared_calibration_config_sha256 does not match computed shared calibration contract hash"
                )
            shared_calibration_config_sha256 = str(shared_cal_raw)
        elif (
            contract_mode in {"PILOT_ONLY", "DEVELOPMENT", "FINAL"}
            and target_shared_cal_sha is not None
        ):
            shared_calibration_config_sha256 = target_shared_cal_sha
        else:
            shared_calibration_config_sha256 = None

        if v4_verdict is not None:
            calibration_reuse_verdict = v4_verdict

        model_freeze_raw = hooks.get("model_freeze_receipt_sha256") or (
            rt_cfg.get("model_freeze_receipt_sha256") if isinstance(rt_cfg, Mapping) else None
        )
        model_freeze_evidence: dict[str, object] | None = None
        v4_final = v4_final_contract(contract_mode, campaign_id, phase_cfg)
        if v4_final:
            # Sample-size record 2026-12-04 §6A.1 C1 (decision (e)): the FINAL scenario freeze of
            # a campaign v4 resolves no model-freeze bundle; a receipt named for it is refused.
            if model_freeze_raw is not None:
                raise ValueError(_v4_final_no_model_freeze())
            model_freeze_receipt_sha256: str | None = None
        elif contract_mode == "FINAL":
            combined_hooks = {**dict(rt_cfg), **dict(hooks)}
            m_path, r_path = resolve_final_model_freeze_paths(
                campaign_dir,
                hooks=combined_hooks,
            )
            model_freeze_evidence = verify_final_model_freeze_bundle(
                manifest_path=m_path,
                receipt_path=r_path,
                expected_shared_calibration_config_sha256=shared_calibration_config_sha256,
                expected_receipt_sha256=(
                    str(model_freeze_raw) if model_freeze_raw is not None else None
                ),
            )
            model_freeze_receipt_sha256 = str(model_freeze_evidence["receipt_sha256"])
        elif model_freeze_raw is not None:
            model_freeze_receipt_sha256 = str(model_freeze_raw)
        else:
            model_freeze_receipt_sha256 = None

        warmup_timeouts: dict[str, dict[str, Any]] | None = None
        timing_prior_sha256: str | None = None
        if timing_prior_path is not None:
            # Run-limits record L2 (T-b): one frozen warm-up timeout per run of the campaign, bound
            # to the prior file's digest (ruling R9).
            from paper1.nvidia_contract import expand_runs
            from paper1.nvidia_feasibility import compute_warmup_timeouts, load_timing_prior_file
            from paper1.nvidia_timing_prior import preflight_gpu_name

            timing_prior, timing_prior_sha256 = load_timing_prior_file(timing_prior_path)
            if phase_cfg is None:
                raise ValueError("a timing prior needs a resolvable campaign config")
            gpu_name = preflight_gpu_name(pre_dict)
            if gpu_name is None:
                raise ValueError("TIMING_PRIOR_GPU_NAME_MISSING: the preflight report has no gpu_name")
            feasibility_runs = expand_runs(phase_cfg)
            warmup_timeouts = compute_warmup_timeouts(
                feasibility_runs,
                timing_prior=timing_prior,
                lambda_cap_by_model=caps_map,
                gpu_name=gpu_name,
            )
        else:
            feasibility_runs = []

        # Run-limits record L6: the feasibility report and the freeze gate. With no timing prior the
        # per-run ratio checks are skipped and only the total is checked (ruling R13); the report is
        # then not bound into the freeze, whose digest stays as before.
        from paper1.nvidia_feasibility import (
            build_feasibility_report,
            feasibility_refusal,
            load_estimate_eta_upper_seconds,
            serialize_feasibility_report,
        )

        eta_upper_seconds = load_estimate_eta_upper_seconds(campaign_dir)
        if eta_upper_seconds is None:
            print("NO_ESTIMATE", file=sys.stderr)
        feasibility_report = build_feasibility_report(
            feasibility_runs,
            warmup_timeouts,
            eta_upper_seconds=eta_upper_seconds,
            max_seconds=float(max_seconds),
            max_usd=float(max_usd),
            hourly_rate_usd=authorized_hourly_rate({"hourly_rate_usd": hourly_rate_usd}, campaign_id),
        )
        feasibility_code = feasibility_refusal(feasibility_report)
        feasibility_report["verdict"] = "FEASIBLE" if feasibility_code is None else "REFUSED"
        feasibility_report["refusal"] = feasibility_code
        if feasibility_report_out is not None:
            feasibility_report_out.clear()
            feasibility_report_out.update(feasibility_report)
        if feasibility_code is not None:
            raise ValueError(f"freeze refused: {feasibility_code}")
        feasibility_report_sha256 = (
            hashlib.sha256(serialize_feasibility_report(feasibility_report)).hexdigest()
            if warmup_timeouts is not None
            else None
        )

        freeze = freeze_rates_and_deadlines(
            capacities=cap_reports_map,
            deadline_calibrations=dl_reports_map,
            skeletons=skeletons,
            operator_cost_approved=operator_cost_approved,
            source_sha256=q_rep.source_sha256,
            config_sha256=target_config_sha256,
            runtime_sha256=q_rep.runtime_sha256,
            raw_file_inventory=merged_inv,
            # Campaign v4: carry the quantile labels so that d0 is selected by definition.
            include_deadline_quantiles=(
                phase_cfg is not None and phase_cfg.schema_version == "1.3.0"
            ),
            warmup_timeouts=warmup_timeouts,
            timing_prior_sha256=timing_prior_sha256,
            feasibility_report_sha256=feasibility_report_sha256,
            calibration_config_sha256=v4_cal_digests,
        )
        agreement_refusal = v4_freeze_schedule_agreement_refusal(
            campaign_dir,
            campaign_id,
            phase_cfg,
            sched_inv,
            {
                str(run_id): {"arrival_offsets_s": [float(x) for x in s.arrival_offsets_s]}
                for run_id, s in freeze.concrete_schedules.items()
            },
        )
        if agreement_refusal is not None:
            raise ValueError(agreement_refusal)
        # the top-up and the replacement (batch plan I3) carry the DEV calibration unchanged, as FINAL does
        v4_topup = is_v4_topup_campaign(campaign_id, phase_cfg) or is_v4_replacement_campaign(campaign_id, phase_cfg)
        if v4_final or (v4_topup and is_v4_campaign(campaign_id, phase_cfg)):  # item 55 (1): the shared condition
            from paper1.nvidia_evidence import scenario_freeze_payload

            binding_refusal = v4_dev_freeze_copy_binding_refusal(
                campaign_dir, hooks, rt_cfg if isinstance(rt_cfg, Mapping) else None
            )
            if binding_refusal is not None:
                raise ValueError(binding_refusal)
            equality_refusal = v4_final_freeze_equals_dev_refusal(
                campaign_dir,
                hooks,
                rt_cfg if isinstance(rt_cfg, Mapping) else None,
                scenario_freeze_payload(freeze),
            )
            if equality_refusal is not None:
                raise ValueError(equality_refusal)
        if v4_topup or (
            v4_final
            and phase_cfg is not None
            and any(str(c.stage) == "E5" for c in phase_cfg.cells)
        ):
            copy_refusal = v4_dev_7b_copy_refusal(
                campaign_dir, hooks, rt_cfg if isinstance(rt_cfg, Mapping) else None
            )
            if copy_refusal is not None:
                raise ValueError(copy_refusal)
            # Sample-size record 2026-12-04 §6A.1 C4 (decision (e)): the 3B model-freeze receipt
            # is no longer sealed here; it is bound on the analysis side when FINAL is opened.
        main_manifest = build_main_manifest(
            campaign_id=campaign_id,
            qualification_report=q_rep,
            capacity_reports=cap_reports_map,
            scenario_freeze=freeze,
            source_sha256=q_rep.source_sha256,
            config_sha256=target_config_sha256,
            runtime_sha256=q_rep.runtime_sha256,
            raw_file_inventory=merged_inv,
            max_seconds=float(max_seconds),
            max_usd=float(max_usd),
            contract_mode=contract_mode,
            shared_calibration_config_sha256=shared_calibration_config_sha256,
            source_qualification_config_sha256=source_qualification_config_sha256,
            model_freeze_receipt_sha256=model_freeze_receipt_sha256,
            model_freeze_evidence=model_freeze_evidence,
            calibration_reuse_verdict=calibration_reuse_verdict,
            hourly_rate_usd=hourly_rate_usd,
            calibration_config_sha256=v4_cal_digests,
        )
        keep_sched_dir = bool(persist_schedules)
        return main_manifest, freeze, created_sched_dir if keep_sched_dir else None
    finally:
        if not keep_sched_dir and created_sched_dir is not None and not created_sched_dir.is_symlink():
            shutil.rmtree(created_sched_dir, ignore_errors=True)


def _run_freeze_cmd(
    args: argparse.Namespace,
    runtime_hooks: Mapping[str, Any],
) -> int:
    import shutil

    from paper1.nvidia_calibration import scenario_freeze_to_dict
    from paper1.nvidia_evidence import is_sha256_hex, validate_approvals

    if not args.approvals.is_file() or args.approvals.is_symlink():
        return _refuse('freeze', 'NOT_ARGS_APPROVALS_IS_FILE_OR_ARGS_APPROVALS_IS_SYMLINK', 'condition: not args.approvals.is_file() or args.approvals.is_symlink()')
    campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    rt_cfg_frz = _load_production_runtime_config(campaign_dir)
    if not _verify_execution_assets_ready(
        campaign_dir,
        runtime_hooks,
        rt_cfg_frz if isinstance(rt_cfg_frz, Mapping) else None,
    ):
        return _refuse('freeze', 'NOT_VERIFY_EXECUTION_ASSETS_READY_CAMPAIGN_DIR_RUNTIME_HOOKS', 'condition: not _verify_execution_assets_ready( campaign_dir, runtime_hooks, rt_cfg_frz if isinstance(rt_cfg_frz, Mapping) else None, )')
    frz_refusal = v4_freeze_refusal(campaign_dir, args.campaign)
    if frz_refusal is None and is_v4_topup_campaign(args.campaign):
        frz_refusal = v4_topup_before_final_refusal(campaign_dir)  # Plan A1 Task 10
    if frz_refusal is None and is_v4_replacement_campaign(args.campaign):
        frz_refusal = v4_replacement_window_refusal(campaign_dir)  # batch plan I3, record 1 §6.1 a
    if frz_refusal is None and is_v4_campaign(args.campaign):
        rt_map_frz = rt_cfg_frz if isinstance(rt_cfg_frz, Mapping) else None
        try:
            frz_cfg, _ = _resolve_campaign_toml_and_config(
                campaign_dir, args.campaign, hooks=runtime_hooks, rt_cfg=rt_map_frz
            )
        except (ValueError, OSError):
            frz_cfg = None
        if frz_cfg is not None and (
            is_v4_dev_contingent_campaign(args.campaign, frz_cfg)
            or (
                v4_final_contract(frz_cfg.resolved_contract_mode, args.campaign, frz_cfg)  # item 55 (1)
                and any(str(c.stage) == "E5" for c in frz_cfg.cells)
            )
        ):
            frz_refusal = v4_dev_7b_copy_refusal(campaign_dir, runtime_hooks, rt_map_frz)
    if frz_refusal is not None:
        print(frz_refusal, file=sys.stderr)
        return 2
    from paper1.nvidia_feasibility import (
        FEASIBILITY_REFUSED_REPORT_NAME,
        FEASIBILITY_REPORT_NAME,
        serialize_feasibility_report,
    )

    qual_dir = campaign_dir / "qualification"
    manifest_dir = campaign_dir / "manifest"
    created_sched_dir: Path | None = None
    freeze_succeeded = False
    feasibility_report: dict[str, Any] = {}
    try:
        approvals_raw = json.loads(args.approvals.read_text(encoding="utf-8"))
        if not isinstance(approvals_raw, dict):
            return _refuse('freeze', 'NOT_ISINSTANCE_APPROVALS_RAW_DICT', 'condition: not isinstance(approvals_raw, dict)')
        op_approved = approvals_raw.get("operator_cost_approved") is True
        if not op_approved:
            return _refuse('freeze', 'NOT_OP_APPROVED', 'condition: not op_approved')
        if not is_sha256_hex(approvals_raw.get("manifest_sha256")):
            return _refuse('freeze', 'NOT_IS_SHA256_HEX_APPROVALS_RAW_GET_MANIFEST_SHA256', 'condition: not is_sha256_hex(approvals_raw.get("manifest_sha256"))')

        existing_scen_path = qual_dir / "scenario-freeze.json"
        existing_main_path = manifest_dir / "main-manifest.json"
        existing_root_main_path = campaign_dir / "main.json"
        existing_app_path = manifest_dir / "approvals.json"
        existing_report_path = qual_dir / FEASIBILITY_REPORT_NAME
        for p in (
            existing_scen_path, existing_main_path, existing_root_main_path, existing_app_path,
            existing_report_path,
        ):
            if p.is_symlink():
                return _refuse('freeze', 'P_IS_SYMLINK', 'condition: p.is_symlink()')

        if "max_seconds" in runtime_hooks and runtime_hooks["max_seconds"] is not None:
            max_seconds = float(runtime_hooks["max_seconds"])
        elif "max_seconds" in approvals_raw and approvals_raw["max_seconds"] is not None:
            max_seconds = float(approvals_raw["max_seconds"])
        else:
            max_seconds = 14400.0
        if "max_usd" in runtime_hooks and runtime_hooks["max_usd"] is not None:
            max_usd = float(runtime_hooks["max_usd"])
        elif "max_usd" in approvals_raw and approvals_raw["max_usd"] is not None:
            max_usd = float(approvals_raw["max_usd"])
        else:
            max_usd = 25.0

        effective_hooks = dict(runtime_hooks)
        for extra_k in (
            "contract_mode",
            "shared_calibration_config_sha256",
            "model_freeze_receipt_sha256",
        ):
            if extra_k in approvals_raw and extra_k not in effective_hooks:
                effective_hooks[extra_k] = approvals_raw[extra_k]

        prior_path = getattr(args, "timing_prior", None)
        if prior_path is None:
            print("NO_TIMING_PRIOR", file=sys.stderr)

        main_manifest, freeze, created_sched_dir = prepare_candidate_main_manifest(
            campaign_dir,
            campaign_id=args.campaign,
            max_seconds=max_seconds,
            max_usd=max_usd,
            operator_cost_approved=op_approved,
            runtime_hooks=effective_hooks,
            persist_schedules=True,
            hourly_rate_usd=(
                float(approvals_raw["hourly_rate_usd"])
                if approvals_raw.get("hourly_rate_usd") is not None
                else None
            ),
            timing_prior_path=prior_path,
            feasibility_report_out=feasibility_report,
        )
        manifest_sha = str(main_manifest["manifest_sha256"])

        normalized_approvals = dict(approvals_raw)
        normalized_approvals.setdefault("schema_version", "paper1-nvidia-approvals-v2")
        normalized_approvals.setdefault("campaign_id", args.campaign)
        normalized_approvals["operator_cost_approved"] = op_approved
        validate_approvals(
            normalized_approvals,
            manifest_sha256=manifest_sha,
            campaign_id=args.campaign,
        )

        serialized_scen = json.dumps(scenario_freeze_to_dict(freeze), indent=2, sort_keys=True) + "\n"
        serialized_manifest = json.dumps(main_manifest, indent=2, sort_keys=True) + "\n"
        serialized_approvals = json.dumps(normalized_approvals, indent=2, sort_keys=True) + "\n"
        # Run-limits record L6: written in all cases; bound into the freeze only with a timing prior.
        serialized_report = serialize_feasibility_report(feasibility_report).decode("utf-8")

        for existing_p, expected_text in (
            (existing_scen_path, serialized_scen),
            (existing_main_path, serialized_manifest),
            (existing_root_main_path, serialized_manifest),
            (existing_app_path, serialized_approvals),
            (existing_report_path, serialized_report),
        ):
            if existing_p.exists() and (
                not existing_p.is_file() or existing_p.read_text(encoding="utf-8") != expected_text
            ):
                return _refuse('freeze', 'EXISTING_P_EXISTS_AND_NOT_EXISTING_P_IS_FILE_OR_EXISTING_P_R', 'condition: existing_p.exists() and ( not existing_p.is_file() or existing_p.read_text(encoding="utf-8") != expected_text )')

        manifest_dir.mkdir(parents=True, exist_ok=True)
        for target_p, expected_text in (
            (existing_report_path, serialized_report),
            (existing_scen_path, serialized_scen),
            (existing_main_path, serialized_manifest),
            (existing_root_main_path, serialized_manifest),
            (existing_app_path, serialized_approvals),
        ):
            if not target_p.exists():
                target_p.write_text(expected_text, encoding="utf-8")
        freeze_succeeded = True
    except (KeyError, TypeError, ValueError, OSError) as freeze_exc:
        if str(freeze_exc).startswith("freeze refused:"):
            print(str(freeze_exc), file=sys.stderr)
        if feasibility_report.get("verdict") == "REFUSED":
            # Run-limits record L6: a refused report goes to its own name, for the operator; it is
            # not a freeze file and no later command reads it. Overwritten by each refused attempt.
            refused_path = qual_dir / FEASIBILITY_REFUSED_REPORT_NAME
            if not refused_path.is_symlink() and not qual_dir.is_symlink():
                try:
                    refused_path.write_bytes(serialize_feasibility_report(feasibility_report))
                except OSError:
                    pass
        return _refuse('freeze', 'EXCEPTION_KEYERROR_TYPEERROR_VALUEERROR_OSERROR', f"{type(freeze_exc).__name__}: {freeze_exc}")
    finally:
        if not freeze_succeeded and created_sched_dir is not None and not created_sched_dir.is_symlink():
            shutil.rmtree(created_sched_dir, ignore_errors=True)
            parent = created_sched_dir.parent
            while parent not in {qual_dir, campaign_dir} and campaign_dir in parent.parents:
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
    return 0


def _run_spool_cmd(cmd: str, args: argparse.Namespace) -> int:
    """``spool-status`` and ``verify-spool``: counts, ages and problem codes only, never a unit's contents."""
    from paper1.nvidia_release import _atomic_write_no_replace, _has_symlink_in_path
    from paper1.nvidia_spool import spool_status, verify_spool

    spool_dir = Path(args.spool_dir)
    if _has_symlink_in_path(spool_dir) or not spool_dir.is_dir():
        return _refuse(cmd, "SPOOL_DIR_NOT_A_DIRECTORY", "the spool directory is absent or reached through a symlink")
    if cmd == "spool-status":
        sys.stdout.write(json.dumps(spool_status(spool_dir, now=time.time()), indent=2, sort_keys=True) + "\n")
        return 0
    if (args.archive is None) != (args.sums is None):
        return _refuse(cmd, "ARCHIVE_AND_SUMS_TOGETHER", "--archive and --sums are given together or not at all")
    receipt_out = Path(args.receipt_out)
    spool_r = spool_dir.resolve()
    receipt_r = receipt_out.resolve()
    if receipt_r == spool_r or spool_r in receipt_r.parents:
        return _refuse(cmd, "RECEIPT_INSIDE_SPOOL_DIR", "the receipt is written outside the spool directory")
    if _has_symlink_in_path(receipt_out) or os.path.lexists(receipt_out):
        return _refuse(cmd, "RECEIPT_PATH_UNUSABLE", "the receipt path exists or is reached through a symlink")
    receipt = verify_spool(spool_dir, archive=args.archive, sums=args.sums)
    payload = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_no_replace(receipt_out, payload)
    sys.stdout.write(payload.decode("utf-8"))
    return 0 if receipt["status"] == "SPOOL_VERIFIED" else 1


_SPOOL_REQUIRED_CAMPAIGN_PREFIXES = (
    "nvidia-campaign-v4-dev",
    "nvidia-campaign-v4-final",
    "nvidia-campaign-v4-main",
)


def _run_collect_cmd(
    args: argparse.Namespace,
    runtime_hooks: Mapping[str, Any],
) -> int:
    from dataclasses import replace

    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.nvidia_campaign import (
        CampaignRunner,
        build_macroblock_schedule,
        plan_cell_warmup,
    )
    from paper1.nvidia_contract import ArrivalMode, expand_runs, load_campaign
    from paper1.nvidia_evidence import validate_approvals
    from paper1.nvidia_runtime import NvidiaRuntime, resolve_lifecycle_port

    campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    spool_dir_arg = getattr(args, "spool_dir", None)
    spool_dir: Path | None = None
    if spool_dir_arg is not None:
        from paper1.nvidia_spool import SpoolDirRefused, check_spool_index, validate_spool_dir

        try:
            spool_dir = validate_spool_dir(Path(spool_dir_arg), campaign_dir)
            check_spool_index(spool_dir, campaign_dir, args.campaign)  # A2 final review m1
        except SpoolDirRefused as exc:
            return _refuse('collect', 'SPOOL_DIR_REFUSED', str(exc))
    elif args.campaign.startswith(_SPOOL_REQUIRED_CAMPAIGN_PREFIXES) and not getattr(args, "_paper1_rehearsal", False):
        return _refuse('collect', 'SPOOL_DIR_REQUIRED',
                       'a main campaign (dev, final or main) runs with --spool-dir at all times (sample-size record 6D.7); '
                       'the STOP_AFTER_RUN stop request is not available without --spool-dir')
    rt_cfg_col = _load_production_runtime_config(campaign_dir)
    if not _verify_execution_assets_ready(
        campaign_dir,
        runtime_hooks,
        rt_cfg_col if isinstance(rt_cfg_col, Mapping) else None,
        release_path=getattr(args, "release", None),
    ):
        return _refuse('collect', 'NOT_VERIFY_EXECUTION_ASSETS_READY_CAMPAIGN_DIR_RUNTIME_HOOKS', 'condition: not _verify_execution_assets_ready( campaign_dir, runtime_hooks, rt_cfg_col if isinstance(rt_cfg_col, Mapping) else None, release_path=getattr(args, "release", None), )')
    auth = _require_valid_manifest_authorization(
        args.manifest,
        expected_scope=args.campaign,
        campaign_dir=campaign_dir,
        stage_scope="main",
    )
    if auth is None:
        return _refuse('collect', 'AUTH_IS_NONE', 'condition: auth is None')
    owned_servers: list[Any] = []
    runner: Any = None
    backend: Any = None
    block_model_id: str | None = None  # FINAL v4 / top-up: the model whose block this collect runs
    # Run-limits record L4: the probes of the post-failure checks; an in-process test hook only.
    quiescence_probes: dict[str, Any] = dict(runtime_hooks.get("quiescence_probes") or {})
    try:
        validate_v4_runtime_config(_load_production_runtime_config(campaign_dir), campaign_dir)
        main_manifest_path = campaign_dir / "manifest" / "main-manifest.json"
        if main_manifest_path.is_symlink():
            return _refuse('collect', 'MAIN_MANIFEST_PATH_IS_SYMLINK', 'condition: main_manifest_path.is_symlink()')
        if main_manifest_path.is_file():
            main_manifest = json.loads(main_manifest_path.read_text(encoding="utf-8"))
        else:
            main_manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        approvals_path = campaign_dir / "manifest" / "approvals.json"
        if approvals_path.is_symlink():
            return _refuse('collect', 'APPROVALS_PATH_IS_SYMLINK', 'condition: approvals_path.is_symlink()')
        approvals = json.loads(approvals_path.read_text(encoding="utf-8"))
        expected_manifest_sha = verify_manifest_integrity(
            main_manifest,
            campaign_id=args.campaign,
            require_main_schema=True,
            expected_stage_scope="main",
        )
        validate_approvals(
            approvals,
            manifest_sha256=expected_manifest_sha,
            campaign_id=args.campaign,
        )
        raw_auth_payload = json.loads(args.manifest.read_text(encoding="utf-8"))
        auth_payload = {
            k: v
            for k, v in raw_auth_payload.items()
            if not (k == "schema_version" and v != "paper1-nvidia-authorization-v1")
        }

        scen = main_manifest.get("scenario_freeze") or {}
        caps = {str(k): float(v) for k, v in (scen.get("capacities_rps") or {}).items()}
        pre_dict: dict[str, Any] = {}
        pre_file = campaign_dir / "qualification" / "preflight-report.json"
        if not pre_file.is_file():
            pre_file = campaign_dir / "preflight.json"
        if pre_file.is_file():
            loaded_pre = json.loads(pre_file.read_text(encoding="utf-8"))
            if isinstance(loaded_pre, Mapping) and isinstance(loaded_pre.get("evidence"), Mapping):
                pre_dict = dict(loaded_pre["evidence"])
        resolved_gpu_uuid = pre_dict.get("gpu_uuid") or runtime_hooks.get("gpu_uuid")
        resolved_image_digest = pre_dict.get("image_digest") or runtime_hooks.get("image_digest")
        if not runtime_hooks and (not resolved_gpu_uuid or not resolved_image_digest):
            return _refuse('collect', 'NOT_RUNTIME_HOOKS_AND_NOT_RESOLVED_GPU_UUID_OR_NOT_RESOLVED', 'condition: not runtime_hooks and (not resolved_gpu_uuid or not resolved_image_digest)')
        hw_fp: dict[str, Any] = {
            "gpu_uuid": str(resolved_gpu_uuid or "GPU-1111"),
            "image_digest": str(resolved_image_digest or ("sha256:" + "a" * 64)),
            "source_sha256": str(main_manifest.get("source_sha256") or ""),
        }
        if "hardware_fingerprint" in runtime_hooks and isinstance(
            runtime_hooks["hardware_fingerprint"], Mapping
        ):
            hw_fp.update(dict(runtime_hooks["hardware_fingerprint"]))

        rt_cfg_loaded = _load_production_runtime_config(campaign_dir)
        rt_cfg: dict[str, Any] = dict(rt_cfg_loaded) if isinstance(rt_cfg_loaded, Mapping) else {}
        if isinstance(runtime_hooks.get("runtime_config"), Mapping):
            rt_cfg.update(runtime_hooks["runtime_config"])
        for sw_key in ("server_switcher", "lifecycle_manager", "condition_switch_hook"):
            if sw_key in runtime_hooks and sw_key not in rt_cfg:
                rt_cfg[sw_key] = runtime_hooks[sw_key]

        manifest_contract_mode = main_manifest.get("contract_mode")
        qual_dir_col = campaign_dir / "qualification"
        if (
            manifest_contract_mode in {"DEVELOPMENT", "FINAL"}
            or main_manifest.get("source_qualification_config_sha256") is not None
            or main_manifest.get("calibration_reuse_verdict") is not None
            or (qual_dir_col / "source-calibration-fingerprint.json").is_file()
            or runtime_hooks.get("source_calibration_fingerprint") is not None
        ):
            from paper1.nvidia_contract import compute_shared_calibration_config_sha256
            from paper1.nvidia_evidence import (
                resolve_final_model_freeze_paths,
                verify_final_model_freeze_bundle,
            )
            from paper1.nvidia_qualification import (
                preflight_report_from_dict,
                qualification_report_from_dict,
            )

            pre_col_path = (
                qual_dir_col / "preflight-report.json"
                if (qual_dir_col / "preflight-report.json").is_file()
                else campaign_dir / "preflight.json"
            )
            qual_col_path = (
                qual_dir_col / "qualification-report.json"
                if (qual_dir_col / "qualification-report.json").is_file()
                else campaign_dir / "qualification.json"
            )
            pre_col_rep = preflight_report_from_dict(
                json.loads(pre_col_path.read_text(encoding="utf-8"))
            )
            q_col_rep = qualification_report_from_dict(
                json.loads(qual_col_path.read_text(encoding="utf-8"))
            )
            phase_col_cfg, _ = _resolve_campaign_toml_and_config(
                campaign_dir, args.campaign, hooks=runtime_hooks, rt_cfg=rt_cfg
            )
            if (
                main_manifest.get("source_qualification_config_sha256") is not None
                or str(main_manifest.get("config_sha256")) != str(q_col_rep.config_sha256)
            ):
                if phase_col_cfg is None:
                    raise ValueError("cannot resolve target phase CampaignConfig for collect")
                src_qual_cfg = _resolve_source_qualification_config_by_sha256(
                    str(q_col_rep.config_sha256),
                    campaign_dir,
                    hooks=runtime_hooks,
                    rt_cfg=rt_cfg,
                )
                if src_qual_cfg is None or str(
                    src_qual_cfg.resolved_contract_mode.value
                ) == "PILOT_ONLY":
                    raise ValueError(
                        "invalid or PILOT_ONLY source qualification config during collect"
                    )
                src_shared_sha = compute_shared_calibration_config_sha256(src_qual_cfg)
                tgt_shared_sha = compute_shared_calibration_config_sha256(phase_col_cfg)
                if (
                    src_shared_sha != tgt_shared_sha
                    or main_manifest.get("shared_calibration_config_sha256") != tgt_shared_sha
                ):
                    raise ValueError(
                        "shared calibration contract drift detected prior to collect"
                    )
            if (
                manifest_contract_mode == "FINAL"
                or main_manifest.get("source_qualification_config_sha256") is not None
                or main_manifest.get("calibration_reuse_verdict") is not None
                or (qual_dir_col / "source-calibration-fingerprint.json").is_file()
                or runtime_hooks.get("source_calibration_fingerprint") is not None
            ):
                _verify_cli_shared_calibration_reuse(
                    campaign_dir,
                    pre_rep=pre_col_rep,
                    q_rep=q_col_rep,
                    hooks=runtime_hooks,
                    rt_cfg=rt_cfg,
                    campaign_id=args.campaign,
                )
            if v4_final_contract(manifest_contract_mode, args.campaign, phase_col_cfg):
                # D8 (reviewer round-16 ruling item 55 (1), Category A): the same v4 FINAL exemption as the
                # manifest build (sample-size record §6A.1 C1/C2): no model-freeze bundle is resolved here, and a
                # model-freeze receipt named by the manifest, the runtime config or a hook is refused. For v4 the
                # O2 deadline-grid check runs at the sealed gate (analysis.preregistered.campaign_rows.
                # open_sealed_final_gate, _check_o2) and for 3B in pipeline_v4._evaluate_pre_opening_checks.
                if any(src.get(key) is not None
                       for src in (main_manifest, rt_cfg, runtime_hooks)
                       for key in ("model_freeze_receipt_sha256", "model_freeze_evidence")):
                    raise ValueError(_v4_final_no_model_freeze())
            elif manifest_contract_mode == "FINAL":
                m_freeze_p, r_freeze_p = resolve_final_model_freeze_paths(
                    campaign_dir,
                    hooks={**dict(rt_cfg), **dict(runtime_hooks)},
                    allow_sibling_fallback=not is_v4_campaign(args.campaign),
                )
                # O2 (deadline-grid binding, signed 2026-11-13): the frozen evaluation deadlines
                # must equal this campaign's main7b DEADLINE-CAL grid in seconds, before any FINAL
                # run is collected.
                scen_freeze_path = qual_dir_col / "scenario-freeze.json"
                scen_freeze_obj = json.loads(scen_freeze_path.read_text(encoding="utf-8"))
                verify_final_model_freeze_bundle(
                    expected_deadline_grids_ms=scen_freeze_obj.get("deadline_grids_ms") or {},
                    deadline_model_id="main7b",
                    manifest_path=m_freeze_p,
                    receipt_path=r_freeze_p,
                    expected_shared_calibration_config_sha256=(
                        str(main_manifest["shared_calibration_config_sha256"])
                        if main_manifest.get("shared_calibration_config_sha256") is not None
                        else None
                    ),
                    expected_receipt_sha256=str(
                        main_manifest.get("model_freeze_receipt_sha256") or ""
                    ),
                )

        v4_final_collect = v4_final_contract(manifest_contract_mode, args.campaign)
        if v4_final_collect:
            # Sample-size record 2026-12-04 §6A.9: the FINAL session logs go under the seal from the
            # start (also on a resumed collect), set before the lifecycle manager reads them.
            rt_cfg.update(v4_final_session_paths(campaign_dir))
        hooks_injected = runtime_hooks.get("backend") is not None or runtime_hooks.get("request_dispatcher") is not None
        cli_lifecycle = (
            _ensure_cli_lifecycle_manager(rt_cfg, campaign_dir, owned_out=owned_servers)
            if rt_cfg and not hooks_injected
            else None
        )
        session_refusal = v4_collect_session_refusal(
            args.campaign,
            str(manifest_contract_mode) if manifest_contract_mode is not None else None,
            cli_lifecycle is not None and any(cli_lifecycle is m for m in owned_servers),
            hooks_injected,
        )
        if session_refusal is not None:
            print(session_refusal, file=sys.stderr)
            return 2

        runs = runtime_hooks.get("runs")
        cfg = None
        rehearsal_selection: dict[str, Any] | None = None
        if runs is None:
            cfg, _ = _resolve_campaign_toml_and_config(
                campaign_dir, args.campaign, hooks=runtime_hooks, rt_cfg=rt_cfg
            )
            if cfg is None:
                for cfg_dir in _discover_config_dirs(campaign_dir, runtime_hooks, rt_cfg):
                    v1_toml = cfg_dir / "nvidia-campaign-v1.toml"
                    if v1_toml.is_file() and not v1_toml.is_symlink():
                        cfg = load_campaign(v1_toml)
                        break
            if cfg is None:
                return _refuse('collect', 'CFG_IS_NONE', 'condition: cfg is None')
            cfg_refusal = v4_final_config_refusal(campaign_dir, args.campaign, cfg)
            if cfg_refusal is None and is_v4_topup_campaign(args.campaign, cfg):
                cfg_refusal = v4_topup_before_final_refusal(campaign_dir)  # Plan A1 Task 10
            if cfg_refusal is None and is_v4_replacement_campaign(args.campaign, cfg):
                window = v4_replacement_window_refusal(campaign_dir)  # batch plan I3, record 1 §6.1 a
                cfg_refusal = None if window is None else f"collect refused: {window}"
            if cfg_refusal is not None:
                print(cfg_refusal, file=sys.stderr)
                return 2
            all_ordered = build_macroblock_schedule(expand_runs(cfg), lambda_cap_by_model=caps)
            if is_v4_topup_campaign(args.campaign, cfg):
                # Plan A1 Task 10: only the selected top-up cells run, one round, before FINAL
                topup_refusal, all_ordered = v4_topup_selection(
                    campaign_dir, all_ordered, v4_topup_ledger_run_ids(campaign_dir)
                )
                if topup_refusal is not None:
                    print(topup_refusal, file=sys.stderr)
                    return 2
            if is_v4_replacement_campaign(args.campaign, cfg):
                # batch plan I3: only the named replacement runs, one round, after DEV, before the pre-FINAL gate
                repl_refusal, all_ordered = v4_replacement_selection(
                    campaign_dir, all_ordered, v4_topup_ledger_run_ids(campaign_dir)
                )
                if repl_refusal is not None:
                    print(repl_refusal, file=sys.stderr)
                    return 2
            # Run-limits record L2 (T-b, signed 2026-11-25): each run warms up with its frozen timeout.
            # Applied before rehearsal selection, so rehearsal runs carry it too. A freeze without
            # warmup_timeouts (no timing prior) keeps the LimitsConfig value; CampaignRunner refuses a
            # run whose timeout differs from its frozen entry (WARMUP_TIMEOUT_NOT_FROZEN).
            frozen_warmup_timeouts = scen.get("warmup_timeouts")
            if isinstance(frozen_warmup_timeouts, Mapping):
                all_ordered = [
                    replace(r, warmup_timeout_s=frozen_warmup_timeouts[r.run_id]["timeout_s"])
                    if isinstance(frozen_warmup_timeouts.get(r.run_id), Mapping)
                    else r
                    for r in all_ordered
                ]
            if getattr(args, "_paper1_rehearsal", False):
                from paper1.nvidia_rehearsal import select_rehearsal_runs

                # Reduced targets (decision 2026-11-20, §9.4); run_ids and overrides unused. Run-limits
                # record L7: with frozen warm-up timeouts, the slowest run of each stage family and both
                # model switches are added; a freeze without them keeps today's four runs.
                expected_warmup = (
                    {
                        str(rid): float(entry["expected_warmup_s"])
                        for rid, entry in frozen_warmup_timeouts.items()
                        if isinstance(entry, Mapping) and entry.get("expected_warmup_s") is not None
                    }
                    if isinstance(frozen_warmup_timeouts, Mapping)
                    else None
                )
                runs = select_rehearsal_runs(all_ordered, expected_warmup_s=expected_warmup)
                if expected_warmup is None:
                    # Final review I1: never silent. A pilot frozen without a timing prior (the rental-1
                    # prior has no 3B closed-loop source) gives the rehearsal no L7 runs.
                    print("REHEARSAL_L7_NOT_APPLIED: no frozen warm-up timeouts; rehearsal uses the 4 base runs",
                          file=sys.stderr)
                rehearsal_selection = {"l7_applied": expected_warmup is not None,
                                       "run_ids": [str(r.run_id) for r in runs]}
            elif isinstance(rt_cfg.get("run_ids"), Sequence) and not isinstance(
                rt_cfg.get("run_ids"), (str, bytes)
            ):
                allowed_ids = {str(rid) for rid in rt_cfg["run_ids"]}
                budget_override = rt_cfg.get("attempt_budget_override")
                target_override = rt_cfg.get("completion_target_override")
                selected = [r for r in all_ordered if r.run_id in allowed_ids]
                if type(budget_override) is int and type(target_override) is int:
                    selected = [
                        replace(
                            r,
                            attempt_budget=int(budget_override),
                            completion_target=int(target_override),
                        )
                        for r in selected
                    ]
                runs = selected
            else:
                runs = all_ordered
        if not runs:
            return _refuse('collect', 'NOT_RUNS', 'condition: not runs')
        # Record 1 of 2026-12-07 §9.4-9.5; reviewer ruling 2026-12-08 (second) Q17, Q19, Q22 d: FINAL v4 and the
        # top-up collect one model's block, only after that model's `qualify --model` (5 % rule, no restart since).
        per_model_role = per_model_start_role(args.campaign, cfg) if is_v4_campaign(args.campaign, cfg) else None
        block_refusal, block_runs = per_model_block_selection(per_model_role, runs, getattr(args, "model", None))
        if block_refusal is not None:
            print(block_refusal, file=sys.stderr)
            return 2
        if per_model_role is not None:
            block_model_id = str(block_runs[0].model_id)
            gate_refusal = per_model_block_refusal(campaign_dir, per_model_role, block_model_id)
            if gate_refusal is not None:
                print(gate_refusal, file=sys.stderr)
                return 2
        mix2_refusal = mix2_blocked_collect_refusal(campaign_dir, runs, runtime_hooks, rt_cfg)
        if mix2_refusal is not None:
            print(mix2_refusal, file=sys.stderr)
            return 2
        e5_refusal = v4_e5_receipt_refusal(  # P10: only the runs of the block being collected
            campaign_dir, args.campaign, cfg, block_runs if per_model_role is not None else runs, runtime_hooks,
            rt_cfg, main_manifest,
        )
        if e5_refusal is not None:
            print(e5_refusal, file=sys.stderr)
            return 2

        open_loop_runs = [
            r
            for r in runs
            if getattr(r, "arrival_mode", None)
            in {ArrivalMode.POISSON_RHO, ArrivalMode.PERIODIC_POISSON, ArrivalMode.GAMMA_RENEWAL}
            or str(getattr(getattr(r, "arrival_mode", None), "value", getattr(r, "arrival_mode", "")))
            in {"POISSON_RHO", "PERIODIC_POISSON", "GAMMA_RENEWAL"}
        ]
        schedule_refusal = v4_measurement_schedule_refusal(
            args.campaign, cfg, open_loop_runs, scen if isinstance(scen, Mapping) else {}
        )
        if schedule_refusal is not None:
            print(schedule_refusal, file=sys.stderr)
            return 2
        warmup_sched_descriptor = _resolve_and_verify_collect_warmup_schedule(
            campaign_dir,
            main_manifest=main_manifest,
            scen=scen if isinstance(scen, Mapping) else {},
            caps=caps,
            open_loop_runs=open_loop_runs,
            runtime_hooks=runtime_hooks,
            rt_cfg=rt_cfg,
        )
        concrete_schedules_arg: dict[str, Any] = (
            dict(scen.get("schedules") or {})
            if isinstance(scen, Mapping) and isinstance(scen.get("schedules"), Mapping)
            else {}
        )
        if warmup_sched_descriptor is not None:
            concrete_schedules_arg["WARMUP"] = warmup_sched_descriptor

        backend = runtime_hooks.get("backend")
        b_url_to_check: str | None = None
        kv_sampler_url: str | None = runtime_hooks.get("kv_sampler_url")
        if backend is None:
            dispatcher = runtime_hooks.get("request_dispatcher")
            stream_backend = runtime_hooks.get("stream_backend")
            warmup_runner = runtime_hooks.get("warmup_runner")
            drain_runner = runtime_hooks.get("drain_runner")
            telemetry_sampler = runtime_hooks.get("telemetry_sampler")
            workload_bundles = runtime_hooks.get("workload_bundles")
            client_clock_probe = runtime_hooks.get("client_clock_domain_probe")
            admission_collector = runtime_hooks.get("admission_collector")

            if dispatcher is None and stream_backend is None and isinstance(rt_cfg, Mapping):
                b_url = _resolve_model_base_url(rt_cfg)
                if not b_url:
                    return _refuse('collect', 'NOT_B_URL', 'condition: not b_url')
                b_url_to_check = b_url
                stream_backend = OpenAIStreamingBackend.from_generation_contract(
                    base_url=b_url,
                    model=str(rt_cfg.get("default_model", "main7b")),
                    contract=rt_cfg.get("generation_contract", {}),
                    use_http_sse=True,
                    timeout_s=float(rt_cfg.get("request_timeout_s", 30.0)),
                )
                if drain_runner is None:
                    drain_runner = lambda run_id, _t, _u=b_url: {
                        "run_id": run_id,
                        **_fetch_prometheus_metrics(_u),
                    }
                kv_sampler_url = b_url
                if telemetry_sampler is None and not is_v4_campaign(args.campaign):
                    # Campaign v4 samples out of band (a separate process, see below); the
                    # in-process telemetry thread stays for the older schemas only.
                    telemetry_sampler = lambda _u=b_url: _fetch_prometheus_metrics(_u)
                if workload_bundles is None:
                    workload_bundles = _load_workload_bundles_from_cfg(
                        rt_cfg, campaign_dir, runtime_hooks=runtime_hooks
                    )
                explicit_client_clock = _resolve_explicit_client_clock_domain_id(rt_cfg)
                if client_clock_probe is None and explicit_client_clock is not None:
                    client_clock_probe = lambda _c=explicit_client_clock: _c
                if admission_collector is None:
                    eng_clock_dom = str(rt_cfg.get("clock_domain_id") or "").strip()
                    adm_cfg = _build_admission_config_from_cfg(
                        rt_cfg, eng_clock_dom, campaign_dir
                    )

                    admission_collector = _make_production_admission_collector(
                        rt_cfg,
                        campaign_dir,
                        adm_cfg,
                        {
                            str(r.run_id): str(r.model_id)
                            for r in runs
                            if getattr(r, "model_id", None) is not None
                        },
                    )

            try:
                release_arg: Any = resolve_stage_release(
                    "collect", campaign_dir, args.campaign, runtime_hooks, getattr(args, "release", None)
                ).release
            except StageReleaseRefused as refused:
                return _refuse("collect", refused.code, refused.detail)
            if (dispatcher is None and stream_backend is None) or not isinstance(release_arg, Mapping):
                return _refuse('collect', 'DISPATCHER_IS_NONE_AND_STREAM_BACKEND_IS_NONE_OR_NO_RELEASE', 'condition: (dispatcher is None and stream_backend is None) or not isinstance(release_arg, Mapping)')
            server_starter = runtime_hooks.get("server_starter")
            server_lifecycle: Any = None
            if server_starter is None and isinstance(rt_cfg, Mapping):
                lm = rt_cfg.get("server_switcher") or rt_cfg.get("lifecycle_manager")
                if lm is not None:
                    # a stateful manager (it stops servers); without stop_without_drain the L4 stop fails closed
                    server_lifecycle = lm if (callable(getattr(lm, "stop_without_drain", None))
                                              or callable(getattr(lm, "drain_and_stop", None))) else None
                    if hasattr(lm, "switch_model"):
                        server_starter = lambda m_id, *args, _lm=lm, **kwargs: _lm.switch_model(m_id)
                    elif callable(lm):
                        server_starter = lambda m_id, *args, _lm=lm, **kwargs: _lm(m_id, "C")
            backend = NvidiaRuntime(
                campaign_id=args.campaign,
                campaign_dir=campaign_dir,
                release_manifest=release_arg,
                verified_manifest=main_manifest,
                verified_approvals=approvals,
                authorization=auth_payload,
                stage_scope="main",
                request_dispatcher=dispatcher,
                stream_backend=stream_backend,
                server_starter=server_starter,
                warmup_runner=warmup_runner,
                drain_runner=drain_runner,
                concrete_schedules=concrete_schedules_arg or None,
                workload_bundles=workload_bundles,
                lambda_cap_by_model=caps,
                telemetry_sampler=telemetry_sampler,
                fingerprint_probe=runtime_hooks.get("fingerprint_probe"),
                admission_collector=admission_collector,
                client_clock_domain_probe=client_clock_probe,
                # Run-limits record L4: the server a local run failure stops (test hook: quiescence_probes).
                lifecycle_port=int(quiescence_probes.get(
                    "port", resolve_lifecycle_port(rt_cfg if isinstance(rt_cfg, Mapping) else None))),
                lifecycle_proc_root=Path(quiescence_probes.get("proc_root", "/proc")),
                server_lifecycle=server_lifecycle,
            )

        if is_v4_campaign(args.campaign) and kv_sampler_url:
            backend = KvSampledBackend(
                backend,
                url=str(kv_sampler_url),
                out_dir=campaign_dir / "logs" / KV_SAMPLER_DIRNAME,
                sealed_root=campaign_dir / "sealed-final",  # sample-size record 2026-12-04 §6A.9
                launcher=runtime_hooks.get("kv_sampler_launcher"),
            )

        if (
            open_loop_runs
            and getattr(backend, "_warmup_runner", None) is None
            and hasattr(backend, "_resolve_warmup_schedule")
        ):
            for ol_run in open_loop_runs:
                wp = plan_cell_warmup(ol_run, lambda_cap=caps[ol_run.model_id])
                ol_is_e4 = (
                    bool(wp.get("reset_e4_phase_zero", False))
                    or wp.get("stage") == "E4"
                    or wp.get("warmup_load") == "0.6*lambda_cap"
                )
                ol_cap = float(wp.get("lambda_cap", caps[ol_run.model_id]))
                ol_rate = (
                    0.6 * ol_cap
                    if ol_is_e4
                    else float(ol_run.rho_nominal or 0.6) * ol_cap
                )
                ol_meta, _ = backend._resolve_warmup_schedule(
                    ol_run.run_id,
                    wp,
                    model_id=str(ol_run.model_id),
                    is_open_loop=True,
                    is_e4=ol_is_e4,
                    poisson_rate=ol_rate,
                    lambda_cap=ol_cap,
                    max_warmup_attempts=int(wp.get("warmup_attempt_ceiling", 440) or 440),
                )
                if ol_meta.get("schedule_source") != "FROZEN_WARMUP_SCHEDULE":
                    raise ValueError(
                        f"open-loop run {ol_run.run_id} did not resolve to FROZEN_WARMUP_SCHEDULE"
                    )
        if b_url_to_check is not None and getattr(backend, "_server_starter", None) is None and not _check_http_health(b_url_to_check):
            return _refuse('collect', 'B_URL_TO_CHECK_IS_NOT_NONE_AND_GETATTR_BACKEND_SERVER_STARTE', 'condition: b_url_to_check is not None and getattr(backend, "_server_starter", None) is None and not _check_http_health(b_url_to_check)')

        runner = CampaignRunner(
            campaign_id=args.campaign,
            root_dir=args.root,
            runs=runs,
            backend=backend,
            hardware_fingerprint=hw_fp,
            authorized_ceiling=auth_payload,
            lambda_cap_by_model=caps,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            rehearsal=bool(getattr(args, "_paper1_rehearsal", False)),
        )
        if quiescence_probes:
            runner.quiescence_probes = quiescence_probes  # in-process test hook; production probes otherwise
        if rehearsal_selection is not None:
            runner.rehearsal_selection = rehearsal_selection  # final review I1: kept in the rehearsal ledger
        if spool_dir is not None:
            from paper1.nvidia_spool import SpoolWriter

            runner.spool = SpoolWriter(
                spool_dir, campaign_dir, args.campaign,
                sealed=any(getattr(r.split, "value", r.split) == "FINAL" for r in runs),
            )
        if block_model_id is not None:
            # every selected run is registered in the ledger; only this model's runs execute (ruling Q19)
            runner.block_model_id = block_model_id
            append_server_session(campaign_dir, command="collect", model_ids=[block_model_id])
        final_state = runner.resume_collection()
        if cli_lifecycle is not None and hasattr(cli_lifecycle, "drain_and_stop"):
            cli_lifecycle.drain_and_stop()
        if runner.spool is not None:
            # The last seal and the session tails are copied now that the servers are stopped.
            runner.spool.spool_pending(closing=True)
    except Exception as exc:  # noqa: BLE001
        print(f"collect failed: {type(exc).__name__}: {str(exc)[:2000]}", file=sys.stderr)
        return 2
    finally:
        _stop_owned_cli_servers(owned_servers)
        # the runner's watchdog and the backend's are one object in production; close each once
        _close_watchdogs(
            getattr(runner, "watchdog", None),
            getattr(backend, "watchdog", None),
        )
    if final_state is not CampaignState.CAPTURE_COMPLETE and block_model_id is not None:
        block_open = per_model_block_open_runs(campaign_dir, block_model_id)
        if block_open:
            return _refuse("collect", "BLOCK_NOT_COMPLETE",
                           f"{block_model_id}: runs not COMPLETE: {', '.join(block_open[:10])}")
        print(f"BLOCK_COMPLETE {block_model_id}: the other model's block is still planned (campaign "
              f"{getattr(final_state, 'value', final_state)})")
        return 0
    if final_state is not CampaignState.CAPTURE_COMPLETE:
        return _refuse("collect", "CAMPAIGN_NOT_COMPLETE", f"final campaign state {getattr(final_state, 'value', final_state)}")
    return 0


_IMAGE_ID_RE = re.compile(r"(?:sha256:)?[0-9a-f]{64}")


def require_image_id_format(image_id: str | None) -> None:
    """Refuse an image id that is not a digest (64 hex, with or without ``sha256:``).

    The id comes from a shell command of the caller; an error text of that command must never be
    written into a recount manifest as if it were an id. ``None`` (no id given) stays allowed:
    such a manifest records no image and is refused where an image is required.
    """
    if image_id is not None and not (isinstance(image_id, str) and _IMAGE_ID_RE.fullmatch(image_id)):
        raise ValueError(
            "image id is not a digest (64 hex characters, optionally prefixed with sha256:); "
            f"got {str(image_id)[:80]!r}"
        )


_RECOUNT_LOOP_HELP = """\
Tokenizer gate R3 loop (rulings R21/R22), run locally before shipping:
  1. paper1ctl build-assets-v3 --config configs/nvidia-campaign-v3-main.toml \\
       --slice-dir <slices/p1a-v1> --snapshots main7b=<dir> external3b=<dir> \\
       --out environment/nvidia/release-assets-v2
  2. build-release.sh runs recount-slice inside the built image:
       exit 0 PASS: no drop pending, ship;
       exit 3 REBUILD_REQUIRED: drops pending, see recount-manifest.json;
       exit 2 STOP_R5: R1 / exact-match / R4(c) failed, go to R5 (redraw);
       exit 4: refused input (no manifest written; see stderr);
     build-release.sh exits 5 when the loaded image is not the exported one (no recount ran).
  3. On exit 3: build-assets-v3 ... --dropped-from <recount-manifest.json> (replaces the tree),
     sync the release hashes, rebuild the image and recount again (back to 2).
"""


def _snapshot_paths_from_dirs(
    campaign: Any,
    snapshot_dirs: Mapping[str, Path],
    synthetic_tokenizers: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """SnapshotPath per campaign model from a tokenizer directory (as init_campaign does)."""
    from paper1.nvidia_workload import SnapshotFile, SnapshotPath

    paths: dict[str, Any] = {}
    for model in campaign.models:
        if model.model_id not in snapshot_dirs:
            raise ValueError(f"no tokenizer snapshot given for model {model.model_id}")
        directory = Path(snapshot_dirs[model.model_id])
        files = []
        for path in sorted(directory.iterdir()):
            if not path.is_file() or path.is_symlink():
                continue
            role = path.name if path.name in ("LICENSE", "REVISION") else "TOKENIZER_INPUT"
            files.append(
                SnapshotFile(
                    path=path.name, role=role, sha256=hashlib.sha256(path.read_bytes()).hexdigest()
                )
            )
        paths[model.model_id] = SnapshotPath(
            path=directory,
            tokenizer=synthetic_tokenizers[model.model_id] if synthetic_tokenizers else None,
            provenance_kind=(
                "SYNTHETIC_FIXTURE" if synthetic_tokenizers else "LOCAL_TOKENIZER_SNAPSHOT"
            ),
            revision=model.revision,
            files=tuple(files),
        )
    return paths


def _dropped_from_recount(recount_path: Path, slice_dir: Path) -> frozenset[str]:
    """R3 rebuild input: every drop (FINAL included) of a REBUILD_REQUIRED recount of this slice.

    Review N1: only a recount whose gate passed (verdict REBUILD_REQUIRED, exit_code 3, R1 probe
    passed) and that ran in a recorded image (image_id) may turn into drops; a STOP_R5 recount
    goes to R5 (redraw), never into a rebuild.
    """
    body = json.loads(Path(recount_path).read_text(encoding="utf-8"))
    if not isinstance(body, dict) or body.get("schema_version") != _RECOUNT_SCHEMA:
        found = body.get("schema_version") if isinstance(body, dict) else type(body).__name__
        raise ValueError(f"--dropped-from schema_version {found!r} is not {_RECOUNT_SCHEMA}")
    if body.get("verdict") != "REBUILD_REQUIRED":
        raise ValueError(
            f"--dropped-from verdict {body.get('verdict')!r} is not REBUILD_REQUIRED "
            "(a STOP_R5 recount goes to R5, never into drops)"
        )
    if body.get("exit_code") != 3:
        raise ValueError(f"--dropped-from exit_code {body.get('exit_code')!r} is not 3")
    probe = body.get("probe")
    if not isinstance(probe, dict) or probe.get("passed") is not True:
        raise ValueError("--dropped-from probe.passed is not true (R1 failed)")
    image_id = body.get("image_id")
    if not isinstance(image_id, str) or not image_id:
        raise ValueError("--dropped-from image_id is missing: the recount ran in no recorded image")
    slice_sha = hashlib.sha256((Path(slice_dir) / "slice-manifest.json").read_bytes()).hexdigest()
    if body.get("slice_manifest_sha256") != slice_sha:
        raise ValueError(
            "--dropped-from was recounted on another slice: slice_manifest_sha256 "
            f"{body.get('slice_manifest_sha256')} != {slice_sha}"
        )
    recount = body.get("recount")
    if not isinstance(recount, dict):
        raise ValueError("--dropped-from has no recount section")  # noqa: TRY004
    ids = [*recount.get("dropped_prompt_ids", []), *recount.get("dropped_prompt_ids_final", [])]
    if not all(type(item) is str for item in ids):
        raise ValueError("--dropped-from drop lists must hold prompt ids")
    return frozenset(ids)


def build_release_assets_v3(
    *,
    config_path: Path,
    slice_dir: Path,
    snapshot_dirs: Mapping[str, Path],
    out_dir: Path,
    dropped_from: Path | None = None,
    synthetic_tokenizers: Mapping[str, Any] | None = None,
    source_root: Path | None = None,
) -> Any:
    """Ruling R21: build release-assets-v2 locally (``build_assets``) and ship ``slice/`` with it.

    ``out_dir`` may hold the AWAITING_SLICE placeholder (replaced) or, with ``dropped_from`` (the
    R3 loop), a previously built tree (replaced); anything else refuses. The tree is staged next to
    ``out_dir`` and swapped in only after the build succeeds.
    """
    from paper1.nvidia_contract import V3_SCHEMA_VERSION, V4_SCHEMA_VERSION, load_campaign
    from paper1.nvidia_release import (
        WORKLOAD_ASSETS_V2_AWAITING,
        WORKLOAD_ASSETS_V2_BUILT,
        workload_assets_v2_status,
    )
    from paper1.nvidia_workload import (
        AssetBuildConfig,
        _load_manifest,
        build_assets,
        capacity_sources_from_configs,
    )

    source_root = Path(source_root or Path(__file__).resolve().parents[2]).resolve()
    config_path = Path(config_path).resolve()
    slice_dir = Path(slice_dir)
    out_dir = Path(out_dir)
    campaign = load_campaign(config_path)
    # Schema 1.3.0 (campaign v4) builds from a label-free slice; ``build_assets`` dispatches.
    if campaign.schema_version not in (V3_SCHEMA_VERSION, V4_SCHEMA_VERSION):
        raise ValueError(
            f"build-assets-v3 needs a schema {V3_SCHEMA_VERSION} or {V4_SCHEMA_VERSION} config"
        )
    if out_dir.exists():
        status = workload_assets_v2_status(out_dir / "manifest.json")
        placeholder_only = status == WORKLOAD_ASSETS_V2_AWAITING and [
            p.name for p in out_dir.iterdir()
        ] == ["manifest.json"]
        rebuild = status == WORKLOAD_ASSETS_V2_BUILT and dropped_from is not None
        if not (placeholder_only or rebuild):
            raise FileExistsError(
                f"refusing to replace {out_dir} (status {status}); only the placeholder, or a "
                "built tree with --dropped-from, is replaced"
            )
    dropped = (
        _dropped_from_recount(dropped_from, slice_dir) if dropped_from is not None else frozenset()
    )
    snapshots = _snapshot_paths_from_dirs(campaign, snapshot_dirs, synthetic_tokenizers)
    staging = out_dir.parent / f".{out_dir.name}.build-{os.getpid()}"
    previous = out_dir.parent / f".{out_dir.name}.previous-{os.getpid()}"
    if os.path.lexists(staging) or os.path.lexists(previous):
        raise FileExistsError(f"stale build directory next to {out_dir}")
    import shutil

    try:
        build_assets(
            AssetBuildConfig(
                campaign=campaign,
                source_root=source_root,
                source_allowlist=(
                    "pyproject.toml",
                    "uv.lock",
                    config_path.relative_to(source_root).as_posix(),
                ),
                tokenizer_label=(
                    "synthetic-v2-fixture" if synthetic_tokenizers else "qwen2.5-local-tokenizer-v1"
                ),
                slice_dir=slice_dir,
                # record 1 of 2026-12-07 §9.1: FINAL's capacity set from the sibling DEV opening configs
                capacity_sources=capacity_sources_from_configs(campaign, config_path.parent),
            ),
            snapshots,
            staging,
            dropped_prompt_ids=dropped,
        )
        # Final review I2: ship the vetted copy build_assets wrote (only the slice files and
        # mix2-weights.json), never whatever else sits in the input slice directory.
        vetted = staging / "workloads" / "slice"
        (staging / "slice").mkdir()
        for path in sorted(vetted.iterdir()):
            if path.is_file() and not path.is_symlink():
                shutil.copy2(path, staging / "slice" / path.name)
        if out_dir.exists():
            os.rename(out_dir, previous)
        os.rename(staging, out_dir)
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging)
        if previous.exists() and not out_dir.exists():
            os.rename(previous, out_dir)
        raise
    if previous.exists():
        shutil.rmtree(previous)
    return _load_manifest(out_dir)


# ---- recount-slice: tokenizer gate R0-R4 (docs/decisions/2026-11-11-paper1-tokenizer-gate-before-slice.md §6) ----

_RECOUNT_SCHEMA = "paper1-recount-slice-v1"
_RECOUNT_GATE_RECORD = "docs/decisions/2026-11-11-paper1-tokenizer-gate-before-slice.md"
# R1: the pinned probe sentence and the values recorded for the Qwen2.5 chat template.
_RECOUNT_PINNED_SENTENCE = "The quick brown fox jumps over the lazy dog."
_RECOUNT_EMPTY_CONTENT_TOKENS = 29
_RECOUNT_PINNED_SENTENCE_TOKENS = 39
_RECOUNT_CHAT_TEMPLATE_SHA256 = "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
_RECOUNT_TOKENIZER_FILES = ("merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json")
# R4(b) and R4(c).
_RECOUNT_EXACT_MATCH_MIN = 0.990
_RECOUNT_CELL_FLOOR = 64
_RECOUNT_FLOOR_SPLITS = ("TRAIN", "SELECTION", "FINAL")


def _default_probe_expectations() -> dict[str, Any]:
    """R1 values: probe counts 29 / 39, template SHA-256 and the pinned 7B tokenizer files."""
    from paper1.nvidia_release import PINNED_MODEL_ASSET_DESCRIPTORS

    pinned = PINNED_MODEL_ASSET_DESCRIPTORS["main7b"].required_metadata_files
    return {
        "empty_content_tokens": _RECOUNT_EMPTY_CONTENT_TOKENS,
        "pinned_sentence_tokens": _RECOUNT_PINNED_SENTENCE_TOKENS,
        "chat_template_sha256": _RECOUNT_CHAT_TEMPLATE_SHA256,
        "tokenizer_file_sha256": {name: pinned[name].sha256 for name in _RECOUNT_TOKENIZER_FILES},
    }


def _load_recount_tokenizer(snapshot_dir: Path) -> Any:
    """R0: AutoTokenizer.from_pretrained(local_files_only=True) on the bundled snapshot."""
    from paper1.nvidia_workload import _load_local_tokenizer

    tokenizer, _provenance = _load_local_tokenizer(Path(snapshot_dir))
    return tokenizer


def _recount_library_versions() -> dict[str, str | None]:
    from importlib import metadata

    versions: dict[str, str | None] = {}
    for name in ("transformers", "tokenizers", "jinja2"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def _recount_file_sha256(path: Path) -> str | None:
    if not path.is_file() or path.is_symlink():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _recount_probe(
    tokenizer: Any, snapshot_dir: Path, expectations: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """R1: template probe; returns (probe report, tokenizer provenance)."""
    from paper1.tokenization import count_chat_input_tokens

    file_sha = {
        name: _recount_file_sha256(snapshot_dir / name) for name in _RECOUNT_TOKENIZER_FILES
    }
    template_sha: str | None = None
    try:
        config = json.loads((snapshot_dir / "tokenizer_config.json").read_text(encoding="utf-8"))
        template = config.get("chat_template") if isinstance(config, dict) else None
        if isinstance(template, str) and template:
            template_sha = hashlib.sha256(template.encode("utf-8")).hexdigest()
    except (OSError, ValueError):
        template_sha = None

    def check(expected: object, observed: object) -> dict[str, Any]:
        return {"expected": expected, "observed": observed, "passed": observed == expected}

    probe = {
        "empty_content_tokens": check(
            expectations["empty_content_tokens"], count_chat_input_tokens(tokenizer, "")
        ),
        "pinned_sentence": _RECOUNT_PINNED_SENTENCE,
        "pinned_sentence_tokens": check(
            expectations["pinned_sentence_tokens"],
            count_chat_input_tokens(tokenizer, _RECOUNT_PINNED_SENTENCE),
        ),
        "chat_template_sha256": check(expectations["chat_template_sha256"], template_sha),
        "tokenizer_file_sha256": check(dict(expectations["tokenizer_file_sha256"]), file_sha),
    }
    probe["passed"] = all(
        probe[key]["passed"]
        for key in (
            "empty_content_tokens",
            "pinned_sentence_tokens",
            "chat_template_sha256",
            "tokenizer_file_sha256",
        )
    )
    provenance = {
        "snapshot_dir": str(snapshot_dir),
        "file_sha256": file_sha,
        "chat_template_sha256": template_sha,
    }
    return probe, provenance


def _recount_inputs(
    assets_dir: Path, slice_manifest_sha: str | None
) -> tuple[dict[str, Any], str, list[dict[str, Any]], str, dict[str, Any]]:
    """Asset manifest, its sha, the bank rows, the bank sha and fixed-length.json; refuses drift."""
    manifest_path = assets_dir / "manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    raw = json.loads(manifest_bytes)
    if not isinstance(raw, dict) or raw.get("schema_version") not in ("2.1.0", "2.2.0"):
        raise ValueError(
            "recount-slice needs a built release-assets-v2 tree (asset manifest schema 2.1.0, "
            "or 2.2.0 for a label-free campaign v4 tree), "
            f"found {raw.get('schema_version') if isinstance(raw, dict) else type(raw).__name__!r}"
        )
    bindings = raw.get("slice_bindings")
    bound = bindings.get("slice_manifest_sha256") if isinstance(bindings, dict) else None
    if not is_sha256_hex(bound):
        raise ValueError("asset manifest slice_bindings.slice_manifest_sha256 is missing")
    slice_dir = assets_dir / "workloads" / "slice"
    observed = _recount_file_sha256(slice_dir / "slice-manifest.json")
    if observed != bound:
        raise ValueError(
            f"slice manifest workloads/slice/slice-manifest.json sha256 {observed} does not match "
            f"slice_bindings.slice_manifest_sha256 {bound}"
        )
    if slice_manifest_sha is not None and slice_manifest_sha != bound:
        raise ValueError(
            f"--slice-manifest-sha {slice_manifest_sha} does not match the asset slice manifest "
            f"{bound}"
        )
    bank_bytes = (assets_dir / "workloads" / "prompt-bank-v2.jsonl").read_bytes()
    bank_sha = hashlib.sha256(bank_bytes).hexdigest()
    if bank_sha != raw.get("prompt_bank_v2_sha256"):
        raise ValueError("workloads/prompt-bank-v2.jsonl does not match prompt_bank_v2_sha256")
    rows = [json.loads(line) for line in bank_bytes.splitlines() if line.strip()]
    fixed = json.loads((slice_dir / "fixed-length.json").read_text(encoding="utf-8"))
    if not isinstance(fixed, dict) or not isinstance(fixed.get("targets"), dict):
        raise ValueError("workloads/slice/fixed-length.json has no targets mapping")  # noqa: TRY004
    return raw, hashlib.sha256(manifest_bytes).hexdigest(), rows, bank_sha, fixed


_RECOUNT_MIX1_BINS = frozenset({64, 256, 1024, 4096})


def _recount_cell_key(row: Mapping[str, Any]) -> str:
    """``family|L|split`` for a labelled bank row, ``L|split`` for a label-free one."""
    if "family" in row:
        return f"{row['family']}|{row['l_bin']}|{row['split']}"
    return f"{row['l_bin']}|{row['split']}"


def _recount_rows(tokenizer: Any, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """R2: serving count of every bank row; R3 drop list (leaves its bin, or != exact-fit target)."""
    from collections import Counter

    from paper1.nvidia_workload import _SLICE_L_BINS
    from paper1.tokenization import count_chat_input_tokens

    histogram: Counter[int] = Counter()
    leaves_bin: Counter[str] = Counter()
    exact_fit_mismatch: Counter[str] = Counter()
    entered_other_bin: Counter[str] = Counter()
    exact = 0
    dropped: list[str] = []
    dropped_final: list[str] = []
    for row in rows:
        served = count_chat_input_tokens(tokenizer, str(row["prompt_text"]))
        delta = served - int(row["input_tokens"])
        histogram[delta] += 1
        exact += delta == 0
        target = int(row["l_bin"])
        if row["prompt_source"] == "exact-fit":
            leaves = served != row["target_l"]
            if leaves:
                exact_fit_mismatch[f"{target}|{row['split']}"] += 1
        else:
            lo, hi = _SLICE_L_BINS[target]
            leaves = not lo <= served <= hi
            if leaves:
                leaves_bin[_recount_cell_key(row)] += 1
                into = [t for t, (a, b) in sorted(_SLICE_L_BINS.items()) if a <= served <= b]
                if into:
                    # R3 asymmetry: such prompts are dropped, never added to the bin they enter
                    entered_other_bin[f"{target}->{into[0]}"] += 1
        if leaves:
            # R25: FINAL ids are a rebuild input only; summaries report FINAL as counts
            (dropped_final if row["split"] == "FINAL" else dropped).append(str(row["prompt_id"]))
    total = len(rows)
    exact_fit_rows = sum(1 for row in rows if row.get("prompt_source") == "exact-fit")
    return {
        "total": total,
        # counted from the bank itself: slice prompts + exact-fit prompts = every prompt served
        "prompt_counts": {
            "slice_prompts": total - exact_fit_rows,
            "exact_fit_prompts": exact_fit_rows,
            "total": total,
        },
        "exact_match": exact,
        "exact_match_rate": exact / total if total else 0.0,
        "delta_histogram": {str(k): histogram[k] for k in sorted(histogram)},
        "leaves_bin_per_cell": dict(sorted(leaves_bin.items())),
        "exact_fit_mismatch_per_block": dict(sorted(exact_fit_mismatch.items())),
        "entered_other_bin": dict(sorted(entered_other_bin.items())),
        "found_prompt_ids": sorted(dropped),
        "found_prompt_ids_final": sorted(dropped_final),
    }


def _recount_floor_checks(
    rows: Sequence[Mapping[str, Any]], fixed: Mapping[str, Any], dropped: Sequence[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """R4(c): non-EMPTY TRAIN/SELECTION/FINAL cells under 64, and unfillable exact-fit blocks."""
    from collections import Counter

    from paper1.nvidia_workload import _exact_fit_prompt_id

    drop = set(dropped)
    sizes: Counter[str] = Counter()
    kept: Counter[str] = Counter()
    for row in rows:
        if row["prompt_source"] == "exact-fit":
            continue
        if "family" not in row and int(row["l_bin"]) not in _RECOUNT_MIX1_BINS:
            # Label-free tree (campaign v4): the floor is decided on the four MIX1 bins, the
            # only ones served from the cells (DR-3 R3.3; decision of 2026-11-15).
            continue
        key = _recount_cell_key(row)
        sizes[key] += 1
        kept[key] += row["prompt_id"] not in drop
    cells = [
        {"cell": key, "kept": kept[key], "floor": _RECOUNT_CELL_FLOOR}
        for key in sorted(sizes)
        if key.rsplit("|", 1)[1] in _RECOUNT_FLOOR_SPLITS and kept[key] < _RECOUNT_CELL_FLOOR
    ]
    in_bank = {str(row["prompt_id"]) for row in rows}
    blocks: list[dict[str, Any]] = []
    for l_key, by_split in sorted(fixed["targets"].items(), key=lambda kv: int(kv[0])):
        for split, block in sorted(by_split.items()):
            ids = [
                _exact_fit_prompt_id(int(l_key), split, index)
                for index in range(len(block["entries"]))
            ]
            usable = sum(1 for i in ids if i in in_bank and i not in drop)
            if usable < int(block["needed"]):
                blocks.append(
                    {"block": f"{int(l_key)}|{split}", "usable": usable, "needed": block["needed"]}
                )
    return cells, blocks


def recount_slice(
    *,
    assets_dir: Path,
    snapshot_dir: Path,
    out_path: Path,
    tokenizer: Any | None = None,
    probe_expectations: Mapping[str, Any] | None = None,
    slice_manifest_sha: str | None = None,
    image_id: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Tokenizer gate R0-R4 on a built release-assets-v2 tree; writes a write-once manifest.

    Returns ``(exit_code, manifest)``:

    - 2, verdict ``STOP_R5``: R1 fails, the exact-match rate is below 0.990, or an R4(c) floor
      breaks (go to R5);
    - 3, verdict ``REBUILD_REQUIRED`` (ruling R22): the gate passes but the recounted bank still
      holds prompts that R3 drops; rebuild with ``build-assets-v3 --dropped-from`` this manifest;
    - 0, verdict ``PASS``: the gate passes and no drop is pending against these assets.

    ``dropped_prompt_ids`` / ``dropped_prompt_ids_final`` are cumulative (the asset manifest's
    drops plus the pending ones), FINAL ids apart (ruling R25). Input drift (slice manifest or bank
    sha) raises before anything is written.
    """
    from paper1.nvidia_release import _atomic_write_no_replace

    require_image_id_format(image_id)
    out_path = Path(out_path)
    if os.path.lexists(out_path):
        raise FileExistsError(f"refusing to overwrite recount manifest: {out_path}")
    assets_dir = Path(assets_dir)
    snapshot_dir = Path(snapshot_dir)
    raw, asset_manifest_sha, rows, bank_sha, fixed = _recount_inputs(
        assets_dir, slice_manifest_sha
    )
    expectations = (
        dict(probe_expectations) if probe_expectations is not None else _default_probe_expectations()
    )
    if tokenizer is None:
        tokenizer = _load_recount_tokenizer(snapshot_dir)
    probe, provenance = _recount_probe(tokenizer, snapshot_dir, expectations)
    recount = _recount_rows(tokenizer, rows)
    found = recount.pop("found_prompt_ids")
    found_final = recount.pop("found_prompt_ids_final")
    # Dropped rows are absent from the bank, so every id found here is a pending drop.
    recount["pending_drop_count"] = len(found)
    recount["pending_drop_count_final"] = len(found_final)
    recount["dropped_prompt_ids"] = sorted(set(raw.get("dropped_prompt_ids") or []) | set(found))
    recount["dropped_prompt_ids_final"] = sorted(
        set(raw.get("dropped_prompt_ids_final") or []) | set(found_final)
    )
    cells_below, blocks_unfillable = _recount_floor_checks(rows, fixed, [*found, *found_final])
    thresholds = {
        "r4a_probe_failed": not probe["passed"],
        "r4b_exact_match_below_0_990": recount["exact_match_rate"] < _RECOUNT_EXACT_MATCH_MIN,
        "r4c_cells_below_floor": cells_below,
        "r4c_exact_fit_blocks_unfillable": blocks_unfillable,
    }
    stop = (
        thresholds["r4a_probe_failed"]
        or thresholds["r4b_exact_match_below_0_990"]
        or bool(cells_below)
        or bool(blocks_unfillable)
    )
    pending = bool(found or found_final)
    verdict = "STOP_R5" if stop else ("REBUILD_REQUIRED" if pending else "PASS")
    exit_code = {"STOP_R5": 2, "REBUILD_REQUIRED": 3, "PASS": 0}[verdict]
    body: dict[str, Any] = {
        "schema_version": _RECOUNT_SCHEMA,
        "gate_record": _RECOUNT_GATE_RECORD,
        "slice_manifest_sha256": raw["slice_bindings"]["slice_manifest_sha256"],
        "asset_manifest_sha256": asset_manifest_sha,
        "prompt_bank_v2_sha256": bank_sha,
        "image_id": image_id,
        "tokenizer": provenance,
        "library_versions": _recount_library_versions(),
        "probe": probe,
        "recount": recount,
        "thresholds": thresholds,
        "verdict": verdict,
        "exit_code": exit_code,
    }
    _atomic_write_no_replace(
        out_path, (json.dumps(body, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    return exit_code, body


# ---- out-of-band KV-cache sampler for campaign v4 (DR-4 M3; S8 Q5, signed 2026-11-16) ----
# The sampler is a separate OS process, at most 1 Hz, started around each run's measurement
# and never inside the load generator's process. It only reads the server's /metrics.

KV_SAMPLER_DIRNAME = "kv-sampler"
KV_SAMPLER_MIN_INTERVAL_S = 1.0
KV_SAMPLER_SCHEMA = "paper1-kv-sample-v1"


# The KV-cache gauge of the pinned vLLM 0.25.0 (v1/metrics/loggers.py in the image source,
# read 2026-11-20). vLLM 0.25.0 does not expose "vllm:gpu_cache_usage_perc"; no other name is read.
VLLM_KV_CACHE_USAGE_METRIC = "vllm:kv_cache_usage_perc"


def run_kv_sampler(
    url: str,
    out_path: Path,
    *,
    interval_s: float = KV_SAMPLER_MIN_INTERVAL_S,
    max_seconds: float | None = None,
    fetch: Callable[[str], Mapping[str, Any]] | None = None,
    sleep: Callable[[float], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> int:
    """Append one JSON line per sample to ``out_path`` until stopped; return the sample count.

    Each line: ``{"schema", "t_unix_ns", "t_mono_ns", "kv_cache_usage_perc", "running",
    "waiting"}`` or, when the scrape fails, ``{"schema", "t_unix_ns", "t_mono_ns", "error"}``
    (``t_mono_ns`` is the monotonic stamp of sample-size record 6D.6, G5; the failure is recorded, sampling
    goes on). ``interval_s`` below one second is refused (the signed rule is at most 1 Hz);
    ``out_path`` must not exist. The loop ends on SIGTERM / SIGINT (the launcher's stop), on
    ``should_stop()`` or after ``max_seconds``.
    """
    import signal
    import time

    if not interval_s >= KV_SAMPLER_MIN_INTERVAL_S:
        raise ValueError(f"kv-sample interval must be at least {KV_SAMPLER_MIN_INTERVAL_S} s (1 Hz)")
    out_path = Path(out_path)
    if os.path.lexists(out_path):
        raise FileExistsError(f"refusing to overwrite KV sample file: {out_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fetch = fetch or _fetch_prometheus_metrics
    sleep = sleep or time.sleep
    stopped = {"flag": False}

    def _stop(*_args: object) -> None:
        stopped["flag"] = True

    previous = {}
    if should_stop is None:
        for signum in (signal.SIGTERM, signal.SIGINT):
            try:
                previous[signum] = signal.signal(signum, _stop)
            except ValueError:  # not the main thread
                pass
    started = time.monotonic()
    count = 0
    try:
        with out_path.open("x", encoding="utf-8") as handle:
            while not stopped["flag"] and not (should_stop is not None and should_stop()):
                row: dict[str, Any] = {
                    "schema": KV_SAMPLER_SCHEMA,
                    "t_unix_ns": time.time_ns(),
                    "t_mono_ns": time.monotonic_ns(),
                }
                try:
                    metrics = fetch(url)
                    kv = metrics.get(VLLM_KV_CACHE_USAGE_METRIC)
                    row["kv_metric_name"] = VLLM_KV_CACHE_USAGE_METRIC
                    row["kv_cache_usage_perc"] = None if kv is None else float(kv)
                    if kv is None:
                        row["kv_missing_reason"] = f"METRIC_ABSENT:{VLLM_KV_CACHE_USAGE_METRIC}"
                    row["running"] = float(metrics.get("running", 0.0))
                    row["waiting"] = float(metrics.get("waiting", 0.0))
                except Exception as exc:  # noqa: BLE001 - a failed scrape is a recorded sample
                    row["error"] = type(exc).__name__
                handle.write(json.dumps(row, sort_keys=True) + "\n")
                handle.flush()
                count += 1
                if max_seconds is not None and time.monotonic() - started >= max_seconds:
                    break
                sleep(interval_s)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return count


class KvSampledBackend:
    """Wrap the collect backend: one sampler process around every run's ``execute_run``.

    Runs of a stage in ``V4_KV_SAMPLER_OFF_STAGES`` are executed without a sampler (the
    "sampler off" member of the pilot's pair). Every other attribute is the wrapped backend's.
    The sampler writes ``<out_dir>/<run_id>.jsonl``; a second attempt of the same run writes
    ``<run_id>.attempt<k>.jsonl``. With ``sealed_root`` set, a FINAL run's sampler writes
    ``<sealed_root>/<run_id>/kv-sampler.jsonl``, then ``kv-sampler.attempt<k>.jsonl`` (sample-size
    record 2026-12-04 §6A.9: no FINAL file outside ``sealed-final/``). Stopping the sampler never
    changes the run's outcome.
    """

    def __init__(
        self,
        inner: Any,
        *,
        url: str,
        out_dir: Path,
        sealed_root: Path | None = None,
        launcher: Callable[[Sequence[str]], Any] | None = None,
    ) -> None:
        object.__setattr__(self, "_kv_inner", inner)
        object.__setattr__(self, "_kv_url", url)
        object.__setattr__(self, "_kv_out_dir", Path(out_dir))
        object.__setattr__(self, "_kv_sealed_root", None if sealed_root is None else Path(sealed_root))
        object.__setattr__(self, "_kv_launcher", launcher)

    def __getattr__(self, name: str) -> Any:
        return getattr(object.__getattribute__(self, "_kv_inner"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_kv_inner"), name, value)

    def _sample_path(self, run: Any) -> Path:
        run_id = str(run.run_id)
        split = getattr(run, "split", None)
        sealed_root: Path | None = object.__getattribute__(self, "_kv_sealed_root")
        if sealed_root is not None and str(getattr(split, "value", split)) == "FINAL":
            out_dir, stem = sealed_root / run_id, "kv-sampler"
        else:
            out_dir, stem = object.__getattribute__(self, "_kv_out_dir"), run_id
        path = out_dir / f"{stem}.jsonl"
        attempt = 2
        while os.path.lexists(path):
            path = out_dir / f"{stem}.attempt{attempt}.jsonl"
            attempt += 1
        return path

    def execute_run(self, run: Any, *args: Any, **kwargs: Any) -> Any:
        import subprocess

        from paper1.nvidia_contract import V4_KV_SAMPLER_OFF_STAGES

        inner = object.__getattribute__(self, "_kv_inner")
        if str(getattr(run, "stage", "")) in V4_KV_SAMPLER_OFF_STAGES:
            return inner.execute_run(run, *args, **kwargs)
        path = self._sample_path(run)
        path.parent.mkdir(parents=True, exist_ok=True)
        argv = [
            sys.executable, "-m", "paper1.nvidia_commands", "kv-sample",
            "--url", str(object.__getattribute__(self, "_kv_url")),
            "--out", str(path), "--interval", str(KV_SAMPLER_MIN_INTERVAL_S),
        ]
        launcher = object.__getattribute__(self, "_kv_launcher")
        process = None
        try:
            process = launcher(argv) if launcher is not None else subprocess.Popen(argv)
        except OSError:
            process = None  # the run is measured anyway; M3 reports the missing samples
        try:
            return inner.execute_run(run, *args, **kwargs)
        finally:
            if process is not None:
                try:
                    process.terminate()
                    process.wait(timeout=5.0)
                except Exception:  # noqa: BLE001
                    try:
                        process.kill()
                    except Exception:  # noqa: BLE001, S110
                        pass


# ---- recount-pool: engine lengths of the P1A pool for the label-free slice (DR-3 R3.2) ----

_RECOUNT_POOL_SCHEMA = "paper1-recount-pool-v1"
RECOUNT_POOL_LENGTHS_NAME = "engine-lengths.jsonl"
RECOUNT_POOL_MANIFEST_NAME = "recount-pool-manifest.json"


def recount_pool(
    *,
    input_path: Path,
    snapshot_dir: Path,
    out_dir: Path,
    tokenizer: Any | None = None,
    probe_expectations: Mapping[str, Any] | None = None,
    image_id: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Count every prompt of ``input_path`` with the tokenizer of ``snapshot_dir``; write-once.

    ``input_path`` is a JSONL of ``{"unit_id", "text"}`` rows (the P1A prompts exported on the
    host; it holds FINAL texts and is handled like the pool). The count is
    ``count_chat_input_tokens`` on the tokenizer loaded by ``_load_recount_tokenizer``, i.e. the
    function, chat-template handling and R1 probe of ``recount-slice`` (tokenizer gate R0-R4),
    so the gate of a later image build reproduces these lengths.

    Writes into ``out_dir`` (created; neither target may exist): ``recount-pool-manifest.json``
    always, and ``engine-lengths.jsonl`` (``{"unit_id", "l_tokens"}``, sorted by ``unit_id``)
    only when the R1 probe passes. Returns ``(exit_code, manifest)``: 0 ``PASS``, 2 ``STOP_R1``
    (probe failed, no lengths written). Malformed input raises before anything is written.
    Nothing here prints or records a unit id or a text; refusals carry counts only.
    """
    from paper1.nvidia_release import _atomic_write_no_replace
    from paper1.tokenization import count_chat_input_tokens

    require_image_id_format(image_id)
    input_path, snapshot_dir, out_dir = Path(input_path), Path(snapshot_dir), Path(out_dir)
    lengths_path = out_dir / RECOUNT_POOL_LENGTHS_NAME
    manifest_path = out_dir / RECOUNT_POOL_MANIFEST_NAME
    for target in (lengths_path, manifest_path):
        if os.path.lexists(target):
            raise FileExistsError(f"refusing to overwrite {target.name} in the output directory")
    if input_path.is_symlink() or not input_path.is_file():
        raise ValueError("recount-pool input is not a regular file")
    raw = input_path.read_bytes()
    rows: list[tuple[str, str]] = []
    malformed = 0
    # "\n" only: a text may contain characters that str.splitlines() treats as line ends.
    for line in raw.decode("utf-8").split("\n"):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        if (
            not isinstance(row, dict)
            or set(row) != {"unit_id", "text"}
            or type(row["unit_id"]) is not str
            or not row["unit_id"]
            or type(row["text"]) is not str
            or not row["text"]
        ):
            malformed += 1
            continue
        rows.append((row["unit_id"], row["text"]))
    if malformed:
        raise ValueError(f"recount-pool input has {malformed} malformed row(s)")
    if not rows:
        raise ValueError("recount-pool input has no rows")
    duplicates = len(rows) - len({unit_id for unit_id, _text in rows})
    if duplicates:
        raise ValueError(f"recount-pool input has {duplicates} duplicate unit id(s)")
    expectations = (
        dict(probe_expectations) if probe_expectations is not None else _default_probe_expectations()
    )
    if tokenizer is None:
        tokenizer = _load_recount_tokenizer(snapshot_dir)
    probe, provenance = _recount_probe(tokenizer, snapshot_dir, expectations)
    verdict = "PASS" if probe["passed"] else "STOP_R1"
    exit_code = 0 if probe["passed"] else 2
    lengths_sha: str | None = None
    out_dir.mkdir(parents=True, exist_ok=True)
    if probe["passed"]:
        counted = sorted(
            (unit_id, int(count_chat_input_tokens(tokenizer, text))) for unit_id, text in rows
        )
        lengths_bytes = b"".join(
            (json.dumps({"l_tokens": n, "unit_id": u}, sort_keys=True, separators=(",", ":")) + "\n")
            .encode("utf-8")
            for u, n in counted
        )
        _atomic_write_no_replace(lengths_path, lengths_bytes)
        lengths_sha = hashlib.sha256(lengths_bytes).hexdigest()
    body: dict[str, Any] = {
        "schema_version": _RECOUNT_POOL_SCHEMA,
        "gate_record": _RECOUNT_GATE_RECORD,
        "counting_function": "paper1.tokenization.count_chat_input_tokens",
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "input_rows": len(rows),
        "engine_lengths_sha256": lengths_sha,
        "image_id": image_id,
        "tokenizer": provenance,
        "library_versions": _recount_library_versions(),
        "probe": probe,
        "verdict": verdict,
        "exit_code": exit_code,
    }
    _atomic_write_no_replace(
        manifest_path, (json.dumps(body, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    return exit_code, body


_REHEARSAL_GUARDED_COMMANDS = frozenset(
    {"preflight", "qualify", "estimate", "freeze", "collect", "verify", "export", "status", "stop-owned",
     "closing-check"}
)
# Option A (decision 2026-11-20, §9.2): a rehearsal campaign only collects (then verify/export).
_REHEARSAL_REFUSED_COMMANDS = frozenset({"preflight", "qualify", "estimate", "freeze", "closing-check"})


def _rehearsal_root(hooks: Mapping[str, Any]) -> Path:
    from paper1.nvidia_rehearsal import REHEARSAL_ROOT

    return Path(hooks.get("rehearsal_root") or REHEARSAL_ROOT)


def _rehearsal_guard(cmd: str, args: argparse.Namespace, hooks: Mapping[str, Any]) -> str | None:
    """Rehearsal isolation for every campaign command; returns a refusal reason or None."""
    if cmd not in _REHEARSAL_GUARDED_COMMANDS or not hasattr(args, "campaign") or not hasattr(args, "root"):
        return None
    from paper1.nvidia_rehearsal import RehearsalError, rehearsal_state, require_real_campaign

    try:
        campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        return f"CAMPAIGN_DIR_UNRESOLVED:{type(exc).__name__}"
    if not campaign_dir.is_dir():
        return None
    rt_cfg = _load_production_runtime_config(campaign_dir)
    try:
        is_rehearsal = rehearsal_state(
            campaign_dir,
            rt_cfg if isinstance(rt_cfg, Mapping) else None,
            rehearsal_root=_rehearsal_root(hooks),
            allow_test_overrides=bool(hooks.get("test_allow_target_overrides")),
        )
        if is_rehearsal and cmd in _REHEARSAL_REFUSED_COMMANDS:
            return "REHEARSAL_STAGE_REFUSED: a rehearsal campaign only runs collect, verify and export"
        if not is_rehearsal and cmd in {"collect", "verify", "export"}:
            require_real_campaign(campaign_dir, rt_cfg if isinstance(rt_cfg, Mapping) else None)
    except RehearsalError as exc:
        return str(exc)
    args._paper1_rehearsal = is_rehearsal  # read by collect/export below
    return None


# Each in-flight request holds about 4 descriptors (an asyncio loop: epoll and a socketpair; the HTTP
# socket). T9 on the CPU pod (2026-11-22) hit EMFILE at the container's soft limit of 1024 during an
# overloaded capacity probe, and estimate crashed instead of recording a failed probe. The soft limit
# is raised within the hard limit; nothing is measured differently (Category A, approved 2026-11-22).
# If the limit after raising is still below what the signed outstanding cap needs, qualify, estimate
# and collect refuse with OPEN_FILE_LIMIT_TOO_LOW before any server starts: no silent pass. The
# (soft, hard) in effect is recorded in every server start event (nvidia_runtime._open_file_limits).
OPEN_FILE_SOFT_LIMIT_TARGET = 65536
OPEN_FILE_DESCRIPTORS_PER_REQUEST = 4
OPEN_FILE_MARGIN = 256
OPEN_FILE_GATED_COMMANDS = frozenset({"qualify", "estimate", "collect", "closing-check"})


def raise_open_file_limit(target: int = OPEN_FILE_SOFT_LIMIT_TARGET) -> tuple[int, int] | None:
    """Raise RLIMIT_NOFILE's soft limit to ``min(target, hard)``. Returns (soft, hard) after the
    attempt, or None where the resource module is unavailable. Never lowers a limit. A failed
    setrlimit is not an error here: the caller compares the returned soft limit with what it needs."""
    try:
        import resource
    except ImportError:  # pragma: no cover - not on POSIX
        return None
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    want = target if hard == resource.RLIM_INFINITY else min(target, hard)
    # macOS refuses values above kern.maxfilesperproc even with an infinite hard limit: step down.
    while soft != resource.RLIM_INFINITY and soft < want:
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
            break
        except (ValueError, OSError):
            want //= 2
    return resource.getrlimit(resource.RLIMIT_NOFILE)


def required_open_files(outstanding_cap: int) -> int:
    return int(outstanding_cap) * OPEN_FILE_DESCRIPTORS_PER_REQUEST + OPEN_FILE_MARGIN


def _signed_outstanding_cap(args: argparse.Namespace, hooks: Mapping[str, Any]) -> tuple[int, str]:
    """The outstanding cap the command will use: the campaign TOML's [limits] (the signed config) and
    any runtime-config value; the larger one wins, so the check can only be stricter."""
    from paper1.nvidia_calibration import DEFAULT_CALIBRATION_OUTSTANDING_CAP as _default_cap

    try:
        campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    except (OSError, ValueError):  # the command refuses this itself, with its own reason
        return int(_default_cap), "calibration_default"
    rt_loaded = _load_production_runtime_config(campaign_dir)
    rt_cfg: dict[str, Any] = dict(rt_loaded) if isinstance(rt_loaded, Mapping) else {}
    if isinstance(hooks.get("runtime_config"), Mapping):
        rt_cfg.update(hooks["runtime_config"])
    caps: list[tuple[int, str]] = []
    try:
        cfg, _sha = _resolve_campaign_toml_and_config(campaign_dir, args.campaign, hooks=hooks, rt_cfg=rt_cfg)
    except Exception:  # noqa: BLE001 - an unreadable TOML is refused by the command itself
        cfg = None
    limits = getattr(cfg, "limits", None)
    if limits is not None:
        caps.append((int(limits.outstanding_cap), "campaign_toml_limits"))
    nested = rt_cfg.get("limits") if isinstance(rt_cfg.get("limits"), Mapping) else {}
    for prefix, where in (("", rt_cfg), ("limits.", nested)):
        for key in V4_SIGNED_OPTIONAL_KEYS:  # a v4 campaign refuses a value that differs from the TOML
            raw = where.get(key)
            if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
                caps.append((raw, f"runtime_config.{prefix}{key}"))
    if not caps:
        caps.append((int(_default_cap), "calibration_default"))
    return max(caps)


def _open_file_limit_gate(cmd: str, args: argparse.Namespace, hooks: Mapping[str, Any]) -> int | None:
    """Pass 2e, T9 follow-up: refuse qualify/estimate/collect when the open-file soft limit, after
    raising it, cannot hold the signed outstanding cap. It writes nothing into the campaign (a refused
    command leaves the campaign unchanged); the numbers go to stderr on refusal, and every server
    start records the (soft, hard) in effect in logs/vllm/startup-events.jsonl. Returns an exit code
    to return, or None to continue."""
    if cmd not in OPEN_FILE_GATED_COMMANDS or not hasattr(args, "campaign"):
        return None
    limits = hooks.get("open_file_limit_probe", raise_open_file_limit)()
    if limits is None:  # pragma: no cover - not on POSIX
        return _refuse(cmd, "OPEN_FILE_LIMIT_TOO_LOW", "RLIMIT_NOFILE is not available on this platform")
    soft, hard = int(limits[0]), int(limits[1])
    cap, cap_source = _signed_outstanding_cap(args, hooks)
    required = required_open_files(cap)
    import resource

    if soft == resource.RLIM_INFINITY or soft >= required:
        return None
    return _refuse(
        cmd,
        "OPEN_FILE_LIMIT_TOO_LOW",
        f"soft={soft} hard={hard} required={required} (outstanding_cap {cap} from {cap_source} "
        f"x {OPEN_FILE_DESCRIPTORS_PER_REQUEST} + {OPEN_FILE_MARGIN}); raise the hard limit "
        "(e.g. ulimit -Hn) before the command",
    )


def _cli_v4_schema_gate(cmd: str, args: argparse.Namespace) -> int | None:
    """Review of 30ed031 (2026-11-22, Category A): on the real CLI path, a v4 campaign (directory or
    id prefix) whose runtime-config lacks schema v1 is refused, so deleting ``schema_version`` cannot
    switch the v4 checks off. In-process callers (test fixtures) pass ``runtime_hooks`` and are not
    judged here, the same pattern as ``allow_test_overrides``; migrating those fixtures to a
    production-like runtime-config is an open item (T3 plan, section 11.6)."""
    if not hasattr(args, "campaign") or not hasattr(args, "root"):
        return None
    try:
        campaign_dir = resolve_campaign_dir(args.root, args.campaign)
    except (OSError, ValueError):
        return None  # the command refuses this itself
    path = campaign_dir / "manifest" / "runtime-config.json"
    if not path.is_file():
        return None  # not initialized: the command refuses with its own reason
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # unreadable: the command refuses with its own reason
    is_v4 = campaign_dir.name.startswith(V4_CAMPAIGN_ID_PREFIX) or (
        isinstance(cfg, Mapping) and str(cfg.get("campaign_id", "")).startswith(V4_CAMPAIGN_ID_PREFIX)
    )
    schema = cfg.get("schema_version") if isinstance(cfg, Mapping) else None
    if is_v4 and schema != "paper1-nvidia-runtime-config-v1":
        return _refuse(
            cmd,
            "RUNTIME_CONFIG_V4_SCHEMA_MISSING",
            f"{path} has schema_version {schema!r}; init-campaign writes paper1-nvidia-runtime-config-v1",
        )
    return None


def campaign_main(
    argv: Sequence[str] | None = None,
    *,
    runtime_hooks: Mapping[str, Any] | None = None,
) -> int:
    """Thin CLI entrypoint for paper1ctl commands."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    cmd = str(args.subcommand)
    hooks: Mapping[str, Any] = runtime_hooks or {}
    raise_open_file_limit()

    if hasattr(args, "campaign"):
        try:
            validate_campaign_id(args.campaign)
        except ValueError:
            return _refuse('paper1ctl', 'EXCEPTION_VALUEERROR', 'caught ValueError')

    rehearsal_refusal = _rehearsal_guard(cmd, args, hooks)
    if rehearsal_refusal is not None:
        sys.stderr.write(f"{cmd} refused: {rehearsal_refusal}\n")
        return 2

    if runtime_hooks is None:  # the real CLI never passes hooks; in-process fixtures do
        schema_refusal = _cli_v4_schema_gate(cmd, args)
        if schema_refusal is not None:
            return schema_refusal

    fd_refusal = _open_file_limit_gate(cmd, args, hooks)
    if fd_refusal is not None:
        return fd_refusal

    if cmd == "release-check":
        from paper1.nvidia_release import _has_symlink_in_path, verify_release_and_receipt

        if _has_symlink_in_path(args.release) or not args.release.is_file():
            return _refuse('paper1ctl', 'HAS_SYMLINK_IN_PATH_ARGS_RELEASE_OR_NOT_ARGS_RELEASE_IS_FILE', 'condition: _has_symlink_in_path(args.release) or not args.release.is_file()')
        try:
            payload = json.loads(args.release.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _refuse('paper1ctl', 'EXCEPTION_OSERROR_VALUEERROR', 'caught (OSError, ValueError)')
        if not isinstance(payload, dict):
            return _refuse('paper1ctl', 'NOT_ISINSTANCE_PAYLOAD_DICT', 'condition: not isinstance(payload, dict)')
        base_root = args.release.resolve().parent
        if (
            base_root.name == "nvidia"
            and base_root.parent.name == "environment"
        ) or (base_root.parent.parent / "pyproject.toml").is_file():
            base_root = base_root.parent.parent
        digests_ok = _verify_release_digests(
            args.release,
            payload,
            allow_repo_fallback=False,
        )
        rel_report = verify_release_and_receipt(
            args.release,
            repo_root=base_root,
            receipt_path=getattr(args, "receipt", None),
            asset_root=getattr(args, "asset_root", None),
            descriptor_only=bool(getattr(args, "descriptor_only", False)),
            require_full_weights=bool(getattr(args, "require_full_weights", False)),
        )
        sys.stdout.write(json.dumps(rel_report.to_dict(), indent=2, sort_keys=True) + "\n")
        if not digests_ok:
            return _refuse('paper1ctl', 'NOT_DIGESTS_OK', 'condition: not digests_ok')
        if getattr(args, "require_v3", False) and not rel_report.v3_release_ready:
            return _refuse('paper1ctl', 'GETATTR_ARGS_REQUIRE_V3_FALSE_AND_NOT_REL_REPORT_V3_RELEASE', 'condition: getattr(args, "require_v3", False) and not rel_report.v3_release_ready')
        if getattr(args, "descriptor_only", False) and not getattr(args, "require_full_weights", False):
            return 0 if rel_report.descriptor_verified else _refuse(
                "release-check", "DESCRIPTOR_NOT_VERIFIED", "; ".join(rel_report.errors)
            )
        if not (rel_report.descriptor_verified and rel_report.release_ready):
            return _refuse(
                "release-check",
                "DESCRIPTOR_NOT_VERIFIED" if not rel_report.descriptor_verified else "RELEASE_NOT_READY",
                "; ".join(rel_report.errors),
            )
        return 0

    if cmd == "prepare-assets":
        from paper1.nvidia_release import _has_symlink_in_path, prepare_release_assets

        if _has_symlink_in_path(args.release) or not args.release.is_file():
            return _refuse('paper1ctl', 'HAS_SYMLINK_IN_PATH_ARGS_RELEASE_OR_NOT_ARGS_RELEASE_IS_FILE', 'condition: _has_symlink_in_path(args.release) or not args.release.is_file()')
        try:
            payload = json.loads(args.release.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _refuse('paper1ctl', 'EXCEPTION_OSERROR_VALUEERROR', 'caught (OSError, ValueError)')
        if not isinstance(payload, dict) or not _verify_release_digests(
            args.release,
            payload,
            allow_repo_fallback=True,
        ):
            return _refuse('paper1ctl', 'NOT_ISINSTANCE_PAYLOAD_DICT_OR_NOT_VERIFY_RELEASE_DIGESTS_AR', 'condition: not isinstance(payload, dict) or not _verify_release_digests( args.release, payload, allow_repo_fallback=True, )')
        auth_payload: dict[str, Any] | None = None
        auth_path = getattr(args, "authorization", None)
        if auth_path is not None:
            if _has_symlink_in_path(auth_path) or not auth_path.is_file():
                return _refuse('paper1ctl', 'HAS_SYMLINK_IN_PATH_AUTH_PATH_OR_NOT_AUTH_PATH_IS_FILE', 'condition: _has_symlink_in_path(auth_path) or not auth_path.is_file()')
            try:
                loaded_auth = json.loads(auth_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return _refuse('paper1ctl', 'EXCEPTION_OSERROR_VALUEERROR', 'caught (OSError, ValueError)')
            if type(loaded_auth) is not dict:
                return _refuse('paper1ctl', 'TYPE_LOADED_AUTH_IS_NOT_DICT', 'condition: type(loaded_auth) is not dict')
            auth_payload = loaded_auth
        elif isinstance(hooks.get("authorization"), Mapping):
            auth_payload = dict(hooks["authorization"])

        allow_tok = bool(getattr(args, "allow_tokenizer_only", False))
        req_full = bool(getattr(args, "require_full_weights", False)) or not allow_tok
        prep_res = prepare_release_assets(
            release_json_path=args.release,
            asset_root=args.asset_root,
            source_root=getattr(args, "source_root", None),
            hf_cache_dir=getattr(args, "hf_cache", None),
            require_full_weights=req_full,
            allow_tokenizer_only=allow_tok and not bool(getattr(args, "require_full_weights", False)),
            download_pinned_snapshot=bool(getattr(args, "download_pinned_snapshot", False)),
            authorization=auth_payload,
            receipt_out=getattr(args, "receipt_out", None),
            snapshot_downloader=hooks.get("snapshot_downloader"),
        )
        sys.stdout.write(json.dumps(prep_res.to_dict(), indent=2, sort_keys=True) + "\n")
        return 0 if prep_res.verified else _refuse("prepare-assets", "ASSETS_NOT_VERIFIED", getattr(prep_res, "errors", ""))

    if cmd in ("preflight", "qualify", "closing-check") and getattr(args, "model", None) is None:
        # FINAL v4 / top-up: these commands (re)start servers; the per-model block gate reads the record
        try:
            record_server_session_if_per_model(resolve_campaign_dir(args.root, args.campaign), args.campaign, cmd)
        except (OSError, ValueError) as exc:
            return _refuse(cmd, "SERVER_SESSIONS_INVALID", f"{type(exc).__name__}: {exc}")

    if cmd == "preflight":
        return _run_preflight_cmd(args, hooks)

    if cmd == "qualify" and getattr(args, "model", None) is not None:
        return _with_terminating_signals("qualify", lambda: _run_qualify_model_cmd(args, hooks))

    if cmd == "qualify":
        return _with_terminating_signals("qualify", lambda: _run_qualify_cmd(args, hooks))

    if cmd == "estimate":
        return _with_terminating_signals("estimate", lambda: _run_estimate_cmd(args, hooks))

    if cmd == "closing-check":
        return _with_terminating_signals("closing-check", lambda: _run_closing_check_cmd(args, hooks))

    if cmd == "freeze":
        return _run_freeze_cmd(args, hooks)

    if cmd == "collect":
        return _with_terminating_signals("collect", lambda: _run_collect_cmd(args, hooks))


    if cmd == "status":
        # Strictly read-only: never create directories or write files on disk, and never fall back to another campaign's ledger.
        campaign_dir = resolve_campaign_dir(args.root, args.campaign)
        ledger_path = campaign_dir / "manifest" / "campaign-ledger.json"
        state = CampaignState.PREPARED.value
        if ledger_path.is_file():
            try:
                ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return _refuse('paper1ctl', 'EXCEPTION_OSERROR_VALUEERROR', 'caught (OSError, ValueError)')
            if not isinstance(ledger, dict) or ledger.get("campaign_id") != args.campaign:
                return _refuse('paper1ctl', 'NOT_ISINSTANCE_LEDGER_DICT_OR_LEDGER_GET_CAMPAIGN_ID_ARGS_CA', 'condition: not isinstance(ledger, dict) or ledger.get("campaign_id") != args.campaign')
            state = str(ledger.get("state", state))
        status_report = {
            "campaign_id": args.campaign,
            "campaign_dir": str(campaign_dir),
            "state": state,
            "final_outcomes_exposed": False,
        }
        sys.stdout.write(json.dumps(status_report, indent=2, sort_keys=True) + "\n")
        return 0

    if cmd == "verify":
        if not args.measurement_only:
            return _refuse('paper1ctl', 'NOT_ARGS_MEASUREMENT_ONLY', 'condition: not args.measurement_only')
        campaign_dir = resolve_campaign_dir(args.root, args.campaign)
        ledger_path = campaign_dir / "manifest" / "campaign-ledger.json"
        if not ledger_path.is_file():
            return _refuse('paper1ctl', 'NOT_LEDGER_PATH_IS_FILE', 'condition: not ledger_path.is_file()')
        try:
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _refuse('paper1ctl', 'EXCEPTION_OSERROR_VALUEERROR', 'caught (OSError, ValueError)')
        if not isinstance(ledger, dict) or ledger.get("campaign_id") != args.campaign:
            return _refuse('paper1ctl', 'NOT_ISINSTANCE_LEDGER_DICT_OR_LEDGER_GET_CAMPAIGN_ID_ARGS_CA', 'condition: not isinstance(ledger, dict) or ledger.get("campaign_id") != args.campaign')
        for run_id, entry in ledger.get("runs", {}).items():
            if entry.get("status") == "COMPLETE":
                split = entry.get("split")
                if split not in {"TRAIN", "SELECT", "SELECTION", "FINAL"}:
                    return _refuse('paper1ctl', 'SPLIT_NOT_IN_TRAIN_SELECT_SELECTION_FINAL', 'condition: split not in {"TRAIN", "SELECT", "SELECTION", "FINAL"}')  # never default an unlabelled run to TRAIN
                prefix = "sealed-final" if split == "FINAL" else "raw"
                b_path = campaign_dir / prefix / run_id / "bundle.json"
                if not b_path.is_file():
                    return _refuse('paper1ctl', 'NOT_B_PATH_IS_FILE', 'condition: not b_path.is_file()')
                if hashlib.sha256(b_path.read_bytes()).hexdigest() != entry.get("bundle_sha256"):
                    return _refuse('paper1ctl', 'HASHLIB_SHA256_B_PATH_READ_BYTES_HEXDIGEST_ENTRY_GET_BUNDLE', 'condition: hashlib.sha256(b_path.read_bytes()).hexdigest() != entry.get("bundle_sha256")')
        return 0

    if cmd == "export":
        import tarfile

        from paper1.nvidia_campaign import CompetingLauncherError

        campaign_dir = resolve_campaign_dir(args.root, args.campaign)
        is_rehearsal_export = bool(getattr(args, "_paper1_rehearsal", False))
        if is_rehearsal_export:
            from paper1.nvidia_rehearsal import _under

            exports_root = _rehearsal_root(hooks) / "exports"
            if not _under(Path(args.destination), exports_root):
                sys.stderr.write(f"export refused: a rehearsal exports only under {exports_root}\n")
                return 2
            Path(args.destination).parent.mkdir(parents=True, exist_ok=True)
        try:
            archive_path, sums_path = export_campaign_archive(
                campaign_dir, args.destination, rehearsal=is_rehearsal_export
            )
            archive_sha = sums_path.read_text(encoding="utf-8").strip().split()[0]
            # Sample-size record §6D.5 F3, review I1: export never refuses on an admission defect, but
            # the operator sees it on the pod (result payload + one stderr WARNING per class) while a
            # remedy such as `paper1ctl stop-owned` can still help. rc stays 0.
            from paper1.nvidia_campaign import (
                admission_defect_warnings,
                read_export_admission_defects,
            )

            admission_defects: list[str] | None
            try:
                admission_defects = read_export_admission_defects(archive_path)
            except (OSError, ValueError, tarfile.TarError) as exc:
                # the archive is published already; an unreadable marker is reported, never a refusal
                admission_defects = None
                sys.stderr.write(
                    f"WARNING: export could not read its admission defect marker: {type(exc).__name__}\n"
                )
            result_payload = {
                "schema_version": "paper1-nvidia-export-result-v1",
                "campaign_id": args.campaign,
                "archive_path": str(Path(os.path.abspath(archive_path))),
                "sums_path": str(Path(os.path.abspath(sums_path))),
                "archive_sha256": archive_sha,
                "admission_evidence_defects": admission_defects,
            }
            sys.stdout.write(json.dumps(result_payload, sort_keys=True) + "\n")
            for line in admission_defect_warnings(admission_defects or ()):
                sys.stderr.write(line + "\n")
            return 0
        except (
            CompetingLauncherError,
            FileNotFoundError,
            FileExistsError,
            ValueError,
            OSError,
            tarfile.TarError,
        ) as exc:
            err_payload = {
                "schema_version": "paper1-nvidia-export-result-v1",
                "status": "FAILED",
                "campaign_id": args.campaign,
                "error": str(exc),
            }
            sys.stdout.write(json.dumps(err_payload, sort_keys=True) + "\n")
            return _refuse('paper1ctl', 'EXCEPTION_COMPETINGLAUNCHERERROR_FILENOTFOUNDERROR_FILEEXIST', f"{type(exc).__name__}: {exc}")

    if cmd in {"spool-status", "verify-spool"}:
        return _run_spool_cmd(cmd, args)

    if cmd == "verify-copy":
        import tarfile

        try:
            if args.sums is None:
                raise ValueError("--sums is required for verify-copy")
            if args.receipt_out is None:
                raise ValueError("--receipt-out is required for verify-copy")
            receipt = verify_campaign_copy(
                args.archive,
                sums_path=args.sums,
                receipt_out=args.receipt_out,
                results_home=hooks.get("results_home"),
            )
            if receipt.get("rehearsal") is True:
                sys.stdout.write("REHEARSAL archive: not evidence; never cited or used for any decision\n")
            sys.stdout.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
            return 0
        except (
            FileNotFoundError,
            FileExistsError,
            ValueError,
            OSError,
            tarfile.TarError,
        ) as exc:
            err_payload = {
                "schema_version": "paper1-nvidia-copy-receipt-v2",
                "status": "FAILED",
                "archive_path": str(args.archive),
                "error": str(exc),
            }
            sys.stdout.write(json.dumps(err_payload, sort_keys=True) + "\n")
            return _refuse('paper1ctl', 'EXCEPTION_FILENOTFOUNDERROR_FILEEXISTSERROR_VALUEERROR_OSERR', f"{type(exc).__name__}: {exc}")

    if cmd == "timing-prior":
        import tarfile
        import tempfile

        from paper1.nvidia_timing_prior import build_timing_prior

        try:
            # The same verification verify-copy runs (archive vs SHA256SUMS, inventory, ledger); it only
            # hashes members. The receipt goes to a scratch dir and is discarded.
            with tempfile.TemporaryDirectory() as scratch:
                verify_campaign_copy(
                    args.archive,
                    sums_path=args.sums,
                    receipt_out=Path(scratch) / "copy-receipt.json",
                    results_home=hooks.get("results_home"),
                )
            prior = build_timing_prior(args.archive, args.sums)
            if args.out.exists() or args.out.is_symlink():
                raise FileExistsError(f"timing prior already exists: {args.out}")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as fh:
                fh.write(json.dumps(prior, indent=2, sort_keys=True) + "\n")
            sys.stdout.write(json.dumps(prior, indent=2, sort_keys=True) + "\n")
            return 0
        except (FileNotFoundError, FileExistsError, ValueError, OSError, tarfile.TarError) as exc:
            return _refuse('paper1ctl', 'EXCEPTION_TIMINGPRIOR', f"{type(exc).__name__}: {exc}")

    if cmd == "resolve-unconfirmed-stop":
        from paper1 import nvidia_qualification as _q
        from paper1.nvidia_campaign import (
            UnconfirmedStopResolutionRefused,
            resolve_unconfirmed_stop,
        )
        from paper1.nvidia_runtime import read_boot_id

        campaign_dir = resolve_campaign_dir(args.root, args.campaign)
        rt_cfg = _load_production_runtime_config(campaign_dir)
        try:
            record = resolve_unconfirmed_stop(
                campaign_dir,
                args.campaign,
                operator=args.operator,
                gpu_probe=lambda: _q._probe_foreign_gpu_pids(),
                ports_probe=lambda: _q._probe_listening_ports(),
                runtime_cfg=rt_cfg if isinstance(rt_cfg, Mapping) else None,
                boot_id=read_boot_id(),
            )
        except UnconfirmedStopResolutionRefused as exc:
            return _refuse("resolve-unconfirmed-stop", exc.code, exc.detail)
        except (OSError, ValueError) as exc:
            return _refuse("resolve-unconfirmed-stop", f"EXCEPTION_{type(exc).__name__}", str(exc))
        # Run-limits record L9: one record per resolved stop; the ledger key names the one just written.
        written = json.loads((campaign_dir / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
        print(json.dumps({"campaign_id": args.campaign, "resolved": True,
                          "record": written["unconfirmed_stop_resolved"]["path"],
                          "stop_reason": record.get("stop_reason"),
                          "run_id": record.get("run_id"),
                          "original_unconfirmed_stop_reason": record.get("original_unconfirmed_stop_reason")},
                         indent=2, sort_keys=True))
        return 0

    if cmd == "stop-owned":
        from paper1.nvidia_runtime import (
            OwnershipError,
            ProcessStopError,
            stop_owned_campaign,
        )

        campaign_dir = resolve_campaign_dir(args.root, args.campaign)
        try:
            stop_owned_campaign(campaign_dir, campaign_id=args.campaign)
        except (OwnershipError, ProcessStopError, ValueError, OSError):
            return _refuse('paper1ctl', 'EXCEPTION_OWNERSHIPERROR_PROCESSSTOPERROR_VALUEERROR_OSERROR', 'caught (OwnershipError, ProcessStopError, ValueError, OSError)')
        # T9 rerun (2026-11-23, D3): also the lifecycle's vLLM servers (registry, the port's holder, a
        # vLLM whose environment points into the campaign). rc 0 only when the port is free and none is
        # left.
        from paper1.nvidia_runtime import resolve_lifecycle_port, stop_lifecycle_servers

        try:
            rt_cfg_stop = _load_production_runtime_config(campaign_dir)
            lifecycle_report = stop_lifecycle_servers(campaign_dir, port=resolve_lifecycle_port(rt_cfg_stop))
        except ProcessStopError as exc:
            return _refuse("stop-owned", "STOP_OWNED_INCOMPLETE", str(exc))
        except (OwnershipError, ValueError, OSError) as exc:
            return _refuse("stop-owned", "STOP_OWNED_LIFECYCLE_REGISTRY_UNREADABLE", f"{type(exc).__name__}: {exc}")
        print(json.dumps({"lifecycle_servers": lifecycle_report}, sort_keys=True))
        return 0

    if cmd == "build-assets-v3":
        try:
            snapshot_dirs: dict[str, Path] = {}
            for item in args.snapshots:
                model_id, sep, directory = str(item).partition("=")
                if not sep or not model_id or not directory:
                    raise ValueError(f"--snapshots expects MODEL=DIR, got {item!r}")
                snapshot_dirs[model_id] = Path(directory)
            built = build_release_assets_v3(
                config_path=args.config,
                slice_dir=args.slice_dir,
                snapshot_dirs=snapshot_dirs,
                out_dir=args.out,
                dropped_from=args.dropped_from,
                synthetic_tokenizers=hooks.get("synthetic_tokenizers"),
                source_root=hooks.get("source_root"),
            )
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            sys.stderr.write(f"build-assets-v3 refused: {exc}\n")
            return 2
        sys.stdout.write(
            json.dumps(
                {"out": str(args.out), "manifest_sha256": built.manifest_sha256},
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        return 0

    if cmd == "kv-sample":
        try:
            run_kv_sampler(
                args.url, args.out, interval_s=float(args.interval), max_seconds=args.max_seconds
            )
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"kv-sample refused: {exc}\n")
            return 4
        return 0

    if cmd == "recount-pool":
        try:
            rp_code, rp_body = recount_pool(
                input_path=args.input,
                snapshot_dir=args.snapshot,
                out_dir=args.out_dir,
                image_id=args.image_id,
            )
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            sys.stderr.write(f"recount-pool refused: {exc}\n")
            return 4
        sys.stdout.write(
            json.dumps(
                {
                    "verdict": rp_body["verdict"],
                    "exit_code": rp_code,
                    "input_rows": rp_body["input_rows"],
                    "input_sha256": rp_body["input_sha256"],
                    "engine_lengths_sha256": rp_body["engine_lengths_sha256"],
                    "recount_pool_manifest_sha256": hashlib.sha256(
                        (args.out_dir / RECOUNT_POOL_MANIFEST_NAME).read_bytes()
                    ).hexdigest(),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        return rp_code

    if cmd == "recount-slice":
        try:
            rc_code, rc_body = recount_slice(
                assets_dir=args.assets,
                snapshot_dir=args.snapshot,
                out_path=args.out,
                slice_manifest_sha=args.slice_manifest_sha,
                image_id=args.image_id,
            )
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            sys.stderr.write(f"recount-slice refused: {exc}\n")
            return 4  # review N2: refused input, distinct from 2 (STOP_R5) and 3 (REBUILD)
        sys.stdout.write(
            json.dumps(
                {
                    "verdict": rc_body["verdict"],
                    "exit_code": rc_code,
                    "recount_manifest_path": str(args.out),
                    "recount_manifest_sha256": hashlib.sha256(args.out.read_bytes()).hexdigest(),
                    "exact_match_rate": rc_body["recount"]["exact_match_rate"],
                    "dropped_prompt_count": len(rc_body["recount"]["dropped_prompt_ids"]),
                    "dropped_prompt_count_final": len(
                        rc_body["recount"]["dropped_prompt_ids_final"]
                    ),
                    "pending_drop_count": rc_body["recount"]["pending_drop_count"],
                    "pending_drop_count_final": rc_body["recount"]["pending_drop_count_final"],
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        return rc_code

    if cmd == "release-bundle":
        from paper1.nvidia_release import package_release_transfer_bundle

        base_root = Path.cwd()
        if (base_root / "environment" / "nvidia" / "release.json").is_file():
            repo_root = base_root
        elif (
            base_root
            / "research"
            / "paper1-stochastic-service-queueing"
            / "environment"
            / "nvidia"
            / "release.json"
        ).is_file():
            repo_root = base_root / "research" / "paper1-stochastic-service-queueing"
        else:
            repo_root = Path(__file__).resolve().parents[2]

        rel_path = (
            args.release
            if getattr(args, "release", None) is not None
            else repo_root / "environment" / "nvidia" / "release.json"
        )
        try:
            res = package_release_transfer_bundle(
                repo_root=repo_root,
                out_dir=args.output,
                release_json_path=rel_path,
            )
            sys.stdout.write(
                json.dumps(
                    {
                        "status": "SUCCESS",
                        "bundle": str(args.output),
                        "staged_file_count": len(res.get("file_entries", {})),
                        "transfer_receipt_sha256": res.get("transfer_receipt_sha256"),
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            )
            return 0
        except Exception as exc:  # noqa: BLE001
            sys.stderr.write(f"Error packaging transfer bundle: {exc}\n")
            return 2

    return _refuse("paper1ctl", "UNKNOWN_SUBCOMMAND", cmd)



def main(argv: Sequence[str] | None = None) -> int:
    return campaign_main(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
