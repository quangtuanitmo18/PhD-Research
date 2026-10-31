"""Offline command handlers for preparation and aggregate validation."""

from __future__ import annotations

import argparse
import tempfile
from collections.abc import Sequence
from pathlib import Path

from paper1.engine_overhead_aggregate import (
    publish_verified_overhead_report,
    stage_independent_overhead_report,
    verify_staged_overhead_report,
)
from paper1.engine_overhead_prepare import load_overhead_manifest
from paper1.tokenization import count_chat_input_tokens

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def register_engine_overhead_commands(subparsers: argparse._SubParsersAction) -> None:
    """Register strictly offline commands without loading model or Metal modules."""
    prepare = subparsers.add_parser("mei-overhead-prepare", help="freeze overhead-study inputs")
    prepare.add_argument("--source-package", type=Path, required=True)
    prepare.add_argument("--model-snapshot", type=Path, required=True)
    prepare.add_argument("--output-dir", type=Path, required=True)
    prepare.add_argument("--seed", type=int, required=True)
    prepare.set_defaults(engine_overhead_handler=_prepare_command)

    validate = subparsers.add_parser("validate-mei-overhead", help="offline validate all retained overhead evidence")
    validate.add_argument("--manifest", type=Path, required=True)
    validate.add_argument("--lifecycle-record", type=Path, required=True)
    validate.add_argument("--report-root", type=Path, required=True)
    validate.set_defaults(engine_overhead_handler=_validate_command)


def _prepare_command(args: argparse.Namespace) -> int:
    try:
        from paper1.engine_overhead_prepare import inventory_model_snapshot, prepare_overhead_inputs
        from paper1.engine_overhead_workload import build_overhead_workload

        expected_inventory = inventory_model_snapshot(args.model_snapshot)
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(str(args.model_snapshot), local_files_only=True)
        plan = build_overhead_workload(
            lambda prompt: count_chat_input_tokens(tokenizer, prompt),
            study_id="mei-overhead", seed=args.seed,
        )
        if inventory_model_snapshot(args.model_snapshot) != expected_inventory:
            raise ValueError("model snapshot inventory changed during workload construction")
        prepared = prepare_overhead_inputs(
            plan=plan, source_package=args.source_package, model_snapshot=args.model_snapshot,
            output_dir=args.output_dir,
            patch_path=_PROJECT_ROOT / "experiments/patches/mlx-lm-0.31.3-engine-events.patch",
            runtime_path=_PROJECT_ROOT / "src/paper1/engine_event_runtime.py",
            expected_model_inventory=expected_inventory,
        )
    except Exception:  # noqa: BLE001 - paths and model metadata remain off stdout
        print("MEI overhead preparation status: FAILED")
        print("Reason: strict offline source, model, tokenizer, runtime, or output validation failed")
        return 2
    print("MEI overhead preparation status: PREPARED_NOT_AUTHORIZED")
    print(f"Manifest: {prepared}")
    return 0


def _validate_command(args: argparse.Namespace) -> int:
    staging: Path | None = None
    try:
        preparation = load_overhead_manifest(args.manifest)
        if Path(args.report_root) != Path(preparation.paths["report_root"]):
            raise ValueError("canonical report root differs from manifest")
        staging_root = Path(preparation.paths["staging_root"])
        if staging_root.is_symlink() or not staging_root.is_dir():
            raise ValueError("manifest-authorized staging root is unavailable")
        staging = Path(tempfile.mkdtemp(prefix=".mei-overhead-report-", dir=staging_root))
        staging.rmdir()
        staged = stage_independent_overhead_report(args.manifest, args.lifecycle_record, staging)
        verified = verify_staged_overhead_report(
            staged, manifest_path=args.manifest, lifecycle_record_path=args.lifecycle_record
        )
        published = publish_verified_overhead_report(verified, args.report_root)
    except Exception:  # noqa: BLE001 - only canonical external report retains detailed evidence
        print("MEI overhead validation status: INVALID_EVIDENCE")
        print("Reason: offline aggregate validation or publication failed")
        return 2
    print(f"MEI overhead validation status: {published.status}")
    print(f"Aggregate JSON: {published.json_path}")
    print(f"Aggregate Markdown: {published.markdown_path}")
    for reason in published.reasons:
        print(f"Reason: {reason}")
    return 0 if published.status == "ACCEPTED" else 2


def main(argv: Sequence[str] | None = None) -> int:
    """Small standalone entry point retained for offline command tests."""
    parser = argparse.ArgumentParser(prog="paper1-overhead")
    commands = parser.add_subparsers(dest="command", required=True)
    register_engine_overhead_commands(commands)
    args = parser.parse_args(argv)
    return args.engine_overhead_handler(args)
