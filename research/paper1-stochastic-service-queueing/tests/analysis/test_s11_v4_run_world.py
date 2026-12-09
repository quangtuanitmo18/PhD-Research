"""Plan D Task 15, the part that waited for Task 14: ``s11_v4.run_world`` on the real chain.

Tree (``v4_tree.write_world_tree``: DEV, DEV-3B, FINAL) -> ``python -m analysis.main.pipeline_v4`` ``fit-dev`` ->
``freeze`` (FROZEN_WP5 contract from the world's known K = 16, or UNSUPPORTED without an eligible kernel) ->
``fit-dev`` 3B -> ``freeze-3b`` -> ``evaluate`` (Plan C's sealed gate, ``score_final_v4`` / ``score_e5_v4``) ->
``display_v4.render_all`` with ``data_label = "synthetic rehearsal"``. Every pipeline step goes through
``pipeline_v4.main`` with ``--rehearsal``, as on real data.

Today ``evaluate`` is refused by a production defect (the single-model gate binding of the adapter; reproduced
by ``test_evaluate_refused_by_the_single_model_gate_binding``, reported to the controller, not fixed here), so
the scoring and display steps are wired but not reached on a real v4 FINAL config.

Batch plan A5; record 2 of 2026-12-07 §4; reviewer ruling 2026-12-08 Q7/Q26 (ruling Q27). Small sizes only;
S11 itself (the reference and signed designs on the frozen chain) is Plan D Task 16, a checkpoint, and is
not run here. Synthetic data only: the sealed-final digest is the tree's own (a fixture).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis.main import pipeline_v4 as pv4
from analysis.rehearsal import s11_v4 as s11
from analysis.rehearsal import worlds_v4 as wv

SMALL = {"*": 40}


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """run_world on W3 at small sizes. Today ``evaluate`` is refused by the adapter's single-model gate binding
    (``final_bundles._bind_gate``; see ``test_evaluate_refused_by_the_single_model_gate_binding``), so the
    fixture keeps what ran before the refusal (``WorldRunRefused.partial``)."""
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    try:
        world = wv.make_reference_worlds(moment_sample=20_000)["W3"]
        root = home / "paper1-results" / "rehearsal" / "w3-small"
        try:
            out, refused = s11.run_world(world, root, design="reference", sizes=SMALL), None
        except s11.WorldRunRefused as exc:
            out, refused = exc.partial, exc
    finally:
        mp.undo()
    return out, refused


def test_run_world_drives_the_cli_steps_with_rehearsal(ran):
    out, _refused = ran
    assert [s["cmd"] for s in out["steps"]] == ["fit-dev", "freeze", "fit-dev", "freeze-3b", "evaluate"]
    assert [s["exit_code"] for s in out["steps"][:4]] == [0, 0, 0, 0]
    assert all("--rehearsal" in s["argv"] for s in out["steps"])
    assert out["world"] == "W3" and out["design"] == "reference" and out["sizes"] == SMALL
    for step in out["steps"][:4]:
        assert Path(step["out"], pv4.CLI_RUN_FILE).is_file()  # pipeline_v4.main wrote it, nothing re-implemented


def test_freeze_commits_to_the_sealed_final_digest_of_the_final_tree(ran):
    from analysis.main import service_model as sm

    out, _refused = ran
    mf = out["freeze_7b"]["model_freeze"]
    receipt = sm.read_verified_freeze_receipt(Path(mf["receipt_path"]), expected_receipt_sha256=mf["receipt_sha256"])
    assert receipt["sealed_final_inventory_sha256"] == out["trees"]["final"]["sealed_final_inventory_sha256"]
    m3 = out["freeze_3b"]["model_freeze"]
    receipt3 = sm.read_verified_freeze_receipt(Path(m3["receipt_path"]), expected_receipt_sha256=m3["receipt_sha256"])
    assert receipt3["parent_manifest_sha256"] == mf["manifest_sha256"]
    assert receipt3["sealed_final_inventory_sha256"] == receipt["sealed_final_inventory_sha256"]


def test_the_wp5_contract_follows_the_fit(ran):
    out, _refused = ran
    contract = json.loads(Path(out["wp5_contract_path"]).read_text())
    if out["eligible_kernel"]:
        from analysis.preregistered.wp5_contract import validate_frozen_wp5_contract

        assert contract["status"] == "FROZEN_WP5" and contract["K"] == 16 and contract["max_supported_c_adm"] == 16
        validate_frozen_wp5_contract(contract)
        assert out["freeze_7b"]["g5_report"] is not None  # Q7 order: G5 on the frozen contract
    else:
        assert contract["status"] == "UNSUPPORTED" and contract["reason"]


def test_evaluate_refused_by_the_single_model_gate_binding(ran):
    """Reproducer of a production defect found by Plan D Task 15 (reported, not fixed here; the fix touches the
    sealed gate and the adapter, outside this task). ``evaluate`` passes every FINAL plan of the v4 FINAL config
    (E3, E6 and E5) to ``final_bundles``; ``_bind_gate`` compares their design hashes with
    ``gate.schedule_hashes``, which ``open_sealed_final_gate`` takes from the 7B manifest only (E3, E6;
    ``freeze_v4`` binds the model's own runs). The E5 runs are then "missing" and the conversion is refused, with
    or without a 3B freeze. The refusal comes after the sealed gate logged its opening, so on a real tree the one
    opening is spent. When the binding is fixed this test must be replaced by the end-to-end assertions."""
    out, refused = ran
    assert refused is not None and out["steps"][-1]["cmd"] == "evaluate" and out["steps"][-1]["exit_code"] == 2
    assert "frozen final_schedule_sha256_by_run does not match" in refused.stderr
    assert "-external3b-E5-" in refused.stderr
    lines = Path(out["opening_log"]).read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["event"] == "OPENED"
    assert not Path(out["steps"][-1]["out"]).exists()


def test_run_world_refuses_an_output_outside_the_rehearsal_results(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    world = wv.make_reference_worlds(moment_sample=2_000)["W1"]
    with pytest.raises(ValueError, match="paper1-results/rehearsal"):
        s11.run_world(world, tmp_path / "elsewhere", design="reference", sizes=SMALL)
    assert not (tmp_path / "elsewhere").exists()


def test_run_world_refuses_an_unknown_design(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    world = wv.make_reference_worlds(moment_sample=2_000)["W1"]
    with pytest.raises(ValueError, match="design"):
        s11.run_world(world, tmp_path / "paper1-results" / "rehearsal" / "x", design="tiny")


def test_design_sizes():
    ref = s11.design_sizes("reference")
    assert ref["CL-MIX1:K01"] == 2000 and ref["CL-MIX1"] == 1000 and ref["OPEN-DEV"] == 2000 and ref["E3"] == 2000
    assert s11.design_seeds("reference")["E3"] == (11, 29, 47, 1001, 1002, 1003)
    assert s11.design_sizes("signed") == {"*": None}  # the config's completion targets (sample-size §2)
    assert s11.design_seeds("signed") is None
