"""Admission patch well-formedness and the vLLM image identity checks (decisions of 2026-11-16).

The patch once had a hunk with three leading and two trailing context lines: BSD ``patch`` on
macOS applied it, GNU patch with fuzz 0 (the Dockerfile's command, in the image) refused it.
Patch dry-runs are validated with GNU patch inside the image, never with macOS patch; this test
keeps the structural cause from coming back.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from paper1.nvidia_release import (
    PINNED_PATCH_RELPATH,
    PINNED_UPSTREAM_VLLM_RELPATH,
    PINNED_VLLM_IMAGE_BUILD_COMMIT,
    PINNED_VLLM_IMAGE_COMMIT_ID,
    PINNED_VLLM_SHIPPED_PACKAGE_FILES,
    verify_dockerfile_contract,
)
from paper1.vllm_admission import PINNED_VLLM_COMMIT

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / PINNED_PATCH_RELPATH
DOCKERFILE = ROOT / "environment" / "nvidia" / "Dockerfile"
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _hunks(text: str) -> list[tuple[str, int, list[str]]]:
    """(target, old start, body) per hunk. The body is delimited by the header's line counts;
    an empty line inside a hunk is a blank context line whose leading space was stripped."""
    hunks: list[tuple[str, int, list[str]]] = []
    lines = text.splitlines()
    target, index = "", 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if line.startswith("+++ "):
            target = line[4:]
            continue
        match = HUNK.match(line)
        if not match:
            continue
        old_left, new_left = int(match.group(2) or 1), int(match.group(4) or 1)
        body: list[str] = []
        while old_left or new_left:
            raw = lines[index] or " "
            index += 1
            kind = raw[0]
            assert kind in " +-", (target, raw)
            old_left -= kind in " -"
            new_left -= kind in " +"
            body.append(raw)
        assert old_left == new_left == 0, target
        hunks.append((target, int(match.group(1)), body))
    return hunks


def test_every_hunk_has_equal_leading_and_trailing_context() -> None:
    hunks = _hunks(PATCH.read_text(encoding="utf-8"))
    assert len(hunks) == 9
    for target, _start, body in hunks:
        kinds = [line[0] for line in body]
        leading = next(i for i, k in enumerate(kinds) if k != " ")
        trailing = next(i for i, k in enumerate(reversed(kinds)) if k != " ")
        assert leading == trailing == 3, (target, leading, trailing)


def test_patch_only_adds_lines_and_every_context_line_matches_the_shipped_source() -> None:
    """Strict placement, as GNU patch with fuzz 0 and no offset: every context line equals the
    shipped source at the hunk's own position."""
    source_root = ROOT / PINNED_UPSTREAM_VLLM_RELPATH
    for target, start, body in _hunks(PATCH.read_text(encoding="utf-8")):
        assert not [line for line in body if line[0] == "-"], target
        source = (source_root / target.removeprefix("b/")).read_text(encoding="utf-8").splitlines()
        at = start - 1
        for line in body:
            if line[0] == " ":
                assert source[at] == line[1:], (target, at + 1)
                at += 1


def test_shipped_source_manifest_matches_the_files_the_dockerfile_compares() -> None:
    manifest = json.loads((ROOT / PINNED_UPSTREAM_VLLM_RELPATH / "manifest.json").read_text())
    assert manifest["commit"] == PINNED_VLLM_COMMIT
    package_files = [f for f in manifest["files"] if f["path"].startswith("vllm/")]
    assert len(package_files) == PINNED_VLLM_SHIPPED_PACKAGE_FILES == 24
    for entry in package_files:
        data = (ROOT / PINNED_UPSTREAM_VLLM_RELPATH / entry["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], entry["path"]


def test_dockerfile_checks_the_image_commit_and_the_shipped_files_before_patching(tmp_path) -> None:
    assert PINNED_VLLM_IMAGE_COMMIT_ID == "g" + PINNED_VLLM_IMAGE_BUILD_COMMIT[:9]
    assert PINNED_VLLM_IMAGE_BUILD_COMMIT != PINNED_VLLM_COMMIT
    text = DOCKERFILE.read_text(encoding="utf-8")
    ok, errors = verify_dockerfile_contract(DOCKERFILE)
    assert not [e for e in errors if "VLLM_IMAGE" in e or "SOURCE_IDENTITY" in e or "IDENTITY_CHECK" in e]
    cases = {
        "DOCKERFILE_MISSING_VLLM_IMAGE_COMMIT_CHECK": text.replace('== "gdd10e03f9"', '== "g000000000"'),
        "DOCKERFILE_MISSING_VLLM_SOURCE_IDENTITY_CHECK": text.replace("assert not bad, bad", "print(bad)"),
    }
    for expected, body in cases.items():
        altered = tmp_path / expected
        altered.write_text(body, encoding="utf-8")
        ok, errors = verify_dockerfile_contract(altered)
        assert not ok and expected in errors, expected


def test_pipefail_steps_run_under_bash(tmp_path) -> None:
    """The first real build stopped at `RUN set -euo pipefail` under /bin/sh (dash)."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    shell = 'SHELL ["/bin/bash", "-c"]'
    assert text.index(shell) < text.index("RUN set -euo pipefail")
    ok, errors = verify_dockerfile_contract(DOCKERFILE)
    assert ok, errors
    altered = tmp_path / "Dockerfile"
    altered.write_text(text.replace(shell, ""), encoding="utf-8")
    ok, errors = verify_dockerfile_contract(altered)
    assert not ok and "DOCKERFILE_PIPEFAIL_WITHOUT_BASH_SHELL" in errors

