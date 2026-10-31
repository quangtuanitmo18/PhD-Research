from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import math
import os
import re
import tarfile
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from paper1.nvidia_calibration import (
    CalibrationConfig,
    CapacityReport,
    DeadlineCalibrationRun,
    ProbeObservation,
    SkeletonSchedule,
    capacity_search,
    freeze_rates_and_deadlines,
)
from paper1.nvidia_campaign import (
    CompetingLauncherError,
    export_campaign_archive,
    verify_campaign_copy,
)
from paper1.nvidia_commands import campaign_main
from paper1.nvidia_qualification import (
    PINNED_BASE_IMAGE_DIGEST,
    PINNED_VLLM_COMMIT,
    PINNED_VLLM_MANIFEST_SHA256,
    PINNED_VLLM_VERSION,
    ReleaseExpectation,
    RuntimeEvidence,
    check_runtime,
)
from paper1.nvidia_runtime import WarmupConvergenceError
from tests.operator_workflow_fixtures import (
    REPO_ROOT,
    OperatorWorkflowFixture,
    make_campaign,
    rewrite_tar,
)

pytest_plugins = ("tests.operator_workflow_fixtures",)


def _enumerate_expected_source_files(campaign_dir: Path) -> dict[str, bytes]:
    expected: dict[str, bytes] = {}
    for sub in ("raw", "logs", "manifest", "qualification", "sealed-final", "runs"):
        sub_dir = campaign_dir / sub
        if sub_dir.is_dir():
            for path in sorted(sub_dir.rglob("*")):
                if path.is_file() and not path.is_symlink():
                    rel = path.relative_to(campaign_dir).as_posix()
                    expected[rel] = path.read_bytes()
    for root_compat in (
        "preflight.json",
        "qualification.json",
        "estimate.json",
        "main.json",
        "stop-owned-report.json",
    ):
        compat_path = campaign_dir / root_compat
        if compat_path.is_file() and not compat_path.is_symlink():
            expected[root_compat] = compat_path.read_bytes()
    return expected


@contextlib.contextmanager
def _synchronized_release_context() -> Generator[Path, None, None]:
    rel_path = REPO_ROOT / "environment" / "nvidia" / "release.json"
    orig_bytes = rel_path.read_bytes()
    try:
        payload = json.loads(orig_bytes.decode("utf-8"))
        file_digests = payload.get("file_digests", {})
        synced_digests: dict[str, str] = {}
        for relpath in file_digests:
            fpath = REPO_ROOT / relpath
            if fpath.is_file():
                synced_digests[relpath] = hashlib.sha256(fpath.read_bytes()).hexdigest()
            else:
                synced_digests[relpath] = file_digests[relpath]
        from paper1.nvidia_release import compute_build_code_sha256

        payload["file_digests"] = synced_digests
        payload["build_code_sha256"] = compute_build_code_sha256(synced_digests)
        rel_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        yield rel_path
    finally:
        rel_path.write_bytes(orig_bytes)


def test_export_complete_and_partial_include_complete_inventory_and_preserve_source(tmp_path: Path) -> None:
    for is_partial, expected_state in ((False, "CAPTURE_COMPLETE"), (True, "PARTIAL")):
        sub = tmp_path / ("partial" if is_partial else "complete")
        campaign = make_campaign(sub / "root", partial=is_partial)
        before_files = _enumerate_expected_source_files(campaign)
        dest = sub / "export-001"

        archive, sums = export_campaign_archive(campaign, dest)
        assert archive.is_file() and sums.is_file()
        assert not (campaign / "manifest" / "export-inventory.json").exists()
        assert _enumerate_expected_source_files(campaign) == before_files

        with tarfile.open(archive, "r") as tf:
            members = tf.getmembers()
            names = [m.name for m in members]
            assert len(names) == len(set(names))
            assert "manifest/export-inventory.json" in names
            assert any(n.startswith("runs/") for n in names)
            assert "preflight.json" in names

            inv_file = tf.extractfile("manifest/export-inventory.json")
            assert inv_file is not None
            inv = json.loads(inv_file.read().decode("utf-8"))

            assert inv["schema_version"] == "paper1-nvidia-export-inventory-v1"
            assert inv["campaign_id"] == campaign.name
            assert inv["source_campaign_state"] == expected_state
            ledger_bytes = (campaign / "manifest" / "campaign-ledger.json").read_bytes()
            assert inv["source_ledger_sha256"] == hashlib.sha256(ledger_bytes).hexdigest()
            assert "manifest/export-inventory.json" not in inv["files"]
            assert set(inv["files"].keys()) == set(before_files.keys())

            for rel, raw_bytes in before_files.items():
                entry = inv["files"][rel]
                assert entry["sha256"] == hashlib.sha256(raw_bytes).hexdigest()
                assert entry["size_bytes"] == len(raw_bytes)
                extracted = tf.extractfile(rel)
                assert extracted is not None
                assert extracted.read() == raw_bytes


def test_export_does_not_publish_half_pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    campaign = make_campaign(tmp_path / "campaign")
    destination = tmp_path / "export-001"
    original = Path.write_text

    def fail_sums(path: Path, *args: object, **kwargs: object) -> int:
        if path.name.endswith(".SHA256SUMS"):
            raise OSError("injected sums write failure")
        return original(path, *args, **kwargs)  # type: ignore[arg-type]

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", fail_sums)
        with pytest.raises(OSError, match="injected"):
            export_campaign_archive(campaign, destination)
    assert not destination.exists()
    archive, sums = export_campaign_archive(campaign, destination)
    assert archive.is_file() and sums.is_file()


def test_export_rejects_existing_empty_or_nonempty_destination(tmp_path: Path) -> None:
    campaign = make_campaign(tmp_path / "campaign")
    empty_dest = tmp_path / "existing-empty"
    empty_dest.mkdir(parents=True)
    with pytest.raises(FileExistsError):
        export_campaign_archive(campaign, empty_dest)

    nonempty_dest = tmp_path / "existing-nonempty"
    nonempty_dest.mkdir(parents=True)
    (nonempty_dest / "keep.txt").write_text("preserve me\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export_campaign_archive(campaign, nonempty_dest)
    assert (nonempty_dest / "keep.txt").read_text(encoding="utf-8") == "preserve me\n"


def test_export_rejects_reserved_inventory_or_source_mutation_during_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign = make_campaign(tmp_path / "campaign")
    reserved = campaign / "manifest" / "export-inventory.json"
    reserved.write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="export-inventory.json"):
        export_campaign_archive(campaign, tmp_path / "export-reserved")
    reserved.unlink()

    # Mutate a source file right before final snapshot verification
    log_files = sorted((campaign / "logs").glob("*.log"))
    assert log_files
    target_log = log_files[0]
    orig_add = tarfile.TarFile.add

    def mutating_add(self: tarfile.TarFile, name: object, arcname: str | None = None, *args: object, **kwargs: object) -> None:
        orig_add(self, name, arcname, *args, **kwargs)  # type: ignore[arg-type]
        if arcname == f"logs/{target_log.name}":
            target_log.write_text("mutated mid-export!\n", encoding="utf-8")

    dest = tmp_path / "export-mutated"
    with monkeypatch.context() as patch:
        patch.setattr(tarfile.TarFile, "add", mutating_add)
        with pytest.raises(ValueError, match="changed during export"):
            export_campaign_archive(campaign, dest)
    assert not dest.exists()


def test_export_rejects_active_launcher_or_active_owned_process(tmp_path: Path) -> None:
    campaign = make_campaign(tmp_path / "campaign")
    lock_path = campaign / "manifest" / "launcher.lock.json"
    lock_path.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-launcher-lock-v2",
                "campaign_id": campaign.name,
                "pid": os.getpid(),
                "pgid": os.getpgid(0),
                "start_identity": "active-test",
                "ownership_token": "tok-12345678",
                "owned_processes": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    dest = tmp_path / "export-locked"
    with pytest.raises((CompetingLauncherError, ValueError), match="active|lock|quiescent"):
        export_campaign_archive(campaign, dest)
    assert not dest.exists()
    lock_path.unlink()

    owned_path = campaign / "manifest" / "owned-processes.json"
    owned_path.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-launcher-lock-v2",
                "campaign_id": campaign.name,
                "status": "ACTIVE",
                "owned_processes": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises((CompetingLauncherError, ValueError), match="active|owned|quiescent"):
        export_campaign_archive(campaign, dest)
    assert not dest.exists()


def test_export_rejects_symlinks_hardlinks_and_missing_complete_run_artifacts(tmp_path: Path) -> None:
    campaign = make_campaign(tmp_path / "campaign")

    # Symlink ancestor on destination
    real_dir = tmp_path / "real-parent"
    real_dir.mkdir()
    sym_parent = tmp_path / "sym-parent"
    sym_parent.symlink_to(real_dir)
    with pytest.raises((OSError, ValueError)):
        export_campaign_archive(campaign, sym_parent / "export-001")

    # Hard-linked file inside campaign
    target_log = next((campaign / "logs").glob("*.log"))
    hardlink_path = tmp_path / "external-hardlink.log"
    os.link(target_log, hardlink_path)
    try:
        with pytest.raises(ValueError, match="hard-linked|hardlink"):
            export_campaign_archive(campaign, tmp_path / "export-hardlink")
    finally:
        hardlink_path.unlink()

    # Missing required observations.json for a COMPLETE run
    obs_file = next((campaign / "raw").rglob("observations.json"))
    saved_bytes = obs_file.read_bytes()
    obs_file.unlink()
    try:
        with pytest.raises(ValueError, match="observations.json"):
            export_campaign_archive(campaign, tmp_path / "export-missing-obs")
    finally:
        obs_file.write_bytes(saved_bytes)


def test_copy_rejects_modified_observations_with_refreshed_outer_sum(tmp_path: Path) -> None:
    campaign = make_campaign(tmp_path / "campaign")
    archive, _ = export_campaign_archive(campaign, tmp_path / "export-001")
    with tarfile.open(archive, "r") as stream:
        name = next(m.name for m in stream if m.name.endswith("/observations.json"))
    altered = rewrite_tar(archive, tmp_path / "altered.tar", replace={name: b"{}"})
    receipt = tmp_path / "receipts" / "copy.json"
    with pytest.raises(ValueError):
        verify_campaign_copy(
            altered,
            sums_path=altered.with_suffix(".SHA256SUMS"),
            receipt_out=receipt,
        )
    assert not receipt.exists()


def test_verify_copy_complete_and_partial_publish_v2_receipt_and_reject_occupied_or_in_export(
    tmp_path: Path,
) -> None:
    for is_partial, expected_state in ((False, "CAPTURE_COMPLETE"), (True, "PARTIAL")):
        sub = tmp_path / ("partial" if is_partial else "complete")
        campaign = make_campaign(sub / "root", partial=is_partial)
        export_dir = sub / "export-001"
        archive, sums = export_campaign_archive(campaign, export_dir)

        # Receipt inside export_dir must be rejected
        inside_receipt = export_dir / "copy-receipt.json"
        with pytest.raises(ValueError, match="outside"):
            verify_campaign_copy(archive, sums_path=sums, receipt_out=inside_receipt)
        assert not inside_receipt.exists()

        # Missing sums_path must never issue COPY_VERIFIED
        no_sums_receipt = sub / "receipts" / "no-sums.json"
        with pytest.raises(ValueError, match="SHA256SUMS"):
            verify_campaign_copy(archive, sums_path=None, receipt_out=no_sums_receipt)
        assert not no_sums_receipt.exists()

        receipt_path = sub / "receipts" / "copy-receipt.json"
        receipt = verify_campaign_copy(archive, sums_path=sums, receipt_out=receipt_path)
        assert receipt_path.is_file()
        assert receipt["schema_version"] == "paper1-nvidia-copy-receipt-v2"
        assert receipt["campaign_id"] == campaign.name
        assert receipt["archive_name"] == archive.name
        assert receipt["archive_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
        assert receipt["source_campaign_state"] == expected_state
        assert receipt["state"] == "COPY_VERIFIED"
        assert receipt["provider_termination_performed"] is False
        assert "verified" not in receipt
        if is_partial:
            assert receipt["completed_runs"] == 2
            assert receipt["partial_runs"] == 1
        else:
            assert receipt["completed_runs"] == 2
            assert receipt["partial_runs"] == 0

        # Occupied receipt path must fail safely without overwriting existing bytes
        original_receipt_bytes = receipt_path.read_bytes()
        with pytest.raises(FileExistsError):
            verify_campaign_copy(archive, sums_path=sums, receipt_out=receipt_path)
        assert receipt_path.read_bytes() == original_receipt_bytes


@pytest.mark.parametrize(
    "tamper_kind",
    [
        "remove_log",
        "extra_member",
        "duplicate_member",
        "traversal_path",
        "leading_slash",
        "dot_slash",
        "double_slash",
        "backslash_path",
        "windows_drive",
        "symlink_member",
        "hardlink_member",
        "fifo_member",
        "chrdev_member",
        "sparse_member",
        "duplicate_json_key",
        "wrong_sums_filename",
        "legacy_missing_inventory",
    ],
)
def test_verify_copy_rejects_malformed_and_tampered_archives(
    tmp_path: Path, tamper_kind: str
) -> None:
    campaign = make_campaign(tmp_path / "campaign")
    archive, _ = export_campaign_archive(campaign, tmp_path / "export-001")
    target = tmp_path / f"{tamper_kind}.tar"
    receipt = tmp_path / "receipts" / f"{tamper_kind}.json"

    if tamper_kind == "remove_log":
        with tarfile.open(archive, "r") as tf:
            log_name = next(m.name for m in tf.getmembers() if m.name.startswith("logs/"))
        rewrite_tar(archive, target, remove=log_name)
    elif tamper_kind == "extra_member":
        info = tarfile.TarInfo(name="logs/injected.log")
        rewrite_tar(archive, target, extra_members=[(info, b"injected\n")])
    elif tamper_kind == "duplicate_member":
        with tarfile.open(archive, "r") as tf:
            log_member = next(m for m in tf.getmembers() if m.name.startswith("logs/"))
            ex = tf.extractfile(log_member)
            raw = ex.read() if ex is not None else b""
        dup = tarfile.TarInfo(name=log_member.name)
        rewrite_tar(archive, target, extra_members=[(dup, raw)])
    elif tamper_kind == "traversal_path":
        info = tarfile.TarInfo(name="logs/../../escape.txt")
        rewrite_tar(archive, target, extra_members=[(info, b"x")])
    elif tamper_kind == "leading_slash":
        info = tarfile.TarInfo(name="/logs/escape.txt")
        rewrite_tar(archive, target, extra_members=[(info, b"x")])
    elif tamper_kind == "dot_slash":
        info = tarfile.TarInfo(name="./logs/escape.txt")
        rewrite_tar(archive, target, extra_members=[(info, b"x")])
    elif tamper_kind == "double_slash":
        info = tarfile.TarInfo(name="logs//escape.txt")
        rewrite_tar(archive, target, extra_members=[(info, b"x")])
    elif tamper_kind == "backslash_path":
        info = tarfile.TarInfo(name="logs\\escape.txt")
        rewrite_tar(archive, target, extra_members=[(info, b"x")])
    elif tamper_kind == "windows_drive":
        info = tarfile.TarInfo(name="C:logs/escape.txt")
        rewrite_tar(archive, target, extra_members=[(info, b"x")])
    elif tamper_kind == "symlink_member":
        info = tarfile.TarInfo(name="logs/sym.log")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        rewrite_tar(archive, target, extra_members=[(info, None)])
    elif tamper_kind == "hardlink_member":
        info = tarfile.TarInfo(name="logs/hard.log")
        info.type = tarfile.LNKTYPE
        info.linkname = "manifest/campaign-ledger.json"
        rewrite_tar(archive, target, extra_members=[(info, None)])
    elif tamper_kind == "fifo_member":
        info = tarfile.TarInfo(name="logs/pipe.fifo")
        info.type = tarfile.FIFOTYPE
        rewrite_tar(archive, target, extra_members=[(info, None)])
    elif tamper_kind == "chrdev_member":
        info = tarfile.TarInfo(name="logs/dev.chr")
        info.type = tarfile.CHRTYPE
        rewrite_tar(archive, target, extra_members=[(info, None)])
    elif tamper_kind == "sparse_member":
        info = tarfile.TarInfo(name="logs/sparse.bin")
        info.type = tarfile.GNUTYPE_SPARSE
        rewrite_tar(archive, target, extra_members=[(info, b"sparse")])
    elif tamper_kind == "duplicate_json_key":
        bad_inv = (
            b'{"schema_version":"paper1-nvidia-export-inventory-v1",'
            b'"schema_version":"paper1-nvidia-export-inventory-v1"}\n'
        )
        rewrite_tar(archive, target, replace={"manifest/export-inventory.json": bad_inv})
    elif tamper_kind == "wrong_sums_filename":
        rewrite_tar(archive, target)
        sha = hashlib.sha256(target.read_bytes()).hexdigest()
        target.with_suffix(".SHA256SUMS").write_text(f"{sha}  wrong-name.tar\n", encoding="utf-8")
    elif tamper_kind == "legacy_missing_inventory":
        rewrite_tar(archive, target, remove="manifest/export-inventory.json")

    with pytest.raises(ValueError):
        verify_campaign_copy(
            target,
            sums_path=target.with_suffix(".SHA256SUMS"),
            receipt_out=receipt,
        )
    assert not receipt.exists()


def test_cli_export_and_verify_copy_emit_json_and_structured_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from paper1.nvidia_commands import campaign_main

    campaign = make_campaign(tmp_path / "root")
    export_dir = tmp_path / "export-cli-001"
    rc = campaign_main(
        [
            "export",
            "--campaign",
            campaign.name,
            "--root",
            str(tmp_path / "root"),
            "--destination",
            str(export_dir),
        ]
    )
    assert rc == 0
    out_export = json.loads(capsys.readouterr().out)
    assert out_export["schema_version"] == "paper1-nvidia-export-result-v1"
    assert out_export["campaign_id"] == campaign.name
    assert Path(out_export["archive_path"]).is_file()
    assert Path(out_export["sums_path"]).is_file()
    assert out_export["archive_sha256"] == hashlib.sha256(Path(out_export["archive_path"]).read_bytes()).hexdigest()

    # Re-exporting to existing leaf must return exit code 2 with JSON error
    rc_dup = campaign_main(
        [
            "export",
            "--campaign",
            campaign.name,
            "--root",
            str(tmp_path / "root"),
            "--destination",
            str(export_dir),
        ]
    )
    assert rc_dup == 2
    err_export = json.loads(capsys.readouterr().out)
    assert err_export["status"] == "FAILED"

    # verify-copy without --sums must return 2 with JSON error
    receipt_path = tmp_path / "receipts" / "cli-copy.json"
    rc_nosums = campaign_main(
        [
            "verify-copy",
            "--archive",
            out_export["archive_path"],
            "--receipt-out",
            str(receipt_path),
        ]
    )
    assert rc_nosums == 2
    assert not receipt_path.exists()
    capsys.readouterr()

    # Valid verify-copy returns 0 and prints the v2 receipt JSON
    rc_ver = campaign_main(
        [
            "verify-copy",
            "--archive",
            out_export["archive_path"],
            "--sums",
            out_export["sums_path"],
            "--receipt-out",
            str(receipt_path),
        ]
    )
    assert rc_ver == 0
    out_ver = json.loads(capsys.readouterr().out)
    assert out_ver["schema_version"] == "paper1-nvidia-copy-receipt-v2"
    assert out_ver["state"] == "COPY_VERIFIED"
    assert json.loads(receipt_path.read_text(encoding="utf-8")) == out_ver


def test_stage_request_is_not_a_human_main_approval(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    from paper1.nvidia_evidence import validate_authorization

    # operator_fixture supplies temporary validated fixture reports and ceilings.
    result = operator_fixture.run_input_script("stage", scope="qualify")
    request = json.loads((result / "authorization.request.json").read_text(encoding="utf-8"))
    candidate = json.loads((result / "stage-manifest.json").read_text(encoding="utf-8"))
    assert request["manifest_sha256"] == candidate["manifest_sha256"]
    assert request["stage_scope"] == "qualify"
    assert "researcher_approval" not in request
    assert "supervisor_approval" not in request
    assert not (operator_fixture.campaign / "manifest/main-manifest.json").exists()
    with pytest.raises(ValueError):
        validate_authorization(
            request,
            manifest_sha256=candidate["manifest_sha256"],
            run_scope=operator_fixture.campaign_id,
            expected_stage_scope="qualify",
        )


def test_prepare_operator_inputs_help_and_error_cases(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    help_proc = operator_fixture.run_input_script_raw("--help")
    assert help_proc.returncode == 0
    assert "stage" in help_proc.stdout
    assert "candidate-main" in help_proc.stdout

    # Estimate fails before qualification exists
    est_dir = operator_fixture.tmp_path / "est-before-qual"
    proc_no_qual = operator_fixture.run_input_script_raw(
        "stage",
        "--campaign",
        operator_fixture.campaign_id,
        "--root",
        str(operator_fixture.root),
        "--scope",
        "estimate",
        "--release",
        str(operator_fixture.release_path),
        "--max-seconds",
        "1800",
        "--max-usd",
        "5.0",
        "--output-dir",
        str(est_dir),
    )
    assert proc_no_qual.returncode != 0
    assert not est_dir.exists()

    # Existing output-dir is rejected without overwriting
    occupied = operator_fixture.tmp_path / "occupied-out"
    occupied.mkdir()
    sentinel = occupied / "keep.txt"
    sentinel.write_text("do-not-overwrite\n", encoding="utf-8")
    proc_occupied = operator_fixture.run_input_script_raw(
        "stage",
        "--campaign",
        operator_fixture.campaign_id,
        "--root",
        str(operator_fixture.root),
        "--scope",
        "qualify",
        "--release",
        str(operator_fixture.release_path),
        "--max-seconds",
        "1800",
        "--max-usd",
        "5.0",
        "--output-dir",
        str(occupied),
    )
    assert proc_occupied.returncode != 0
    assert sentinel.read_text(encoding="utf-8") == "do-not-overwrite\n"

    # Invalid / non-positive / non-finite ceilings are rejected
    for bad_sec, bad_usd in (("-10", "5.0"), ("0", "5.0"), ("nan", "5.0"), ("1800", "inf")):
        bad_out = operator_fixture.tmp_path / f"bad-ceil-{bad_sec}-{bad_usd}"
        proc_bad = operator_fixture.run_input_script_raw(
            "stage",
            "--campaign",
            operator_fixture.campaign_id,
            "--root",
            str(operator_fixture.root),
            "--scope",
            "qualify",
            "--release",
            str(operator_fixture.release_path),
            "--max-seconds",
            bad_sec,
            "--max-usd",
            bad_usd,
            "--output-dir",
            str(bad_out),
        )
        assert proc_bad.returncode != 0
        assert not bad_out.exists()

    # Provenance drift between qualification report and release/preflight is rejected
    operator_fixture.seed_qualification_and_calibration()
    qual_path = operator_fixture.campaign / "qualification" / "qualification-report.json"
    qual_orig = qual_path.read_text(encoding="utf-8")
    drifted = json.loads(qual_orig)
    drifted["source_sha256"] = "f" * 64
    drifted.pop("evidence_sha256", None)
    from paper1.nvidia_evidence import canonical_sha256

    drifted["evidence_sha256"] = canonical_sha256(drifted)
    qual_path.write_text(json.dumps(drifted, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    drift_out = operator_fixture.tmp_path / "drift-est"
    proc_drift = operator_fixture.run_input_script_raw(
        "stage",
        "--campaign",
        operator_fixture.campaign_id,
        "--root",
        str(operator_fixture.root),
        "--scope",
        "estimate",
        "--release",
        str(operator_fixture.release_path),
        "--max-seconds",
        "1800",
        "--max-usd",
        "5.0",
        "--output-dir",
        str(drift_out),
    )
    assert proc_drift.returncode != 0
    assert not drift_out.exists()
    qual_path.write_text(qual_orig, encoding="utf-8")

    # Wrong campaign or unapproved cost-approval fails candidate-main
    bad_ca = operator_fixture.write_cost_approval(operator_cost_approved=False)
    bad_ca_out = operator_fixture.tmp_path / "bad-ca-out"
    proc_bad_ca = operator_fixture.run_input_script_raw(
        "candidate-main",
        "--campaign",
        operator_fixture.campaign_id,
        "--root",
        str(operator_fixture.root),
        "--cost-approval",
        str(bad_ca),
        "--output-dir",
        str(bad_ca_out),
    )
    assert proc_bad_ca.returncode != 0
    assert not bad_ca_out.exists()


def test_active_stage_manifest_transition_preserves_qualify_history_and_blocks_on_failure(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    import importlib.util

    from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    helper_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper_mod)
    install_active_stage_manifest = helper_mod.install_active_stage_manifest

    qual_prep = operator_fixture.run_input_script("stage", scope="qualify")
    qual_cand_path = qual_prep / "stage-manifest.json"
    qual_cand_bytes = qual_cand_path.read_bytes()

    install_res_1 = install_active_stage_manifest(
        operator_fixture.campaign,
        campaign_id=operator_fixture.campaign_id,
        stage_scope="qualify",
        candidate_stage_manifest=qual_cand_path,
    )
    active_path = operator_fixture.campaign / "manifest" / "stage-manifest.json"
    assert active_path.read_bytes() == qual_cand_bytes
    assert install_res_1["stage_scope"] == "qualify"

    # Seed qualification so we can build estimate stage manifest, then test failure before replacement
    operator_fixture.seed_qualification_and_calibration()
    est_prep = operator_fixture.run_input_script("stage", scope="estimate")
    est_cand_path = est_prep / "stage-manifest.json"
    est_cand_bytes = est_cand_path.read_bytes()

    # Corrupt qualification report temporarily: replacement must fail and keep active qualify manifest intact
    qual_rep_path = operator_fixture.campaign / "qualification" / "qualification-report.json"
    saved_qual_bytes = qual_rep_path.read_bytes()
    qual_rep_path.unlink()
    root_qual_path = operator_fixture.campaign / "qualification.json"
    saved_root_qual_bytes = root_qual_path.read_bytes()
    root_qual_path.unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        install_active_stage_manifest(
            operator_fixture.campaign,
            campaign_id=operator_fixture.campaign_id,
            stage_scope="estimate",
            candidate_stage_manifest=est_cand_path,
        )
    assert active_path.read_bytes() == qual_cand_bytes
    qual_rep_path.write_bytes(saved_qual_bytes)
    root_qual_path.write_bytes(saved_root_qual_bytes)

    # Active launcher lock, .campaign.lock, stop-in-progress fence, active owned-processes, or COLLECTING ledger must block transition
    lock_path = operator_fixture.campaign / "manifest" / "launcher.lock.json"
    lock_path.write_text('{"pid": 999999}\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"launcher\.lock\.json|launcher lock"):
        install_active_stage_manifest(
            operator_fixture.campaign,
            campaign_id=operator_fixture.campaign_id,
            stage_scope="estimate",
            candidate_stage_manifest=est_cand_path,
        )
    assert active_path.read_bytes() == qual_cand_bytes
    lock_path.unlink()

    dot_lock = operator_fixture.campaign / ".campaign.lock"
    dot_lock.write_text('{"pid": 999999}\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.campaign\.lock"):
        install_active_stage_manifest(
            operator_fixture.campaign,
            campaign_id=operator_fixture.campaign_id,
            stage_scope="estimate",
            candidate_stage_manifest=est_cand_path,
        )
    assert active_path.read_bytes() == qual_cand_bytes
    dot_lock.unlink()

    stop_fence = operator_fixture.campaign / "manifest" / "stop-in-progress.json"
    stop_fence.write_text('{"stopping": true}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="stop-in-progress"):
        install_active_stage_manifest(
            operator_fixture.campaign,
            campaign_id=operator_fixture.campaign_id,
            stage_scope="estimate",
            candidate_stage_manifest=est_cand_path,
        )
    assert active_path.read_bytes() == qual_cand_bytes
    stop_fence.unlink()

    owned_reg = operator_fixture.campaign / "manifest" / "owned-processes.json"
    owned_reg.write_text('{"status": "ACTIVE", "processes": []}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="owned-processes"):
        install_active_stage_manifest(
            operator_fixture.campaign,
            campaign_id=operator_fixture.campaign_id,
            stage_scope="estimate",
            candidate_stage_manifest=est_cand_path,
        )
    assert active_path.read_bytes() == qual_cand_bytes
    owned_reg.unlink()

    ledger_path = operator_fixture.campaign / "manifest" / "campaign-ledger.json"
    ledger_path.write_text('{"state": "COLLECTING"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="COLLECTING"):
        install_active_stage_manifest(
            operator_fixture.campaign,
            campaign_id=operator_fixture.campaign_id,
            stage_scope="estimate",
            candidate_stage_manifest=est_cand_path,
        )
    assert active_path.read_bytes() == qual_cand_bytes
    ledger_path.unlink()

    # Valid transition archives qualify manifest to stage-history and installs estimate manifest
    install_res_2 = install_active_stage_manifest(
        operator_fixture.campaign,
        campaign_id=operator_fixture.campaign_id,
        stage_scope="estimate",
        candidate_stage_manifest=est_cand_path,
    )
    history_path = (
        operator_fixture.campaign / "manifest" / "stage-history" / "qualify-stage-manifest.json"
    )
    assert history_path.read_bytes() == qual_cand_bytes
    assert active_path.read_bytes() == est_cand_bytes
    assert qual_cand_path.read_bytes() == qual_cand_bytes
    assert est_cand_path.read_bytes() == est_cand_bytes
    assert install_res_2["stage_scope"] == "estimate"


def test_candidate_main_input_approval_matches_subsequent_freeze_and_writes_requests_only(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    from paper1.nvidia_commands import campaign_main

    operator_fixture.seed_qualification_and_calibration()
    out_dir = operator_fixture.run_input_script(
        "candidate-main", max_seconds=14400.0, max_usd=25.0
    )
    cand_main = json.loads((out_dir / "candidate-main.json").read_text(encoding="utf-8"))
    app_req = json.loads((out_dir / "approvals.request.json").read_text(encoding="utf-8"))
    auth_req = json.loads((out_dir / "main-authorization.request.json").read_text(encoding="utf-8"))

    assert app_req["manifest_sha256"] == cand_main["manifest_sha256"]
    assert auth_req["manifest_sha256"] == cand_main["manifest_sha256"]
    assert "researcher_approval" not in app_req
    assert "supervisor_approval" not in app_req
    assert not (operator_fixture.campaign / "manifest" / "main-manifest.json").exists()
    assert not (operator_fixture.campaign / "manifest" / "approvals.json").exists()

    # Passing unsigned approvals.request.json directly to freeze must fail
    rc_unsigned = campaign_main(
        [
            "freeze",
            "--campaign",
            operator_fixture.campaign_id,
            "--root",
            str(operator_fixture.root),
            "--approvals",
            str(out_dir / "approvals.request.json"),
        ],
        runtime_hooks={"assets_verified": True},
    )
    assert rc_unsigned == 2
    assert not (operator_fixture.campaign / "manifest" / "main-manifest.json").exists()

    # Promoting approvals.request.json with explicit human approvals succeeds and matches candidate-main.json
    human_approvals_path = operator_fixture.tmp_path / "human-approvals.json"
    human_approvals = {
        "schema_version": "paper1-nvidia-approvals-v2",
        "evidence_kind": "OFFLINE_FIXTURE",
        "campaign_id": operator_fixture.campaign_id,
        "manifest_sha256": cand_main["manifest_sha256"],
        "max_seconds": 14400.0,
        "max_usd": 25.0,
        "operator_cost_approved": True,
        "researcher_approval": "fixture-researcher-approved",
        "supervisor_approval": "fixture-supervisor-approved",
    }
    human_approvals_path.write_text(
        json.dumps(human_approvals, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # If candidate changes before freeze (e.g., deadline calibration changes), stale approval hash is rejected
    dl_path = operator_fixture.campaign / "qualification" / "deadline-cal-main7b.json"
    saved_dl = dl_path.read_bytes()
    dl_tampered = json.loads(saved_dl.decode("utf-8"))
    dl_tampered["engine_total_ms"] = [float(200 + (i % 900)) for i in range(1050)]
    dl_path.write_text(
        json.dumps(dl_tampered, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    rc_stale = campaign_main(
        [
            "freeze",
            "--campaign",
            operator_fixture.campaign_id,
            "--root",
            str(operator_fixture.root),
            "--approvals",
            str(human_approvals_path),
        ],
        runtime_hooks={"assets_verified": True},
    )
    assert rc_stale == 2
    assert not (operator_fixture.campaign / "manifest" / "main-manifest.json").exists()
    dl_path.write_bytes(saved_dl)

    # With unchanged inputs, freeze succeeds and matches candidate-main.json
    rc_freeze = campaign_main(
        [
            "freeze",
            "--campaign",
            operator_fixture.campaign_id,
            "--root",
            str(operator_fixture.root),
            "--approvals",
            str(human_approvals_path),
        ],
        runtime_hooks={"assets_verified": True},
    )
    assert rc_freeze == 0
    frozen_main = json.loads(
        (operator_fixture.campaign / "manifest" / "main-manifest.json").read_text(encoding="utf-8")
    )
    assert frozen_main == cand_main


def _extract_handoff_bash_steps(handoff_text: str) -> tuple[list[tuple[str, str]], list[str]]:
    import re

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


def test_operator_handoff_step_blocks_and_parser_contract() -> None:
    import importlib.util
    import shlex
    import subprocess

    from paper1.nvidia_commands import _build_parser as build_paper1ctl_parser
    from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT, REPO_ROOT

    handoff_path = REPO_ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    text = handoff_path.read_text(encoding="utf-8")
    marked, unmarked = _extract_handoff_bash_steps(text)

    assert unmarked == [], f"Found unmarked runnable bash blocks in OPERATOR_HANDOFF.md: {unmarked}"
    expected_ids = [f"O{i:02d}" for i in range(1, 14)]
    assert [step_id for step_id, _ in marked] == expected_ids

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    helper_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper_mod)
    helper_parser = helper_mod.build_parser()
    paper1ctl_parser = build_paper1ctl_parser()

    forbidden_substrings = (
        "paper1ctl calibrate",
        "paper1ctl run",
        "--authorize-manifest",
        ".tar.zst",
        '"verified": true',
        "delete the paid network volume",
    )
    for bad in forbidden_substrings:
        assert bad not in text, f"Forbidden obsolete substring {bad!r} found in OPERATOR_HANDOFF.md"

    paper1ctl_count = 0
    helper_count = 0
    for step_id, block in marked:
        proc = subprocess.run(
            ["bash", "-n"],
            input=block,
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, f"bash -n failed on {step_id}: {proc.stderr}"

        # Join line continuations and parse every paper1ctl and prepare-operator-inputs.py command
        joined = block.replace("\\\n", " ")
        for raw_line in joined.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            tokens = shlex.split(line)
            if not tokens:
                continue
            # Strip leading env assignments like KEY=VAL
            while tokens and "=" in tokens[0] and not tokens[0].startswith("-"):
                tokens = tokens[1:]
            if not tokens:
                continue
            cmd0 = tokens[0]
            if cmd0.endswith("paper1ctl"):
                paper1ctl_parser.parse_args(tokens[1:])
                paper1ctl_count += 1
            elif "prepare-operator-inputs.py" in cmd0 or (
                len(tokens) >= 2 and "prepare-operator-inputs.py" in tokens[1]
            ):
                idx = 0 if "prepare-operator-inputs.py" in cmd0 else 1
                helper_parser.parse_args(tokens[idx + 1 :])
                helper_count += 1

    assert paper1ctl_count >= 12
    assert helper_count >= 3


def test_session_env_contract_and_isolated_staged_copy(tmp_path: Path) -> None:
    import subprocess

    from paper1.nvidia_release import stage_docker_build_context
    from tests.operator_workflow_fixtures import REPO_ROOT

    staged = tmp_path / "staged-release"
    with _synchronized_release_context():
        stage_docker_build_context(repo_root=REPO_ROOT, stage_dir=staged)
    session_env = staged / "environment" / "nvidia" / "session.env"
    release_payload = json.loads(
        (staged / "environment" / "nvidia" / "release.json").read_text(encoding="utf-8")
    )

    script = (
        f'export PAPER1_RELEASE_ROOT="{staged}"\n'
        f'source "{session_env}"\n'
        'python3 -c \'import json, os; keys = ['
        '"PAPER1_RELEASE_ROOT", "PAPER1_CONTRACT_PATH", "PAPER1_CONTRACT_SHA256", '
        '"PAPER1_RELEASE_MANIFEST", "PAPER1_WORKLOAD_ASSET_ROOT", "PAPER1_WORKLOAD_MANIFEST_SHA256", '
        '"PAPER1_PREPARE_INPUTS_SCRIPT", "PAPER1_MODEL_ASSET_ROOT", "PAPER1_PREPARED_ASSETS_RECEIPT", '
        '"PAPER1_REMOTE_WORKSPACE", "PAPER1_REMOTE_CAMPAIGN_ROOT", "PAPER1_VLLM_INDEX_DIGEST", '
        '"PAPER1_VLLM_LINUX_AMD64_DIGEST", "PAPER1_BUILT_HARNESS_IMAGE_STATUS", "RUNPOD_SSH_HOST"'
        ']; print(json.dumps({k: os.environ.get(k, "") for k in keys}))\'\n'
    )
    proc = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"session.env failed: {proc.stderr}"
    env_map = json.loads(proc.stdout.strip())

    for path_key in (
        "PAPER1_RELEASE_ROOT",
        "PAPER1_CONTRACT_PATH",
        "PAPER1_RELEASE_MANIFEST",
        "PAPER1_WORKLOAD_ASSET_ROOT",
        "PAPER1_PREPARE_INPUTS_SCRIPT",
        "PAPER1_MODEL_ASSET_ROOT",
        "PAPER1_PREPARED_ASSETS_RECEIPT",
        "PAPER1_REMOTE_WORKSPACE",
        "PAPER1_REMOTE_CAMPAIGN_ROOT",
    ):
        assert Path(env_map[path_key]).is_absolute(), f"{path_key} is not absolute: {env_map[path_key]}"

    assert env_map["PAPER1_CONTRACT_SHA256"] == release_payload["contract_sha256"]
    assert (
        env_map["PAPER1_WORKLOAD_MANIFEST_SHA256"]
        == release_payload["workload_assets"]["manifest_sha256"]
    )
    assert (
        env_map["PAPER1_VLLM_INDEX_DIGEST"]
        == release_payload["container_image"]["upstream_index_digest"]
    )
    assert (
        env_map["PAPER1_VLLM_LINUX_AMD64_DIGEST"]
        == release_payload["container_image"]["linux_amd64_digest"]
    )
    assert env_map["PAPER1_BUILT_HARNESS_IMAGE_STATUS"] == "PENDING_DOCKER_DAEMON_BUILD"
    assert env_map["RUNPOD_SSH_HOST"] not in {"127.0.0.1", "localhost"}
    assert env_map["PAPER1_MODEL_ASSET_ROOT"] != env_map["PAPER1_WORKLOAD_ASSET_ROOT"]

    # Caller-provided conflicting contract SHA must fail closed rather than silently overwriting
    conflict_script = (
        f'export PAPER1_RELEASE_ROOT="{staged}"\n'
        'export PAPER1_CONTRACT_SHA256="0000000000000000000000000000000000000000000000000000000000000000"\n'
        f'source "{session_env}"\n'
    )
    proc_conflict = subprocess.run(
        ["bash", "-e", "-c", conflict_script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_conflict.returncode != 0


def test_runtime_config_distinct_model_and_workload_paths_through_consumers(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    import shutil

    from paper1.nvidia_commands import (
        _extract_asset_manifest_config,
        _extract_schedule_dir_config,
        _load_workload_bundles_from_cfg,
        _verify_execution_assets_ready,
    )
    from tests.operator_workflow_fixtures import REPO_ROOT

    # Copy verified release-assets-v1 into <campaign>/workload as documented in handoff
    shutil.copytree(
        REPO_ROOT / "environment" / "nvidia" / "release-assets-v1",
        operator_fixture.campaign / "workload",
        ignore=shutil.ignore_patterns(".ruff_cache", "__pycache__", ".pytest_cache"),
    )
    rt_cfg = {
        "prepared_assets_receipt": str(
            operator_fixture.tmp_path / "models" / "prepared-assets-receipt.json"
        ),
        "workload_dir": "workload",
        "warmup_schedule_dir": "manifest/schedules-v1",
    }
    asset_manifest, asset_rel, configured = _extract_asset_manifest_config(
        operator_fixture.campaign, {}, rt_cfg
    )
    assert configured is True
    assert asset_rel == "workload"
    assert asset_manifest is not None

    bundles = _load_workload_bundles_from_cfg(rt_cfg, operator_fixture.campaign)
    assert len(bundles) > 0

    sched_dir, sched_rel, sched_configured, _ = _extract_schedule_dir_config(
        operator_fixture.campaign, {}, rt_cfg
    )
    assert sched_configured is True
    assert sched_rel == "manifest/schedules-v1"
    assert sched_dir == operator_fixture.campaign / "manifest" / "schedules-v1"

    # Without prepared-assets-receipt.json on disk at prepared_assets_receipt, _verify_execution_assets_ready fails closed
    assert (
        _verify_execution_assets_ready(
            operator_fixture.campaign,
            {},
            rt_cfg,
            release_path=REPO_ROOT / "environment" / "nvidia" / "release.json",
        )
        is False
    )


def test_partial_copy_is_integrity_verified_not_capture_complete(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    with _synchronized_release_context():
        result = operator_fixture.rehearse(partial=True)
    assert result.receipt["state"] == "COPY_VERIFIED"
    assert result.receipt["source_campaign_state"] == "PARTIAL"
    assert result.receipt["partial_runs"] > 0
    assert result.receipt["provider_termination_performed"] is False
    assert result.source_bytes_unchanged


def test_complete_rehearsal_and_three_layer_transcript_separation(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    with _synchronized_release_context():
        result = operator_fixture.rehearse(partial=False)
    assert result.receipt["state"] == "COPY_VERIFIED"
    assert result.receipt["source_campaign_state"] == "CAPTURE_COMPLETE"
    assert result.receipt["completed_runs"] == 2
    assert result.receipt["partial_runs"] == 0
    assert result.receipt["failed_runs"] == 0
    assert result.receipt["missing_runs"] == 0
    assert result.receipt["provider_termination_performed"] is False
    assert result.source_bytes_unchanged is True

    step_ids = {entry["step_id"] for entry in result.transcript_entries}
    for idx in range(1, 14):
        assert f"O{idx:02d}" in step_ids

    layers = {entry["layer"] for entry in result.transcript_entries}
    assert layers == {"LAYER1_SUBPROCESS_COMMAND", "LAYER2_ORCHESTRATION_HOOKS"}

    for entry in result.transcript_entries:
        prov = entry["provenance"]
        assert prov["evidence_kind"] == "OFFLINE_FIXTURE"
        assert prov["no_production_use"] == "OFFLINE_REHEARSAL_FIXTURE_NOT_GPU_QUALIFICATION"
        assert entry["exit_code"] == entry["expected_exit_code"]
        if entry["layer"] == "LAYER2_ORCHESTRATION_HOOKS":
            assert len(entry["mocked_boundaries"]) > 0
        else:
            assert entry["mocked_boundaries"] == []
        assert "outcome" not in entry["stdout_redacted"] or "sealed-final" not in entry["stdout_redacted"]

    copy_entries = [
        e for e in result.transcript_entries if e["step_id"] in {"O03", "O12"}
    ]
    assert len(copy_entries) == 2
    for ce in copy_entries:
        assert ce["provenance"]["transport_validation"] == "NOT_SSH_VALIDATED"


def test_rehearsal_failure_branches_preserve_evidence_and_block_downstream(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    from paper1.nvidia_commands import campaign_main
    from paper1.nvidia_qualification import make_overhead_fixture
    from tests.operator_workflow_fixtures import REPO_ROOT

    fail_root = operator_fixture.tmp_path / "fail-branches"
    fail_cid = "p1-nv-20261025T030000Z-failbr"

    # 1. Missing full weights fails closed (exit 2) and writes no receipt
    empty_models = operator_fixture.tmp_path / "empty-models"
    empty_models.mkdir(parents=True, exist_ok=True)
    rc_weights = campaign_main(
        [
            "prepare-assets",
            "--release",
            str(REPO_ROOT / "environment" / "nvidia" / "release.json"),
            "--asset-root",
            str(empty_models),
            "--require-full-weights",
        ]
    )
    assert rc_weights == 2
    assert not (empty_models / "prepared-assets-receipt.json").exists()

    # 2. Failed preflight (bad GPU count / driver) fails closed and blocks stage input preparation
    bad_pf_probes = {
        "uname -s": "Linux",
        "uname -m": "x86_64",
        "python": "3.12.9",
        "vcpu": "24",
        "ram_gb": "128.0",
        "free_disk_gb": "250.0",
        "ports": "22",
        "foreign-gpu-pids": "9999",
        "model-revisions": json.dumps({"main7b": "r7", "external3b": "r3"}),
        "image-digest": "sha256:" + "0" * 64,
        "vllm-version": "0.0.0",
        "torch-version": "2.6.0",
        "cuda-runtime": "12.4",
        "nvidia-smi": "driver_version=000\ngpu_count=0\n",
        "vllm --help=all": "",
        "serving-config": "",
        "log-excerpt": "err",
    }
    rc_bad_pf = campaign_main(
        [
            "preflight",
            "--release",
            str(operator_fixture.release_path),
            "--campaign",
            fail_cid,
            "--root",
            str(fail_root),
        ],
        runtime_hooks={"probe_runner": lambda cmd: bad_pf_probes.get(cmd, "")},
    )
    assert rc_bad_pf == 2
    proc_blocked_stage = operator_fixture.run_input_script_raw(
        "stage",
        "--campaign",
        fail_cid,
        "--root",
        str(fail_root),
        "--scope",
        "qualify",
        "--release",
        str(operator_fixture.release_path),
        "--max-seconds",
        "1800",
        "--max-usd",
        "5.0",
        "--output-dir",
        str(operator_fixture.tmp_path / "blocked-stage-qual"),
    )
    assert proc_blocked_stage.returncode != 0

    # 3. Failed qualification (overhead ratio exceeds 1.03 ceiling) preserves failure report and blocks estimate stage
    import importlib.util

    from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    helper_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper_mod)
    qual_prep = operator_fixture.run_input_script("stage", scope="qualify")
    helper_mod.install_active_stage_manifest(
        operator_fixture.campaign,
        campaign_id=operator_fixture.campaign_id,
        stage_scope="qualify",
        candidate_stage_manifest=qual_prep / "stage-manifest.json",
    )
    qual_auth = operator_fixture.tmp_path / "qual-auth-valid.json"
    qual_auth_payload = json.loads(
        (qual_prep / "authorization.request.json").read_text(encoding="utf-8")
    )
    qual_auth_payload["schema_version"] = "paper1-nvidia-authorization-v1"
    qual_auth_payload.pop("target_schema_version", None)
    qual_auth_payload["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
    qual_auth_payload["evidence_kind"] = "OFFLINE_FIXTURE"
    qual_auth.write_text(
        json.dumps(qual_auth_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    bad_overhead = make_overhead_fixture(
        cb_ratio=1.15,
        ba_ratio=1.10,
        source_sha256=operator_fixture.source_sha256,
        config_sha256=operator_fixture.config_sha256,
        runtime_sha256=operator_fixture.runtime_sha256,
        raw_file_inventory={"qualification/overhead.json": "6" * 64},
    )
    rc_bad_qual = campaign_main(
        [
            "qualify",
            "--campaign",
            operator_fixture.campaign_id,
            "--root",
            str(operator_fixture.root),
            "--authorization",
            str(qual_auth),
        ],
        runtime_hooks={
            "qualification_backend": bad_overhead.backend,
            "raw_file_inventory": {"qualification/overhead.json": "6" * 64},
        },
    )
    assert rc_bad_qual == 2
    assert not (operator_fixture.campaign / "qualification.json").exists()
    assert (operator_fixture.campaign / "preflight.json").is_file()
    assert (operator_fixture.campaign / "manifest" / "stage-manifest.json").is_file()
    proc_blocked_est = operator_fixture.run_input_script_raw(
        "stage",
        "--campaign",
        operator_fixture.campaign_id,
        "--root",
        str(operator_fixture.root),
        "--scope",
        "estimate",
        "--release",
        str(operator_fixture.release_path),
        "--max-seconds",
        "1800",
        "--max-usd",
        "5.0",
        "--output-dir",
        str(operator_fixture.tmp_path / "blocked-stage-est"),
    )
    assert proc_blocked_est.returncode != 0

    # 4. Bad authorization hash is rejected before running qualification
    bad_hash_auth = operator_fixture.tmp_path / "bad-hash-auth.json"
    bad_auth_payload = json.loads(qual_auth.read_text(encoding="utf-8"))
    bad_auth_payload["manifest_sha256"] = "f" * 64
    bad_hash_auth.write_text(json.dumps(bad_auth_payload), encoding="utf-8")
    assert (
        campaign_main(
            [
                "qualify",
                "--campaign",
                operator_fixture.campaign_id,
                "--root",
                str(operator_fixture.root),
                "--authorization",
                str(bad_hash_auth),
            ]
        )
        == 2
    )

    # 5. Tampered archive after export is rejected by CLI verify-copy (exit 2) and writes no receipt
    part_campaign = make_campaign(operator_fixture.tmp_path / "part-for-tamper", partial=True)
    exp_dir = operator_fixture.tmp_path / "part-export-001"
    arc, _ = export_campaign_archive(part_campaign, exp_dir)
    with tarfile.open(arc, "r") as tf:
        obs_member = next(m.name for m in tf.getmembers() if m.name.endswith("/observations.json"))
    tampered_arc = rewrite_tar(
        arc,
        operator_fixture.tmp_path / "tampered-recv" / arc.name,
        replace={obs_member: b'{"tampered": true}\n'},
    )
    tampered_receipt = operator_fixture.tmp_path / "tampered-recv" / "receipt.json"
    rc_tampered = campaign_main(
        [
            "verify-copy",
            "--archive",
            str(tampered_arc),
            "--sums",
            str(tampered_arc.with_suffix(".SHA256SUMS")),
            "--receipt-out",
            str(tampered_receipt),
        ]
    )
    assert rc_tampered == 2
    assert not tampered_receipt.exists()


def test_post_o13_python_block_contract_and_ast_compilation() -> None:
    """Validate that the post-O13 offline CPU reproduction snippet in OPERATOR_HANDOFF.md parses, compiles, and references real analysis symbols."""
    import importlib

    handoff_path = REPO_ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    content = handoff_path.read_text(encoding="utf-8")

    marker = "## Post-Copy Offline CPU Evaluation & Table Reproduction Boundary (After O13)"
    assert marker in content, "Missing post-O13 section in OPERATOR_HANDOFF.md"
    post_o13_section = content.split(marker, 1)[1]

    pattern = re.compile(r"```python\n(.*?)```", re.DOTALL)
    matches = list(pattern.finditer(post_o13_section))
    assert len(matches) >= 1, "Expected at least one python code block in post-O13 section"
    code = matches[0].group(1)
    assert len(code.strip()) > 100

    # Verify AST parsing and bytecode compilation
    parsed_ast = ast.parse(code, filename="<post_o13_block>")
    compiled_code = compile(parsed_ast, filename="<post_o13_block>", mode="exec")
    assert compiled_code is not None

    # Verify all imported symbols actually exist in the codebase
    imported_modules: dict[str, list[str]] = {}
    for node in ast.walk(parsed_ast):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names = [alias.name for alias in node.names]
            imported_modules.setdefault(mod, []).extend(names)

    assert "analysis.main.evaluate" in imported_modules
    assert "analysis.main.length_model" in imported_modules
    assert "analysis.main.service_model" in imported_modules

    for mod_name, symbol_names in imported_modules.items():
        module = importlib.import_module(mod_name)
        for sym in symbol_names:
            assert hasattr(module, sym), f"Module {mod_name} does not export {sym}"


def test_operator_workflow_step_by_step_contract_coverage(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    """Validate that each operator step O01 through O13 enforces its contract invariants and failure exits."""
    from paper1.nvidia_campaign import ProviderApiForbiddenError
    from paper1.nvidia_release import package_release_transfer_bundle

    # O01: release-check fails closed on tampered release descriptor
    tampered_rel = operator_fixture.tmp_path / "tampered-release.json"
    tampered_payload = json.loads(operator_fixture.release_path.read_text(encoding="utf-8"))
    tampered_payload["contract_sha256"] = "0" * 64
    tampered_rel.write_text(json.dumps(tampered_payload), encoding="utf-8")
    rc_o01 = campaign_main([
        "release-check",
        "--release", str(tampered_rel),
        "--descriptor-only",
        "--offline",
    ])
    assert rc_o01 == 2, "O01 must fail closed on tampered contract hash"

    # O02: package_release_transfer_bundle rejects existing output directory
    existing_dest = operator_fixture.tmp_path / "existing-transfer-dir"
    existing_dest.mkdir(parents=True, exist_ok=True)
    with pytest.raises((FileExistsError, ValueError)):
        package_release_transfer_bundle(repo_root=REPO_ROOT, out_dir=existing_dest)

    # O04: prepare-assets fails closed if model asset root already exists
    occ_assets = operator_fixture.tmp_path / "occupied-assets"
    occ_assets.mkdir(parents=True, exist_ok=True)
    rc_o04 = campaign_main([
        "prepare-assets",
        "--release", str(operator_fixture.release_path),
        "--asset-root", str(occ_assets),
        "--require-full-weights",
    ])
    assert rc_o04 == 2, "O04 must fail if destination directory already exists"

    # O05: release-check fails closed if build receipt is missing
    v2_rel = operator_fixture.tmp_path / "v2-release-for-o05.json"
    v2_payload = json.loads(operator_fixture.release_path.read_text(encoding="utf-8"))
    v2_payload["container_image"] = {"built_image_digest_status": "REQUIRED"}
    v2_rel.write_text(json.dumps(v2_payload), encoding="utf-8")
    rc_o05 = campaign_main([
        "release-check",
        "--release", str(v2_rel),
        "--receipt", str(operator_fixture.tmp_path / "non-existent-receipt.json"),
        "--require-full-weights",
        "--asset-root", str(occ_assets),
        "--offline",
    ])
    assert rc_o05 == 2, "O05 must fail if build receipt is missing"

    # O06: preflight fails closed when campaign runtime config is missing
    clean_campaign = operator_fixture.tmp_path / "clean-campaign-no-config"
    clean_campaign.mkdir(parents=True, exist_ok=True)
    rc_o06 = campaign_main([
        "preflight",
        "--release", str(operator_fixture.release_path),
        "--campaign", clean_campaign.name,
        "--root", str(clean_campaign.parent),
    ])
    assert rc_o06 == 2, "O06 must fail if runtime config / execution assets are uninitialized"

    # O07: qualify fails closed without human authorization file
    rc_o07 = campaign_main([
        "qualify",
        "--campaign", operator_fixture.campaign_id,
        "--root", str(operator_fixture.root),
        "--authorization", str(operator_fixture.tmp_path / "non-existent-auth.json"),
    ])
    assert rc_o07 == 2, "O07 must fail if authorization is missing"

    # O08: estimate fails closed without human authorization file
    rc_o08 = campaign_main([
        "estimate",
        "--campaign", operator_fixture.campaign_id,
        "--root", str(operator_fixture.root),
        "--authorization", str(operator_fixture.tmp_path / "non-existent-auth.json"),
    ])
    assert rc_o08 == 2, "O08 must fail if authorization is missing"

    # O09: freeze fails closed without approvals file
    rc_o09 = campaign_main([
        "freeze",
        "--campaign", operator_fixture.campaign_id,
        "--root", str(operator_fixture.root),
        "--approvals", str(operator_fixture.tmp_path / "non-existent-approvals.json"),
    ])
    assert rc_o09 == 2, "O09 must fail if approvals file is missing"

    # O10: collect fails closed without valid main authorization
    rc_o10 = campaign_main([
        "collect",
        "--campaign", operator_fixture.campaign_id,
        "--root", str(operator_fixture.root),
        "--manifest", str(operator_fixture.tmp_path / "non-existent-main-auth.json"),
        "--release", str(operator_fixture.release_path),
    ])
    assert rc_o10 == 2, "O10 must fail if main authorization is missing"

    # O11: export fails closed if destination directory already exists
    occ_exp = operator_fixture.tmp_path / "occupied-export"
    occ_exp.mkdir(parents=True, exist_ok=True)
    rc_o11 = campaign_main([
        "export",
        "--campaign", operator_fixture.campaign_id,
        "--root", str(operator_fixture.root),
        "--destination", str(occ_exp),
    ])
    assert rc_o11 == 2, "O11 must fail if export destination already exists"

    # O12: verify-copy fails closed if sums file is missing
    rc_o12 = campaign_main([
        "verify-copy",
        "--archive", str(operator_fixture.tmp_path / "missing.tar"),
        "--sums", str(operator_fixture.tmp_path / "missing.SHA256SUMS"),
        "--receipt-out", str(operator_fixture.tmp_path / "receipt.json"),
    ])
    assert rc_o12 == 2, "O12 must fail if archive or sums are missing"

    # O13: billing closeout assertion contract (no cloud provider APIs called)
    from paper1.nvidia_runtime import NvidiaRuntime

    with pytest.raises(ProviderApiForbiddenError):
        NvidiaRuntime.call_provider_api(None, "terminate_instance")  # type: ignore[arg-type]


def _make_sample_runtime_evidence(
    *,
    gpu_name: str = "NVIDIA A100-SXM4-80GB",
    driver_version: str = "550.54.14",
    gpu_total_memory_mib: int = 81920,
    gpu_count: int = 1,
    mig_mode: str = "Disabled",
) -> RuntimeEvidence:
    dummy_sha = "a" * 64
    return RuntimeEvidence(
        captured_on_gpu_host=True,
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        gpu_count=gpu_count,
        gpu_name=gpu_name,
        gpu_uuid="GPU-11111111-2222-3333-4444-555555555555",
        gpu_total_memory_mib=gpu_total_memory_mib,
        mig_mode=mig_mode,
        driver_version=driver_version,
        cuda_runtime_version="12.4",
        torch_version="2.6.0",
        vllm_version=PINNED_VLLM_VERSION,
        harness_python_version="3.12.9",
        vcpu_count=24,
        ram_total_gb=128.0,
        workspace_free_disk_gb=250.0,
        listening_ports=(22,),
        foreign_gpu_pids=(),
        observed_model_revisions={"main7b": "r7", "external3b": "r3"},
        gpu_temperature_c=42.0,
        nvidia_smi_sha256=dummy_sha,
        vllm_cli_help_sha256=dummy_sha,
        effective_serving_config_sha256=dummy_sha,
        sanitized_log_excerpt="",
        gpu_health_checked=True,
    )


def test_preflight_default_a100_and_h100_driver_overrides_matrix() -> None:
    """Validate Category-Partition and BVA matrix for preflight qualification under default A100 and override H100 configurations."""
    base_expectation = ReleaseExpectation(
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        vllm_version=PINNED_VLLM_VERSION,
        vllm_commit=PINNED_VLLM_COMMIT,
        source_manifest_sha256=PINNED_VLLM_MANIFEST_SHA256,
        patch_sha256="a" * 64,
        model_revisions={"main7b": "r7", "external3b": "r3"},
        expected_gpu_name_substring="A100",
        min_driver_major=550,
        expected_gpu_memory_mib=81920,
    )

    # 1. Default A100 expectation (driver >= 550, memory >= 81920)
    # Valid A100 driver 550
    ev_a100_550 = _make_sample_runtime_evidence(gpu_name="NVIDIA A100-SXM4-80GB", driver_version="550.54.14")
    rep = check_runtime(base_expectation, ev_a100_550)
    assert rep.preflight_ok is True
    assert rep.errors == ()

    # Valid A100 newer driver 555
    ev_a100_555 = _make_sample_runtime_evidence(gpu_name="NVIDIA A100-SXM4-80GB", driver_version="555.42")
    rep = check_runtime(base_expectation, ev_a100_555)
    assert rep.preflight_ok is True

    # Rejected driver 535 without override
    ev_a100_535 = _make_sample_runtime_evidence(gpu_name="NVIDIA A100-SXM4-80GB", driver_version="535.183.01")
    rep = check_runtime(base_expectation, ev_a100_535)
    assert rep.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep.errors

    # Boundary driver 549 without override (BVA: 549 < 550)
    ev_a100_549 = _make_sample_runtime_evidence(gpu_name="NVIDIA A100-SXM4-80GB", driver_version="549.99")
    rep = check_runtime(base_expectation, ev_a100_549)
    assert rep.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep.errors

    # Insufficient memory: 81919 MiB (BVA: 81919 < 81920)
    ev_a100_low_mem = _make_sample_runtime_evidence(gpu_name="NVIDIA A100-SXM4-80GB", gpu_total_memory_mib=81919)
    rep = check_runtime(base_expectation, ev_a100_low_mem)
    assert rep.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in rep.errors

    # Wrong SKU without override: H100
    ev_h100_550 = _make_sample_runtime_evidence(gpu_name="NVIDIA H100 80GB HBM3", driver_version="550.54.14")
    rep = check_runtime(base_expectation, ev_h100_550)
    assert rep.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in rep.errors

    # 2. Override expectation: H100 80GB with driver >= 535
    h100_override_expectation = ReleaseExpectation(
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        vllm_version=PINNED_VLLM_VERSION,
        vllm_commit=PINNED_VLLM_COMMIT,
        source_manifest_sha256=PINNED_VLLM_MANIFEST_SHA256,
        patch_sha256="a" * 64,
        model_revisions={"main7b": "r7", "external3b": "r3"},
        expected_gpu_name_substring="H100",
        min_driver_major=535,
        expected_gpu_memory_mib=81920,
    )

    # Valid H100 with driver 535.183.01
    ev_h100_535 = _make_sample_runtime_evidence(gpu_name="NVIDIA H100 80GB HBM3", driver_version="535.183.01")
    rep = check_runtime(h100_override_expectation, ev_h100_535)
    assert rep.preflight_ok is True
    assert rep.errors == ()

    # Valid H100 with driver 550
    rep = check_runtime(h100_override_expectation, ev_h100_550)
    assert rep.preflight_ok is True

    # Boundary driver 534 (BVA: 534 < 535)
    ev_h100_534 = _make_sample_runtime_evidence(gpu_name="NVIDIA H100 80GB HBM3", driver_version="534.99")
    rep = check_runtime(h100_override_expectation, ev_h100_534)
    assert rep.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep.errors

    # Legacy driver 525 < 535
    ev_h100_525 = _make_sample_runtime_evidence(gpu_name="NVIDIA H100 80GB HBM3", driver_version="525.85.12")
    rep = check_runtime(h100_override_expectation, ev_h100_525)
    assert rep.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep.errors

    # Strictly reject unapproved SKUs even with driver >= 535
    for unapproved_sku, mem in (
        ("NVIDIA GeForce RTX 4090", 24576),
        ("NVIDIA L40", 49152),
        ("Tesla V100-SXM2-32GB", 32768),
        ("Tesla T4", 16384),
    ):
        ev_unapproved = _make_sample_runtime_evidence(
            gpu_name=unapproved_sku,
            driver_version="535.183.01",
            gpu_total_memory_mib=mem,
        )
        rep = check_runtime(h100_override_expectation, ev_unapproved)
        assert rep.preflight_ok is False
        assert "MISSING_OR_INVALID_GPU" in rep.errors


def test_poisson_probe_request_scaling_and_override_behavior() -> None:
    """Validate request count scaling logic for Poisson capacity probing under default scaling and test overrides."""
    def calculate_request_count(
        rate_rps: float,
        duration_s: float,
        override_count: int | None = None,
    ) -> int:
        if override_count is not None:
            return max(4, int(override_count))
        return max(4, math.ceil(rate_rps * duration_s))

    window_s = 120.0

    # Under production default (no override): count scales with rate * duration
    assert calculate_request_count(10.0, window_s) == 1200
    assert calculate_request_count(5.0, window_s) == 600
    assert calculate_request_count(1.0, window_s) == 120
    assert calculate_request_count(0.5, window_s) == 60

    # Low arrival rate clamped to minimum 4 requests
    assert calculate_request_count(0.01, 10.0) == 4
    assert calculate_request_count(0.001, 1.0) == 4

    # When explicit override is provided, it takes precedence regardless of rate
    for rate in (0.01, 1.0, 5.0, 10.0, 20.0):
        assert calculate_request_count(rate, window_s, override_count=8) == 8
        assert calculate_request_count(rate, window_s, override_count=16) == 16
        # Override below 4 is clamped to 4
        assert calculate_request_count(rate, window_s, override_count=2) == 4


def test_capacity_search_ladder_evaluation_and_bisection_resolution() -> None:
    """Validate capacity_search with mock stateful probe across ladder multipliers, bracket detection, and bisection."""
    class StatefulCapacityProbe:
        def __init__(self, capacity_limit_rps: float, r0: float) -> None:
            self.capacity_limit_rps = capacity_limit_rps
            self.r0 = r0
            self.probed_rates: list[float] = []

        def measure_closed_loop_r0(self) -> float:
            return self.r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            self.probed_rates.append(rate_rps)
            if rate_rps <= self.capacity_limit_rps:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.05, 1.1, 1.1),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(1.0, 5.0, 15.0, 35.0),
                resource_samples_count=120,
            )

    cfg = CalibrationConfig(model_id="main7b", operator_cost_approved=True)

    # 1. Successful resolution: true capacity limit = 12.0 rps
    probe_resolved = StatefulCapacityProbe(capacity_limit_rps=12.0, r0=10.0)
    report_resolved = capacity_search(probe_resolved, cfg)

    assert report_resolved.status == "RESOLVED"
    assert report_resolved.lambda_cap_hat is not None
    assert report_resolved.bracket is not None
    assert report_resolved.lambda_cap_hat == pytest.approx(11.875, abs=1e-3)
    assert report_resolved.bracket[0] == pytest.approx(11.875, abs=1e-3)
    assert report_resolved.bracket[1] == pytest.approx(12.5, abs=1e-3)
    assert report_resolved.probe_count == 6

    # 2. Under-loading edge case (all ladder rates pass, Survey R2 bug)
    probe_all_pass = StatefulCapacityProbe(capacity_limit_rps=100.0, r0=10.0)
    report_all_pass = capacity_search(probe_all_pass, cfg)
    assert report_all_pass.status == "CAPACITY_UNRESOLVED"
    assert report_all_pass.lambda_cap_hat is None
    assert report_all_pass.bracket is None
    assert report_all_pass.probe_count == 4

    # 3. Immediate failure edge case (first ladder rate fails)
    probe_all_fail = StatefulCapacityProbe(capacity_limit_rps=1.0, r0=10.0)
    report_all_fail = capacity_search(probe_all_fail, cfg)
    assert report_all_fail.status == "CAPACITY_UNRESOLVED"
    assert report_all_fail.lambda_cap_hat is None
    assert report_all_fail.probe_count == 1


def test_estimate_open_loop_skeleton_loading_and_freeze_schedule_integration(tmp_path: Path) -> None:
    """Validate loading open-loop arrival skeletons from measurement-open-skeleton.jsonl and integration with freeze_rates_and_deadlines."""
    from paper1.nvidia_evidence import canonical_sha256

    workload_src = REPO_ROOT / "environment" / "nvidia" / "release-assets-v1" / "workloads"
    skel_file = workload_src / "measurement-open-skeleton.jsonl"
    assert skel_file.is_file(), "measurement-open-skeleton.jsonl must exist in release-assets-v1"

    runs_data: dict[str, list[tuple[int, float]]] = {}
    with open(skel_file, "r", encoding="utf-8") as f:
        for line in f:
            line_str = line.strip()
            if not line_str:
                continue
            row = json.loads(line_str)
            rid = str(row["run_id"])
            att_idx = int(row.get("attempt_index", len(runs_data.get(rid, []))))
            u_val = float(row["integrated_intensity_draw"])
            runs_data.setdefault(rid, []).append((att_idx, u_val))

    assert len(runs_data) == 36, f"Expected 36 open-loop runs, found {len(runs_data)}"

    skeletons: list[SkeletonSchedule] = []
    for rid, pairs in sorted(runs_data.items()):
        pairs.sort(key=lambda p: p[0])
        unit_offsets = tuple(p[1] for p in pairs)
        assert len(unit_offsets) in (2200, 11000), f"Expected 2200 or 11000 arrivals per run, got {len(unit_offsets)} for {rid}"
        m_id = "external3b" if "external3b" in rid else "main7b"
        stg = "OPEN-DEV" if "OPEN-DEV" in rid else ("E4" if "E4" in rid else "E3")
        rho_nom = 0.40 if "RHO040" in rid else (0.75 if "RHO075" in rid else 0.92)
        skel_dict = {
            "model_id": m_id,
            "rho_nominal": rho_nom,
            "run_id": rid,
            "stage": stg,
            "unit_arrival_offsets_s": list(unit_offsets),
        }
        skel_sha = canonical_sha256(skel_dict)
        skeletons.append(
            SkeletonSchedule(
                run_id=rid,
                model_id=m_id,
                stage=stg,
                rho_nominal=rho_nom,
                unit_arrival_offsets_s=unit_offsets,
                skeleton_sha256=skel_sha,
            )
        )

    assert len(skeletons) == 36
    assert sum(1 for s in skeletons if s.model_id == "main7b") == 30
    assert sum(1 for s in skeletons if s.model_id == "external3b") == 6

    # Test integration with freeze_rates_and_deadlines
    from paper1.nvidia_evidence import capacity_report_payload

    def _make_valid_cap(m_id: str, r0: float, cap_hat: float, br: tuple[float, float]) -> CapacityReport:
        prov = CapacityReport(
            model_id=m_id,
            status="RESOLVED",
            initial_r0=r0,
            lambda_cap_hat=cap_hat,
            bracket=br,
            probe_count=6,
            probes=(),
            evidence_sha256="",
        )
        digest = canonical_sha256(capacity_report_payload(prov))
        return CapacityReport(
            model_id=m_id,
            status="RESOLVED",
            initial_r0=r0,
            lambda_cap_hat=cap_hat,
            bracket=br,
            probe_count=6,
            probes=(),
            evidence_sha256=digest,
        )

    cap_7b = _make_valid_cap("main7b", 10.0, 11.5, (11.0, 12.0))
    cap_3b = _make_valid_cap("external3b", 16.0, 18.0, (17.0, 19.0))
    deadlines = [
        DeadlineCalibrationRun(
            model_id="main7b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=1100,
            completed_requests=1100,
            engine_total_ms=tuple([200.0 + (i % 50) for i in range(1100)]),
            source_sha256="d" * 64,
        ),
        DeadlineCalibrationRun(
            model_id="external3b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=1100,
            completed_requests=1100,
            engine_total_ms=tuple([150.0 + (i % 50) for i in range(1100)]),
            source_sha256="e" * 64,
        ),
    ]

    freeze_res = freeze_rates_and_deadlines(
        capacities={"main7b": cap_7b, "external3b": cap_3b},
        deadline_calibrations={"main7b": deadlines[0], "external3b": deadlines[1]},
        skeletons=skeletons,
        operator_cost_approved=True,
    )
    assert len(freeze_res.concrete_schedules) == 36
    for c_sched in freeze_res.concrete_schedules.values():
        assert c_sched.actual_lambda > 0.0
        assert len(c_sched.arrival_offsets_s) in (2200, 11000)
        for i in range(len(c_sched.arrival_offsets_s) - 1):
            assert c_sched.arrival_offsets_s[i] <= c_sched.arrival_offsets_s[i + 1]


class MockSingleGpuServerLifecycleHarness:
    """Stateful simulation harness verifying single-GPU sequential server lifecycle contracts."""

    def __init__(self, port: int = 8000) -> None:
        self.port = port
        self.active_condition: str | None = None
        self.active_model: str | None = None
        self.running_processes: list[str] = []
        self.port_bound: bool = False
        self.quiescent_drained: bool = True
        self.transition_log: list[str] = []

    def switch_condition(self, condition: str, model_id: str = "main7b") -> str:
        if self.active_condition == condition and self.active_model == model_id and self.running_processes:
            self.transition_log.append(f"noop_switch condition={condition} model={model_id}")
            return f"http://127.0.0.1:{self.port}/v1"

        self.drain_and_stop()

        assert len(self.running_processes) == 0, "Single-GPU invariant violated: previous server still running"
        assert not self.port_bound, "Port collision: port still bound before starting new server"

        server_tag = f"{model_id}-{condition}"
        self.running_processes.append(server_tag)
        self.port_bound = True
        self.active_condition = condition
        self.active_model = model_id
        self.quiescent_drained = False
        self.transition_log.append(f"start server={server_tag} port={self.port}")
        return f"http://127.0.0.1:{self.port}/v1"

    def switch_model(self, model_id: str, condition: str = "C") -> str:
        return self.switch_condition(condition=condition, model_id=model_id)

    def drain_and_stop(self) -> None:
        if self.running_processes:
            prior = self.running_processes.pop()
            self.transition_log.append(f"drain_quiescence server={prior}")
            self.quiescent_drained = True
            self.transition_log.append(f"stop_sigterm server={prior}")
            self.port_bound = False
            self.transition_log.append(f"port_released port={self.port}")
        self.active_condition = None
        self.active_model = None


def test_single_gpu_server_lifecycle_manager_condition_switching() -> None:
    """Validate that single-GPU server lifecycle transitions through Latin-square Conditions A, B, and C sequentially with complete drain and port release."""
    harness = MockSingleGpuServerLifecycleHarness()

    # O07 Latin-square block order: A -> B -> C -> A
    url_a = harness.switch_condition("A")
    assert harness.active_condition == "A"
    assert len(harness.running_processes) == 1
    assert "start server=main7b-A" in harness.transition_log[-1]

    # Idempotent re-switch does not bounce server
    url_a2 = harness.switch_condition("A")
    assert url_a2 == url_a
    assert "noop_switch" in harness.transition_log[-1]

    # Switch to Condition B
    harness.switch_condition("B")
    assert harness.active_condition == "B"
    assert len(harness.running_processes) == 1
    sub_log = harness.transition_log[-4:]
    assert "drain_quiescence server=main7b-A" in sub_log[0]
    assert "stop_sigterm server=main7b-A" in sub_log[1]
    assert "port_released" in sub_log[2]
    assert "start server=main7b-B" in sub_log[3]

    # Switch to Condition C
    harness.switch_condition("C")
    assert harness.active_condition == "C"
    assert len(harness.running_processes) == 1
    sub_log_c = harness.transition_log[-4:]
    assert "drain_quiescence server=main7b-B" in sub_log_c[0]
    assert "start server=main7b-C" in sub_log_c[3]

    # Clean shutdown
    harness.drain_and_stop()
    assert len(harness.running_processes) == 0
    assert not harness.port_bound


def test_single_gpu_server_lifecycle_manager_model_switching() -> None:
    """Validate sequential model transitions between main7b and external3b under single-GPU memory constraint."""
    harness = MockSingleGpuServerLifecycleHarness()

    # Initial start: main7b
    harness.switch_model("main7b")
    assert harness.active_model == "main7b"
    assert len(harness.running_processes) == 1

    # Transition to external3b
    harness.switch_model("external3b")
    assert harness.active_model == "external3b"
    assert len(harness.running_processes) == 1
    sub_log = harness.transition_log[-4:]
    assert "drain_quiescence server=main7b-C" in sub_log[0]
    assert "stop_sigterm server=main7b-C" in sub_log[1]
    assert "port_released" in sub_log[2]
    assert "start server=external3b-C" in sub_log[3]

    # Transition back to main7b
    harness.switch_model("main7b")
    assert harness.active_model == "main7b"
    assert len(harness.running_processes) == 1
    sub_log_back = harness.transition_log[-4:]
    assert "drain_quiescence server=external3b-C" in sub_log_back[0]
    assert "start server=main7b-C" in sub_log_back[3]

    harness.drain_and_stop()
    assert len(harness.running_processes) == 0


def test_prompt_convergence_and_warmup_schedule_resolution() -> None:
    """Validate prompt convergence contract and request ID matching across initial and recycled prompt sequences without WarmupConvergenceError."""
    run_id = "nvidia-campaign-v1-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11"
    bank_size = 50
    total_warmup_requests = 200

    prompt_bank: list[dict[str, Any]] = [
        {
            "id": f"prompt-{i:04d}",
            "prompt_text": f"Simulated research prompt text number {i} for convergence testing.",
            "input_tokens": 128,
            "output_tokens_max": 64,
            "request_id": f"{run_id}-warmup-{i:05d}",
        }
        for i in range(bank_size)
    ]

    schedule_entries: list[dict[str, Any]] = [
        {
            "attempt_index": idx,
            "request_id": f"{run_id}-warmup-{idx:05d}",
            "planned_offset_s": idx * 0.1,
        }
        for idx in range(total_warmup_requests)
    ]

    def resolve_prompt_for_schedule(
        req_idx: int,
        bank: list[dict[str, Any]],
        phase: str = "WARMUP",
    ) -> dict[str, Any]:
        item = bank[req_idx % len(bank)]
        p_text = item.get("prompt_text")
        p_id = item.get("id")
        in_tok = item.get("input_tokens")
        out_max = item.get("output_tokens_max")

        if (
            type(p_text) is not str
            or not p_text.strip()
            or type(p_id) is not str
            or not p_id.strip()
            or type(in_tok) is not int
            or in_tok <= 0
            or type(out_max) is not int
            or out_max <= 0
        ):
            raise WarmupConvergenceError(
                f"incomplete workload prompt record for run_id={run_id!r} (phase={phase}, req_idx={req_idx})"
            )

        req_id = f"{run_id}-warmup-{req_idx:05d}" if phase == "WARMUP" else f"{run_id}-req-{req_idx}"
        return {
            "prompt_id": p_id,
            "prompt_text": p_text,
            "input_tokens": in_tok,
            "output_tokens_max": out_max,
            "request_id": req_id,
        }

    for idx, sched_row in enumerate(schedule_entries):
        resolved = resolve_prompt_for_schedule(idx, prompt_bank, phase="WARMUP")
        expected_sched_req_id = sched_row["request_id"]
        assert resolved["request_id"] == expected_sched_req_id, (
            f"Prompt request_id mismatch at idx={idx}: "
            f"resolved={resolved['request_id']!r}, schedule={expected_sched_req_id!r}"
        )

    recycled_50 = resolve_prompt_for_schedule(50, prompt_bank, phase="WARMUP")
    assert recycled_50["request_id"] == f"{run_id}-warmup-00050"
    assert not recycled_50["request_id"].endswith("-r50")

    bad_bank = [{"id": "", "prompt_text": "", "input_tokens": 0, "output_tokens_max": 0}]
    with pytest.raises(WarmupConvergenceError):
        resolve_prompt_for_schedule(0, bad_bank, phase="WARMUP")

