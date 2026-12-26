"""Pilot v4 (signed run table of 2026-11-16): contract, asset build, the sampler pair's shared
schedule, the pilot E6 run, and the pilot's CAP-CAL sources. Offline, synthetic slice."""

from __future__ import annotations

import dataclasses
import shutil
from collections import Counter
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1.nvidia_calibration import (
    cap_cal_source_run_id,
    cap_cal_source_seeds,
    select_cap_cal_prompt_pool_label_free,
)
from paper1.nvidia_contract import (
    V4_KV_SAMPLER_OFF_STAGES,
    ArrivalMode,
    ContractMode,
    Split,
    expand_runs,
    load_campaign,
    v4_pilot_cell_table,
)
from paper1.nvidia_workload import (
    load_workload_bundles_from_dir,
    request_sequence_sources,
    reuses_arrival_schedule,
    unit_increments,
    verify_assets,
)
from tests.test_nvidia_workload_v4 import _all_rows, build_v4

ROOT = Path(__file__).resolve().parents[1]
PILOT = "nvidia-campaign-v4-pilot"
LONG_075 = f"{PILOT}-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11"
LONG_092 = f"{PILOT}-main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47"
NOSAMPLER = f"{PILOT}-main7b-OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47"
E6 = f"{PILOT}-main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11"
SRC_3B = f"{PILOT}-external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11"
IDENTITY = {"run_id", "request_id"}


def _config():
    return load_campaign(ROOT / "configs" / f"{PILOT}.toml")


@pytest.fixture(scope="module")
def pilot(tmp_path_factory):
    return build_v4(tmp_path_factory.mktemp("v4pilot"), "pilot")


def test_pilot_contract_is_the_signed_run_table() -> None:
    config = _config()
    runs = expand_runs(config)
    assert config.resolved_contract_mode is ContractMode.PILOT_ONLY and config.seeds == (11, 47)
    assert len(runs) == 26 and sum(r.completion_target for r in runs) == 17_300  # by the signed uniform-cap amendment A4 (2026-11-25)
    assert not any(r.split is Split.FINAL for r in runs)
    assert {r.split for r in runs if r.replicate_seed == 11} == {Split.TRAIN}
    assert {r.split for r in runs if r.replicate_seed == 47} == {Split.SELECTION}
    per_stage = Counter(r.stage for r in runs)
    assert per_stage == {
        "E1": 8, "CL-MIX1": 6, "OPEN-DEV": 6, "OPEN-DEV-LONG": 2, "OPEN-DEV-NOSAMPLER": 1,
        "PILOT-E6": 1, "CL-MIX1-3B": 1, "OPEN-DEV-3B": 1,
    }
    by_id = {r.run_id: r for r in runs}
    assert by_id[LONG_075].completion_target == by_id[LONG_092].completion_target == 5_000
    assert by_id[NOSAMPLER].completion_target == by_id[E6].completion_target == 1_000
    assert by_id[SRC_3B].completion_target == 1_000
    # the seed-47 run at rho 0.92 carries 500 completions (its own cell), the seed-11 run 200
    open_092 = {r.replicate_seed: r.completion_target for r in runs
                if r.stage == "OPEN-DEV" and r.rho_nominal == 0.92}
    assert open_092 == {11: 200, 47: 500}
    assert {r.model_id for r in runs} == {"main7b", "external3b"}
    assert V4_KV_SAMPLER_OFF_STAGES == {"OPEN-DEV-NOSAMPLER"}
    assert sum(r.stage in V4_KV_SAMPLER_OFF_STAGES for r in runs) == 1


def test_pilot_config_refuses_another_cell_table(tmp_path: Path) -> None:
    text = (ROOT / "configs" / f"{PILOT}.toml").read_text(encoding="utf-8")
    altered = tmp_path / f"{PILOT}.toml"
    altered.write_text(text.replace("completion_target = 5000", "completion_target = 4000", 1))
    with pytest.raises(ValueError, match="does not match the signed cell table"):
        load_campaign(altered)
    assert len(v4_pilot_cell_table()) == 17


def test_pilot_assets_build_and_verify(pilot) -> None:
    manifest, tokenizers, _slice = pilot
    report = verify_assets(manifest, synthetic_tokenizers=tokenizers)
    assert report.ok, report.errors


def test_sampler_off_run_is_the_first_1100_rows_of_the_long_run_schedule_included(pilot) -> None:
    """Rows 5 and 6 of the signed table differ only in the sampler flag: same prompts, same
    output caps, same unit arrival increments and cumulative draws, in both phases."""
    manifest, _tok, _slice = pilot
    runs = {r.run_id: r for r in expand_runs(_config())}
    assert reuses_arrival_schedule(runs[NOSAMPLER], runs[LONG_092])
    assert request_sequence_sources(list(runs.values()))[NOSAMPLER] is runs[LONG_092]
    for phase, count in (("MEASUREMENT", 1_100), ("WARMUP", 220)):
        rows = _all_rows(manifest, phase)
        off, on = rows[NOSAMPLER], rows[LONG_092][:count]
        assert len(off) == count
        strip = lambda row: {k: v for k, v in row.items() if k not in IDENTITY}
        assert [strip(r) for r in off] == [strip(r) for r in on], phase
        assert "unit_rate_exponential_increment" in off[0] and "integrated_intensity_draw" in off[0]
        assert all(r["run_id"] == NOSAMPLER for r in off)


def test_pilot_e6_reuses_the_long_run_requests_with_its_own_gamma_arrivals(pilot) -> None:
    manifest, _tok, _slice = pilot
    runs = {r.run_id: r for r in expand_runs(_config())}
    assert not reuses_arrival_schedule(runs[E6], runs[LONG_075])
    rows = _all_rows(manifest, "MEASUREMENT")
    e6, source = rows[E6], rows[LONG_075][:1_100]
    keys = ("prompt_id", "input_tokens", "l_bin", "output_tokens_max", "split", "attempt_index")
    assert [[r[k] for k in keys] for r in e6] == [[r[k] for k in keys] for r in source]
    own = unit_increments(E6, "MEASUREMENT", ArrivalMode.GAMMA_RENEWAL, 0.5)
    assert [r["unit_rate_gamma_increment"] for r in e6[:50]] == [next(own) for _ in range(50)]


def test_same_arrival_mode_at_another_load_is_refused() -> None:
    runs = list(expand_runs(_config()))
    off = next(r for r in runs if r.run_id == NOSAMPLER)
    changed = [dataclasses.replace(off, rho_nominal=0.75) if r is off else r for r in runs]
    with pytest.raises(ValueError, match="same arrival mode but another load"):
        request_sequence_sources(changed)


def test_pilot_cap_cal_sources_and_their_mark_shares(pilot, tmp_path: Path) -> None:
    """S8 Q11: 7B takes the long rho 0.75 run, 3B its 1 100-row run; no fallback seed. The mark
    counts depend on the run ids only and are the ones reported before the table was signed."""
    manifest, _tok, _slice = pilot
    assert cap_cal_source_seeds(PILOT) == (11,)
    assert cap_cal_source_run_id(PILOT, "main7b", 11) == LONG_075
    assert cap_cal_source_run_id(PILOT, "external3b", 11) == SRC_3B
    assert cap_cal_source_seeds("nvidia-campaign-v4-dev") == (11, 29)
    root = tmp_path / "campaign" / "workload"
    root.parent.mkdir(parents=True)
    shutil.copytree(manifest.root, root)
    bundles = load_workload_bundles_from_dir(root)
    bank = cmds._load_bank_split(root)
    # by the signed uniform-cap amendment A1 (2026-11-25): mark keys only; the counts are unchanged
    expected = {
        "main7b": (LONG_075, 5_500, {"64x1024": 283, "256x1024": 265, "1024x1024": 276, "4096x1024": 276}),
        "external3b": (SRC_3B, 1_100, {"64x1024": 266, "256x1024": 293, "1024x1024": 268, "4096x1024": 273}),
    }
    for model, (source, size, segment) in expected.items():
        pool, fingerprint = select_cap_cal_prompt_pool_label_free(
            bundles, model, campaign_id=PILOT, bank_split=bank
        )
        assert fingerprint["source_ref"] == source and len(pool) == size
        assert fingerprint["rejected_sources"] == []
        assert fingerprint["source_rule"]["seeds_in_order"] == [11]
        assert fingerprint["mark_share_check"]["deadline_cal_segment_mark_counts"] == segment
        assert {p["split"] for p in pool} == {"TRAIN"}


def test_estimate_in_the_pilot_calibrates_both_models() -> None:
    assert cmds.v4_estimate_models(PILOT, _config()) == (None, ("main7b", "external3b"))
