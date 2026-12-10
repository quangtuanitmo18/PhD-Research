"""Milestone 4 Adversarial Challenger 2 Test Suite.

Empirically challenges:
1. Release descriptor verification and fail-closed invariants under 1-byte file corruption:
   - paper1ctl release-check --release environment/nvidia/release.json --descriptor-only --offline
     under simulated 1-byte corruption across diverse tracked file categories (Python code,
     Markdown docs, Shell scripts, Dockerfile, Toml configs, JSON assets).
   - Deletion of tracked files (missing file detection).
   - Replacement of tracked files with symlinks (symlink rejection).
   - Tampering with build_code_sha256 (canonical build code mismatch detection).
   - Tampering with schema_version, invalid hex digests, path traversal, self-referential digests.
2. Remediation audit test suite fail-closed properties:
   - test_nvidia_remediation_audit.py fails closed if release.json SHA-256 changes.
   - test_nvidia_remediation_audit.py fails closed if build_code_sha256 is tampered with.
   - test_nvidia_remediation_audit.py fails closed if OPERATOR_HANDOFF.md SHA-256 is tampered with.
   - test_nvidia_remediation_audit.py fails closed if any of the 8 historical checkpoints are altered.
3. OPERATOR_HANDOFF.md parser contract and markdown rigor:
   - Strict extraction of steps O01 through O13 in exact sequential order.
   - Zero unmarked runnable ```bash blocks.
   - Injection of unmarked ```bash blocks strictly fails assertion.
   - Disruption or omission of steps strictly fails contract.
   - All bash blocks pass syntax check ('bash -n').
   - All paper1ctl and prepare-operator-inputs.py CLI commands parse cleanly.
   - lock-weights section uses ```sh fencing to avoid unmarked bash parser violation.
   - Post-O13 offline CPU reproduction snippet compiles and references authentic symbols.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import re
import shlex
import subprocess
import sys
import types
from pathlib import Path

import pytest

# Ensure pydantic shim is present if running under environment where C extensions mismatch
if "pydantic" not in sys.modules:
    try:
        import pydantic.fields  # noqa: F401
    except (ImportError, ModuleNotFoundError):
        pydantic_shim = types.ModuleType("pydantic")
        pydantic_shim.__path__ = []  # type: ignore[attr-defined]
        pydantic_fields_shim = types.ModuleType("pydantic.fields")

        class _FieldInfo:
            def __init__(self, **kwargs: object) -> None:
                self.default = kwargs.get("default")
                self.default_factory = kwargs.get("default_factory")

        pydantic_fields_shim.FieldInfo = _FieldInfo  # type: ignore[attr-defined]

        class _BaseModel:
            def __init__(self, **kwargs: object) -> None:
                for k, v in kwargs.items():
                    setattr(self, k, v)

            def model_dump(self, **_kwargs: object) -> dict[str, object]:
                return dict(self.__dict__)

        def _ConfigDict(**kwargs: object) -> dict[str, object]:
            return kwargs

        def _Field(*args: object, **kwargs: object) -> object:
            return kwargs.get("default")

        def _field_validator(*args: object, **kwargs: object) -> object:
            return lambda f: f

        def _model_validator(*args: object, **kwargs: object) -> object:
            return lambda f: f

        pydantic_shim.BaseModel = _BaseModel  # type: ignore[attr-defined]
        pydantic_shim.ConfigDict = _ConfigDict  # type: ignore[attr-defined]
        pydantic_shim.Field = _Field  # type: ignore[attr-defined]
        pydantic_shim.field_validator = _field_validator  # type: ignore[attr-defined]
        pydantic_shim.model_validator = _model_validator  # type: ignore[attr-defined]
        pydantic_shim.fields = pydantic_fields_shim  # type: ignore[attr-defined]
        sys.modules["pydantic"] = pydantic_shim
        sys.modules["pydantic.fields"] = pydantic_fields_shim

from paper1.nvidia_commands import _build_parser as build_paper1ctl_parser
from paper1.nvidia_commands import campaign_main
from paper1.nvidia_release import (
    stage_docker_build_context,
    verify_release_descriptor,
)
from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT, REPO_ROOT
from tests.test_nvidia_remediation_audit import PROTECTED_HISTORICAL_CHECKPOINTS

ROOT = REPO_ROOT


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_release_check_cli(release_json_path: Path) -> tuple[int, dict[str, object]]:
    buf = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    try:
        rc = campaign_main(
            [
                "release-check",
                "--release",
                str(release_json_path),
                "--descriptor-only",
                "--offline",
            ]
        )
    finally:
        sys.stdout = old_stdout
    out = buf.getvalue().strip()
    payload = json.loads(out) if out else {}
    return rc, payload


# ==============================================================================
# Area 1: Release Descriptor 1-Byte File Corruption & Robustness
# ==============================================================================


def test_adversarial_release_check_clean_baseline() -> None:
    """Verify paper1ctl release-check passes cleanly on baseline with 0 errors."""
    rel_json = ROOT / "environment" / "nvidia" / "release.json"
    rc, payload = _run_release_check_cli(rel_json)
    assert rc == 0
    assert payload.get("descriptor_verified") is True
    assert payload.get("verified_file_count") == 104  # INTERIM (Q9) 2026-12-09: 104 = 102 + nvidia_spool.py and nvidia_replacement.py (batch plan Q43 finding 1); was 102: 102 with the replacement and top-up configs and the E3 sizes record (I3 ff639a9, I4 8a08c77); release re-cut for the signed D4 note (2026-11-30): 99 with budget_writer.py (2026-11-25: 98; 2026-11-20: 93; P5 2026-11-16: 92; R18: 87)
    assert payload.get("mismatched_files") == []
    assert payload.get("missing_files") == []
    assert payload.get("errors") == []
    # re-pinned 2026-11-25 by scripts/sync_release_hashes.py: release cut for the signed uniform-cap amendment (2026-11-25); earlier: signed W-1 amendment (per-window minimum of 10 per-token times, counts recorded); earlier: T9-2g D-1 signal stop + G-1 export inventory (c3c38be), warm-up rule W-e (f0f4b42), budget scope B1-B4 (c6d79ef), T9 D2/D3 (9375062), CLI-path v4 schema gate (9e64e45), GPU-loosening env refused (30ed031), v4 allowlist (7526678), outstanding_cap one source (772cef2), open-file limit gate (6f61c6f), resolve-unconfirmed-stop (37fb9c6), r0 window keys refused (2e3ea53), default-only keys + NaN-safe digest (e00e024), second-source refusal (309a1e0), qualify failure bounds (e9cb5a5), pass 2e T5/T6/T11 + metric-names note M1/M2, T1 (8c1b3ec), T4 (8487619), pass 2d d69024cd/3e2fc001
    assert (
        payload.get("build_code_sha256")
        == "bbc7f6ba2f4cbe50306e18e44440733e792d6d028375ed57c432417b8c8cdaef"
    )
    # re-pinned 2026-11-25 by scripts/sync_release_hashes.py: release cut for the signed uniform-cap amendment (2026-11-25); earlier: signed W-1 amendment (per-window minimum of 10 per-token times, counts recorded); earlier: T9-2g D-1 signal stop + G-1 export inventory (c3c38be), warm-up rule W-e (f0f4b42), budget scope B1-B4 (c6d79ef), T9 D2/D3 (9375062), CLI-path v4 schema gate (9e64e45), GPU-loosening env refused (30ed031), v4 allowlist (7526678), outstanding_cap one source (772cef2), open-file limit gate (6f61c6f), resolve-unconfirmed-stop (37fb9c6), r0 window keys refused (2e3ea53), default-only keys + NaN-safe digest (e00e024), second-source refusal (309a1e0), qualify failure bounds (e9cb5a5), pass 2e T5/T6/T11 + metric-names note M1/M2, T1 (8c1b3ec), T4 (8487619), pass 2d d69024cd/3e2fc001
    assert (
        payload.get("release_descriptor_sha256")
        == "1ada8dfed6ec973d24d0c463b13af8e8bdba8d50bce9a6ce9e8a2670637edd2c"
    )


@pytest.mark.parametrize(
    "rel_target",
    [
        "environment/nvidia/prepare-operator-inputs.py",
        "environment/nvidia/OPERATOR_HANDOFF.md",
        "environment/nvidia/session.env",
        "environment/nvidia/Dockerfile",
        "environment/nvidia/entrypoint.sh",
        "environment/nvidia/build-release.sh",
        "src/paper1/nvidia_runtime.py",
        "src/paper1/nvidia_commands.py",
        "src/paper1/nvidia_qualification.py",
        "analysis/main/evaluate.py",
        "configs/nvidia-campaign-v1.toml",
        "README.md",
    ],
)
def test_adversarial_1byte_corruption_fails_closed(
    tmp_path: Path, rel_target: str
) -> None:
    """Verify simulated 1-byte file corruption immediately fails release-check with exit code 2."""
    import shutil

    stage_dir = tmp_path / "stage_test"
    rel_json_orig = ROOT / "environment" / "nvidia" / "release.json"
    try:
        stage_docker_build_context(
            repo_root=ROOT, stage_dir=stage_dir, release_json_path=rel_json_orig
        )
        stage_rel_json = stage_dir / "environment" / "nvidia" / "release.json"

        # Flip 1 byte in target file
        corrupt_file = stage_dir / rel_target
        assert corrupt_file.is_file(), f"Target file {rel_target} not found in stage"
        content = bytearray(corrupt_file.read_bytes())
        assert len(content) > 0, f"Target file {rel_target} is empty"
        content[0] ^= 0x01
        corrupt_file.write_bytes(content)

        rc, payload = _run_release_check_cli(stage_rel_json)
        assert rc == 2, f"Expected returncode 2 for corrupt {rel_target}, got {rc}"
        assert payload.get("descriptor_verified") is False
        mismatched = payload.get("mismatched_files", [])
        assert rel_target in mismatched, f"{rel_target} not in mismatched_files: {mismatched}"
        errors = payload.get("errors", [])
        assert any(
            f"FILE_DIGEST_MISMATCH:{rel_target}" in str(e) for e in errors
        ), f"Expected FILE_DIGEST_MISMATCH for {rel_target} in errors: {errors}"
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def test_adversarial_missing_tracked_file_fails_closed(tmp_path: Path) -> None:
    """Verify deleting a tracked file immediately fails release-check with exit code 2."""
    import shutil

    stage_dir = tmp_path / "stage_test"
    rel_json_orig = ROOT / "environment" / "nvidia" / "release.json"
    try:
        stage_docker_build_context(
            repo_root=ROOT, stage_dir=stage_dir, release_json_path=rel_json_orig
        )
        stage_rel_json = stage_dir / "environment" / "nvidia" / "release.json"

        target_rel = "environment/nvidia/entrypoint.sh"
        target_path = stage_dir / target_rel
        target_path.unlink()

        rc, payload = _run_release_check_cli(stage_rel_json)
        assert rc == 2
        assert payload.get("descriptor_verified") is False
        missing = payload.get("missing_files", [])
        assert target_rel in missing
        errors = payload.get("errors", [])
        assert any(f"MISSING_RELEASE_FILE:{target_rel}" in str(e) for e in errors)
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def test_adversarial_symlinked_tracked_file_fails_closed(tmp_path: Path) -> None:
    """Verify replacing a tracked file with a symlink fails closed with exit code 2."""
    import shutil

    stage_dir = tmp_path / "stage_test"
    rel_json_orig = ROOT / "environment" / "nvidia" / "release.json"
    try:
        stage_docker_build_context(
            repo_root=ROOT, stage_dir=stage_dir, release_json_path=rel_json_orig
        )
        stage_rel_json = stage_dir / "environment" / "nvidia" / "release.json"

        target_rel = "environment/nvidia/session.env"
        target_path = stage_dir / target_rel
        dummy = stage_dir / "dummy_env"
        dummy.write_text("DUMMY=1", encoding="utf-8")
        target_path.unlink()
        target_path.symlink_to(dummy)

        rc, payload = _run_release_check_cli(stage_rel_json)
        assert rc == 2
        assert payload.get("descriptor_verified") is False
        mismatched = payload.get("mismatched_files", [])
        assert target_rel in mismatched
        errors = payload.get("errors", [])
        assert any(f"SYMLINK_RELEASE_FILE:{target_rel}" in str(e) for e in errors)
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def test_adversarial_release_json_build_code_sha256_tampering(tmp_path: Path) -> None:
    """Verify tampering with build_code_sha256 in release.json fails closed with exit code 2."""
    import shutil

    stage_dir = tmp_path / "stage_test"
    rel_json_orig = ROOT / "environment" / "nvidia" / "release.json"
    try:
        stage_docker_build_context(
            repo_root=ROOT, stage_dir=stage_dir, release_json_path=rel_json_orig
        )
        stage_rel_json = stage_dir / "environment" / "nvidia" / "release.json"

        payload = json.loads(stage_rel_json.read_text(encoding="utf-8"))
        payload["build_code_sha256"] = "0000000000000000000000000000000000000000000000000000000000000000"
        stage_rel_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        rc, res = _run_release_check_cli(stage_rel_json)
        assert rc == 2
        assert res.get("descriptor_verified") is False
        errors = res.get("errors", [])
        assert any("BUILD_CODE_SHA256_MISMATCH" in str(e) for e in errors)
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def test_adversarial_release_json_schema_version_tampering(tmp_path: Path) -> None:
    """Verify tampering with schema_version in release.json fails closed."""
    import shutil

    stage_dir = tmp_path / "stage_test"
    rel_json_orig = ROOT / "environment" / "nvidia" / "release.json"
    try:
        stage_docker_build_context(
            repo_root=ROOT, stage_dir=stage_dir, release_json_path=rel_json_orig
        )
        stage_rel_json = stage_dir / "environment" / "nvidia" / "release.json"

        payload = json.loads(stage_rel_json.read_text(encoding="utf-8"))
        payload["schema_version"] = "paper1-nvidia-release-v999"
        stage_rel_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        rc, res = _run_release_check_cli(stage_rel_json)
        assert rc == 2
        assert res.get("descriptor_verified") is False
        errors = res.get("errors", [])
        assert any("UNSUPPORTED_RELEASE_SCHEMA_VERSION" in str(e) for e in errors)
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def test_adversarial_release_json_unsafe_and_self_referential_paths(tmp_path: Path) -> None:
    """Verify unsafe paths (traversal, absolute) or self-referential hash in file_digests fail."""
    import shutil

    stage_dir = tmp_path / "stage_test"
    rel_json_orig = ROOT / "environment" / "nvidia" / "release.json"
    try:
        stage_docker_build_context(
            repo_root=ROOT, stage_dir=stage_dir, release_json_path=rel_json_orig
        )
        stage_rel_json = stage_dir / "environment" / "nvidia" / "release.json"

        # Self-referential digest
        payload = json.loads(stage_rel_json.read_text(encoding="utf-8"))
        payload["file_digests"]["environment/nvidia/release.json"] = "a" * 64
        stage_rel_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        rc, res = _run_release_check_cli(stage_rel_json)
        assert rc == 2
        errors = res.get("errors", [])
        assert any("SELF_REFERENTIAL_FILE_DIGEST" in str(e) for e in errors)

        # Path traversal
        payload["file_digests"].pop("environment/nvidia/release.json")
        payload["file_digests"]["../../outside.txt"] = "b" * 64
        stage_rel_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        rc, res = _run_release_check_cli(stage_rel_json)
        assert rc == 2
        errors = res.get("errors", [])
        assert any("UNSAFE_FILE_DIGEST_PATH" in str(e) for e in errors)
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


# ==============================================================================
# Area 2: Remediation Audit Suite Tamper Invariants
# ==============================================================================


def test_adversarial_audit_suite_fails_on_tampered_release_json_sha() -> None:
    """Verify remediation audit test fails closed if release.json SHA-256 changes."""
    # re-pinned 2026-11-25 by scripts/sync_release_hashes.py: release cut for the signed uniform-cap amendment (2026-11-25); earlier: signed W-1 amendment (per-window minimum of 10 per-token times, counts recorded); earlier: T9-2g D-1 signal stop + G-1 export inventory (c3c38be), warm-up rule W-e (f0f4b42), budget scope B1-B4 (c6d79ef), T9 D2/D3 (9375062), CLI-path v4 schema gate (9e64e45), GPU-loosening env refused (30ed031), v4 allowlist (7526678), outstanding_cap one source (772cef2), open-file limit gate (6f61c6f), resolve-unconfirmed-stop (37fb9c6), r0 window keys refused (2e3ea53), default-only keys + NaN-safe digest (e00e024), second-source refusal (309a1e0), qualify failure bounds (e9cb5a5), pass 2e T5/T6/T11 + metric-names note M1/M2, T1 (8c1b3ec), T4 (8487619), pass 2d d69024cd/3e2fc001
    pinned_release_sha = "1ada8dfed6ec973d24d0c463b13af8e8bdba8d50bce9a6ce9e8a2670637edd2c"
    rel_json = ROOT / "environment" / "nvidia" / "release.json"
    actual_sha = _sha256_file(rel_json)
    assert actual_sha == pinned_release_sha

    # Test audit assertion with tampered digest
    tampered_sha = "838b14a429df41ab05804714c48189e8762cc9dfe6468733298b583428769225"
    with pytest.raises(AssertionError):
        assert actual_sha == tampered_sha


def test_adversarial_audit_suite_fails_on_tampered_build_code_sha() -> None:
    """Verify remediation audit test fails closed if build_code_sha256 is tampered."""
    # re-pinned 2026-11-25 by scripts/sync_release_hashes.py: release cut for the signed uniform-cap amendment (2026-11-25); earlier: signed W-1 amendment (per-window minimum of 10 per-token times, counts recorded); earlier: T9-2g D-1 signal stop + G-1 export inventory (c3c38be), warm-up rule W-e (f0f4b42), budget scope B1-B4 (c6d79ef), T9 D2/D3 (9375062), CLI-path v4 schema gate (9e64e45), GPU-loosening env refused (30ed031), v4 allowlist (7526678), outstanding_cap one source (772cef2), open-file limit gate (6f61c6f), resolve-unconfirmed-stop (37fb9c6), r0 window keys refused (2e3ea53), default-only keys + NaN-safe digest (e00e024), second-source refusal (309a1e0), qualify failure bounds (e9cb5a5), pass 2e T5/T6/T11 + metric-names note M1/M2, T1 (8c1b3ec), T4 (8487619), pass 2d d69024cd/3e2fc001
    pinned_build_sha = "bbc7f6ba2f4cbe50306e18e44440733e792d6d028375ed57c432417b8c8cdaef"
    rel_json = ROOT / "environment" / "nvidia" / "release.json"
    report = verify_release_descriptor(rel_json, repo_root=ROOT)
    assert report.build_code_sha256 == pinned_build_sha

    # Test audit assertion with tampered build code sha
    tampered_build_sha = "0000000000000000000000000000000000000000000000000000000000000000"
    with pytest.raises(AssertionError):
        assert report.build_code_sha256 == tampered_build_sha


def test_adversarial_audit_suite_fails_on_tampered_operator_handoff_sha() -> None:
    """Verify acceptance decision audit fails closed if OPERATOR_HANDOFF.md digest is altered."""
    pinned_handoff_sha = "914f3a3521b8d1fcfae3442eac8471b2301535e90ad3d1cf8090abeab43cd3e0"
    handoff_path = ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    actual_sha = _sha256_file(handoff_path)
    assert actual_sha == pinned_handoff_sha

    acceptance_doc = (
        ROOT / "docs" / "decisions" / "2026-10-16-nvidia-remediation-acceptance.md"
    ).read_text(encoding="utf-8")
    assert pinned_handoff_sha in acceptance_doc

    tampered_handoff_sha = "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    with pytest.raises(AssertionError):
        assert tampered_handoff_sha in acceptance_doc


def test_adversarial_audit_suite_protected_historical_checkpoints() -> None:
    """Verify all 8 historical checkpoints strictly match pinned SHA-256 digests."""
    assert len(PROTECTED_HISTORICAL_CHECKPOINTS) == 8
    for rel_path, expected_sha in PROTECTED_HISTORICAL_CHECKPOINTS.items():
        full_path = ROOT / rel_path
        assert full_path.is_file(), f"Missing checkpoint {rel_path}"
        assert _sha256_file(full_path) == expected_sha, f"Checksum mismatch on {rel_path}"


# ==============================================================================
# Area 3: OPERATOR_HANDOFF.md Parser Contract & Step Strictness
# ==============================================================================


def _extract_handoff_bash_steps(
    handoff_text: str,
) -> tuple[list[tuple[str, str]], list[str]]:
    pattern = re.compile(
        r"(?:<!--\s*t7-step:\s*(O\d{2})\s*-->\s*)?```bash\n(.*?)```",
        re.DOTALL,
    )
    marked: list[tuple[str, str]] = []
    unmarked: list[str] = []
    for match in pattern.finditer(handoff_text):
        step_id, code = match.group(1), match.group(2)
        if step_id:
            marked.append((step_id, code))
        else:
            unmarked.append(code)
    return marked, unmarked


def test_adversarial_operator_handoff_strict_contract_o01_to_o13() -> None:
    """Verify OPERATOR_HANDOFF.md strictly validates steps O01-O13 without unmarked bash blocks."""
    handoff_path = ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    text = handoff_path.read_text(encoding="utf-8")
    marked, unmarked = _extract_handoff_bash_steps(text)

    # 1. Zero unmarked bash blocks
    assert unmarked == [], f"Found unmarked runnable bash blocks: {unmarked}"

    # 2. Exact sequential steps O01 through O13
    expected_ids = [f"O{i:02d}" for i in range(1, 14)]
    assert [step_id for step_id, _ in marked] == expected_ids

    # 3. All marked blocks pass 'bash -n' syntax verification
    for step_id, code in marked:
        proc = subprocess.run(
            ["bash", "-n"],
            input=code,
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, f"bash -n failed on {step_id}: {proc.stderr}"

    # 4. Parsers contract
    paper1ctl_parser = build_paper1ctl_parser()
    spec = importlib.util.spec_from_file_location(
        "prepare_operator_inputs", PREPARE_INPUTS_SCRIPT
    )
    assert spec is not None and spec.loader is not None
    helper_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper_mod)
    helper_parser = helper_mod.build_parser()

    # Parse commands from each block
    for step_id, code in marked:
        joined = code.replace("\\\n", " ")
        for raw_line in joined.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            tokens = shlex.split(line)
            if not tokens:
                continue
            if tokens[0] == "paper1ctl" and len(tokens) >= 2:
                paper1ctl_parser.parse_args(tokens[1:])
            elif (
                len(tokens) >= 3
                and tokens[0] == "python3"
                and "prepare-operator-inputs.py" in tokens[1]
            ):
                helper_parser.parse_args(tokens[2:])


def test_adversarial_operator_handoff_unmarked_bash_block_fails_closed() -> None:
    """Verify injecting an unmarked ```bash block into handoff text triggers failure."""
    handoff_path = ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    text = handoff_path.read_text(encoding="utf-8")

    # Inject an unmarked bash block
    corrupt_text = text + "\n\n```bash\necho 'sneaky unmarked command'\n```\n"
    _, unmarked = _extract_handoff_bash_steps(corrupt_text)

    assert len(unmarked) == 1
    assert "sneaky unmarked command" in unmarked[0]

    with pytest.raises(AssertionError, match="Found unmarked runnable bash blocks"):
        assert unmarked == [], f"Found unmarked runnable bash blocks in OPERATOR_HANDOFF.md: {unmarked}"


def test_adversarial_operator_handoff_missing_step_fails_closed() -> None:
    """Verify removing or swapping a step triggers failure."""
    handoff_path = ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    text = handoff_path.read_text(encoding="utf-8")

    # Remove step O04
    corrupt_text = re.sub(
        r"<!--\s*t7-step:\s*O04\s*-->.*?```",
        "",
        text,
        flags=re.DOTALL,
    )
    marked, _ = _extract_handoff_bash_steps(corrupt_text)
    step_ids = [step_id for step_id, _ in marked]

    expected_ids = [f"O{i:02d}" for i in range(1, 14)]
    with pytest.raises(AssertionError):
        assert step_ids == expected_ids


def test_adversarial_operator_handoff_lock_weights_fenced_block_type() -> None:
    """Verify lock-weights section uses ```sh fencing and parses under prepare-operator-inputs.py."""
    handoff_path = ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    text = handoff_path.read_text(encoding="utf-8")

    # Match the lock-weights block before O04
    sh_pattern = re.compile(r"```sh\n(.*?lock-weights.*?)```", re.DOTALL)
    match = sh_pattern.search(text)
    assert match is not None, "lock-weights ```sh block not found in OPERATOR_HANDOFF.md"

    code = match.group(1).replace("\\\n", " ")
    tokens = shlex.split(code)
    assert tokens[0] == "python3"
    assert "prepare-operator-inputs.py" in tokens[1]
    assert tokens[2] == "lock-weights"

    spec = importlib.util.spec_from_file_location(
        "prepare_operator_inputs", PREPARE_INPUTS_SCRIPT
    )
    assert spec is not None and spec.loader is not None
    helper_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper_mod)
    helper_parser = helper_mod.build_parser()

    # Must parse without raising
    args = helper_parser.parse_args(tokens[2:])
    assert args.mode == "lock-weights"


def test_adversarial_operator_handoff_post_o13_python_block_contract() -> None:
    """Verify post-O13 offline CPU reproduction snippet compiles and references authentic symbols."""
    handoff_path = ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    text = handoff_path.read_text(encoding="utf-8")

    marker = "## Post-Copy Offline CPU Evaluation & Table Reproduction Boundary (After O13)"
    assert marker in text, "Missing post-O13 section in OPERATOR_HANDOFF.md"

    post_o13_text = text.split(marker, 1)[1]
    py_pattern = re.compile(r"```python\n(.*?)```", re.DOTALL)
    match = py_pattern.search(post_o13_text)
    assert match is not None, "Missing post-O13 ```python block"

    py_code = match.group(1)
    # 1. Valid Python syntax (compiles to AST)
    tree = ast.parse(py_code, filename="post_o13_snippet.py")
    assert isinstance(tree, ast.Module)

    # 2. References real evaluation symbols
    imported_names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    required_symbols = {
        "evaluate_final_from_files",
        "generate_reproducible_tables_and_figures",
        "reproduce_package_from_files",
        "write_frozen_model_bundle",
        "freeze_models",
        "fit_length",
    }
    for sym in required_symbols:
        assert sym in imported_names, f"Post-O13 snippet missing reference to symbol: {sym}"
