"""Console entry points for Paper 1 experiment commands."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from collections.abc import Sequence
from pathlib import Path
from urllib.request import Request, urlopen

from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.e0 import E0Config, run_e0
from paper1.records import BackendKind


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run a command and print only artifact paths and qualification reasons."""

    args = build_parser().parse_args(argv)
    if args.command != "e0":  # pragma: no cover - argparse constrains commands
        raise ValueError(f"unsupported command: {args.command}")
    api_key_env = os.environ.get("PAPER1_API_KEY_ENV")
    backend = OpenAIStreamingBackend(args.base_url, args.model, api_key_env)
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
            vllm_version=_installed_vllm_version() if args.backend == "vllm" else None,
        )
    )
    print(f"E0 status: {report.status}")
    if report.run_dir is not None:
        print(f"Run bundle: {report.run_dir}")
    for reason in report.reasons:
        print(f"Reason: {reason}")
    return 0 if report.status in {"PILOT_ONLY", "QUALIFIED_MAIN"} else 2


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


def _installed_vllm_version() -> str | None:
    """Record only a locally observed vLLM package version; never infer one remotely."""

    try:
        return importlib.metadata.version("vllm")
    except importlib.metadata.PackageNotFoundError:
        return None
