"""Plan D Task 11: ``python -m analysis.main.pipeline_v4`` (fit-dev, freeze, freeze-3b, evaluate) and the
FINAL spy tests.

Batch plan A5; record 2 of 2026-12-07 §4; reviewer ruling 2026-12-08 Q7/Q26 (rulings Q27, Q33): ``freeze``
runs the Q7 order (freeze FROZEN_WP5 -> G5 on the frozen contract -> G5 status into the v2 receipt, Q26 a);
``evaluate`` opens FINAL only through Plan C's sealed gate (``open_sealed_final_gate``), scores 7B through
``score_final_v4`` (never ``evaluate_final_v4`` directly, F9) and E5 through ``score_e5_v4`` (the 3B/E5
completeness check); Q33 (f): a null in ``mu_hat_used`` is a stop-and-ask point (P1), so ``freeze`` prints a
WARNING naming it and records it, without refusing. Every subcommand refuses an existing ``--out``;
``--rehearsal`` follows ``diagnostics_v4.main`` (``analysis_guard`` / ``allow_rehearsal_data``).

Synthetic DEV trees (``v4_dev_tree_fixture``) and fixture digests only; the one FINAL bundle under
``sealed-final/`` is the fixture's spy probe. No FINAL or sealed-final data is read.
"""

from __future__ import annotations

import builtins
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import analysis.main.service_model as sm
from analysis.adapter.common import plan_field, run_plans
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import campaign_rows, wp5_contract
from tests.analysis.test_pipeline_v4_freeze import _contract
from tests.analysis.test_pipeline_v4_g5 import _add_selection_schedules
from tests.analysis.v4_dev_tree_fixture import build_dev_tree
from tests.analysis.v4_wp5_contract_fixture import add_wp5_dev_records

REPO = Path(__file__).resolve().parents[2]
FINAL_CONFIG = REPO / "configs" / "nvidia-campaign-v4-final.toml"
SEALED = "ab" * 32  # fixture digest, not a sealed-final inventory


def _final_hashes_file(path: Path) -> Path:
    """``final-schedule-hashes.json`` as ``python -m analysis.adapter schedule-hashes`` writes it (fixture
    values; the sealed gate re-derives the design hashes at opening, ``final_bundles._bind_gate``)."""
    plans = run_plans(FINAL_CONFIG)
    hashes = {rid: "a" * 64 for rid, p in plans.items() if plan_field(p, "split") == "FINAL"}
    path.write_text(json.dumps({"final_schedule_sha256_by_run": hashes, "splits": ["FINAL"]}), encoding="utf-8")
    return path


class _Spy:
    """Every path opened for reading (Path.read_bytes / read_text / open, builtins.open, the gate's JSON reader)."""

    def __init__(self, mp: pytest.MonkeyPatch) -> None:
        self.opened: list[str] = []
        real_bytes, real_text, real_popen = Path.read_bytes, Path.read_text, Path.open
        real_open, real_json = builtins.open, campaign_rows._read_json

        def note(p):
            self.opened.append(str(p))

        mp.setattr(Path, "read_bytes", lambda s: (note(s), real_bytes(s))[1])
        mp.setattr(Path, "read_text", lambda s, *a, **k: (note(s), real_text(s, *a, **k))[1])
        mp.setattr(Path, "open", lambda s, *a, **k: (note(s), real_popen(s, *a, **k))[1])
        mp.setattr(builtins, "open", lambda f, *a, **k: (note(f), real_open(f, *a, **k))[1])
        mp.setattr(campaign_rows, "_read_json", lambda p: (note(p), real_json(p))[1])


def _run(argv: list[str], capsys) -> tuple[int, str]:
    code = pv4.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return code, cap.out + cap.err


@pytest.fixture(scope="module")
def cli(tmp_path_factory):
    """fit-dev then freeze (FROZEN_WP5, a *_rho winner, G5 on the frozen contract) through ``main``, on a DEV
    tree that also holds a FINAL bundle under ``sealed-final/``, with every read spied."""
    root = tmp_path_factory.mktemp("pd11")
    tree = build_dev_tree(root / "tree", sealed_final=True)
    _add_selection_schedules(tree)
    # reviewer ruling 2026-12-09 WP5 contract writer, rule 2: freeze compares the contract's release_json_sha256 and
    # capacity_workload_sha256 with the DEV campaign's records, so the tree records them and the contract carries them
    recorded = add_wp5_dev_records(tree.campaign)
    assert any((tree.campaign / "sealed-final").iterdir())
    hashes = _final_hashes_file(root / "final-schedule-hashes.json")
    mp = pytest.MonkeyPatch()
    spy = _Spy(mp)
    try:
        code_fit = pv4.main(["fit-dev", "--campaign-dir", str(tree.campaign), "--asset-root", str(tree.assets),
                             "--config", str(tree.config), "--model-id", "main7b", "--out", str(root / "fit")])
        fit_out = json.loads((root / "fit" / pv4.CLI_RUN_FILE).read_text())
        fit = pv4.load_dev_fit(root / "fit" / pv4.DEV_FIT_FILE, expected_sha256=fit_out["dev_fit_sha256"])
        contract = _contract(fit)
        contract["calibration_provenance"].update(recorded)
        contract["contract_sha256"] = wp5_contract.compute_contract_sha256(contract)
        (root / "contract.json").write_text(json.dumps(contract), encoding="utf-8")
        code_freeze = pv4.main([
            "freeze", "--dev-fit", str(root / "fit" / pv4.DEV_FIT_FILE), "--dev-fit-sha256", fit_out["dev_fit_sha256"],
            "--wp5-contract", str(root / "contract.json"), "--campaign-dir", str(tree.campaign),
            "--asset-root", str(tree.assets), "--config", str(tree.config), "--final-config", str(FINAL_CONFIG),
            "--final-schedule-hashes", str(hashes), "--sealed-final-inventory-sha256", SEALED,
            "--out", str(root / "freeze")])
    finally:
        mp.undo()
    return SimpleNamespace(root=root, tree=tree, fit=fit, fit_out=fit_out, hashes=hashes, opened=spy.opened,
                           contract=contract,
                           code_fit=code_fit, code_freeze=code_freeze,
                           run=json.loads((root / "freeze" / pv4.CLI_RUN_FILE).read_text()))


def test_fit_dev_and_freeze_open_no_sealed_final(cli):
    assert cli.code_fit == 0 and cli.code_freeze == 0
    assert cli.opened and any(str(cli.tree.campaign) in p for p in cli.opened)
    assert not [p for p in cli.opened if "sealed-final" in p]


def test_freeze_follows_the_q7_order_and_writes_a_verified_v2_receipt(cli):
    run = cli.run
    mf = run["model_freeze"]
    receipt = sm.read_verified_freeze_receipt(Path(mf["receipt_path"]), expected_receipt_sha256=mf["receipt_sha256"])
    assert receipt["schema_version"] == sm.MODEL_FREEZE_RECEIPT_SCHEMA_V2
    assert receipt["sealed_final_inventory_sha256"] == SEALED and receipt["parent_manifest_sha256"] is None
    # G5 on the frozen contract, its status in the receipt (Q7, Q26 a)
    g5 = run["g5_report"]
    assert receipt["g5_diagnostic"]["report_sha256"] == g5["sha256"] == pv4.verify_g5_selection_report_v4(
        Path(g5["path"]), g5["sha256"], cli.tree.campaign, cli.tree.assets, cli.tree.config,
        dev_fit_path=cli.root / "fit" / pv4.DEV_FIT_FILE, expected_dev_fit_sha256=cli.fit_out["dev_fit_sha256"],
        q1_state_contract=cli.contract)["sha256"]
    man, _sha = sm.load_frozen_model_bundle(Path(mf["manifest_path"]), Path(mf["receipt_path"]),
                                            expected_receipt_sha256=mf["receipt_sha256"])
    block = pv4.v4_block(man)
    assert block["wp5_status"]["status"] == "FROZEN_WP5"
    assert block["dev_fit_sha256"] == cli.fit_out["dev_fit_sha256"]
    assert block["h1b"] == {"status": "NOT_RECORDED"}
    assert man.service_model.family == cli.fit.selection_report.winning_family
    assert man.service_model.rho_nom_clamp == sm.RHO_NOM_CLAMP_BY_MODEL["main7b"]  # frozen with its train_rho rows
    frozen = set(man.freeze_context.evaluation_policy["queue_policy"]["final_schedule_sha256_by_run"])
    plans = run_plans(FINAL_CONFIG)
    assert frozen == {r for r, p in plans.items() if plan_field(p, "split") == "FINAL"
                      and plan_field(p, "model_id") == "main7b"}
    # M3-empPMF side file (Q32 d) beside the bundle
    assert pv4.read_emp_pmf_record(Path(mf["manifest_path"]).parent)["status"] in ("FITTED", "NOT_EVALUATED")
    assert run["final_schedule_hashes_file_sha256"] and run["argv"][0] == "freeze"


def test_freeze_warns_and_records_a_null_in_mu_hat_used(cli, capsys):
    """Q33 (f): the fixture's mu-hat is NOT_QUALIFIED, so mu_hat_used is frozen with nulls; the freeze goes on
    (the decision is the researcher's) and says so."""
    check = cli.run["mu_hat_check"]
    assert check["status"] == pv4.MU_HAT_USED_HAS_NULL
    assert check["null_levels_c"] == list(range(1, 17))
    assert "Q33 (f)" in check["rule"] and "P1" in check["rule"]
    assert pv4.mu_hat_check_v4({"mu_hat_used": [1.0] * 16, "mu_hat_status": "QUALIFIED"})["status"] == "COMPLETE"
    assert pv4.mu_hat_check_v4({"mu_hat_used": [1.0] * 15 + [None], "mu_hat_status": "x"})["null_levels_c"] == [16]


def test_freeze_prints_the_mu_hat_warning(tmp_path, capsys, monkeypatch):
    tree = build_dev_tree(tmp_path / "t")
    monkeypatch.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 1.0})  # fast: no kernel
    code, _ = _run(["fit-dev", "--campaign-dir", tree.campaign, "--asset-root", tree.assets, "--config", tree.config,
                    "--model-id", "main7b", "--out", tmp_path / "fit"], capsys)
    assert code == 0
    sha = json.loads((tmp_path / "fit" / pv4.CLI_RUN_FILE).read_text())["dev_fit_sha256"]
    (tmp_path / "c.json").write_text(json.dumps({"status": "UNSUPPORTED", "reason": "no eligible kernel"}))
    code, text = _run(["freeze", "--dev-fit", tmp_path / "fit" / pv4.DEV_FIT_FILE, "--dev-fit-sha256", sha,
                       "--wp5-contract", tmp_path / "c.json", "--campaign-dir", tree.campaign, "--asset-root",
                       tree.assets, "--config", tree.config, "--final-config", FINAL_CONFIG,
                       "--final-schedule-hashes", _final_hashes_file(tmp_path / "h.json"),
                       "--sealed-final-inventory-sha256", SEALED, "--out", tmp_path / "freeze"], capsys)
    assert code == 0
    assert f"WARNING: {pv4.MU_HAT_USED_HAS_NULL}" in text and "Q33 (f)" in text
    run = json.loads((tmp_path / "freeze" / pv4.CLI_RUN_FILE).read_text())
    # the no-kernel freeze (Q30, F6): G5 NOT_EVALUATED with the no-kernel reason, no G5 report, no empPMF file
    assert run["g5_report"] is None
    receipt = sm.read_verified_freeze_receipt(Path(run["model_freeze"]["receipt_path"]),
                                              expected_receipt_sha256=run["model_freeze"]["receipt_sha256"])
    assert receipt["g5_diagnostic"]["outcome"] == "NOT_EVALUATED"
    assert pv4.M3_NO_ELIGIBLE_KERNEL in receipt["g5_diagnostic"]["table3_g5_status"]
    assert not (Path(run["model_freeze"]["manifest_path"]).parent / pv4.EMP_PMF_RECORD_FILE).exists()


def test_freeze_binds_the_h1b_report_to_the_dev_campaign(cli, tmp_path, capsys):
    base = ["freeze", "--dev-fit", cli.root / "fit" / pv4.DEV_FIT_FILE, "--dev-fit-sha256",
            cli.fit_out["dev_fit_sha256"], "--wp5-contract", cli.root / "contract.json", "--campaign-dir",
            cli.tree.campaign, "--asset-root", cli.tree.assets, "--config", cli.tree.config, "--final-config",
            FINAL_CONFIG, "--final-schedule-hashes", cli.hashes, "--sealed-final-inventory-sha256", SEALED]
    other = {"schema_version": "paper1-h1b-scv1-v1", "direction": "OVER", "ci95": [0.1, 0.2],
             "ledger_sha256": "f" * 64}
    (tmp_path / "h1b.json").write_text(json.dumps(other))
    code, text = _run([*base, "--pre-final-gate", tmp_path / "h1b.json", "--out", tmp_path / "o"], capsys)
    assert code == 2 and "ledger" in text and not (tmp_path / "o").exists()
    good = {**other, "ledger_sha256": cli.fit.provenance["ledger_sha256"]}
    (tmp_path / "h1b-ok.json").write_text(json.dumps(good))
    code, _ = _run([*base, "--pre-final-gate", tmp_path / "h1b-ok.json", "--out", tmp_path / "ok"], capsys)
    assert code == 0
    mf = json.loads((tmp_path / "ok" / pv4.CLI_RUN_FILE).read_text())["model_freeze"]
    man, _ = sm.load_frozen_model_bundle(Path(mf["manifest_path"]), Path(mf["receipt_path"]),
                                         expected_receipt_sha256=mf["receipt_sha256"])
    h1b = pv4.v4_block(man)["h1b"]
    assert h1b["status"] == "RECORDED" and h1b["direction"] == "OVER" and h1b["ci95"] == [0.1, 0.2]


def _evaluate_args(cli, out: Path, *, receipt_sha: str | None = None) -> list:
    mf = cli.run["model_freeze"]
    camp = cli.tree.campaign
    return ["evaluate", "--manifest", mf["manifest_path"], "--receipt", mf["receipt_path"],
            "--receipt-sha256", receipt_sha or mf["receipt_sha256"], "--external3b-not-frozen",
            "--campaign-dir", camp, "--copy-receipt", cli.root / "copy-receipt.json", "--asset-root", cli.tree.assets,
            "--final-config", FINAL_CONFIG, "--opening-log", camp / "manifest" / "final-opening-log.jsonl",
            "--dev-campaign-dir", camp, "--dev-config", cli.tree.config, "--dev-asset-root", cli.tree.assets,
            "--out", out]


def test_evaluate_refuses_without_verified_gate(cli, tmp_path, capsys):
    here = cli.tree.campaign.parent  # the opening log lives beside the campaign directory
    before = sorted(str(p) for p in here.rglob("*"))
    code, text = _run(_evaluate_args(cli, tmp_path / "ev", receipt_sha="0" * 64), capsys)
    assert code == 2 and "receipt" in text.lower()
    assert not (tmp_path / "ev").exists()
    assert sorted(str(p) for p in here.rglob("*")) == before  # no opening-log line, nothing written


def test_evaluate_scores_through_score_final_and_score_e5_after_the_gate(cli, tmp_path, capsys, monkeypatch):
    """Wiring (the end-to-end FINAL tree is Plan D Task 14's writer): pre-gate checks, then the sealed gate, then
    the adapter's FINAL bundles, then ``score_final_v4`` (7B) and ``score_e5_v4`` (E5); never
    ``evaluate_final_v4`` directly; no FINAL value on stdout."""
    import analysis.adapter.final_bundles as fb

    calls: list[str] = []
    sealed = SimpleNamespace(source_ledger_sha256="c" * 64)
    gate = SimpleNamespace(sealed=sealed, manifest_sha256=cli.run["model_freeze"]["manifest_sha256"], receipt_sha256="r", opening_event="OPENED",
                           opening_time_utc="t", opening_line_sha256="l" * 64)
    b7 = {"run_id": "r7", "model_id": "main7b", "stage": "E3"}
    b3 = {"run_id": "r3", "model_id": "external3b", "stage": "E5"}

    def fake_gate(campaign_dir, **kw):
        calls.append("gate")
        assert kw["external3b"] is None and kw["external3b_not_frozen"] is True
        return gate

    def fake_bundles(campaign_dir, asset_root, **kw):
        calls.append("bundles")
        assert kw["gate"] is gate and kw["allow_excluded_runs"] is True
        return [b7, b3], {"ledger_sha256": "c" * 64, "runs_excluded": []}

    def fake_score(manifest, bundles, **kw):
        calls.append("score_final")
        assert bundles == [b7] and kw["expected_ledger_sha256"] == "c" * 64
        assert kw["freeze_receipt"]["schema_version"] == sm.MODEL_FREEZE_RECEIPT_SCHEMA_V2
        assert kw["emp_pmf_record"] is not None and kw["emp_pmf"] is not None
        return {"secret_final_value": 0.123456789}

    def fake_e5(m7, m3, bundles, **kw):
        calls.append("score_e5")
        assert m3 is None and bundles == [b3] and kw["expected_sha256_3b"] is None
        return {"status": "NOT_EVALUATED", "reason": "3B MF not frozen"}

    monkeypatch.setattr(campaign_rows, "open_sealed_final_gate", fake_gate)
    monkeypatch.setattr(fb, "final_bundles", fake_bundles)
    monkeypatch.setattr(pv4, "score_final_v4", fake_score)
    monkeypatch.setattr(pv4, "score_e5_v4", fake_e5)
    monkeypatch.setattr(pv4, "evaluate_final_v4", lambda *a, **k: pytest.fail("evaluate_final_v4 called directly"))
    code, text = _run(_evaluate_args(cli, tmp_path / "ev"), capsys)
    assert code == 0, text
    assert calls == ["gate", "bundles", "score_final", "score_e5"]
    assert "0.123456789" not in text  # FINAL values are never printed
    out = tmp_path / "ev"
    assert json.loads((out / pv4.FINAL_REPORT_FILE).read_text()) == {"secret_final_value": 0.123456789}
    assert json.loads((out / pv4.E5_REPORT_FILE).read_text())["status"] == "NOT_EVALUATED"
    run = json.loads((out / pv4.CLI_RUN_FILE).read_text())
    assert run["opening"]["event"] == "OPENED" and run["argv"][0] == "evaluate"


def test_evaluate_refuses_a_3b_binding_with_external3b_not_frozen(cli, tmp_path, capsys):
    mf = cli.run["model_freeze"]
    args = _evaluate_args(cli, tmp_path / "ev")
    args += ["--manifest-3b", mf["manifest_path"], "--receipt-3b", mf["receipt_path"],
             "--receipt-3b-sha256", mf["receipt_sha256"]]
    code, text = _run(args, capsys)
    assert code == 2 and "external3b" in text and not (tmp_path / "ev").exists()


@pytest.mark.parametrize("cmd", ["fit-dev", "freeze", "freeze-3b", "evaluate"])
def test_refuses_overwrite(cmd, cli, tmp_path, capsys):
    out = tmp_path / "exists"
    out.mkdir()
    (out / "keep.txt").write_text("x")
    mf = cli.run["model_freeze"]
    args = {
        "fit-dev": ["fit-dev", "--campaign-dir", cli.tree.campaign, "--asset-root", cli.tree.assets,
                    "--config", cli.tree.config, "--model-id", "main7b"],
        "freeze": ["freeze", "--dev-fit", cli.root / "fit" / pv4.DEV_FIT_FILE, "--dev-fit-sha256",
                   cli.fit_out["dev_fit_sha256"], "--wp5-contract", cli.root / "contract.json", "--campaign-dir",
                   cli.tree.campaign, "--asset-root", cli.tree.assets, "--config", cli.tree.config,
                   "--final-config", FINAL_CONFIG, "--final-schedule-hashes", cli.hashes,
                   "--sealed-final-inventory-sha256", SEALED],
        "freeze-3b": ["freeze-3b", "--dev-fit", cli.root / "fit" / pv4.DEV_FIT_FILE, "--dev-fit-sha256",
                      cli.fit_out["dev_fit_sha256"], "--parent-manifest", mf["manifest_path"], "--parent-receipt",
                      mf["receipt_path"], "--parent-receipt-sha256", mf["receipt_sha256"], "--wp5-contract",
                      cli.root / "contract.json", "--campaign-dir", cli.tree.campaign, "--asset-root",
                      cli.tree.assets, "--config", cli.tree.config, "--final-config", FINAL_CONFIG,
                      "--final-schedule-hashes", cli.hashes, "--sealed-final-inventory-sha256", SEALED],
        "evaluate": _evaluate_args(cli, out)[:-2],
    }[cmd]
    code, text = _run([*args, "--out", out], capsys)
    assert code == 2 and "overwrite" in text
    assert sorted(p.name for p in out.iterdir()) == ["keep.txt"]


def test_rehearsal_guard_like_diagnostics_v4(cli, tmp_path, capsys, monkeypatch):
    from paper1.nvidia_rehearsal import REHEARSAL_MARKER

    base = ["fit-dev", "--campaign-dir", cli.tree.campaign, "--asset-root", cli.tree.assets, "--config",
            cli.tree.config, "--model-id", "main7b"]
    code, text = _run([*base, "--rehearsal", "--out", tmp_path / "a"], capsys)
    assert code == 2 and "REHEARSAL_FLAG_ON_REAL_DATA" in text
    # a rehearsal campaign: refused without the flag, and the flag needs ~/paper1-results/rehearsal/
    import shutil

    reh = tmp_path / "reh"
    shutil.copytree(cli.tree.campaign, reh)
    (reh / REHEARSAL_MARKER).write_text("rehearsal\n")
    rbase = ["fit-dev", "--campaign-dir", reh, "--asset-root", cli.tree.assets, "--config", cli.tree.config,
             "--model-id", "main7b"]
    code, text = _run([*rbase, "--out", tmp_path / "b"], capsys)
    assert code == 2 and "REHEARSAL_DATA_WITHOUT_FLAG" in text
    code, text = _run([*rbase, "--rehearsal", "--out", tmp_path / "c"], capsys)
    assert code == 2 and "REHEARSAL_OUTPUT_OUTSIDE_RESULTS" in text
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    seen: list[bool] = []

    def fake_fit(*a, **k):
        seen.append(campaign_rows._ALLOW_REHEARSAL.get())
        raise ValueError("stop here")

    monkeypatch.setattr(pv4, "fit_dev_v4", fake_fit)
    out = tmp_path / "home" / "paper1-results" / "rehearsal" / "fit"
    code, text = _run([*rbase, "--rehearsal", "--out", out], capsys)
    assert seen == [True] and code == 2 and "stop here" in text and not out.exists()


def test_rehearsal_guard_scans_bundles_but_never_sealed_final(tmp_path, monkeypatch):
    from paper1.nvidia_rehearsal import RehearsalError

    camp = tmp_path / "camp"
    (camp / "raw" / "r1").mkdir(parents=True)
    (camp / "raw" / "r1" / "bundle.json").write_text(json.dumps({"rehearsal": False}))
    (camp / "sealed-final" / "f1").mkdir(parents=True)
    (camp / "sealed-final" / "f1" / "bundle.json").write_text(json.dumps({"rehearsal": True}))
    opened: list[str] = []
    real_text = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda s, *a, **k: (opened.append(str(s)), real_text(s, *a, **k))[1])
    pv4._rehearsal_guard(camp, rehearsal_flag=False, out=tmp_path / "o")  # real data; sealed-final not parsed
    assert opened and not [p for p in opened if "sealed-final" in p]
    (camp / "raw" / "r1" / "bundle.json").write_text(json.dumps({"rehearsal": True}))
    with pytest.raises(RehearsalError, match="REHEARSAL_DATA_WITHOUT_FLAG"):
        pv4._rehearsal_guard(camp, rehearsal_flag=False, out=tmp_path / "o")


def test_fit_dev_3b_and_freeze_3b(cli, tmp_path, capsys):
    """DEV-3B fit from the verified parent freeze, then the 3B freeze: v2 receipt naming the parent, G5
    NOT_EVALUATED (no 3B SELECTION, Q31 c), the E5 schedule only, the 3B manifest carried from this parent."""
    mf = cli.run["model_freeze"]
    tree3 = build_dev_tree(tmp_path / "t3", "external3b", n_req=208, s0_req=40, burst_open_dev=True)
    parent = ["--parent-manifest", mf["manifest_path"], "--parent-receipt", mf["receipt_path"],
              "--parent-receipt-sha256", mf["receipt_sha256"]]
    code, text = _run(["fit-dev", "--campaign-dir", tree3.campaign, "--asset-root", tree3.assets, "--config",
                       tree3.config, "--model-id", "external3b", "--out", tmp_path / "f3"], capsys)
    assert code == 2 and "--parent-manifest" in text
    code, text = _run(["fit-dev", "--campaign-dir", tree3.campaign, "--asset-root", tree3.assets, "--config",
                       tree3.config, "--model-id", "external3b", *parent, "--out", tmp_path / "f3"], capsys)
    assert code == 0, text
    sha3 = json.loads((tmp_path / "f3" / pv4.CLI_RUN_FILE).read_text())["dev_fit_sha256"]
    # the 3B DEV fit is refused by the 7B freeze
    code, text = _run(["freeze", "--dev-fit", tmp_path / "f3" / pv4.DEV_FIT_FILE, "--dev-fit-sha256", sha3,
                       "--wp5-contract", cli.root / "contract.json", "--campaign-dir", tree3.campaign,
                       "--asset-root", tree3.assets, "--config", tree3.config, "--final-config", FINAL_CONFIG,
                       "--final-schedule-hashes", cli.hashes, "--sealed-final-inventory-sha256", SEALED,
                       "--out", tmp_path / "no"], capsys)
    assert code == 2 and "freeze-3b" in text and not (tmp_path / "no").exists()
    code, text = _run(["freeze-3b", "--dev-fit", tmp_path / "f3" / pv4.DEV_FIT_FILE, "--dev-fit-sha256", sha3,
                       *parent, "--wp5-contract", cli.root / "contract.json", "--campaign-dir", tree3.campaign,
                       "--asset-root", tree3.assets, "--config", tree3.config, "--final-config", FINAL_CONFIG,
                       "--final-schedule-hashes", cli.hashes, "--sealed-final-inventory-sha256", SEALED,
                       "--out", tmp_path / "z3"], capsys)
    assert code == 0, text
    run = json.loads((tmp_path / "z3" / pv4.CLI_RUN_FILE).read_text())
    m3 = run["model_freeze"]
    receipt = sm.read_verified_freeze_receipt(Path(m3["receipt_path"]), expected_receipt_sha256=m3["receipt_sha256"])
    assert receipt["parent_manifest_sha256"] == mf["manifest_sha256"] == run["parent_manifest_sha256"]
    assert receipt["g5_diagnostic"]["outcome"] == "NOT_EVALUATED"
    assert receipt["sealed_final_inventory_sha256"] == SEALED
    man3, _ = sm.load_frozen_model_bundle(Path(m3["manifest_path"]), Path(m3["receipt_path"]),
                                          expected_receipt_sha256=m3["receipt_sha256"])
    man7, _ = sm.load_frozen_model_bundle(Path(mf["manifest_path"]), Path(mf["receipt_path"]),
                                          expected_receipt_sha256=mf["receipt_sha256"])
    pv4.verify_carried_manifest(man3, parent=man7)
    assert set(pv4.final_schedule_runs_v4(man3)) == {
        r for r, p in run_plans(FINAL_CONFIG).items()
        if plan_field(p, "split") == "FINAL" and plan_field(p, "model_id") == "external3b"}
    assert run["mu_hat_check"]["status"] in (pv4.MU_HAT_USED_HAS_NULL, "COMPLETE")
