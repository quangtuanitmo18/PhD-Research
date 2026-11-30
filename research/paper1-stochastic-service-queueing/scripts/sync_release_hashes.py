#!/usr/bin/env python3
"""Standalone offline maintenance script to synchronize release descriptor hashes.

This script executes the deterministic hash cascade across:
1. Tracked file SHA-256 digests in environment/nvidia/release.json
2. Canonical build_code_sha256 computation
3. docs/decisions/2026-10-16-nvidia-remediation-acceptance.md ledger
4. tests/test_nvidia_remediation_audit.py assertions
5. tests/test_m4_2_adversarial_challenger.py assertions
6. .superpowers/sdd/2026-10-27-t12-independent-release-audit/final-sha256.json

This script is an operational utility intended for manual/offline execution.
It is deliberately NOT a pytest test and must NEVER be executed during test runs.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

# Resolve repository root
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from paper1.nvidia_release import (
    REQUIRED_RELEASE_SOURCE_FILES,
    build_release_descriptor_payload,
    compute_build_code_sha256,
    verify_release_descriptor,
)

# Tests that pin the number of release-tracked files. The tool does not rewrite these counts:
# a re-cut that adds a tracked file must also name it in the release-tracking test, which only a
# person can do. So the tool refuses to run while any count pin differs from the tracked list
# (2026-11-30: the 99-file re-cut left five pins at 98, and they failed only at the full gate).
_FILE_COUNT_PIN = re.compile(
    r'(?:verified_file_count"?\)?|len\(file_digests\)|REQUIRED_RELEASE_SOURCE_FILES\))\s*==\s*(\d+)\b'
)


def file_count_pins(repo_root: Path) -> list[tuple[str, int, int]]:
    """Every literal file-count pin under ``tests/``, as (path, line, pinned count)."""
    pins: list[tuple[str, int, int]] = []
    for path in sorted((repo_root / "tests").rglob("*.py")):
        rel = path.relative_to(repo_root).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for match in _FILE_COUNT_PIN.finditer(line):
                pins.append((rel, lineno, int(match.group(1))))
    return pins


def check_file_count_pins(repo_root: Path, expected: int) -> None:
    """Refuse when no count pin is found or when any count pin differs from ``expected``."""
    pins = file_count_pins(repo_root)
    if not pins:
        raise RuntimeError("no release file-count pin found under tests/; the pin pattern is stale")
    stale = [f"{rel}:{lineno} pins {count}" for rel, lineno, count in pins if count != expected]
    if stale:
        raise RuntimeError(
            f"the release tracks {expected} files but these file-count pins differ; update each one "
            "and name the added files in test_the_release_tracks_*_files_and_the_added_ones_are_named, "
            "then run this tool again (nothing was written): " + "; ".join(stale)
        )


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest().lower()


def _atomic_write_json(path: Path, data: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        delete=False,
    ) as tmp:
        tmp_name = tmp.name
        tmp.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        tmp.flush()
        os.fsync(tmp.fileno())

    try:
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        delete=False,
    ) as tmp:
        tmp_name = tmp.name
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())

    try:
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def sync_release_hashes() -> dict[str, str]:
    rel_path = REPO_ROOT / "environment" / "nvidia" / "release.json"
    handoff_path = REPO_ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    acceptance_path = (
        REPO_ROOT / "docs" / "decisions" / "2026-10-16-nvidia-remediation-acceptance.md"
    )
    audit_test_path = REPO_ROOT / "tests" / "test_nvidia_remediation_audit.py"
    ch2_test_path = REPO_ROOT / "tests" / "test_m4_2_adversarial_challenger.py"
    sdd_sha_path = (
        REPO_ROOT.parent.parent
        / ".superpowers"
        / "sdd"
        / "2026-10-27-t12-independent-release-audit"
        / "final-sha256.json"
    )

    assert rel_path.is_file(), f"Missing release.json at {rel_path}"
    assert handoff_path.is_file(), f"Missing OPERATOR_HANDOFF.md at {handoff_path}"

    # 0. Every file-count pin in the tests must match the tracked list before anything is written.
    check_file_count_pins(REPO_ROOT, len(REQUIRED_RELEASE_SOURCE_FILES))

    rel_data = json.loads(rel_path.read_text(encoding="utf-8"))

    # 1. Update file_digests for all REQUIRED_RELEASE_SOURCE_FILES (87 tracked files, R18)
    new_digests: dict[str, str] = {}
    for f in sorted(REQUIRED_RELEASE_SOURCE_FILES):
        p = REPO_ROOT / f
        assert p.is_file(), f"Missing tracked file: {f}"
        new_digests[f] = _sha256(p)

    rel_data["file_digests"] = new_digests

    fresh_payload = build_release_descriptor_payload(REPO_ROOT)
    rel_data["study_contract"] = fresh_payload["study_contract"]
    rel_data["phase_campaigns"] = fresh_payload["phase_campaigns"]
    # R19/R20: the release-assets-v2 block (manifest path/sha, status, v3 attempt counts) and the
    # phase_campaigns_v3 sibling block are re-derived on every run.
    rel_data["workload_assets_v2"] = fresh_payload["workload_assets_v2"]
    rel_data["phase_campaigns_v3"] = fresh_payload["phase_campaigns_v3"]
    rel_data["phase_campaigns_v4"] = fresh_payload["phase_campaigns_v4"]
    # The pinned upstream identity (vLLM commits, base-image digests, admission patch SHA-256)
    # is re-derived too, so a change of a pinned value in nvidia_release.py or of the patch file
    # reaches the descriptor. The build-status fields of container_image are kept.
    rel_data["upstream_vllm"] = fresh_payload["upstream_vllm"]
    fresh_image = fresh_payload["container_image"]
    kept_image = dict(rel_data.get("container_image") or {})
    for key, value in fresh_image.items():
        if key not in ("built_image_digest", "built_image_digest_status", "qualification_status"):
            kept_image[key] = value
    rel_data["container_image"] = kept_image

    # 2. Recompute canonical build_code_sha256
    new_build_code_sha = compute_build_code_sha256(new_digests)
    rel_data["build_code_sha256"] = new_build_code_sha

    # 3. Write release.json atomically
    _atomic_write_json(rel_path, rel_data)

    # 4. Compute release.json and OPERATOR_HANDOFF.md hashes
    new_release_sha = _sha256(rel_path)
    new_handoff_sha = _sha256(handoff_path)

    # 5. Update docs/decisions/2026-10-16-nvidia-remediation-acceptance.md
    if acceptance_path.is_file():
        acc_text = acceptance_path.read_text(encoding="utf-8")
        acc_text = re.sub(
            r"(\|\s*\*\*Layer-1 Release Descriptor\*\*\s*\|\s*`environment/nvidia/release\.json`\s*\|\s*`)[0-9a-f]{64}(`\s*\|)",
            rf"\g<1>{new_release_sha}\g<2>",
            acc_text,
        )
        # R18: 87 release-tracked files after the v3 configs and release-assets-v2 manifest
        acc_text = re.sub(
            r"(\|\s*\*\*Release Build Code Digest \(`(?:77|81|82|87|92)` tracked files\)\*\*\s*\|\s*`environment/nvidia/release\.json\[\"build_code_sha256\"\]`\s*\|\s*`)[0-9a-f]{64}(`\s*\|)",
            rf"\g<1>{new_build_code_sha}\g<2>",
            acc_text,
        )
        acc_text = re.sub(
            r"(\|\s*\*\*Operator Handoff \(`O01`–`O13` \+ Post-`O13` CPU Boundary\)\*\*\s*\|\s*`environment/nvidia/OPERATOR_HANDOFF\.md`\s*\|\s*`)[0-9a-f]{64}(`\s*\|)",
            rf"\g<1>{new_handoff_sha}\g<2>",
            acc_text,
        )
        _atomic_write_text(acceptance_path, acc_text)

    # 6. Update tests/test_nvidia_remediation_audit.py
    if audit_test_path.is_file():
        audit_text = audit_test_path.read_text(encoding="utf-8")
        audit_text = re.sub(
            r'(_sha256_file\(release_json_path\)\s*==\s*")[0-9a-f]{64}(")',
            rf"\g<1>{new_release_sha}\g<2>",
            audit_text,
        )
        audit_text = re.sub(
            r'(report\.build_code_sha256\s*==\s*")[0-9a-f]{64}(")',
            rf"\g<1>{new_build_code_sha}\g<2>",
            audit_text,
        )
        audit_text = re.sub(
            r'(for required_digest in \(\s*")[0-9a-f]{64}(",\s*")[0-9a-f]{64}(",\s*")[0-9a-f]{64}(")',
            rf"\g<1>{new_release_sha}\g<2>{new_build_code_sha}\g<3>{new_handoff_sha}\g<4>",
            audit_text,
        )

        for mod_path in (
            "tests/test_nvidia_calibration.py",
            "tests/test_nvidia_campaign.py",
            "tests/test_nvidia_qualification.py",
            "tests/test_nvidia_operator_workflow.py",
            "tests/test_nvidia_runtime.py",
        ):
            full_p = REPO_ROOT / mod_path
            if full_p.is_file():
                tree = ast.parse(full_p.read_text(encoding="utf-8"))
                count = len([
                    n
                    for n in ast.walk(tree)
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and n.name.startswith("test_")
                ])
                mod_sha = _sha256(full_p)

                pat_cnt = re.compile(rf'"{re.escape(mod_path)}":\s*\d+')
                audit_text = pat_cnt.sub(f'"{mod_path}": {count}', audit_text)

                pat_sha = re.compile(rf'"{re.escape(mod_path)}":\s*"[0-9a-f]{{64}}"')
                audit_text = pat_sha.sub(f'"{mod_path}": "{mod_sha}"', audit_text)

        _atomic_write_text(audit_test_path, audit_text)

    # 7. Update tests/test_m4_2_adversarial_challenger.py
    if ch2_test_path.is_file():
        ch2_text = ch2_test_path.read_text(encoding="utf-8")
        ch2_text = re.sub(
            r'(payload\.get\("build_code_sha256"\)\s*==\s*")[0-9a-f]{64}(")',
            rf"\g<1>{new_build_code_sha}\g<2>",
            ch2_text,
        )
        ch2_text = re.sub(
            r'(payload\.get\("release_descriptor_sha256"\)\s*==\s*")[0-9a-f]{64}(")',
            rf"\g<1>{new_release_sha}\g<2>",
            ch2_text,
        )
        ch2_text = re.sub(
            r'(pinned_release_sha\s*=\s*")[0-9a-f]{64}(")',
            rf"\g<1>{new_release_sha}\g<2>",
            ch2_text,
        )
        ch2_text = re.sub(
            r'(pinned_build_sha\s*=\s*")[0-9a-f]{64}(")',
            rf"\g<1>{new_build_code_sha}\g<2>",
            ch2_text,
        )
        ch2_text = re.sub(
            r'(pinned_handoff_sha\s*=\s*")[0-9a-f]{64}(")',
            rf"\g<1>{new_handoff_sha}\g<2>",
            ch2_text,
        )
        _atomic_write_text(ch2_test_path, ch2_text)

    # 8. Compute hashes of acceptance.md and audit test
    new_acceptance_sha = _sha256(acceptance_path)
    new_audit_sha = _sha256(audit_test_path)

    # 9. Synchronize .superpowers/sdd/2026-10-27-t12-independent-release-audit/final-sha256.json
    if sdd_sha_path.is_file():
        sdd_data = json.loads(sdd_sha_path.read_text(encoding="utf-8"))
        if "core_read_only_files" in sdd_data:
            sdd_data["core_read_only_files"]["environment/nvidia/release.json"] = new_release_sha
        if "t12_modified_and_created_files" in sdd_data:
            sdd_data["t12_modified_and_created_files"]["environment/nvidia/release.json"] = new_release_sha
            sdd_data["t12_modified_and_created_files"]["environment/nvidia/OPERATOR_HANDOFF.md"] = new_handoff_sha
            sdd_data["t12_modified_and_created_files"]["docs/decisions/2026-10-16-nvidia-remediation-acceptance.md"] = new_acceptance_sha
            sdd_data["t12_modified_and_created_files"]["tests/test_nvidia_remediation_audit.py"] = new_audit_sha

        _atomic_write_json(sdd_sha_path, sdd_data)

    # 10. Verify release descriptor self-check
    report = verify_release_descriptor(rel_path, repo_root=REPO_ROOT)
    assert report.descriptor_verified is True, f"Release descriptor verification failed: {report.errors}"
    assert report.build_code_sha256 == new_build_code_sha
    assert report.verified_file_count == len(REQUIRED_RELEASE_SOURCE_FILES)
    assert len(report.errors) == 0
    assert len(report.missing_files) == 0
    assert len(report.mismatched_files) == 0

    return {
        "build_code_sha256": new_build_code_sha,
        "release_json_sha256": new_release_sha,
        "operator_handoff_sha256": new_handoff_sha,
        "acceptance_sha256": new_acceptance_sha,
        "audit_test_sha256": new_audit_sha,
    }


if __name__ == "__main__":
    result = sync_release_hashes()
    print("Hash synchronization cascade completed successfully:")
    for k, v in result.items():
        print(f"  {k}: {v}")
