"""Console entry points for Paper 1 experiment commands."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import signal
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from urllib.request import Request, urlopen

import pyarrow.parquet as pq

from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.e0 import E0Config, EnvironmentEvidence, canonicalize_environment_evidence, run_e0
from paper1.json_evidence import strict_json_loads
from paper1.pilot import PilotRunConfig, _json, _prompt, run_pilot
from paper1.pilot_config import load_pilot_config_snapshot
from paper1.pilot_report import render_pilot_markdown
from paper1.pilot_validation import validate_pilot_bundle
from paper1.pilot_workload import (
    build_measurement_plan,
    build_prompt_bank,
    build_smoke_prompt_bank,
    build_warmup_prompt,
    canonical_json_bytes,
)
from paper1.readiness import validate_readiness
from paper1.records import BackendKind
from paper1.storage import _rename_no_replace
from paper1.tokenization import count_chat_input_tokens

_PILOT_REVISION = "4f83f8f146fdf28b512a06562b671d7af4fab457"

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
    prepare = commands.add_parser("pilot-prepare", help="freeze offline exact-token inventories")
    for name in ("pilot-config", "protocol", "model-snapshot", "output-root"):
        prepare.add_argument(f"--{name}", type=Path, required=True)
    inventory = commands.add_parser("pilot-inventory", help="verify frozen inventory without serving")
    for name in ("pilot-config", "prompt-bank", "planned-workload"):
        inventory.add_argument(f"--{name}", type=Path, required=True)
    inventory.add_argument("--seed", type=int, choices=(11, 29, 47), required=True)
    inventory.add_argument("--smoke", action="store_true")
    for command in ("pilot-smoke", "pilot-run"):
        live = commands.add_parser(command, help="run a bounded client-only Mac pilot")
        live.add_argument("--base-url", required=True)
        live.add_argument("--model", required=True)
        for name in ("protocol", "pilot-config", "prompt-bank", "planned-workload",
                     "environment-manifest", "output-root"):
            live.add_argument(f"--{name}", type=Path, required=True)
        live.add_argument("--seed", type=int, choices=(11, 29, 47), required=True)
        if command == "pilot-run":
            live.add_argument("--warmup-prompt", type=Path, required=True)
            live.add_argument("--confirm-full-pilot", action="store_true", required=True)
    validate = commands.add_parser("validate-pilot", help="independently validate a raw pilot bundle")
    validate.add_argument("--run-dir", type=Path, required=True)
    validate.add_argument("--report-root", type=Path, required=True)
    from paper1.engine_event_commands import register_engine_event_commands
    from paper1.engine_overhead_commands import register_engine_overhead_commands

    register_engine_event_commands(commands)
    register_engine_overhead_commands(commands)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run a command and print only artifact paths and qualification reasons."""

    args = build_parser().parse_args(argv)
    if hasattr(args, "engine_event_handler"):
        return args.engine_event_handler(args)
    if hasattr(args, "engine_overhead_handler"):
        return args.engine_overhead_handler(args)
    if args.command.startswith("pilot-") or args.command == "validate-pilot":
        return _pilot_command(args)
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


def _load_pilot_tokenizer(snapshot: Path):
    """Use only the already-installed pinned tokenizer and local snapshot."""
    from transformers import AutoTokenizer

    if version("transformers") != "5.17.0":
        raise ValueError("pinned tokenizer runtime is required")
    return AutoTokenizer.from_pretrained(
        str(snapshot), local_files_only=True, trust_remote_code=False,
    )


def _prepare_pilot(args: argparse.Namespace) -> None:
    root = args.output_root
    if os.path.lexists(root):
        raise FileExistsError("prepared directory already exists")
    snapshot_path = args.model_snapshot.resolve()
    if snapshot_path.name != _PILOT_REVISION or not snapshot_path.is_dir():
        raise ValueError("pinned local model snapshot is required")
    snapshot = load_pilot_config_snapshot(args.pilot_config, args.protocol)
    tokenizer = _load_pilot_tokenizer(snapshot_path)
    count = lambda prompt: count_chat_input_tokens(tokenizer, prompt)
    files = {"pilot-config.toml": args.pilot_config.read_bytes(),
             "protocol.toml": args.protocol.read_bytes()}
    if (hashlib.sha256(files["pilot-config.toml"]).hexdigest() != snapshot.digest
            or hashlib.sha256(files["protocol.toml"]).hexdigest() != snapshot.protocol_digest):
        raise ValueError("configuration changed during preparation")
    for seed in snapshot.config.seeds:
        for smoke in (False, True):
            phase = "smoke" if smoke else "measurement"
            builder = build_smoke_prompt_bank if smoke else build_prompt_bank
            bank = builder(snapshot.config, seed=seed, count_tokens=count)
            files[f"seed-{seed}/{phase}-prompts.json"] = canonical_json_bytes(bank)
            files[f"seed-{seed}/{phase}-plan.json"] = canonical_json_bytes(
                build_measurement_plan(snapshot.config, bank, seed=seed, smoke=smoke)
            )
        files[f"seed-{seed}/warmup-prompt.json"] = canonical_json_bytes(
            build_warmup_prompt(snapshot.config, seed=seed, count_tokens=count)
        )
    tokenizer_names = ("config.json", "tokenizer.json", "tokenizer_config.json", "vocab.json",
                       "merges.txt", "special_tokens_map.json", "chat_template.jinja")
    manifest = {
        "schema_version": "1.0.0", "usage_scope": "PILOT_DEBUG",
        "model_snapshot": str(snapshot_path), "model_revision": _PILOT_REVISION,
        "transformers_version": "5.17.0",
        "chat_template_sha256": hashlib.sha256(tokenizer.chat_template.encode()).hexdigest(),
        "tokenizer_file_sha256": {name: hashlib.sha256((snapshot_path / name).read_bytes()).hexdigest()
                                  for name in tokenizer_names if (snapshot_path / name).is_file()},
        "sha256": {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()},
    }
    files["manifest.json"] = canonical_json_bytes(manifest)
    root.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".wp2a-prepare-", dir=root.parent))
    try:
        for name, raw in files.items():
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(raw)
        _rename_no_replace(staging, root)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    print(f"Prepared directory: {root}")
    print("Seeds: 11,29,47; measurement prompts: 80/seed; smoke prompts: 4/seed; warmup: 1/seed")
    print(f"Manifest SHA256: {hashlib.sha256(files['manifest.json']).hexdigest()}")


def _pilot_inventory(args: argparse.Namespace) -> None:
    root = args.pilot_config.parent.resolve()
    manifest = _json((root / "manifest.json").read_bytes())
    expected = {"pilot-config.toml", "protocol.toml"} | {
        f"seed-{seed}/{name}.json" for seed in (11, 29, 47)
        for name in ("measurement-prompts", "measurement-plan", "smoke-prompts", "smoke-plan",
                     "warmup-prompt")
    }
    if not isinstance(manifest, dict) or set(manifest.get("sha256", {})) != expected:
        raise ValueError("invalid preparation manifest")
    files = {}
    for name in sorted(expected):
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("prepared file must be inside the immutable directory")
        files[name] = path.read_bytes()
        if hashlib.sha256(files[name]).hexdigest() != manifest["sha256"][name]:
            raise ValueError("prepared inventory checksum mismatch")
    settings = load_pilot_config_snapshot(root / "pilot-config.toml", root / "protocol.toml").config
    phase = "smoke" if args.smoke else "measurement"
    bank_name, plan_name = (f"seed-{args.seed}/{phase}-{suffix}.json" for suffix in ("prompts", "plan"))
    if (args.prompt_bank.resolve() != root / bank_name
            or args.planned_workload.resolve() != root / plan_name
            or args.pilot_config.resolve() != root / "pilot-config.toml"):
        raise ValueError("inventory paths do not match the selected seed and phase")
    bank = [_prompt(value, seed=args.seed, namespace=phase) for value in _json(files[bank_name])]
    plan = build_measurement_plan(settings, bank, seed=args.seed, smoke=args.smoke)
    if files[plan_name] != canonical_json_bytes(plan):
        raise ValueError("planned workload does not match the prompt bank")
    print(f"Prompt count: {len(bank)}")
    print(f"Planned attempts: {len(plan)}")
    print(f"Prompt bank SHA256: {manifest['sha256'][bank_name]}")
    print(f"Planned workload SHA256: {manifest['sha256'][plan_name]}")


async def _execute_pilot(args: argparse.Namespace, interruption: dict[str, bool]):
    task = asyncio.current_task()
    assert task is not None
    task.set_name("paper1-pilot")
    running = True

    def interrupt(_signum, _frame):
        interruption["requested"] = True
        if running:
            task.cancel()

    # asyncio.Runner's second SIGINT raises immediately. During pilot execution,
    # route every signal through the runner's cancellation/finalization policy.
    # The command restores the handler after external reports are finalized.
    signal.signal(signal.SIGINT, interrupt)
    backend = OpenAIStreamingBackend(args.base_url, args.model, os.environ.get("PAPER1_API_KEY_ENV"))
    cleanup_failed = False
    try:
        report = await run_pilot(PilotRunConfig(
            backend=backend, backend_kind=BackendKind.MLX, model=args.model,
            protocol_path=args.protocol, pilot_config_path=args.pilot_config,
            prompt_bank_path=args.prompt_bank,
            warmup_prompt_path=getattr(args, "warmup_prompt", None),
            planned_workload_path=args.planned_workload,
            environment_manifest_path=args.environment_manifest,
            output_root=args.output_root, seed=args.seed, smoke=args.command == "pilot-smoke",
        ))
    finally:
        running = False
        if backend._client is not None:
            try:
                closing = asyncio.create_task(backend._client.close())
                while True:
                    try:
                        await asyncio.shield(closing)
                        break
                    except asyncio.CancelledError:
                        interruption["requested"] = True
                        while task.cancelling():
                            task.uncancel()
            except Exception:  # noqa: BLE001 - cleanup must not discard published evidence
                cleanup_failed = True
    return report, cleanup_failed


def _validate_and_render_pilot(run_dir: Path, report_root: Path) -> int:
    # Publish recovery locations before any report checks or writes can fail.
    print(f"Run bundle: {run_dir}")
    print(f"Report directory: {report_root}")
    markdown_path = report_root / f"{run_dir.resolve().name}-validation.md"
    if os.path.lexists(markdown_path):
        raise FileExistsError("descriptive report already exists")
    validation = validate_pilot_bundle(run_dir, report_root)
    print(f"Validation status: {validation.status}")
    print(f"Validation report: {validation.report_path}")
    # The validator binds the complete ordered Parquet snapshot. Never substitute
    # the producer's in-memory records, which have a different serialization.
    rows = pq.read_table(run_dir / "requests.parquet").to_pylist() if validation.valid else []
    markdown = render_pilot_markdown(validation, rows)
    with markdown_path.open("x", encoding="utf-8") as stream:
        stream.write(markdown)
    print(f"Descriptive report: {markdown_path}")
    if validation.reasons:
        # Validator diagnostics can contain malformed source values; keep them
        # in the external report, never echo arbitrary evidence on the console.
        print("Reason: evidence_incomplete_or_invalid; see external validation report")
    return 0 if validation.status in {"SMOKE_VERIFIED", "PILOT_PIPELINE_VERIFIED"} else 2


def _pilot_command(args: argparse.Namespace) -> int:
    interruption = {"requested": False}
    previous_sigint = signal.getsignal(signal.SIGINT)
    reporting_started = False
    try:
        if args.command == "pilot-prepare":
            _prepare_pilot(args)
            return 0
        if args.command == "pilot-inventory":
            _pilot_inventory(args)
            return 0
        if args.command == "validate-pilot":
            reporting_started = True
            return _validate_and_render_pilot(args.run_dir, args.report_root)
        report, cleanup_failed = asyncio.run(_execute_pilot(args, interruption))
        interruption["requested"] |= "user_cancellation" in report.reasons
        print(f"Execution status: {report.status}")
        if cleanup_failed:
            print("Reason: client_cleanup_failed")
        if report.run_dir is None:
            print("Validation status: NOT_RUN")
            print("Reason: pre_dispatch_validation_failed")
            return 2
        reporting_started = True
        validation_exit = _validate_and_render_pilot(report.run_dir, args.output_root.parent / "reports")
        return 2 if cleanup_failed else validation_exit
    except Exception:  # noqa: BLE001 - untrusted input/backend exception text is not CLI output
        print("Pilot status: FAILED")
        if reporting_started:
            print("Reason: external_report_failed")
            print("Recovery: run validate-pilot for the same bundle with a new external --report-root")
        elif args.command == "pilot-prepare":
            print("Reason: preparation failed; use the pinned .venv-mlx runtime, local snapshot, "
                  "valid config and a new output directory (see README)")
        else:
            print("Reason: pilot input, execution or external report could not be verified")
        return 2
    finally:
        if args.command in {"pilot-smoke", "pilot-run"}:
            signal.signal(signal.SIGINT, previous_sigint)
        if interruption["requested"]:
            raise KeyboardInterrupt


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


if __name__ == "__main__":
    raise SystemExit(main())
