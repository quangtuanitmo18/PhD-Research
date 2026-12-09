"""The DEV fits pool the top-up TRAIN runs (reviewer ruling 2026-12-09 Q41, Category A; DR-4 §5; signed note of
2026-12-08 lines 2 and 7): points 1-3 and 5 on the fit side.

7B (``fit_dev_v4``): the COMPLETE top-up runs join the kernel fit, the length/hazard fit, train_rho, S0 (CL-MIX1 K01
only) and mu-hat; never SELECTION; PARTIAL never used; the provenance carries the top-up block with its ledger digest;
the re-reads (freeze, G5, evaluate) refuse a fit and a call that disagree on the top-up. Point 2: G3 support and the
fit pool the same runs, and the WP5 contract writer refuses when they do not. 3B (``fit_3b_v4``): the same on
CL-MIX1-3B / OPEN-DEV-3B and the 3B G3 support. Synthetic trees; no FINAL data."""

from __future__ import annotations

import hashlib
import json

import pytest

from analysis.adapter import model_rows as mr
from analysis.adapter.common import run_plans
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import wp5_gates as wg
from tests.analysis import v4_wp5_contract_fixture as fx
from tests.analysis.test_pipeline_v4_freeze import _contract, _hashes
from tests.analysis.v4_dev_tree_fixture import build_dev_tree
from tests.analysis.v4_topup_tree_fixture import TOPUP_CONFIG, build_topup_campaign, topup_id

RHO092 = ("OPEN-DEV", "RHO092")
K04 = ("CL-MIX1", "K04")
FINAL_CONFIG = pv4.Path(__file__).resolve().parents[2] / "configs" / "nvidia-campaign-v4-final.toml"


def _sha(path) -> str:
    return hashlib.sha256(pv4.Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("topfit")
    tree = build_dev_tree(root / "tree")
    fx.add_wp5_dev_records(tree.campaign)
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092, K04])
    for stage, cell in (RHO092, K04):
        fx.add_receipt(top, topup_id(stage, cell), fx.RECEIPT_SCHEMA)
    fit0 = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    fit1 = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config, topup_campaign_dir=top,
                          topup_campaign_config=TOPUP_CONFIG)
    return tree, top, fit0, fit1, root


def test_the_fit_pools_the_top_up_train_runs_and_records_the_ledger_digest(world):
    _tree, top, fit0, fit1, _root = world
    p0, p1 = fit0.provenance, fit1.provenance
    ids = sorted([topup_id(*RHO092), topup_id(*K04)])
    block = p1[pv4.TOPUP_KEY]
    assert block["run_ids_pooled"] == ids and block["ledger_sha256"] == _sha(top / "manifest" / "campaign-ledger.json")
    assert [(r["run_id"], r["gate"], r["cell_id"]) for r in block["runs"]] == [
        (topup_id(*RHO092), "C_ADM", "RHO092"), (topup_id(*K04), "R2.6", "K04")]
    assert p1["train_run_ids"] == sorted([*p0["train_run_ids"], *ids])
    assert p1["train_rho_run_ids"] == sorted([*p0["train_rho_run_ids"], topup_id(*RHO092)])  # OPEN-DEV only
    assert p1["selection_run_ids"] == p0["selection_run_ids"]  # SELECTION never receives top-up rows
    assert p1["selection_split_sha256"] == p0["selection_split_sha256"]
    assert p1["train_split_sha256"] != p0["train_split_sha256"]
    assert p1["s0_split_sha256"] == p0["s0_split_sha256"]  # no K01 top-up here
    assert p1["ledger_sha256"] == p0["ledger_sha256"]  # the DEV ledger stays the fit's ledger


def test_mu_hat_pools_the_top_up_runs_and_reports_the_precision_gate_before_and_after(world):
    _tree, _top, fit0, fit1, _root = world
    assert set(fit1.mu_hat["runs"]) == {*fit0.mu_hat["runs"], topup_id(*RHO092), topup_id(*K04)}
    top = fit1.mu_hat[pv4.TOPUP_KEY]
    assert top["run_ids_pooled"] == fit1.provenance[pv4.TOPUP_KEY]["run_ids_pooled"]
    assert top["precision_before_topup"] == pv4._mu_precision(fit0.mu_hat)
    assert top["precision_after_topup"] == pv4._mu_precision(fit1.mu_hat)
    assert fit1.mu_hat["lambda_cap_hat_rps"] == fit0.mu_hat["lambda_cap_hat_rps"]  # DEV capacity unchanged


def test_without_a_top_up_nothing_carries_a_top_up_key(world):
    _tree, _top, fit0, _fit1, _root = world
    assert pv4.TOPUP_KEY not in fit0.provenance and pv4.TOPUP_KEY not in fit0.mu_hat


def test_the_re_read_gives_the_fit_rows_and_refuses_a_disagreeing_call(world):
    tree, top, fit0, fit1, _root = world
    from analysis.adapter.model_rows import split_sha256

    dev, _ = pv4._dev_rows_of_provenance(fit1.provenance, "main7b", tree.campaign, tree.assets, tree.config,
                                         label="t", topup_campaign_dir=top, topup_campaign_config=TOPUP_CONFIG)
    assert {topup_id(*RHO092), topup_id(*K04)} <= {r["run_id"] for r in dev.train_kernel}
    assert not {topup_id(*RHO092), topup_id(*K04)} & {r["run_id"] for r in dev.selection_family}
    assert split_sha256(dev.train_kernel) == fit1.provenance["train_split_sha256"]
    # empPMF and the length fit read train_length = train_kernel, so they pool the same rows
    assert pv4.fit_emp_pmf_from_dev(dev).train_split_sha256 == fit1.provenance["train_split_sha256"]
    with pytest.raises(ValueError, match="disagree on the top-up campaign"):
        pv4._dev_rows_of_provenance(fit1.provenance, "main7b", tree.campaign, tree.assets, tree.config, label="t")
    with pytest.raises(ValueError, match="disagree on the top-up campaign"):
        pv4._dev_rows_of_provenance(fit0.provenance, "main7b", tree.campaign, tree.assets, tree.config, label="t",
                                    topup_campaign_dir=top, topup_campaign_config=TOPUP_CONFIG)


def test_g3_support_and_the_fit_pool_the_same_top_up_runs(world):
    tree, top, _fit0, fit1, _root = world
    family = fit1.selection_report.winning_family
    support = wg.dev_wp5_inputs(tree.campaign, tree.assets, winning_family=family, topup_campaign_dir=top)["g3_support"]
    assert pv4.topup_identity(support[pv4.TOPUP_KEY]) == pv4.topup_identity(fit1.provenance[pv4.TOPUP_KEY])


def test_a_partial_top_up_run_is_never_used_by_the_fit(tmp_path):
    tree = build_dev_tree(tmp_path / "tree")
    top = build_topup_campaign(tmp_path / "topup", tree.assets, [RHO092],
                               statuses={topup_id(*RHO092): ("PARTIAL", "CLIENT_TIMEOUT_CONFIRMED_STOP")})
    fit0 = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config, topup_campaign_dir=top,
                         topup_campaign_config=TOPUP_CONFIG)
    assert fit.provenance[pv4.TOPUP_KEY]["run_ids_pooled"] == []
    assert fit.provenance[pv4.TOPUP_KEY]["runs"][0]["ledger_status"] == "PARTIAL"
    assert fit.provenance["train_split_sha256"] == fit0.provenance["train_split_sha256"]


def test_a_top_up_that_did_not_self_qualify_is_refused_by_the_fit(tmp_path):
    tree = build_dev_tree(tmp_path / "tree")
    top = build_topup_campaign(tmp_path / "topup", tree.assets, [RHO092], may_start={"main7b": False})
    with pytest.raises(ValueError, match="TOPUP_NOT_SELF_QUALIFIED"):
        pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config, topup_campaign_dir=top,
                       topup_campaign_config=TOPUP_CONFIG)
    with pytest.raises(ValueError, match="go together"):
        pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config, topup_campaign_dir=top)


# ---- point 2 at the WP5 contract writer: F3 is the pooled support, bound to the fit's top-up -----------------------


def _decision(world, support_topup, *, max_c=16):
    _tree, _top, _fit0, fit1, root = world
    fit_dir = root / f"fit-{len(list(root.glob('fit-*')))}"
    info = pv4.write_dev_fit(fit1, fit_dir)
    ledger = _sha(world[0].campaign / "manifest" / "campaign-ledger.json")
    support = {"max_supported_c_adm": max_c}
    if support_topup is not None:
        support[pv4.TOPUP_KEY] = support_topup
    report = fx.decision_report(fit1, info["sha256"], ledger, support=support)
    path = fit_dir / "decision.json"
    return path, fx.write_json(path, report), pv4.Path(info["path"]), info["sha256"]


def test_the_contract_writer_takes_f3_from_the_pooled_support_bound_to_the_fit(world):
    tree, top, _fit0, fit1, _root = world
    family = fit1.selection_report.winning_family
    support = wg.dev_wp5_inputs(tree.campaign, tree.assets, winning_family=family, topup_campaign_dir=top)["g3_support"]
    path, sha, fit_path, fit_sha = _decision(world, support[pv4.TOPUP_KEY], max_c=support["max_supported_c_adm"])
    contract, _ = pv4.wp5_contract_values(path, sha, fit_path, fit_sha, tree.campaign, topup_campaign_dir=top)
    assert contract["max_supported_c_adm"] == support["max_supported_c_adm"]
    with pytest.raises(ValueError, match="WP5_DECISION_NOT_BOUND.*--topup-campaign-dir"):
        pv4.wp5_contract_values(path, sha, fit_path, fit_sha, tree.campaign)


def test_the_contract_writer_refuses_a_support_without_the_fits_top_up(world):
    tree, top, _fit0, _fit1, _root = world
    path, sha, fit_path, fit_sha = _decision(world, None)
    with pytest.raises(ValueError, match="WP5_SUPPORT_NOT_FIT_ROWS"):
        pv4.wp5_contract_values(path, sha, fit_path, fit_sha, tree.campaign, topup_campaign_dir=top)


# ---- CLI plumbing -------------------------------------------------------------------------------------------------


def test_fit_dev_cli_takes_the_top_up_pair(world, tmp_path, capsys):
    tree, top, _fit0, fit1, _root = world
    base = ["fit-dev", "--campaign-dir", str(tree.campaign), "--asset-root", str(tree.assets), "--config",
            str(tree.config), "--model-id", "main7b"]
    assert pv4.main([*base, "--out", str(tmp_path / "a"), "--topup-campaign-dir", str(top)]) == 2
    assert "go together" in capsys.readouterr().err
    assert pv4.main([*base, "--out", str(tmp_path / "b"), "--topup-campaign-dir", str(top),
                     "--topup-config", str(TOPUP_CONFIG)]) == 0
    body = json.loads((tmp_path / "b" / pv4.DEV_FIT_FILE).read_text())
    assert body["provenance"][pv4.TOPUP_KEY] == fit1.provenance[pv4.TOPUP_KEY]


# ---- point 5: 3B -------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def man7b(tmp_path_factory):
    tree = build_dev_tree(tmp_path_factory.mktemp("dev7b"))
    fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    rows, _ = mr.model_rows_v4(tree.campaign, tree.assets, splits=["TRAIN", "SELECTION"], plans=run_plans(tree.config))
    dev = pv4.dev_row_sets(rows, model_id="main7b", require_selection=True)
    final_plans = run_plans(FINAL_CONFIG)
    return pv4.freeze_v4(fit, q1_state_contract=_contract(fit), final_schedule_hashes=_hashes(final_plans),
                         final_plans=final_plans, h1b=None, train_rho_rows=list(dev.train_rho))


def test_the_3b_fit_and_its_g3_support_pool_the_3b_top_up_runs(tmp_path, man7b):
    tree = build_dev_tree(tmp_path / "tree3b", "external3b", n_req=40, s0_req=40)
    cells = [("OPEN-DEV-3B", "RHO040"), ("CL-MIX1-3B", "K04")]
    top = build_topup_campaign(tmp_path / "topup", tree.assets, [*cells, RHO092])
    fit0 = pv4.fit_3b_v4(tree.campaign, tree.assets, tree.config, parent=man7b)
    fit = pv4.fit_3b_v4(tree.campaign, tree.assets, tree.config, parent=man7b, topup_campaign_dir=top,
                        topup_campaign_config=TOPUP_CONFIG)
    ids = sorted(topup_id(*c) for c in cells)
    block = fit.provenance[pv4.TOPUP_KEY]
    assert block["model_id"] == "external3b" and block["run_ids_pooled"] == ids  # 7B's RHO092 is not 3B's
    assert fit.provenance["train_run_ids"] == sorted([*fit0.provenance["train_run_ids"], *ids])
    assert fit.provenance["train_rho_run_ids"] == sorted([*fit0.provenance["train_rho_run_ids"],
                                                          topup_id("OPEN-DEV-3B", "RHO040")])
    support = fit.mean_preservation[pv4.G3_SUPPORT_3B_KEY]
    assert pv4.topup_identity(support[pv4.TOPUP_KEY]) == pv4.topup_identity(block)
    assert support[pv4.TOPUP_KEY]["before_topup"]["max_supported_c_adm"] == (
        fit0.mean_preservation[pv4.G3_SUPPORT_3B_KEY]["max_supported_c_adm"])
    assert set(fit.mu_hat["runs"]) == {*fit0.mu_hat["runs"], *ids}
    assert pv4.TOPUP_KEY not in fit0.provenance
    dev3, _ = pv4._dev_rows_of_provenance(fit.provenance, "external3b", tree.campaign, tree.assets, tree.config,
                                          label="freeze-3b", topup_campaign_dir=top, topup_campaign_config=TOPUP_CONFIG)
    assert set(ids) <= {r["run_id"] for r in dev3.train_kernel}
