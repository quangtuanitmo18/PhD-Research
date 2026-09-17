"""Console entry points for Paper 1 experiment commands."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.e0 import E0Config, EnvironmentEvidence, canonicalize_environment_evidence, run_e0
from paper1.json_evidence import strict_json_loads
from paper1.readiness import validate_readiness
from paper1.records import BackendKind

_SERVER_MANIFEST_KEYS = frozenset(
    {
        "vllm_version",
        "command_line_flags",
        "parser_identifier",
        "version_compatibility_verified",
    }
)
_EXPECTED_VLLM_QUALIFICATION_FLAGS = ("--enable-per-request-metrics",)
_ENVIRONMENT_MANIFEST_KEYS = frozenset(
    {
        "model_revision",
        "hardware_json",
        "os_version",
        "driver_version",
        "cuda_version",
        "power_thermal_settings_json",
        "engine_version",
        "serving_config_json",
        "raw_captures",
    }
)


@dataclass(frozen=True, slots=True)
class _ServerManifest:
    vllm_version: str
    command_line_flags: tuple[str, ...]
    parser_identifier: str
    version_compatibility_verified: bool


def build_parser() -> argparse.ArgumentParser:
    """Build the public command-line parser without contacting a server."""

    parser = argparse.ArgumentParser(prog="paper1")
    commands = parser.add_subparsers(dest="command", required=True)
    e0 = commands.add_parser("e0", help="run E0 instrumentation qualification")
    e0.add_argument("--base-url", required=True)
    e0.add_argument("--model", required=True)
    e0.add_argument("--backend", choices=("mlx", "vllm"), required=True)
    e0.add_argument("--protocol", type=Path, required=True)
    e0.add_argument("--seed", type=int, required=True)
    e0.add_argument("--requests", type=int, default=20)
    e0.add_argument("--output-root", type=Path, required=True)
    e0.add_argument(
        "--environment-manifest",
        type=Path,
        help="strict non-secret immutable environment evidence JSON",
    )
    e0.add_argument(
        "--server-manifest",
        type=Path,
        help="strict vLLM version/flags/parser evidence JSON (required for vLLM)",
    )
    readiness = commands.add_parser("validate-readiness", help="validate a finalized E0 bundle")
    readiness.add_argument("--run-dir", type=Path, required=True)
    readiness.add_argument("--backend", choices=("mlx", "vllm"), required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run a command and print only artifact paths and qualification reasons."""

    args = build_parser().parse_args(argv)
    if args.command == "validate-readiness":
        report = validate_readiness(args.run_dir, backend=args.backend)
        print(f"Readiness status: {report.status}")
        print(f"Readiness report: {report.path}")
        for reason in report.reasons:
            print(f"Reason: {reason}")
        return 0 if report.status in {"PILOT_ONLY", "QUALIFIED_MAIN"} else 2
    if args.command != "e0":  # pragma: no cover - argparse constrains commands
        raise ValueError(f"unsupported command: {args.command}")
    try:
        environment = _load_environment_manifest(args.environment_manifest)
    except ValueError:
        print("E0 status: FAILED")
        print("Reason: valid environment manifest evidence is required")
        return 2
    server_manifest: _ServerManifest | None = None
    if args.backend == "vllm":
        try:
            server_manifest = _load_server_manifest(args.server_manifest)
        except ValueError:
            print("E0 status: FAILED")
            print("Reason: valid server manifest evidence is required for vLLM")
            return 2
    api_key_env = os.environ.get("PAPER1_API_KEY_ENV")
    backend = OpenAIStreamingBackend(args.base_url, args.model, api_key_env)
    manifest_values = (
        {}
        if server_manifest is None
        else {
            "vllm_version": server_manifest.vllm_version,
            "vllm_command_line_flags": server_manifest.command_line_flags,
            "vllm_parser_identifier": server_manifest.parser_identifier,
            "vllm_version_compatibility_verified": server_manifest.version_compatibility_verified,
        }
    )
    report = run_e0(
        E0Config(
            backend=backend,
            backend_kind=BackendKind(args.backend.upper()),
            model=args.model,
            protocol_path=args.protocol,
            output_root=args.output_root,
            seed=args.seed,
            request_count=args.requests,
            models_probe=lambda: _probe_models(args.base_url, api_key_env),
            environment=environment,
            **manifest_values,
        )
    )
    print(f"E0 status: {report.status}")
    if report.run_dir is not None:
        print(f"Run bundle: {report.run_dir}")
    for reason in report.reasons:
        print(f"Reason: {reason}")
    return 0 if report.status in {"PILOT_ONLY", "QUALIFIED_MAIN"} else 2


def _load_environment_manifest(path: Path | None) -> EnvironmentEvidence | None:
    """Load typed non-secret environment evidence without printing its contents."""
    if path is None:
        return None
    try:
        payload = strict_json_loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("environment manifest could not be read") from exc
    if type(payload) is not dict or set(payload) != _ENVIRONMENT_MANIFEST_KEYS:
        raise ValueError("environment manifest schema is invalid")
    required_strings = _ENVIRONMENT_MANIFEST_KEYS - {"driver_version", "cuda_version", "raw_captures"}
    if any(type(payload[key]) is not str or not payload[key].strip() for key in required_strings):
        raise ValueError("environment manifest field types are invalid")
    if any(
        payload[key] is not None and type(payload[key]) is not str
        for key in ("driver_version", "cuda_version")
    ):
        raise ValueError("environment manifest field types are invalid")
    if type(payload["raw_captures"]) is not dict:
        raise ValueError("environment manifest field types are invalid")
    try:
        return canonicalize_environment_evidence(EnvironmentEvidence(**payload))
    except ValueError as exc:
        raise ValueError("environment manifest JSON is invalid") from exc


def _load_server_manifest(path: Path | None) -> _ServerManifest:
    """Read strict, user-supplied vLLM evidence without exposing its contents."""

    if path is None:
        raise ValueError("server manifest is required")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("server manifest could not be read") from exc
    if type(payload) is not dict or set(payload) != _SERVER_MANIFEST_KEYS:
        raise ValueError("server manifest schema is invalid")

    version = payload["vllm_version"]
    flags = payload["command_line_flags"]
    parser_identifier = payload["parser_identifier"]
    compatibility_verified = payload["version_compatibility_verified"]
    if (
        type(version) is not str
        or not version.strip()
        or type(parser_identifier) is not str
        or not parser_identifier.strip()
        or type(flags) is not list
        or any(type(flag) is not str or not flag.strip() for flag in flags)
        or type(compatibility_verified) is not bool
    ):
        raise ValueError("server manifest field types are invalid")
    safe_flags = _validate_qualification_flags(flags)
    return _ServerManifest(
        vllm_version=version,
        command_line_flags=safe_flags,
        parser_identifier=parser_identifier,
        version_compatibility_verified=compatibility_verified,
    )


def _validate_qualification_flags(flags: list[object]) -> tuple[str, ...]:
    """Allow only value-free flags required to qualify vLLM timing evidence."""

    for flag in flags:
        assert type(flag) is str
    validated_flags = tuple(flags)  # type check above establishes string values
    if validated_flags != _EXPECTED_VLLM_QUALIFICATION_FLAGS:
        raise ValueError("server manifest qualification flags are not exact")
    return validated_flags


def _probe_models(base_url: str, api_key_env: str | None) -> tuple[str, ...]:
    """Read advertised model IDs from the OpenAI-compatible ``/models`` endpoint."""

    headers = {"Accept": "application/json"}
    if api_key_env is not None:
        api_key = os.environ.get(api_key_env)
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
    request = Request(f"{base_url.rstrip('/')}/models", headers=headers)
    with urlopen(request, timeout=5) as response:
        payload = json.load(response)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise TypeError("/models response does not contain a data list")
    return tuple(
        model_id
        for item in data
        if isinstance(item, dict) and isinstance((model_id := item.get("id")), str)
    )
