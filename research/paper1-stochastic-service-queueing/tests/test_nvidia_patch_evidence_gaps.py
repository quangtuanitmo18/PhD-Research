"""Two fail-closed gaps of the admission-patch evidence, closed on 2026-11-16:

(a) a missing admission trace file makes ``qualify`` write a failure record with the reason
    ``TRACE_MISSING`` instead of ending with a bare exit code;
(b) preflight hashes the installed vllm package on the host and compares it with the declared
    digests (shipped files unchanged, the two patched files equal to the patch's result).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

import paper1.nvidia_qualification as qual
from paper1 import nvidia_commands as cmds
from paper1.nvidia_qualification import (
    capture_runtime,
    check_installed_vllm_source,
    check_runtime,
    run_live_qualification_probes,
)
from paper1.nvidia_release import (
    PINNED_PATCH_RELPATH,
    PINNED_UPSTREAM_VLLM_RELPATH,
    PINNED_VLLM_PATCHED_FILE_SHA256,
    PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES,
    pinned_installed_vllm_files,
)
from paper1.vllm_admission import AdmissionTraceMissingError
from tests.test_nvidia_qualification import release_fixture
from tests.test_vllm_serving_flags_checks import ALL_FLAGS_HELP, BASE_OUTPUTS

ROOT = Path(__file__).resolve().parents[1]
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


# ---- (b) installed source ---------------------------------------------------------------------


def _apply_patch(target: str) -> bytes:
    """Apply the admission patch to one shipped file in pure Python (strict positions)."""
    source = (ROOT / PINNED_UPSTREAM_VLLM_RELPATH / target).read_text(encoding="utf-8").split("\n")
    lines = (ROOT / PINNED_PATCH_RELPATH).read_text(encoding="utf-8").split("\n")
    out: list[str] = []
    cursor, index, active = 0, 0, False
    while index < len(lines):
        line = lines[index]
        index += 1
        if line.startswith("+++ b/"):
            active = line[6:] == target
            continue
        match = HUNK.match(line) if active else None
        if not match:
            continue
        start = int(match.group(1)) - 1
        old_left, new_left = int(match.group(2) or 1), int(match.group(4) or 1)
        out.extend(source[cursor:start])
        cursor = start
        while old_left or new_left:
            raw = lines[index] or " "
            index += 1
            if raw[0] == " ":
                assert source[cursor] == raw[1:]
                out.append(source[cursor])
                cursor += 1
                old_left -= 1
                new_left -= 1
            else:
                assert raw[0] == "+"
                out.append(raw[1:])
                new_left -= 1
    out.extend(source[cursor:])
    return "\n".join(out).encode("utf-8")


def test_pinned_patched_digests_are_the_patch_applied_to_the_shipped_source() -> None:
    manifest = json.loads((ROOT / PINNED_UPSTREAM_VLLM_RELPATH / "manifest.json").read_text())
    upstream = {f["path"]: f["sha256"] for f in manifest["files"] if f["path"].startswith("vllm/")}
    assert set(PINNED_VLLM_PATCHED_FILE_SHA256) == set(PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES)
    for rel, digest in PINNED_VLLM_PATCHED_FILE_SHA256.items():
        assert hashlib.sha256(_apply_patch(rel)).hexdigest() == digest, rel
        assert PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES[rel] == upstream[rel] != digest
    assert len(pinned_installed_vllm_files()) == 24
    for rel, digest in pinned_installed_vllm_files().items():
        assert digest == PINNED_VLLM_PATCHED_FILE_SHA256.get(rel, upstream[rel])


def test_check_installed_vllm_source_verdicts() -> None:
    good = dict(pinned_installed_vllm_files())
    assert check_installed_vllm_source(json.dumps(good)) == []
    unpatched = {**good, **PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES}
    assert check_installed_vllm_source(json.dumps(unpatched)) == ["VLLM_PATCH_NOT_APPLIED"]
    one_patched = {**good, "vllm/v1/request.py": PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES["vllm/v1/request.py"]}
    assert check_installed_vllm_source(json.dumps(one_patched)) == ["VLLM_PATCH_NOT_APPLIED"]
    edited = {**good, "vllm/v1/engine/core.py": "0" * 64, "vllm/v1/request.py": "1" * 64}
    assert check_installed_vllm_source(json.dumps(edited)) == ["VLLM_INSTALLED_SOURCE_MISMATCH:2"]
    missing_file = {**good, "vllm/v1/metrics/stats.py": None}
    assert check_installed_vllm_source(json.dumps(missing_file)) == ["VLLM_INSTALLED_SOURCE_MISMATCH:1"]
    for bad in ("", "not json", "[]", json.dumps({"vllm/v1/request.py": "0" * 64})):
        assert check_installed_vllm_source(bad) == ["VLLM_INSTALLED_SOURCE_UNVERIFIABLE"]


def _system_capture(monkeypatch, source_output: str):
    outputs = {**BASE_OUTPUTS, "vllm --help=all": ALL_FLAGS_HELP, "vllm-installed-source": source_output}
    monkeypatch.setattr(qual, "make_system_probe_runner", lambda **_kw: lambda cmd: outputs.get(cmd, ""))
    return capture_runtime()


def test_preflight_on_the_host_fails_when_the_installed_package_is_not_the_declared_one(monkeypatch) -> None:
    good = _system_capture(monkeypatch, json.dumps(pinned_installed_vllm_files()))
    assert good.probe_status["vllm_installed_source"] == "ok"
    assert not [e for e in good.probe_errors if e.startswith("VLLM_")]
    unpatched = {**pinned_installed_vllm_files(), **PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES}
    for output, code in (
        (json.dumps(unpatched), "VLLM_PATCH_NOT_APPLIED"),
        ("", "VLLM_INSTALLED_SOURCE_UNVERIFIABLE"),
    ):
        evidence = _system_capture(monkeypatch, output)
        assert evidence.probe_status["vllm_installed_source"] == "error"
        report = check_runtime(release_fixture(), evidence)
        assert report.preflight_ok is False and code in report.errors


def test_the_host_probe_hashes_files_without_importing_vllm(tmp_path: Path) -> None:
    """Run the real probe script against a fake site-packages with a ``vllm`` package."""
    import subprocess
    import sys

    site = tmp_path / "site"
    for rel in pinned_installed_vllm_files():
        path = site / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {rel}\n", encoding="utf-8")
    (site / "vllm" / "__init__.py").write_text("raise RuntimeError('vllm must not be imported')\n")
    proc = subprocess.run(
        [sys.executable, "-c", qual._INSTALLED_VLLM_SOURCE_SCRIPT,
         json.dumps(sorted(pinned_installed_vllm_files()))],
        capture_output=True, text=True, check=True, env={"PYTHONPATH": str(site)},
    )
    observed = json.loads(proc.stdout)
    assert set(observed) == set(pinned_installed_vllm_files())
    rel = "vllm/v1/request.py"
    assert observed[rel] == hashlib.sha256(f"# {rel}\n".encode()).hexdigest()
    assert check_installed_vllm_source(proc.stdout)[0].startswith("VLLM_INSTALLED_SOURCE_MISMATCH:")


# ---- (a) missing trace ------------------------------------------------------------------------


def test_reading_a_missing_trace_raises_the_typed_error(tmp_path: Path) -> None:
    campaign = tmp_path / "campaign"
    campaign.mkdir()
    with pytest.raises(AdmissionTraceMissingError) as err:
        cmds._read_admission_capture({}, campaign, model_id="main7b")
    assert isinstance(err.value, ValueError) and err.value.reason_code == "TRACE_MISSING"


def test_state_probe_without_a_trace_is_a_reasoned_failure() -> None:
    from paper1.nvidia_qualification import make_overhead_fixture

    fixture = make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00)
    rows = {(r.model_id, r.regime_id, r.block_index, r.condition): r for r in fixture.backend()}

    def state_probe(model_id: str):
        raise AdmissionTraceMissingError(f"Admission trace file does not exist: /x/{model_id}.jsonl")

    report = run_live_qualification_probes(
        fixture.config,
        overhead_probe_runner=lambda model, regime, block, condition: rows[(model, regime, block, condition)],
        e0_probe_runner=lambda model_id: ({"completed": True, "output_tokens_actual": 4},),
        state_probe_runner=state_probe,
    )
    assert report.status == "FAILED" and report.main_allowed is False
    for model in ("main7b", "external3b"):
        assert f"STATE_QUALIFICATION_FAILED_{model}" in report.reasons
        assert f"STATE_{model}_TRACE_MISSING" in report.reasons
    # the state probe contributes exactly these four reasons (the fixture's overhead rows add
    # their own, unrelated pairing reasons in live mode)
    assert len([r for r in report.reasons if r.startswith("STATE_")]) == 4


def test_failure_record_is_written_and_never_replaces_the_report(tmp_path: Path, capsys) -> None:
    campaign = tmp_path / "campaign"
    cmds._write_qualification_failure(campaign, ("TRACE_MISSING",), detail="trace x missing")
    body = json.loads((campaign / "qualification" / "qualification-failure.json").read_text())
    assert body["status"] == "FAILED" and body["main_allowed"] is False
    assert body["reasons"] == ["TRACE_MISSING"] and body["detail"] == "trace x missing"
    assert not (campaign / "qualification" / "qualification-report.json").exists()
    assert "qualify failed: TRACE_MISSING" in capsys.readouterr().err


# ---- qualify: no bare exit; a failed attempt invalidates an earlier QUALIFIED report ----------


def _qualify(seeded, campaign_id: str, toml: Path, hooks: dict, *, with_auth: bool = True) -> int:
    from paper1.nvidia_evidence import build_stage_manifest

    auth = seeded.tmp / f"qualify-authorisation-{campaign_id}-{len(list(seeded.tmp.iterdir()))}.json"
    if with_auth:
        stage = build_stage_manifest(
            campaign_id=campaign_id, stage_scope="qualify", source_sha256=seeded.fix.source_sha256,
            config_sha256=seeded.fix.config_sha256, runtime_sha256=seeded.fix.runtime_sha256,
            max_seconds=3600.0, max_usd=15.0,
        )
        from tests.v4_installed_vllm_fixture import write_stage_authorization

        write_stage_authorization(seeded.root / campaign_id, stage, auth)
    return cmds.campaign_main(
        ["qualify", "--campaign", campaign_id, "--root", str(seeded.root), "--authorization", str(auth)],
        runtime_hooks={"campaign_config_path": str(toml), **hooks},
    )


def test_qualify_never_ends_with_a_bare_exit_and_invalidates_stale_reports(tmp_path: Path, capsys) -> None:
    from paper1.nvidia_qualification import make_overhead_fixture
    from tests.test_nvidia_v4_freeze_estimate_e2e import DEV, _Seeded

    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(DEV)
    qual = campaign_dir / "qualification"
    report, legacy = qual / "qualification-report.json", campaign_dir / "qualification.json"
    assert json.loads(report.read_text())["status"] == "QUALIFIED" and legacy.is_file()
    failure = qual / "qualification-failure.json"

    # 1. refused before any probe ran (no authorisation): a reason is recorded, earlier
    #    QUALIFIED reports are left alone
    assert _qualify(seeded, DEV, toml, {}, with_auth=False) == 2
    body = json.loads(failure.read_text())
    assert body["reasons"] == ["QUALIFY_AUTHORIZATION_INVALID"] and body["superseded_reports"] == []
    assert report.is_file() and legacy.is_file()
    assert "qualify failed: QUALIFY_AUTHORIZATION_INVALID" in capsys.readouterr().err

    # 2. the attempt itself fails with an exception: recorded with its type and message, and
    #    the earlier QUALIFIED reports are renamed
    def broken_backend():
        raise ValueError("probe exploded")

    assert _qualify(seeded, DEV, toml, {"qualify_backend": broken_backend}) == 2
    body = json.loads(failure.read_text())
    assert body["reasons"] == ["QUALIFY_EXCEPTION_ValueError"] and body["detail"] == "probe exploded"
    assert body["status"] == "FAILED" and body["main_allowed"] is False
    assert len(body["superseded_reports"]) == 2
    assert not report.exists() and not legacy.exists()
    assert (qual / "qualification-report.superseded-1.json").is_file()
    assert (campaign_dir / "qualification.superseded-1.json").is_file()

    # 3. a failed report (not an exception) is recorded with its reasons
    fixture = make_overhead_fixture(cb_ratio=1.50, ba_ratio=1.00)
    assert _qualify(seeded, DEV, toml, {"qualify_backend": fixture.backend}) == 2
    body = json.loads(failure.read_text())
    assert body["reasons"] and all(isinstance(reason, str) for reason in body["reasons"])
    assert not report.exists()

    # 4. a later attempt that qualifies writes the report and retires the failure record
    good = make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00)
    assert _qualify(seeded, DEV, toml, {"qualify_backend": good.backend}) == 0
    assert json.loads(report.read_text())["status"] == "QUALIFIED"
    assert not failure.exists() and (qual / "qualification-failure.superseded-1.json").is_file()
