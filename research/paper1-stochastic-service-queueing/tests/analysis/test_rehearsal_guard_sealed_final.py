"""F12 (reviewer ruling 2026-12-09 Q36): the rehearsal guard of the analysis CLIs never reads ``sealed-final/``.

``nvidia_rehearsal.analysis_guard`` / ``is_rehearsal_data`` decide "is this campaign a rehearsal?" from the
campaign marker and the ``"rehearsal": true`` flag of unsealed ``bundle.json`` files only; nothing under a
``sealed-final/`` directory is listed or opened. ``require_real_campaign`` (pod side, collect) still scans
the whole tree. The rehearsal flag of a sealed-final bundle is checked right after the sealed gate opens, on
the loaded bundles (``campaign_rows.load_rows`` -> ``refuse_rehearsal_bundle``), which refuses to score.

Spy tests: one per caller (``diagnostics_v4``, ``h1b_scv1``, ``coverage_gates_v4``, ``measurement_report_v4``,
``wp5_gates``, ``s7_capacity_sensitivity``, ``pipeline_v4``). Synthetic trees only; the one sealed-final
bundle is the fixture's spy probe. No FINAL or sealed data is read.
"""

from __future__ import annotations

import builtins
import hashlib
import io
import json
import os
from pathlib import Path

import pytest

from analysis.preregistered import campaign_rows as cr
from paper1 import nvidia_rehearsal as rh
from tests.analysis.campaign_fixture import rehash_bundle
from tests.analysis.v4_dev_tree_fixture import build_dev_tree

SEALED = "sealed-final"
PROBE = "nvidia-campaign-v4-dev-sealed-probe"


class _Spy:
    """Every path opened or listed (open in all its forms, os.open, os.scandir, os.listdir, the JSON reader)."""

    def __init__(self, mp: pytest.MonkeyPatch) -> None:
        self.seen: list[str] = []
        real_open, real_io_open, real_os_open = builtins.open, io.open, os.open
        real_scandir, real_listdir = os.scandir, os.listdir
        real_bytes, real_text, real_popen = Path.read_bytes, Path.read_text, Path.open
        real_json = cr._read_json

        def note(p):
            if isinstance(p, (str, bytes, os.PathLike)):
                self.seen.append(os.fsdecode(p))

        mp.setattr(builtins, "open", lambda f, *a, **k: (note(f), real_open(f, *a, **k))[1])
        mp.setattr(io, "open", lambda f, *a, **k: (note(f), real_io_open(f, *a, **k))[1])
        mp.setattr(os, "open", lambda f, *a, **k: (note(f), real_os_open(f, *a, **k))[1])
        mp.setattr(os, "scandir", lambda p=".": (note(p), real_scandir(p))[1])
        mp.setattr(os, "listdir", lambda p=".": (note(p), real_listdir(p))[1])
        mp.setattr(Path, "read_bytes", lambda s: (note(s), real_bytes(s))[1])
        mp.setattr(Path, "read_text", lambda s, *a, **k: (note(s), real_text(s, *a, **k))[1])
        mp.setattr(Path, "open", lambda s, *a, **k: (note(s), real_popen(s, *a, **k))[1])
        mp.setattr(cr, "_read_json", lambda p: (note(p), real_json(p))[1])

    def sealed(self) -> list[str]:
        return [p for p in self.seen if SEALED in Path(p).parts]


def _small_campaign(root: Path, *, raw_flag: bool, sealed_flag: bool) -> Path:
    camp = root / "camp"
    (camp / "raw" / "r1").mkdir(parents=True)
    (camp / "raw" / "r1" / "bundle.json").write_text(json.dumps({"rehearsal": raw_flag}))
    (camp / SEALED / "f1").mkdir(parents=True)
    (camp / SEALED / "f1" / "bundle.json").write_text(json.dumps({"rehearsal": sealed_flag}))
    return camp


# --- the shared guard -----------------------------------------------------------------------------------


def test_analysis_guard_never_lists_or_opens_sealed_final(tmp_path, monkeypatch):
    camp = _small_campaign(tmp_path, raw_flag=False, sealed_flag=True)
    spy = _Spy(monkeypatch)
    rh.analysis_guard(camp, rehearsal_flag=False, out=tmp_path / "o")  # real data; the sealed flag is not read
    assert any(p.endswith(os.path.join("raw", "r1", "bundle.json")) for p in spy.seen)
    assert spy.sealed() == []
    assert rh.is_rehearsal_data(camp) is False
    assert spy.sealed() == []


def test_analysis_guard_still_finds_an_unsealed_flag(tmp_path, monkeypatch):
    camp = _small_campaign(tmp_path, raw_flag=True, sealed_flag=False)
    spy = _Spy(monkeypatch)
    with pytest.raises(rh.RehearsalError, match="REHEARSAL_DATA_WITHOUT_FLAG"):
        rh.analysis_guard(camp, rehearsal_flag=False, out=tmp_path / "o")
    assert rh.is_rehearsal_data(camp) is True
    assert spy.sealed() == []


def test_a_nested_sealed_final_directory_is_skipped_too(tmp_path, monkeypatch):
    camp = tmp_path / "camp"
    (camp / "extracted" / SEALED / "f1").mkdir(parents=True)
    (camp / "extracted" / SEALED / "f1" / "bundle.json").write_text(json.dumps({"rehearsal": True}))
    spy = _Spy(monkeypatch)
    assert rh.is_rehearsal_data(camp) is False
    assert spy.sealed() == []


def test_a_campaign_dir_inside_sealed_final_is_never_walked(tmp_path, monkeypatch):
    camp = _small_campaign(tmp_path, raw_flag=False, sealed_flag=True)
    spy = _Spy(monkeypatch)
    assert rh.flagged_rehearsal_documents(camp / SEALED, skip_sealed_final=True) == []
    assert spy.sealed() == []


def test_require_real_campaign_still_scans_sealed_final(tmp_path, monkeypatch):
    """Pod side (collect, init-rehearsal) is unchanged: a rehearsal-flagged sealed-final bundle is refused."""
    camp = _small_campaign(tmp_path, raw_flag=False, sealed_flag=True)
    spy = _Spy(monkeypatch)
    with pytest.raises(rh.RehearsalError, match="REHEARSAL_DOCUMENT_IN_REAL_CAMPAIGN"):
        rh.require_real_campaign(camp, {})
    assert spy.sealed()  # the pod-side scan reads sealed-final, as before
    assert rh.flagged_rehearsal_documents(camp) == [camp / SEALED / "f1" / "bundle.json"]


def test_pipeline_v4_uses_the_shared_guard(tmp_path, monkeypatch):
    """One guard: ``pipeline_v4._rehearsal_guard`` is ``analysis_guard``'s rule (no own scan)."""
    from analysis.main import pipeline_v4 as pv4

    calls: list[tuple] = []
    monkeypatch.setattr(rh, "analysis_guard", lambda c, **kw: calls.append((c, kw)))
    pv4._rehearsal_guard(tmp_path / "c", rehearsal_flag=True, out=tmp_path / "o")
    assert calls == [(tmp_path / "c", {"rehearsal_flag": True, "out": tmp_path / "o"})]


# --- the sealed-final flag: checked after the opening, on the loaded bundles --------------------------------


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    """A DEV tree with one FINAL bundle under ``sealed-final/`` that carries ``"rehearsal": true`` (the probe);
    every unsealed document is real, so the old guard refused this tree only by reading the sealed bundle."""
    root = tmp_path_factory.mktemp("f12")
    t = build_dev_tree(root / "tree", sealed_final=True)
    probe = t.campaign / SEALED / PROBE / "bundle.json"
    doc = json.loads(probe.read_text())
    doc["rehearsal"] = True
    probe.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    rehash_bundle(t.campaign, PROBE)
    return t


def _gate_for(campaign: Path) -> cr.FinalGate:
    """A verified-gate stand-in bound to this ledger (the sealed gate's checks are tested in
    ``test_sealed_final_gate``); used only to reach ``load_rows``' FINAL read."""
    ledger = campaign / "manifest" / "campaign-ledger.json"
    sealed = cr.SealedBinding(
        campaign_id=json.loads(ledger.read_text())["campaign_id"],
        source_ledger_sha256=hashlib.sha256(ledger.read_bytes()).hexdigest(),
        archive_sha256="a" * 64, export_inventory_sha256="b" * 64, sealed_final_inventory_sha256="c" * 64,
        main7b_receipt_sha256="d" * 64, main7b_manifest_sha256="e" * 64,
        external3b_receipt_sha256=None, external3b_manifest_sha256=None,
    )
    return cr.FinalGate("e" * 64, "d" * 64, cr._GATE_TOKEN, sealed=sealed)


def test_the_sealed_final_flag_is_refused_on_the_loaded_bundles(tree):
    """After the opening: a rehearsal-flagged FINAL bundle in a real campaign is refused before any score."""
    assert rh.is_rehearsal_data(tree.campaign) is False  # the guard no longer sees it
    with pytest.raises(cr.RehearsalDataError, match=PROBE):
        cr.load_rows(tree.campaign, tree.assets, splits=["FINAL"], final_gate=_gate_for(tree.campaign))
    with cr.allow_rehearsal_data():  # only an explicit --rehearsal run reads it
        loaded = cr.load_rows(tree.campaign, tree.assets, splits=["FINAL"], final_gate=_gate_for(tree.campaign))
    assert loaded.rows and {r.run_id for r in loaded.rows} == {PROBE}


# --- spy test per caller -----------------------------------------------------------------------------------

_CALLERS = {
    "diagnostics_v4": ("analysis.preregistered.diagnostics_v4", []),
    "h1b_scv1": ("analysis.preregistered.h1b_scv1", []),
    "coverage_gates_v4": ("analysis.preregistered.coverage_gates_v4", []),
    "measurement_report_v4": ("analysis.preregistered.measurement_report_v4", []),
    "wp5_gates": ("analysis.preregistered.wp5_gates", []),
    "s7_capacity_sensitivity": ("analysis.preregistered.s7_capacity_sensitivity", ["mu16"]),
    "pipeline_v4": ("analysis.main.pipeline_v4", ["fit-dev"]),
}


@pytest.mark.parametrize("caller", sorted(_CALLERS))
def test_caller_never_opens_sealed_final(caller, tree, tmp_path, monkeypatch, capsys):
    import importlib

    module_name, head = _CALLERS[caller]
    module = importlib.import_module(module_name)
    argv = [*head, "--campaign-dir", str(tree.campaign), "--asset-root", str(tree.assets),
            "--out", str(tmp_path / "out")]
    if caller == "pipeline_v4":
        argv += ["--config", str(tree.config), "--model-id", "main7b"]
    spy = _Spy(monkeypatch)
    try:
        code = module.main(argv)
    except Exception as exc:  # noqa: BLE001 - a later refusal is fine; only the reads matter here
        code = type(exc).__name__
    text = capsys.readouterr()
    monkeypatch.undo()
    assert "REHEARSAL_DATA_WITHOUT_FLAG" not in text.out + text.err, (caller, code)
    assert any(f"{os.sep}raw{os.sep}" in p for p in spy.seen), (caller, code)  # the guard did scan
    assert spy.sealed() == [], (caller, code)
