"""Batch plan I6: the rebuilt campaign v4 workload asset tree (``release-assets-v2-i6``).

The tree is built locally from ``configs/nvidia-campaign-v4-main.toml`` and the shipped label-free
slice; only its ``manifest.json`` is tracked (same convention as ``release-assets-v2``). The tests
read that manifest (ids, counts and digests, never prompt text) and, for the per-campaign
invariants, build every release campaign's rows over the synthetic label-free slice fixture.

Reviewer ruling 2026-12-08 Q6: the R3 recount may be reused iff the prompt-id set the new tree
serves is a subset of the set already recounted. The prompt bank of a v4 tree is built from the
slice alone (campaign-independent), so an equal ``prompt_bank_v2_sha256`` on the same slice
manifest means an equal prompt-id set.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_release import (
    V4_RELEASE_CAMPAIGNS,
    WORKLOAD_ASSETS_V2_BUILT,
    compute_attempt_counts,
    expected_workload_assets_v2_block,
    workload_assets_v2_status,
)
from paper1.nvidia_workload import (
    _OPEN_MODES,
    _context_v4,
    _iter_attempt_rows_v2,
    capacity_measurement_rows,
    capacity_sources_from_configs,
    load_slice_assets_v4,
)
from tests.test_nvidia_workload_v4 import label_free_slice

ROOT = Path(__file__).resolve().parents[1]
I6_MANIFEST = ROOT / "environment/nvidia/release-assets-v2-i6/manifest.json"
# the R3 recount that gated the current release tree (image 2k): verdict PASS, no drops
RECOUNT_2K = ROOT / "docs/evidence/pass2k-build-2026-11/recount-manifest.json"
MAIN = "nvidia-campaign-v4-main"
FINAL = "nvidia-campaign-v4-final"

# Runs record 1 of 2026-12-07 adds (batch plan N1), as run in the main campaign the tree serves.
NEW_MAIN_RUN_IDS = tuple(
    f"{MAIN}-{model}-{cell}-NATURAL_EOS-seed{seed}"
    for model, cell in (
        ("main7b", "OPEN-DEV-RHO020"),
        ("external3b", "OPEN-DEV-3B-RHO020"),
        ("external3b", "OPEN-DEV-3B-RHO040"),
        ("external3b", "OPEN-DEV-3B-RHO085"),
        ("external3b", "CL-MIX1-3B-K12"),
    )
    for seed in (11, 29)
)


def _i6() -> dict:
    return json.loads(I6_MANIFEST.read_text(encoding="utf-8"))


def _runs(campaign_id: str):
    return expand_runs(load_campaign(ROOT / "configs" / f"{campaign_id}.toml"))


def test_i6_manifest_is_a_built_v4_tree():
    raw = _i6()
    assert raw["schema_version"] == "2.2.0"
    assert raw["slice_mode"] == "LABEL_FREE"
    assert raw["tokenizer_validation"] == "LOCAL_TOKENIZER_INPUTS_CHECKED"
    assert workload_assets_v2_status(I6_MANIFEST) == WORKLOAD_ASSETS_V2_BUILT


def test_i6_manifest_serves_the_current_main_config_with_the_new_runs():
    raw = _i6()
    campaign = load_campaign(ROOT / "configs" / f"{MAIN}.toml")
    assert raw["campaign_sha256"] == hashlib.sha256(campaign.to_json_bytes()).hexdigest()
    config_sha = hashlib.sha256((ROOT / "configs" / f"{MAIN}.toml").read_bytes()).hexdigest()
    assert raw["files"][f"source/configs/{MAIN}.toml"] == config_sha
    run_ids = {run.run_id for run in expand_runs(campaign)}
    assert set(raw["run_inventory_sha256"]["MEASUREMENT"]) == run_ids
    assert set(raw["run_inventory_sha256"]["WARMUP"]) <= run_ids
    assert set(NEW_MAIN_RUN_IDS) <= run_ids


def test_i6_attempt_counts_match_the_configs_of_the_seven_release_campaigns():
    assert V4_RELEASE_CAMPAIGNS == (
        "nvidia-campaign-v4-dev",
        "nvidia-campaign-v4-dev-3b",
        "nvidia-campaign-v4-dev-replacement",
        "nvidia-campaign-v4-dev-topup",
        "nvidia-campaign-v4-final",
        "nvidia-campaign-v4-main",
        "nvidia-campaign-v4-pilot",
    )
    raw = _i6()
    assert raw["attempt_counts"] == compute_attempt_counts(ROOT, (MAIN,))[MAIN]
    block = expected_workload_assets_v2_block(ROOT, I6_MANIFEST)
    assert tuple(block["attempt_counts"]) == V4_RELEASE_CAMPAIGNS
    for campaign_id in V4_RELEASE_CAMPAIGNS:
        runs = _runs(campaign_id)
        counts = block["attempt_counts"][campaign_id]
        assert counts["MEASUREMENT"] == sum(run.attempt_budget for run in runs)
        assert counts["MEASUREMENT_OPEN"] == sum(
            run.attempt_budget for run in runs if run.arrival_mode in _OPEN_MODES
        )
        assert counts["WARMUP_POTENTIAL"] == sum(run.warmup_attempt_ceiling for run in runs)
    # the campaigns I3 / I4 add: replacement seeds 127, 131, 137 and top-up seed 113 only
    assert {run.replicate_seed for run in _runs("nvidia-campaign-v4-dev-replacement")} == {127, 131, 137}
    assert len(_runs("nvidia-campaign-v4-dev-replacement")) == 9
    assert {run.replicate_seed for run in _runs("nvidia-campaign-v4-dev-topup")} == {113}


def test_q6_the_i6_prompt_set_is_the_set_the_r3_recount_already_covered():
    """Reviewer ruling 2026-12-08 Q6: the new tree serves no prompt id the recount did not count."""
    raw = _i6()
    recount = json.loads(RECOUNT_2K.read_text(encoding="utf-8"))
    assert recount["schema_version"] == "paper1-recount-slice-v1"
    assert recount["verdict"] == "PASS" and recount["exit_code"] == 0
    assert recount["probe"]["passed"] is True
    # same slice, same bank bytes: the same prompt ids (a v4 bank is built from the slice alone)
    assert raw["slice_bindings"]["slice_manifest_sha256"] == recount["slice_manifest_sha256"]
    assert raw["prompt_bank_v2_sha256"] == recount["prompt_bank_v2_sha256"]
    # nothing to carry through --dropped-from: the recount dropped nothing, the tree drops nothing
    assert recount["recount"]["dropped_prompt_ids"] == raw["dropped_prompt_ids"] == []
    assert recount["recount"]["dropped_prompt_ids_final"] == raw["dropped_prompt_ids_final"] == []
    assert raw["dropped_prompts"] == {} and raw["exact_fit_replacements"] == []


def _campaign_rows(campaign, assets):
    runs = expand_runs(campaign)
    ctx, _full, prompt_rows, _dropped, _repl = _context_v4(campaign, assets, runs, frozenset())
    rows = [
        row
        for phase in ("MEASUREMENT", "WARMUP")
        for open_loop in (False, True)
        for row in _iter_attempt_rows_v2(runs, ctx, phase=phase, open_loop=open_loop)
    ]
    return runs, prompt_rows, rows


def test_every_release_campaign_on_the_slice_fixture_keeps_final_prompts_out_and_one_bank(tmp_path):
    """Per campaign: the bank is campaign-independent (Q6 for all seven), no FINAL prompt id in a
    DEV / replacement / top-up / pilot run, row counts equal the config, and FINAL's labelled
    capacity set (record 1 of 2026-12-07 §9.1) is disjoint from FINAL prompts."""
    assets = load_slice_assets_v4(label_free_slice(Path(os.path.realpath(tmp_path)) / "fixture"))
    banks: dict[str, frozenset[str]] = {}
    final_prompts: frozenset[str] | None = None
    for campaign_id in V4_RELEASE_CAMPAIGNS:
        campaign = load_campaign(ROOT / "configs" / f"{campaign_id}.toml")
        runs, prompt_rows, rows = _campaign_rows(campaign, assets)
        banks[campaign_id] = frozenset(row["prompt_id"] for row in prompt_rows)
        split_of = {row["prompt_id"]: row["split"] for row in prompt_rows}
        final_prompts = frozenset(p for p, s in split_of.items() if s == "FINAL")
        assert final_prompts
        assert len(rows) == sum(r.attempt_budget + r.warmup_attempt_ceiling for r in runs)
        for row in rows:
            if row["split"] != "FINAL":
                assert row["prompt_id"] not in final_prompts, (campaign_id, row["run_id"])
        if campaign_id in (
            "nvidia-campaign-v4-dev",
            "nvidia-campaign-v4-dev-3b",
            "nvidia-campaign-v4-dev-replacement",
            "nvidia-campaign-v4-dev-topup",
        ):
            assert all(run.split.name != "FINAL" for run in runs)
            assert not {row["prompt_id"] for row in rows} & final_prompts
        capacity = capacity_measurement_rows(
            campaign, capacity_sources_from_configs(campaign, ROOT / "configs"), assets, frozenset()
        )
        assert (capacity is not None) == (campaign_id == FINAL)
        if capacity is not None:
            capacity_rows, sources = capacity
            assert set(sources) == {"main7b", "external3b"}
            capacity_ids = {row["prompt_id"] for row in capacity_rows}
            assert capacity_ids and not capacity_ids & final_prompts
            assert {split_of[p] for p in capacity_ids} == {"TRAIN"}
            assert capacity_ids <= banks[campaign_id]
    assert len(set(banks.values())) == 1
