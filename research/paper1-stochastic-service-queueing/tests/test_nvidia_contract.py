from collections import Counter
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from paper1.nvidia_contract import expand_runs, load_campaign

CAMPAIGN_PATH = Path("configs/nvidia-campaign-v1.toml")


def test_core_accounting_matches_specified_runbook() -> None:
    runs = expand_runs(load_campaign(CAMPAIGN_PATH))

    assert len(runs) == 132
    assert len({run.run_id for run in runs}) == 132
    assert sum(run.completion_target for run in runs) == 336_000
    assert sum(run.attempt_budget for run in runs) == 369_600
    assert {run.replicate_seed for run in runs} == {11, 29, 47}
    assert all(run.attempt_budget > run.completion_target for run in runs)
    assert all(run.split == "FINAL" for run in runs if run.stage in {"E3", "E4", "E5"})


def test_specified_runbook_per_stage_split_mode_and_budget_accounting() -> None:
    runs = expand_runs(load_campaign(CAMPAIGN_PATH))

    assert Counter(run.stage for run in runs) == {
        "E1": 48,
        "E2": 36,
        "OPEN-DEV": 9,
        "E3": 18,
        "E4": 3,
        "E5": 18,
    }
    assert Counter(run.model_id for run in runs) == {"main7b": 114, "external3b": 18}
    assert Counter(run.split for run in runs) == {"TRAIN": 54, "SELECTION": 27, "FINAL": 51}
    assert Counter(run.generation_mode for run in runs) == {
        "FIXED_LENGTH": 42,
        "NATURAL_EOS": 90,
    }
    assert Counter(run.completion_target for run in runs) == {2_000: 123, 10_000: 9}
    assert Counter(run.attempt_budget for run in runs) == {2_200: 123, 11_000: 9}
    assert {
        split: sum(run.completion_target for run in runs if run.split == split)
        for split in ("TRAIN", "SELECTION", "FINAL")
    } == {"TRAIN": 108_000, "SELECTION": 54_000, "FINAL": 174_000}
    held_out = [run for run in runs if run.stage == "E1" and run.cell_id in {"H01", "H02"}]
    e1_development = [run for run in runs if run.stage == "E1" and run.cell_id.startswith("P")]
    assert len(held_out) == 12
    assert {run.split for run in held_out} == {"FINAL"}
    assert Counter(run.split for run in e1_development) == {"TRAIN": 24, "SELECTION": 12}


def test_expansion_carries_workload_and_arrival_metadata() -> None:
    runs = expand_runs(load_campaign(CAMPAIGN_PATH))
    e1 = next(
        run
        for run in runs
        if (run.stage, run.cell_id, run.generation_mode, run.replicate_seed)
        == ("E1", "P01", "FIXED_LENGTH", 11)
    )
    e3 = next(
        run
        for run in runs
        if (run.stage, run.cell_id, run.replicate_seed) == ("E3", "RHO020", 11)
    )
    e4 = next(run for run in runs if (run.stage, run.replicate_seed) == ("E4", 11))
    e5_service = next(run for run in runs if (run.stage, run.cell_id) == ("E5", "S01"))
    e5_queue = next(run for run in runs if (run.stage, run.cell_id) == ("E5", "MIX040"))

    assert (e1.input_tokens, e1.output_max_tokens, e1.client_concurrency) == (32, 16, 1)
    assert (e1.rho_nominal, e1.arrival_mode) == (None, "SEQUENTIAL")
    assert e3.workload_id == "MIX1"
    assert (e3.input_tokens, e3.output_max_tokens, e3.client_concurrency) == (None, None, None)
    assert (e3.rho_nominal, e3.arrival_mode) == (0.20, "POISSON_RHO")
    assert (e4.rho_nominal, e4.arrival_mode, e4.phase_period_s) == (
        0.60,
        "PERIODIC_POISSON",
        20,
    )
    assert (e4.phase_low_seconds, e4.phase_low_rho, e4.phase_high_rho) == (10, 0.20, 1.00)
    assert (e5_service.model_id, e5_service.client_concurrency, e5_service.arrival_mode) == (
        "external3b",
        1,
        "SEQUENTIAL",
    )
    assert (e5_queue.model_id, e5_queue.rho_nominal, e5_queue.arrival_mode) == (
        "external3b",
        0.40,
        "POISSON_RHO",
    )
    assert all(run.run_id.startswith("nvidia-campaign-v1-") for run in runs)
    assert all(run.timeout_s == 300 for run in runs)
    assert all((run.warmup_min, run.warmup_max) == (200, 400) for run in runs)
    assert all(run.actual_lambda is None for run in runs)


def test_campaign_is_frozen_and_serializes_canonically() -> None:
    campaign = load_campaign(CAMPAIGN_PATH)

    assert campaign.to_json_bytes() == load_campaign(CAMPAIGN_PATH).to_json_bytes()
    assert campaign.to_json_bytes().endswith(b"\n")
    assert b'"schema_version":"1.0.0"' in campaign.to_json_bytes()
    with pytest.raises(FrozenInstanceError):
        campaign.schema_version = "other"  # type: ignore[misc]


def _mutated_campaign(tmp_path: Path, old: str, new: str) -> Path:
    source = CAMPAIGN_PATH.read_text(encoding="utf-8")
    assert old in source
    path = tmp_path / "campaign.toml"
    path.write_text(source.replace(old, new, 1), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            "input_tokens = 4096\noutput_max_tokens = 512",
            "input_tokens = 8000\noutput_max_tokens = 512",
            "context",
        ),
        (
            'generation_modes = ["FIXED_LENGTH", "NATURAL_EOS"]',
            'generation_modes = ["INVALID_MODE"]',
            "generation",
        ),
        ("rho_nominal = 0.20", "rho_nominal = -0.20", "rho"),
        ("ordinary_completion_target = 2000", "ordinary_completion_target = -1", "completion"),
        ('cell_id = "P02"', 'cell_id = "P01"', "duplicate"),
        ("max_model_len = 8192", "max_model_len = 4096", "max_model_len"),
        ("max_num_seqs = 16", "max_num_seqs = true", "max_num_seqs"),
        ("gpu_memory_utilization = 0.90", "gpu_memory_utilization = inf", "finite"),
    ],
)
def test_campaign_rejects_invalid_or_unlocked_values(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    path = _mutated_campaign(tmp_path, old, new)

    with pytest.raises(ValueError, match=message):
        load_campaign(path)


def test_campaign_rejects_unknown_fields_and_hidden_retries(tmp_path: Path) -> None:
    path = tmp_path / "campaign.toml"
    path.write_text(CAMPAIGN_PATH.read_text(encoding="utf-8") + "retry_attempts = 1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="unknown"):
        load_campaign(path)


def test_public_expansion_revalidates_dataclass_replacements_and_has_no_bypass() -> None:
    campaign = load_campaign(CAMPAIGN_PATH)
    bool_as_number = replace(campaign, hardware=replace(campaign.hardware, gpu_count=True))

    with pytest.raises(ValueError, match="canonical"):
        expand_runs(bool_as_number)
    with pytest.raises(TypeError):
        expand_runs(bool_as_number, _validated=True)  # type: ignore[call-arg]


def test_public_expansion_rejects_mutable_collections_and_raw_enum_values() -> None:
    campaign = load_campaign(CAMPAIGN_PATH)
    mutable_cells = replace(campaign, cells=list(campaign.cells))
    raw_generation_mode = replace(
        campaign,
        cells=(
            replace(campaign.cells[0], generation_modes=("FIXED_LENGTH", "NATURAL_EOS")),
            *campaign.cells[1:],
        ),
    )

    with pytest.raises(ValueError, match="typed immutable"):
        expand_runs(mutable_cells)
    with pytest.raises(ValueError, match="typed immutable"):
        expand_runs(raw_generation_mode)


def test_campaign_rejects_count_preserving_heldout_split_mutation(tmp_path: Path) -> None:
    path = _mutated_campaign(
        tmp_path,
        'seed_splits = { "11" = "FINAL", "29" = "FINAL", "47" = "FINAL" }',
        'seed_splits = { "11" = "TRAIN", "29" = "FINAL", "47" = "FINAL" }',
    )

    with pytest.raises(ValueError, match="canonical cell matrix"):
        load_campaign(path)


def test_campaign_rejects_count_preserving_e3_rho_and_tail_mutations(tmp_path: Path) -> None:
    source = CAMPAIGN_PATH.read_text(encoding="utf-8")
    path = tmp_path / "campaign.toml"
    path.write_text(
        source.replace(
            'stage = "E3"\ncell_id = "RHO075"\nmodel_id = "main7b"\nworkload_id = "MIX1"\nrho_nominal = 0.75',
            'stage = "E3"\ncell_id = "RHO075"\nmodel_id = "main7b"\nworkload_id = "MIX1"\nrho_nominal = 0.85',
            1,
        )
        .replace(
            'stage = "E3"\ncell_id = "RHO092"\nmodel_id = "main7b"\nworkload_id = "MIX1"\nrho_nominal = 0.92\ngeneration_modes = ["NATURAL_EOS"]\narrival_mode = "POISSON_RHO"\nsampling_class = "TAIL"',
            'stage = "E3"\ncell_id = "RHO092"\nmodel_id = "main7b"\nworkload_id = "MIX1"\nrho_nominal = 0.92\ngeneration_modes = ["NATURAL_EOS"]\narrival_mode = "POISSON_RHO"\nsampling_class = "ORDINARY"',
            1,
        )
        .replace(
            'stage = "E3"\ncell_id = "RHO085"\nmodel_id = "main7b"\nworkload_id = "MIX1"\nrho_nominal = 0.85\ngeneration_modes = ["NATURAL_EOS"]\narrival_mode = "POISSON_RHO"\nsampling_class = "ORDINARY"',
            'stage = "E3"\ncell_id = "RHO085"\nmodel_id = "main7b"\nworkload_id = "MIX1"\nrho_nominal = 0.85\ngeneration_modes = ["NATURAL_EOS"]\narrival_mode = "POISSON_RHO"\nsampling_class = "TAIL"',
            1,
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="canonical cell matrix"):
        load_campaign(path)


def test_campaign_rejects_count_preserving_e5_model_assignment_mutation(tmp_path: Path) -> None:
    path = _mutated_campaign(
        tmp_path,
        'stage = "E5"\ncell_id = "S01"\nmodel_id = "external3b"',
        'stage = "E5"\ncell_id = "S01"\nmodel_id = "main7b"',
    )

    with pytest.raises(ValueError, match="canonical cell matrix"):
        load_campaign(path)
