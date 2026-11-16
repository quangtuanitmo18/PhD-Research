"""Pass-1 evidence (2026-11-16): audit of the real label-free slice and the +/-3-point mark
check of the named CAP-CAL sources on asset trees built from it.

Run from the project directory with the workload environment (transformers on the host is used
only for the exact-fit recount of the audit and to validate the tokenizer snapshots of the
build; bin membership uses the engine lengths):

    PYTHONPATH=src:. .venv-workload/bin/python docs/evidence/label-free-slice-pass1-2026-11/run_audit_and_mark_check.py <build dir>

``<build dir>`` holds ``slice-v4-label-free/`` and ``recount/run1/`` (outside the repository).
Prints and writes counts only; no prompt id or text.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

from analysis.workload.audit_slice import audit_slice
from analysis.workload.pool_build import qwen_count_tokens
from paper1 import nvidia_commands as cmds
from paper1.nvidia_calibration import select_cap_cal_prompt_pool_label_free
from paper1.nvidia_contract import load_campaign
from paper1.nvidia_workload import AssetBuildConfig, build_assets, load_workload_bundles_from_dir

HERE = Path(__file__).resolve().parent
SNAPSHOT = Path("inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer")
SNAPSHOTS = {
    "main7b": SNAPSHOT,
    "external3b": Path("inputs/upstream/qwen2.5-3b-instruct-aa8e7253-tokenizer"),
}


def main(build_dir: Path) -> int:
    slice_dir = build_dir / "slice-v4-label-free"
    recount = build_dir / "recount" / "run1"
    if (HERE / "audit" / "report.json").is_file():
        # The audit bundle is write-once; a second run only repeats the mark check.
        report = json.loads((HERE / "audit" / "report.json").read_text(encoding="utf-8"))
    else:
        report = audit_slice(
            slice_dir,
            Path("data/processed/pool-v1/partitions"),
            Path("data/interim/pool-v1/pool.parquet"),
            Path("data/interim/pool-v1/clusters.parquet"),
            qwen_count_tokens(SNAPSHOT),
            HERE / "audit",
            count_tokens_id=f"host transformers, qwen chat template, snapshot {SNAPSHOT}",
            allow_unanchored=True,
            engine_lengths_path=recount / "engine-lengths.jsonl",
            recount_manifest_path=recount / "recount-pool-manifest.json",
        )
    print("audit passed:", report["passed"], "failures:", report["failures"])

    results = {}
    for name, model in (("dev", "main7b"), ("dev-3b", "external3b")):
        campaign_id = f"nvidia-campaign-v4-{name}"
        config_path = Path("configs") / f"{campaign_id}.toml"
        campaign = load_campaign(config_path)
        work = Path(tempfile.mkdtemp(prefix=f"p1-markcheck-{name}-", dir=build_dir))
        try:
            tree = work / "assets"
            build_assets(
                AssetBuildConfig(
                    campaign=campaign,
                    source_root=Path.cwd(),
                    source_allowlist=("pyproject.toml", "uv.lock", config_path.as_posix()),
                    tokenizer_label="qwen2.5-local-tokenizer-v1",
                    slice_dir=slice_dir,
                ),
                cmds._snapshot_paths_from_dirs(campaign, SNAPSHOTS, None),
                tree,
            )
            bundles = load_workload_bundles_from_dir(tree)
            _pool, fingerprint = select_cap_cal_prompt_pool_label_free(
                bundles, model, campaign_id=campaign_id, bank_split=cmds._load_bank_split(tree)
            )
            manifest = json.loads((tree / "manifest.json").read_text(encoding="utf-8"))
            results[campaign_id] = {
                "model": model,
                "source_ref": fingerprint["source_ref"],
                "rejected_sources": [r["source_ref"] for r in fingerprint["rejected_sources"]],
                "mark_share_check": fingerprint["mark_share_check"],
                "prompt_pool_sha256": fingerprint["prompt_pool_sha256"],
                "asset_manifest": {
                    key: manifest[key]
                    for key in ("schema_version", "slice_mode", "empty_bins", "attempt_counts",
                                "prompt_bank_v2_sha256", "slice_bindings", "tokenizer_validation")
                },
                "bank_rows": sum(1 for _ in (tree / "workloads" / "prompt-bank-v2.jsonl").open()),
            }
        finally:
            shutil.rmtree(work, ignore_errors=True)
    (HERE / "mark-check.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: {"source_ref": v["source_ref"], "check": v["mark_share_check"]}
                      for k, v in results.items()}, indent=1))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
