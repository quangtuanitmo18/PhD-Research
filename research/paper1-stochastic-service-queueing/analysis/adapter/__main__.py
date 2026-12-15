"""CLI of the v3 adapter: ``schedule-hashes``, ``model-rows``, ``final-bundles``.

Every subcommand checks, before reading any run: the asset manifest SHA-256 against the value
given from the release descriptor (C10), and (for runs) the campaign's COPY_VERIFIED receipt.
Outputs go to a new directory (refused if it exists) with ``manifest.json`` listing input hashes,
code state and argv. ``final-bundles`` verifies the frozen model bundle before opening
``sealed-final/`` (guardrail 7).
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from analysis.adapter.common import canonical_bytes, load_scenario_freeze, run_plans, sha256_file

CODE_PATHS: Final = ("analysis/adapter", "analysis/preregistered")


def _code_state(repo_root: Path) -> dict[str, Any]:
    from analysis.workload.provenance import code_state

    state = code_state(repo_root, CODE_PATHS)
    if state["dirty"]:
        raise RuntimeError(f"code paths {list(CODE_PATHS)} are dirty; commit before running")
    return state


def _check_assets(asset_root: Path, expected: str) -> str:
    actual = sha256_file(Path(asset_root) / "manifest.json")
    if actual != expected:
        raise ValueError(f"asset manifest SHA-256 {actual} is not the expected {expected} (C10)")
    return actual


def _campaign_id(config: Path) -> str:
    with Path(config).open("rb") as handle:
        return str(tomllib.load(handle)["campaign_id"])


def _refuse_existing(out: Path) -> None:
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"{out} exists; adapter outputs are written once")


def _new_dir(out: Path) -> Path:
    out = Path(out)
    _refuse_existing(out)
    out.mkdir(parents=True)
    return out


def _write(path: Path, data: bytes) -> str:
    from paper1.nvidia_raw_evidence import write_once

    return write_once(path, data)


def cmd_schedule_hashes(args: argparse.Namespace) -> dict[str, Any]:
    from analysis.adapter.schedule import final_schedule_hashes
    from analysis.preregistered.campaign_rows import inventory_rows

    state = _code_state(args.repo_root)
    asset_sha = _check_assets(args.asset_root, args.expected_asset_manifest_sha256)
    plans = run_plans(args.campaign_config)
    splits = tuple(args.splits)
    ids = [rid for rid, p in plans.items() if getattr(p.split, "value", p.split) in splits]
    by_run, _ = inventory_rows(args.asset_root, ids)
    hashes = final_schedule_hashes(plans, by_run, load_scenario_freeze(args.campaign), splits=splits,
                                   open_loop_only=(splits == ("SELECTION",)))
    out = _new_dir(args.out)
    body = {"final_schedule_sha256_by_run": hashes, "splits": list(splits)}
    sha = _write(out / "final-schedule-hashes.json", canonical_bytes(body))
    manifest = {"outputs": {"final-schedule-hashes.json": sha}, "asset_manifest_sha256": asset_sha,
                "scenario_freeze_sha256": sha256_file(Path(args.campaign) / "qualification" / "scenario-freeze.json"),
                "campaign_config_sha256": sha256_file(args.campaign_config), "code_state": state,
                "argv": args.argv}
    _write(out / "manifest.json", canonical_bytes(manifest))
    return manifest


def cmd_model_rows(args: argparse.Namespace) -> dict[str, Any]:
    from analysis.adapter.model_rows import model_rows, split_sha256
    from analysis.preregistered.campaign_rows import check_receipt

    state = _code_state(args.repo_root)
    asset_sha = _check_assets(args.asset_root, args.expected_asset_manifest_sha256)
    receipt_sha = check_receipt(args.receipt, args.campaign, _campaign_id(args.campaign_config))
    plans = run_plans(args.campaign_config)
    out = _new_dir(args.out)
    outputs, reports = {}, {}
    for split in args.splits:
        rows, report = model_rows(args.campaign, args.asset_root, splits=[split], plans=plans)
        name = f"rows-{split.lower()}.jsonl"
        outputs[name] = _write(out / name, b"".join(canonical_bytes(r) for r in rows))
        reports[split] = {**report, "split_sha256": split_sha256(rows)}
    manifest = {"outputs": outputs, "reports": reports, "asset_manifest_sha256": asset_sha,
                "receipt_sha256": receipt_sha, "campaign_config_sha256": sha256_file(args.campaign_config),
                "code_state": state, "argv": args.argv}
    _write(out / "manifest.json", canonical_bytes(manifest))
    return manifest


def cmd_final_bundles(args: argparse.Namespace) -> dict[str, Any]:
    from analysis.adapter.final_bundles import final_bundles
    from analysis.preregistered.campaign_rows import (
        V4_CAMPAIGN_PREFIX,
        FrozenBinding,
        check_receipt,
        open_final_gate,
        open_sealed_final_gate,
    )
    from analysis.preregistered.sealed_final import opening_log_path

    _refuse_existing(args.out)  # before the gate: a refused --out never consumes an opening
    state = _code_state(args.repo_root)
    asset_sha = _check_assets(args.asset_root, args.expected_asset_manifest_sha256)
    campaign_id = _campaign_id(args.campaign_config)
    receipt_sha = check_receipt(args.receipt, args.campaign, campaign_id)
    if campaign_id.startswith(V4_CAMPAIGN_PREFIX):
        # v4 FINAL opens only through the sealed gate (sample-size record §6A.3)
        if args.opening_log is None:
            raise ValueError("a v4 FINAL opening needs --opening-log (sample-size record §6A.3)")
        fixed_log = opening_log_path(args.campaign, campaign_id)
        if Path(args.opening_log).resolve() != fixed_log:
            raise ValueError(f"--opening-log must be {fixed_log} (one fixed log per campaign, record §6A.3)")
        three = (args.frozen_manifest_3b, args.freeze_receipt_3b, args.expected_freeze_receipt_3b_sha256)
        if any(x is not None for x in three) and not all(x is not None for x in three):
            raise ValueError("--frozen-manifest-3b, --freeze-receipt-3b and --expected-freeze-receipt-3b-sha256 go together")
        external3b = None if three[0] is None else FrozenBinding(Path(three[0]), Path(three[1]), str(three[2]))
        gate = open_sealed_final_gate(
            args.campaign, copy_receipt=args.receipt, freeze=load_scenario_freeze(args.campaign),
            main7b=FrozenBinding(Path(args.frozen_manifest), Path(args.freeze_receipt),
                                 args.expected_freeze_receipt_sha256),
            external3b=external3b, external3b_not_frozen=args.external3b_not_frozen,
            opening_log=args.opening_log, reopen_reason=args.reopen_reason)
    else:
        gate = open_final_gate(args.frozen_manifest, args.freeze_receipt,
                               expected_receipt_sha256=args.expected_freeze_receipt_sha256)
    plans = run_plans(args.campaign_config)
    bundles, report = final_bundles(args.campaign, args.asset_root, gate=gate, plans=plans,
                                    freeze=load_scenario_freeze(args.campaign),
                                    allow_excluded_runs=args.allow_excluded_runs)
    out = _new_dir(args.out)
    by_stage: dict[str, list[dict[str, Any]]] = {}
    for b in bundles:
        by_stage.setdefault(b["stage"].lower(), []).append(b)
    outputs = {}
    for stage, items in sorted(by_stage.items()):
        name = f"final/{stage}-final.json"
        data = (json.dumps(items, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
        outputs[name] = _write(out / name, data)
    manifest = {"outputs": outputs, "report": report, "asset_manifest_sha256": asset_sha,
                "scenario_freeze_sha256": sha256_file(Path(args.campaign) / "qualification" / "scenario-freeze.json"),
                "receipt_sha256": receipt_sha, "campaign_config_sha256": sha256_file(args.campaign_config),
                "code_state": state, "argv": args.argv}
    _write(out / "manifest.json", canonical_bytes(manifest))
    return manifest


def _parser() -> argparse.ArgumentParser:
    """The CLI parser (the operator-sheet test parses the sheet's ``schedule-hashes`` line with it; round-19 item
    68)."""
    parser = argparse.ArgumentParser(prog="python -m analysis.adapter")
    sub = parser.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    for flag in ("--campaign", "--asset-root", "--campaign-config", "--repo-root", "--out"):
        common.add_argument(flag, type=Path, required=True)
    common.add_argument("--expected-asset-manifest-sha256", required=True)
    h = sub.add_parser("schedule-hashes", parents=[common])
    h.add_argument("--splits", nargs="+", choices=["SELECTION", "FINAL"], default=["FINAL"])
    m = sub.add_parser("model-rows", parents=[common])
    m.add_argument("--receipt", type=Path, required=True)
    m.add_argument("--splits", nargs="+", choices=["TRAIN", "SELECTION"], required=True)
    f = sub.add_parser("final-bundles", parents=[common])
    f.add_argument("--receipt", type=Path, required=True)
    f.add_argument("--frozen-manifest", type=Path, required=True)
    f.add_argument("--freeze-receipt", type=Path, required=True)
    f.add_argument("--expected-freeze-receipt-sha256", required=True)
    f.add_argument("--allow-excluded-runs", action="store_true")
    f.add_argument("--frozen-manifest-3b", type=Path)
    f.add_argument("--freeze-receipt-3b", type=Path)
    f.add_argument("--expected-freeze-receipt-3b-sha256")
    f.add_argument("--external3b-not-frozen", action="store_true")
    f.add_argument("--opening-log", type=Path)  # required for a v4 config
    f.add_argument("--reopen-reason")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = _parser().parse_args(argv)
    args.argv = argv
    handler = {"schedule-hashes": cmd_schedule_hashes, "model-rows": cmd_model_rows,
               "final-bundles": cmd_final_bundles}[args.cmd]
    try:
        manifest = handler(args)
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError, KeyError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(manifest.get("outputs", {}), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
