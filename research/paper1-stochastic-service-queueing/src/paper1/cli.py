"""Console entry points for Paper 1 experiment commands."""

from __future__ import annotations

import argparse
import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.e0 import E0Config, run_e0
from paper1.records import BackendKind

_SERVER_MANIFEST_KEYS = frozenset(
    {
        "vllm_version",
        "command_line_flags",
        "parser_identifier",
        "version_compatibility_verified",
    }
)
_SENSITIVE_FLAG_FRAGMENTS = (
    "access-token",
    "api-key",
    "authorization",
    "cookie",
    "credential",
    "header",
    "password",
    "secret",
    "token",
)
_CREDENTIAL_VALUE_PREFIXES = (
    "authorization:",
    "bearer ",
    "basic ",
    "proxy-authorization:",
    "x-api-key:",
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
        "--server-manifest",
        type=Path,
        help="strict vLLM version/flags/parser evidence JSON (required for vLLM)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run a command and print only artifact paths and qualification reasons."""

    args = build_parser().parse_args(argv)
    if args.command != "e0":  # pragma: no cover - argparse constrains commands
        raise ValueError(f"unsupported command: {args.command}")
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
            **manifest_values,
        )
    )
    print(f"E0 status: {report.status}")
    if report.run_dir is not None:
        print(f"Run bundle: {report.run_dir}")
    for reason in report.reasons:
        print(f"Reason: {reason}")
    return 0 if report.status in {"PILOT_ONLY", "QUALIFIED_MAIN"} else 2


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
    safe_flags = _sanitize_command_line_flags(flags)
    return _ServerManifest(
        vllm_version=version,
        command_line_flags=safe_flags,
        parser_identifier=parser_identifier,
        version_compatibility_verified=compatibility_verified,
    )


def _sanitize_command_line_flags(flags: list[object]) -> tuple[str, ...]:
    """Reject credential-bearing options before they can enter E0 artifacts."""

    for flag in flags:
        assert type(flag) is str
        if _is_sensitive_option(flag) or _looks_like_credential_value(flag):
            raise ValueError("server manifest contains a sensitive command flag")
    return tuple(flags)  # type check above establishes the safe string tuple


def _is_sensitive_option(flag: str) -> bool:
    """Detect sensitive options structurally, including split option/value forms."""

    if not flag.startswith("-"):
        return False
    option = flag.split("=", maxsplit=1)[0].lstrip("-")
    normalized = re.sub(r"[_-]+", "-", option.casefold())
    if normalized == "h":
        return True
    return any(
        normalized == fragment
        or normalized.startswith(f"{fragment}-")
        or normalized.endswith(f"-{fragment}")
        for fragment in _SENSITIVE_FLAG_FRAGMENTS
    )


def _looks_like_credential_value(flag: str) -> bool:
    """Catch credential-shaped values even when supplied by a generic option."""

    normalized = flag.strip().casefold()
    return normalized.startswith(_CREDENTIAL_VALUE_PREFIXES) or bool(
        re.fullmatch(r"(?:sk|gh[opusr]|xox[baprs])-[a-z0-9_-]+", normalized)
    )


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
