"""D8 (batch plan item 55; reviewer round-16 ruling, Category A): the v4 FINAL ``collect`` path resolves no
model-freeze bundle, as the v4 FINAL manifest build already does (sample-size record 2026-12-04 §6A.1 C1/C2,
decision (e): the model freezes come after the sealed FINAL collect and its export).

R2 run 3 (2026-12-14) stopped here: FINAL ``qualify --model`` passed for both models, then ``collect --model`` refused
for both, because the collect path still called ``resolve_final_model_freeze_paths`` /
``verify_final_model_freeze_bundle`` for every FINAL campaign.

- (1) One shared condition ``nvidia_commands.v4_final_contract`` for the manifest build and the collect path; v2/v3
  FINAL keep the model-freeze verification.
- (2) For v4 the O2 deadline-grid check does not run at collect (there is no frozen model yet); it runs in
  ``analysis.preregistered.campaign_rows.open_sealed_final_gate`` (``_check_o2`` on the 7B frozen manifest against
  the FINAL scenario freeze's main7b grid, before the opening is logged) and, for the 3B manifest, in
  ``pipeline_v4._evaluate_pre_opening_checks``. Tested here at the gate.
- (3) In-image tests (``tests/in_image_suite.txt``, after the marker): v4 FINAL collect runs without a model-freeze
  bundle; a runtime config with ``model_freeze_receipt_sha256`` is still refused.

The collect is the production ``campaign_main(["collect", ...])`` on a FINAL seated in the signed pod order
(``tests/v4_three_campaign_fixture.ThreeCampaigns``) and frozen by the production ``freeze``. Only the authorization
file check and the execution-asset check are replaced; the probe is ``v4_collect_session_refusal``, the first check
after the model-freeze block: reaching it means the model-freeze block passed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from tests.v4_three_campaign_fixture import FINAL, ThreeCampaigns

PAST_MODEL_FREEZE = "PROBE_REACHED_SESSION_CHECK"


def _seated_final(tmp_path: Path) -> ThreeCampaigns:
    camps = ThreeCampaigns(tmp_path / "three")
    camps.build_dev()
    camps.build_dev3b()
    camps.build_final()
    assert camps.freeze(FINAL) == 0
    return camps


def _collect(camps: ThreeCampaigns, monkeypatch, capsys, *, runtime_config: dict | None = None) -> tuple[int, str]:
    final = camps.dir(FINAL)
    main_manifest = json.loads((final / "manifest" / "main-manifest.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(cmds, "_require_valid_manifest_authorization", lambda *_a, **_k: dict(main_manifest))
    monkeypatch.setattr(cmds, "_verify_execution_assets_ready", lambda *_a, **_k: True)
    monkeypatch.setattr(cmds, "v4_collect_session_refusal", lambda *_a, **_k: PAST_MODEL_FREEZE)
    spool = camps.tmp / "spool" / FINAL
    spool.mkdir(parents=True, exist_ok=True)
    hooks = {**camps.hooks(FINAL), "request_dispatcher": lambda *_a: {}}
    if runtime_config is not None:
        hooks["runtime_config"] = runtime_config
    rc = cmds.campaign_main(
        ["collect", "--campaign", FINAL, "--root", str(camps.root), "--manifest",
         str(final / "manifest" / "main-manifest.json"), "--model", "main7b", "--spool-dir", str(spool)],
        runtime_hooks=hooks,
    )
    return rc, capsys.readouterr().err


def test_v4_final_collect_runs_without_a_model_freeze_bundle(tmp_path: Path, monkeypatch, capsys) -> None:
    camps = _seated_final(tmp_path)

    def boom(*_a, **_k):
        raise AssertionError("model freeze resolved on the v4 FINAL collect path")

    monkeypatch.setattr("paper1.nvidia_evidence.resolve_final_model_freeze_paths", boom)
    monkeypatch.setattr("paper1.nvidia_evidence.verify_final_model_freeze_bundle", boom)
    rc, err = _collect(camps, monkeypatch, capsys)
    assert PAST_MODEL_FREEZE in err, err
    assert rc == 2  # the probe's refusal, nothing earlier
    assert not (camps.dir(FINAL) / "manifest" / "frozen-models-main7b").exists()


def test_v4_final_collect_refuses_a_runtime_config_model_freeze_receipt(tmp_path: Path, monkeypatch, capsys) -> None:
    camps = _seated_final(tmp_path)
    rc, err = _collect(camps, monkeypatch, capsys, runtime_config={"model_freeze_receipt_sha256": "a" * 64})
    assert rc == 2
    assert PAST_MODEL_FREEZE not in err
    assert "carries no model freeze" in err, err


@pytest.mark.parametrize(("mode", "campaign", "expected"), [
    ("FINAL", "nvidia-campaign-v4-final", True),
    ("DEVELOPMENT", "nvidia-campaign-v4-dev", False),
    ("FINAL", "nvidia-campaign-v3-final", False),
    ("FINAL", "nvidia-campaign-v2-final", False),
])
def test_one_v4_final_condition(mode: str, campaign: str, expected: bool) -> None:
    assert cmds.v4_final_contract(mode, campaign) is expected


def test_the_manifest_build_and_the_collect_path_use_the_shared_condition() -> None:
    import inspect

    build = inspect.getsource(cmds.prepare_candidate_main_manifest)
    collect = inspect.getsource(cmds._run_collect_cmd)
    assert "v4_final_contract(" in build and "v4_final_contract(" in collect
    assert "is_v4_campaign(args.campaign) and manifest_contract_mode" not in collect
    from paper1 import nvidia_evidence as ev

    for fn in (ev.verify_manifest_integrity, ev.build_main_manifest):
        src = inspect.getsource(fn)
        assert "v4_final = v4_final_contract(contract_mode, cid)" in src, fn.__name__
    assert "shared(contract_mode, campaign_id, cfg)" in inspect.getsource(cmds.v4_final_contract)


def test_v4_o2_runs_at_the_sealed_gate_before_the_opening_is_logged() -> None:
    """Item 55 (2): where O2 runs for v4. Not at collect (above: no model freeze exists then). At the sealed gate,
    ``_check_o2`` on the 7B frozen manifest against the FINAL scenario freeze's main7b grid, before the opening line
    is written (behaviour: ``tests/analysis/test_sealed_final_gate.py::test_refused_openings_write_no_log_line[o2]``);
    the 3B frozen deadlines in ``pipeline_v4._evaluate_pre_opening_checks`` (behaviour:
    ``tests/analysis/test_s11_v4_run_world.py``, "3B frozen deadlines_s"); ``evaluate`` runs both before it opens."""
    import inspect

    from analysis.main import pipeline_v4
    from analysis.preregistered import campaign_rows as cr

    gate = inspect.getsource(cr.open_sealed_final_gate)
    assert '_check_o2(m7_manifest, freeze, "main7b")' in gate
    assert gate.index("_check_o2(") < gate.index("record_opening_line(")
    pre = inspect.getsource(pipeline_v4._evaluate_pre_opening_checks)
    assert "frozen_deadlines_s(freeze, EXTERNAL_MODEL_ID)" in pre
    ev = inspect.getsource(pipeline_v4._cmd_evaluate)
    assert ev.index("_evaluate_pre_opening_checks(") < ev.index("open_sealed_final_gate(")


# ---- P10 (FINAL-branch table, docs/plans/2026-12-15-paper1-final-branch-v4-table-plan.md): the E5 check ----------
# Category A, decided overnight by the controller under the researcher's delegation, for reviewer re-check. Sample-size
# record 2026-12-04 §6A.1 C2/C4: a v4 FINAL main manifest carries no model-freeze key (the 3B receipt is no longer
# sealed into any main manifest; the 3B freeze is bound at the sealed gate, campaign_rows.open_sealed_final_gate step
# 6). The collect E5 check demanded model_freeze_receipt_sha256_external3b and got all FINAL runs, so both blocks of a
# v4 FINAL were refused.

PAST_E5_CHECK = "PROBE_REACHED_SCHEDULE_CHECK"


@pytest.mark.parametrize("model", ["main7b", "external3b"])
def test_v4_final_collect_needs_no_3b_receipt_in_the_main_manifest(tmp_path: Path, monkeypatch, capsys,
                                                                    model: str) -> None:
    camps = _seated_final(tmp_path)
    final = camps.dir(FINAL)
    main_manifest = json.loads((final / "manifest" / "main-manifest.json").read_text(encoding="utf-8"))
    assert cmds.EXTERNAL3B_RECEIPT_SHA256_KEY not in main_manifest  # C4
    monkeypatch.setattr(cmds, "_require_valid_manifest_authorization", lambda *_a, **_k: dict(main_manifest))
    monkeypatch.setattr(cmds, "_verify_execution_assets_ready", lambda *_a, **_k: True)
    monkeypatch.setattr(cmds, "v4_collect_session_refusal", lambda *_a, **_k: None)
    # the fixture seats no e3-final-sizes record and no `qualify --model` report: those gates are tested elsewhere
    monkeypatch.setattr(cmds, "v4_final_config_refusal", lambda *_a, **_k: None)
    monkeypatch.setattr(cmds, "per_model_block_refusal", lambda *_a, **_k: None)
    monkeypatch.setattr(cmds, "v4_measurement_schedule_refusal", lambda *_a, **_k: PAST_E5_CHECK)
    spool = camps.tmp / "spool" / FINAL
    spool.mkdir(parents=True, exist_ok=True)
    hooks = {**camps.hooks(FINAL), "request_dispatcher": lambda *_a: {}}
    rc = cmds.campaign_main(
        ["collect", "--campaign", FINAL, "--root", str(camps.root), "--manifest",
         str(final / "manifest" / "main-manifest.json"), "--model", model, "--spool-dir", str(spool)],
        runtime_hooks=hooks,
    )
    err = capsys.readouterr().err
    assert PAST_E5_CHECK in err, err
    assert rc == 2  # the probe's refusal, nothing earlier
    assert "does not seal model_freeze_receipt_sha256_external3b" not in err


def test_the_e5_check_exempts_v4_final_by_the_shared_condition_and_gets_the_block() -> None:
    import inspect

    src = inspect.getsource(cmds.v4_e5_receipt_refusal)
    assert "v4_final_contract(" in src
    collect = inspect.getsource(cmds._run_collect_cmd)
    call = collect[collect.index("e5_refusal = v4_e5_receipt_refusal("):]
    assert "block_runs" in call[: call.index(")")]
