"""Record 1 of 2026-12-07 §9: FINAL qualifies on itself (reviewer ruling 2026-12-08, Q5).

- §9.6 / Q5: the legacy ``init-campaign --reuse-calibration-from`` path, which overwrites FINAL's own
  preflight with the source campaign's, is removed for the v4 contract only; v2/v3 are unchanged.
- §9.3 / §9.6: candidate-main of a v4 campaign accepts the campaign's own qualification report only
  (its own contract digest); no DEV digest of a phase map is accepted.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT


def _helper():
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs_i1", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("cid", ["nvidia-campaign-v4-final", "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b"])
def test_legacy_reuse_refused_for_v4(tmp_path: Path, cid: str) -> None:
    mod = _helper()
    source = tmp_path / "dev-campaign"
    (source / "qualification").mkdir(parents=True)
    (source / "qualification" / "preflight-report.json").write_text("{}\n", encoding="utf-8")
    root = tmp_path / "root"
    with pytest.raises(ValueError, match="LEGACY_REUSE_REFUSED_V4"):
        mod.init_campaign(cid, root, tmp_path / "no-workload", reuse_calibration_from=source)
    # refused before anything is created: no campaign directory, no copied preflight
    assert not (root / cid).exists()


def test_frozen_model_bundle_refused_for_v4_final(tmp_path: Path) -> None:
    """P14 (FINAL-branch table 2026-12-15): Category A, decided overnight by the controller under the researcher's
    delegation, for reviewer re-check. Sample-size record 2026-12-04 §6A.1 C1/C2: a v4 FINAL carries no model freeze
    (the freezes come after its sealed collect), so `init-campaign --frozen-model-bundle` is refused before anything
    is created."""
    mod = _helper()
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    root = tmp_path / "root"
    with pytest.raises(ValueError, match="FROZEN_MODEL_BUNDLE_REFUSED_V4_FINAL"):
        mod.init_campaign("nvidia-campaign-v4-final", root, tmp_path / "no-workload", frozen_model_bundle_dir=bundle)
    assert not (root / "nvidia-campaign-v4-final").exists()


@pytest.mark.parametrize("cid", ["nvidia-campaign-v4-dev", "nvidia-campaign-v2-final", "nvidia-campaign-v3-final"])
def test_frozen_model_bundle_refusal_is_v4_final_only(tmp_path: Path, cid: str) -> None:
    mod = _helper()
    with pytest.raises(Exception) as info:  # any later failure, but not the v4 FINAL refusal
        mod.init_campaign(cid, tmp_path / "root", tmp_path / "no-workload", frozen_model_bundle_dir=tmp_path / "b")
    assert "FROZEN_MODEL_BUNDLE_REFUSED_V4_FINAL" not in str(info.value)


def test_legacy_reuse_still_reaches_v2_and_v3_init(tmp_path: Path) -> None:
    """v2/v3 behaviour is unchanged (Q5): the v4 refusal does not fire; init proceeds to its own checks."""
    mod = _helper()
    for cid in ("nvidia-campaign-v2-final", "nvidia-campaign-v3-final"):
        with pytest.raises(Exception) as info:  # any later failure, but not the v4 refusal
            mod.init_campaign(cid, tmp_path / cid, tmp_path / "no-workload",
                              reuse_calibration_from=tmp_path / "missing-source")
        assert "LEGACY_REUSE_REFUSED_V4" not in str(info.value)


def test_candidate_main_v4_accepts_its_own_qualification_digest_only() -> None:
    mod = _helper()
    release = {
        "phase_campaigns": {"DEVELOPMENT": {"contract_sha256": "d" * 64}},
        "phase_campaigns_v3": {"DEVELOPMENT": {"contract_sha256": "e" * 64}},
        "phase_campaigns_v4": {"nvidia-campaign-v4-dev": {"contract_sha256": "f" * 64}},
    }
    assert mod._allowed_qualification_config_digests("nvidia-campaign-v4-final", release, "a" * 64) == {"a" * 64}
    assert mod._allowed_qualification_config_digests("nvidia-campaign-v3-final", release, "a" * 64) == {
        "a" * 64, "e" * 64}
    assert mod._allowed_qualification_config_digests("nvidia-campaign-v2-final", release, "a" * 64) == {
        "a" * 64, "d" * 64}


def test_final_scenario_freeze_uses_dev_rates(tmp_path: Path) -> None:
    """Record 1 §9.3 (C8 unchanged): FINAL's own qualification result never re-derives a rate. A FINAL-start
    capacity report beside the calibration files (a 4 % higher capacity, inside the 5 % stop) leaves the
    FINAL scenario freeze equal to the DEV values, and FINAL's capacity files stay the verbatim DEV copies."""
    import hashlib
    import json

    from paper1 import nvidia_calibration as cal
    from paper1 import nvidia_capacity_qualification as cq
    from tests.v4_three_campaign_fixture import DEV_3B, FINAL, ThreeCampaigns

    camps = ThreeCampaigns(tmp_path)
    camps.build_dev()
    camps.build_dev3b()
    final = camps.build_final()
    dev_freeze = json.loads((camps.dir(DEV_3B) / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    for model_id in ("main7b", "external3b"):
        cap_path = final / "qualification" / f"capacity-{model_id}.json"
        opening = json.loads(cap_path.read_text(encoding="utf-8"))
        lam = float(opening["lambda_cap_hat_rps"])
        entries = [{"replicate": i, "seed": seed, "status": cq.STATUS_RESOLVED, "reason": None,
                    "qualification_completions": 1600, "mu16_rps": 1.04 * lam}
                   for i, seed in enumerate(cq.QUALIFICATION_SEEDS, start=1)]
        opening_two = {**opening, "replicates": [{"seed": s, "mu16_rps": lam} for s in cq.QUALIFICATION_SEEDS]}
        report = cq.build_final_start_check_report(
            model_id=model_id, opening=opening_two, opening_sha256=hashlib.sha256(cap_path.read_bytes()).hexdigest(),
            entries=entries, aggregate=cq.aggregate_replicates(entries, qualification_completions=1600),
            qualification_completions=1600)
        assert report["final_block_may_start"] is True and report["enters_scenario_freeze"] is False
        (final / "qualification" / f"final-start-capacity-{model_id}.json").write_text(
            json.dumps(report, sort_keys=True), encoding="utf-8")
        assert cal.capacity_report_from_dict(opening).lambda_cap_hat == pytest.approx(lam)
    manifest, _freeze = camps.candidate(FINAL)
    assert manifest["scenario_freeze"]["capacities_rps"] == dev_freeze["capacities_rps"]


# ---- §9.1-9.2: the labelled capacity-measurement set inside FINAL's assets ------------------------------

MODELS_OPENING = {"main7b": "nvidia-campaign-v4-dev", "external3b": "nvidia-campaign-v4-dev-3b"}


@pytest.fixture(scope="module")
def trees(tmp_path_factory):
    """DEV, DEV-3B and FINAL trees built from one label-free slice (the same dropped ids: none)."""
    from tests.test_nvidia_workload_v4 import build_v4, label_free_slice

    base = tmp_path_factory.mktemp("i1-trees")
    slice_dir = label_free_slice(base / "shared")
    built = {name: build_v4(base, name, slice_dir=slice_dir)[0] for name in ("dev", "dev-3b", "final")}
    return built


def _rows(path: Path) -> list[dict]:
    import json

    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def test_final_capacity_workload_equals_dev_opening(trees) -> None:
    """§9.1: FINAL's capacity set is exactly the DEV opening's CAP-CAL workload per model: the label-free
    pool (same prompt ids, same order, same fingerprint) and so the same mark-balanced order for the
    replicate seeds 1101 and 1102."""
    from paper1 import nvidia_capacity_qualification as cq
    from paper1.nvidia_calibration import select_cap_cal_prompt_pool_label_free
    from paper1.nvidia_commands import _load_bank_split
    from paper1.nvidia_workload import (
        CAPACITY_MEASUREMENT_LABEL,
        load_capacity_measurement_bundles,
        load_workload_bundles_from_dir,
    )

    assert MODELS_OPENING == dict(cq.S6_OPENING_CAMPAIGN)
    final_root = trees["final"].root
    capacity = load_capacity_measurement_bundles(final_root)
    assert capacity and {b.label for b in capacity.values()} == {CAPACITY_MEASUREMENT_LABEL}
    for model_id, dev_id in MODELS_OPENING.items():
        dev_root = trees["dev" if model_id == "main7b" else "dev-3b"].root
        dev_bundles = load_workload_bundles_from_dir(dev_root)
        dev_pool, dev_fp = select_cap_cal_prompt_pool_label_free(
            dev_bundles, model_id, campaign_id=dev_id, bank_split=_load_bank_split(dev_root))
        fin_pool, fin_fp = select_cap_cal_prompt_pool_label_free(
            capacity, model_id, campaign_id=dev_id, bank_split=_load_bank_split(final_root))
        assert [r["prompt_id"] for r in fin_pool] == [r["prompt_id"] for r in dev_pool]
        assert fin_fp == dev_fp
        for run_id, bundle in capacity.items():
            if bundle.model_id == model_id:
                assert [p.request_id for p in bundle.prompts] == [p.request_id for p in dev_bundles[run_id].prompts]
                assert [p.prompt_id for p in bundle.prompts] == [p.prompt_id for p in dev_bundles[run_id].prompts]
        for seed in cq.QUALIFICATION_SEEDS:
            dev_order, _ = cq.ordered_prompts(dev_pool, 200, seed)
            fin_order, _ = cq.ordered_prompts(fin_pool, 200, seed)
            assert [r["prompt_id"] for r in fin_order] == [r["prompt_id"] for r in dev_order]


def test_capacity_prompt_never_enters_a_final_run(trees) -> None:
    """§9.2, direction 1: no capacity-measurement prompt is in any FINAL run's attempts (measurement and
    warm-up, open and closed), and the run bundles of the FINAL tree hold no labelled bundle."""
    from paper1.nvidia_workload import (
        CAPACITY_MEASUREMENT_INVENTORY_NAME,
        load_capacity_measurement_bundles,
        load_workload_bundles_from_dir,
    )

    root = trees["final"].root
    capacity_rows = _rows(root / "workloads" / CAPACITY_MEASUREMENT_INVENTORY_NAME)
    capacity_ids = {r["prompt_id"] for r in capacity_rows}
    assert capacity_ids and {r["split"] for r in capacity_rows} == {"TRAIN"}
    final_ids: set[str] = set()
    for name in ("measurement-closed-inventory.jsonl", "measurement-open-skeleton.jsonl",
                 "warmup-closed-inventory.jsonl", "warmup-open-skeleton.jsonl"):
        final_ids |= {r["prompt_id"] for r in _rows(root / "workloads" / name)}
    assert final_ids and not (final_ids & capacity_ids)
    bundles = load_workload_bundles_from_dir(root)
    assert all(b.label is None for b in bundles.values())
    assert not set(bundles) & set(load_capacity_measurement_bundles(root))
    assert {p.split for b in bundles.values() for p in b.prompts} == {"FINAL"}


def test_final_qualify_never_selects_a_final_prompt(trees, monkeypatch) -> None:
    """§9.2, direction 2: qualify in FINAL takes only labelled capacity prompts; without the label (the
    FINAL bundles alone) it refuses as before; a FINAL row inside a labelled bundle is never chosen."""
    import dataclasses

    from paper1 import nvidia_commands as cmds
    from paper1.nvidia_commands import _qualify_prompt_bundles, _select_prompt_item
    from paper1.nvidia_workload import load_capacity_measurement_bundles

    # the asset manifest check of the production loader is covered elsewhere; this test reads a fixture tree
    monkeypatch.setattr(cmds, "_load_verified_asset_manifest", lambda *_a, **_k: None)
    root = trees["final"].root
    rt = {"workload_dir": str(root)}
    bundles = _qualify_prompt_bundles(rt)
    capacity_ids = {p.prompt_id for b in load_capacity_measurement_bundles(root).values() for p in b.prompts}
    for idx in range(40):
        for model_id in ("main7b", "external3b"):
            item = _select_prompt_item(bundles, model_id, idx=idx, default_in_tok=256, default_out_max=128)
            assert item["prompt_id"] in capacity_ids
    final_only = {k: v for k, v in bundles.items() if not k.startswith("capacity:")}
    with pytest.raises(ValueError, match="only contain FINAL split prompts"):
        _select_prompt_item(final_only, "main7b", idx=0)
    # a bundle stripped of its label next to a labelled one: only the labelled one is used
    some_final = next(iter(final_only.values()))
    labelled = next(iter(load_capacity_measurement_bundles(root).values()))
    poisoned = dataclasses.replace(labelled, prompts=(*some_final.prompts[:3], *labelled.prompts[:2]))
    unlabelled_train = dataclasses.replace(labelled, run_id="other", label=None)
    picked = {
        _select_prompt_item({"a": poisoned, "b": unlabelled_train}, idx=i)["prompt_id"] for i in range(10)
    }
    assert picked <= {p.prompt_id for p in labelled.prompts[:2]}


def test_dev_tree_has_no_capacity_set_and_final_needs_both_sources(tmp_path: Path, trees) -> None:
    from paper1.nvidia_workload import load_capacity_measurement_bundles
    from tests.test_nvidia_workload_v4 import _campaign, build_v4

    assert load_capacity_measurement_bundles(trees["dev"].root) == {}
    assert "capacity_measurement" not in __import__("json").loads(trees["dev"].manifest_path.read_bytes())
    with pytest.raises(ValueError, match="CAPACITY_SOURCES_MISMATCH"):
        build_v4(tmp_path / "a", "final", capacity_sources=(_campaign("dev"),))
    with pytest.raises(ValueError, match="FINAL-only"):
        build_v4(tmp_path / "b", "dev", capacity_sources=(_campaign("dev"), _campaign("dev-3b")))


def test_verify_detects_a_changed_capacity_row_and_a_missing_block(tmp_path: Path) -> None:
    import os

    from paper1.nvidia_workload import CAPACITY_MEASUREMENT_INVENTORY_NAME, verify_assets
    from tests.test_nvidia_workload_v4 import _edit_json, _rewrite_jsonl, build_v4

    manifest, tokenizers, _slice = build_v4(tmp_path, "final")
    assert verify_assets(manifest, synthetic_tokenizers=tokenizers).ok
    swapped: list[dict] = []

    def swap_first(index, row):
        if index == 0:
            row["attempt_index"] += 1
            swapped.append(row)

    _rewrite_jsonl(manifest.root / "workloads" / CAPACITY_MEASUREMENT_INVENTORY_NAME, swap_first)
    errors = verify_assets(manifest, synthetic_tokenizers=tokenizers).errors
    assert any("capacity measurement inventory differs" in e for e in errors), errors
    os.chmod(manifest.root / "manifest.json", 0o644)
    _edit_json(manifest.root / "manifest.json", lambda body: body.pop("capacity_measurement"))
    errors = verify_assets(manifest, synthetic_tokenizers=tokenizers).errors
    assert any("must carry the capacity_measurement block" in e for e in errors), errors
