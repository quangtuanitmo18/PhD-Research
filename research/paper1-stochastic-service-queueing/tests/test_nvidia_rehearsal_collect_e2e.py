"""Rehearsal collect end to end (decision 2026-11-20-paper1-v4-rehearsal-mode-note.md, §9).

A frozen pilot campaign (the e2e fixture) is copied into a rehearsal campaign; collect runs the four
rehearsal runs at reduced targets with the production collector and a fake engine. The pilot
directory must not change; every bundle carries the flag; real paths refuse rehearsal data.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from analysis.preregistered import campaign_rows
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_rehearsal as rh
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)


def _tree_hashes(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for dirpath, _d, files in os.walk(root):
        for name in files:
            p = Path(dirpath) / name
            if not p.is_symlink():
                out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


@pytest.fixture(scope="module")
def rehearsal_run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("rehearsal-e2e")
    seeded, pilot_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp / "pilot")
    pilot_before = _tree_hashes(pilot_dir)
    reh_root = tmp / "rehearsal"
    reh_dir = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=reh_root)
    engine, sampler = FakeEngine(trace_path), SamplerLog()
    all_hooks = {**collect_hooks(seeded, reh_dir, runs, hooks, engine, sampler), "rehearsal_root": reh_root}
    rc = cmds.campaign_main(
        ["collect", "--campaign", PILOT, "--root", str(reh_root), "--manifest", str(reh_dir / "main.json")],
        runtime_hooks=all_hooks,
    )
    return {
        "tmp": tmp, "rc": rc, "pilot_dir": pilot_dir, "pilot_before": pilot_before, "reh_dir": reh_dir,
        "reh_root": reh_root, "runs": runs, "hooks": all_hooks, "seeded_root": seeded.root,
    }


def test_rehearsal_collects_exactly_the_four_runs(rehearsal_run) -> None:
    assert rehearsal_run["rc"] == 0
    ledger = json.loads((rehearsal_run["reh_dir"] / "manifest" / "campaign-ledger.json").read_text())
    done = {rid for rid, e in ledger["runs"].items() if e.get("status") == "COMPLETE"}
    expected = {r.run_id for r in rh.select_rehearsal_runs(rehearsal_run["runs"])}
    assert done == expected and len(done) == 4


def test_every_rehearsal_bundle_carries_the_flag(rehearsal_run) -> None:
    bundles = list((rehearsal_run["reh_dir"] / "raw").glob("*/bundle.json"))
    assert len(bundles) == 4
    assert all(json.loads(b.read_text())["rehearsal"] is True for b in bundles)


def test_the_pilot_directory_is_unchanged(rehearsal_run) -> None:
    assert _tree_hashes(rehearsal_run["pilot_dir"]) == rehearsal_run["pilot_before"]
    assert not (rehearsal_run["pilot_dir"] / "raw").exists() or not any((rehearsal_run["pilot_dir"] / "raw").iterdir())


def test_rehearsal_refuses_calibration_stages(rehearsal_run) -> None:
    for cmd in ("qualify", "estimate", "preflight"):
        argv = [cmd, "--campaign", PILOT, "--root", str(rehearsal_run["reh_root"])]
        if cmd == "qualify":
            argv += ["--authorization", str(rehearsal_run["reh_dir"] / "main.json")]
        if cmd in {"preflight"}:
            argv += ["--release", str(rehearsal_run["reh_dir"] / "manifest" / "release.json")]
        if cmd == "estimate":
            argv += ["--authorization", str(rehearsal_run["reh_dir"] / "main.json")]
        try:
            rc = cmds.campaign_main(argv, runtime_hooks={"rehearsal_root": rehearsal_run["reh_root"]})
        except SystemExit as exc:  # argparse shape differs per command; refusal must come first anyway
            rc = int(exc.code or 2)
        assert rc == 2


def test_a_rehearsal_bundle_in_a_real_campaign_is_refused_everywhere(rehearsal_run, tmp_path: Path) -> None:
    real_root = tmp_path / "campaigns"
    real = real_root / PILOT
    shutil.copytree(rehearsal_run["pilot_dir"], real)
    rid, src = next(
        (b.parent.name, b) for b in (rehearsal_run["reh_dir"] / "raw").glob("*/bundle.json")
    )
    (real / "raw" / rid).mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, real / "raw" / rid / "bundle.json")
    hooks = {"rehearsal_root": rehearsal_run["reh_root"], "test_allow_target_overrides": True}
    assert cmds.campaign_main(["verify", "--campaign", PILOT, "--root", str(real_root), "--measurement-only"],
                              runtime_hooks=hooks) == 2
    assert cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(real_root),
                               "--manifest", str(real / "main.json")], runtime_hooks=hooks) == 2
    with pytest.raises(campaign_rows.RehearsalDataError):
        campaign_rows.refuse_rehearsal_bundle(json.loads(src.read_text()), rid)


def test_rehearsal_export_name_and_verify_copy_destination(rehearsal_run, tmp_path: Path) -> None:
    reh_root = rehearsal_run["reh_root"]
    bad = cmds.campaign_main(
        ["export", "--campaign", PILOT, "--root", str(reh_root), "--destination", str(tmp_path / "elsewhere")],
        runtime_hooks={"rehearsal_root": reh_root},
    )
    assert bad == 2
    dest = reh_root / "exports" / "run1"
    rc = cmds.campaign_main(
        ["export", "--campaign", PILOT, "--root", str(reh_root), "--destination", str(dest)],
        runtime_hooks={"rehearsal_root": reh_root},
    )
    assert rc == 0
    archive = dest / f"{PILOT}-REHEARSAL.tar"
    sums = dest / f"{PILOT}-REHEARSAL.SHA256SUMS"
    assert archive.is_file() and sums.is_file()
    home = tmp_path / "home"
    results = home / "paper1-results" / "rehearsal" / "run1"
    results.mkdir(parents=True)
    receipts = home / "paper1-results" / "rehearsal" / "receipts"
    receipts.mkdir()
    shutil.copy2(archive, results / archive.name)
    shutil.copy2(sums, results / sums.name)
    refused = cmds.campaign_main(
        ["verify-copy", "--archive", str(results / archive.name), "--sums", str(results / sums.name),
         "--receipt-out", str(home / "receipt.json")],
        runtime_hooks={"results_home": home},
    )
    assert refused == 2
    ok = cmds.campaign_main(
        ["verify-copy", "--archive", str(results / archive.name), "--sums", str(results / sums.name),
         "--receipt-out", str(receipts / "receipt.json")],
        runtime_hooks={"results_home": home},
    )
    assert ok == 0
    assert json.loads((receipts / "receipt.json").read_text())["rehearsal"] is True
