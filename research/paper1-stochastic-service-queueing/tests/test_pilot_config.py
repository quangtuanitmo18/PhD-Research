from pathlib import Path

import pytest
from pydantic import ValidationError

from paper1.pilot_config import load_pilot_config, load_pilot_config_snapshot

PILOT_PATH = Path("configs/wp2a-mac-pilot-v1.toml")


def valid_pilot_toml() -> str:
    return """\
schema_version = "1.0.0"
usage_scope = "PILOT_DEBUG"
input_lengths = [64, 256, 1024, 4096]
output_max_lengths = [32, 128, 512]
seeds = [11, 29, 47]
attempts_per_cell = 20
prompt_families = ["SUMMARIZE_NOTES", "LIST_PROPERTIES"]
variants_per_family = 10
generation_mode = "NATURAL_EOS"
temperature = 0.0
request_seed_enabled = false
client_deadline_ms = 60000.0
request_timeout_s = 120
run_timeout_s = 2700
warmup_input_tokens = 256
warmup_output_max = 32
warmup_min_completions = 200
warmup_max_attempts = 400
warmup_block_size = 20
warmup_relative_median_tolerance = 0.10
warmup_max_seconds = 900
consecutive_failure_limit = 3
target_load = 1.0
target_load_kind = "outstanding_client_request_limit"
arrival_process = "SEQUENTIAL_CLOSED_LOOP_PILOT"
"""


def test_wp2a_config_matches_approved_design() -> None:
    snapshot = load_pilot_config_snapshot(PILOT_PATH)

    assert snapshot.config.input_lengths == [64, 256, 1024, 4096]
    assert snapshot.config.output_max_lengths == [32, 128, 512]
    assert snapshot.config.seeds == [11, 29, 47]
    assert snapshot.config.attempts_per_cell == 20
    assert snapshot.config.warmup_min_completions == 200
    assert snapshot.config.warmup_max_attempts == 400
    assert snapshot.config.request_timeout_s == 120
    assert snapshot.config.run_timeout_s == 2700
    assert snapshot.config.generation_mode == "NATURAL_EOS"
    assert snapshot.config.temperature == 0.0
    assert snapshot.config.request_seed_enabled is False


def test_pilot_config_snapshot_binds_exact_protocol_digest() -> None:
    snapshot = load_pilot_config_snapshot(PILOT_PATH)
    protocol_bytes = Path("configs/protocol-v1.toml").read_bytes()

    import hashlib

    assert snapshot.protocol_digest == hashlib.sha256(protocol_bytes).hexdigest()
    assert snapshot.digest == hashlib.sha256(PILOT_PATH.read_bytes()).hexdigest()


def test_pilot_config_must_match_parent_protocol_grid(tmp_path: Path) -> None:
    config = valid_pilot_toml().replace(
        "input_lengths = [64, 256, 1024, 4096]", "input_lengths = [64]"
    )
    path = tmp_path / "pilot.toml"
    path.write_text(config)

    with pytest.raises(ValueError, match="parent protocol"):
        load_pilot_config_snapshot(path, protocol_path=Path("configs/protocol-v1.toml"))


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("input_lengths", "input_lengths = [64, 64, 1024, 4096]"),
        ("output_max_lengths", "output_max_lengths = [32, 512, 128]"),
        ("seeds", "seeds = [11, 11, 47]"),
    ],
)
def test_pilot_config_rejects_duplicate_or_non_increasing_grids(
    tmp_path: Path, field: str, replacement: str
) -> None:
    path = tmp_path / f"{field}.toml"
    source = valid_pilot_toml()
    old = next(line for line in source.splitlines() if line.startswith(f"{field} ="))
    path.write_text(source.replace(old, replacement))

    with pytest.raises((ValidationError, ValueError)):
        load_pilot_config(path)


def test_pilot_config_rejects_seed_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "pilot.toml"
    path.write_text(valid_pilot_toml().replace("seeds = [11, 29, 47]", "seeds = [11, 29, 53]"))

    with pytest.raises(ValueError, match="parent protocol"):
        load_pilot_config_snapshot(path)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("attempts_per_cell", "attempts_per_cell = 19"),
        ("warmup_max_attempts", "warmup_max_attempts = 199"),
        ("warmup_block_size", "warmup_block_size = 0"),
        ("request_timeout_s", "request_timeout_s = 0"),
        ("run_timeout_s", "run_timeout_s = -1"),
        ("generation_mode", 'generation_mode = "FIXED_LENGTH"'),
        ("temperature", "temperature = 0.1"),
        ("request_seed_enabled", "request_seed_enabled = true"),
    ],
)
def test_pilot_config_rejects_locked_or_nonpositive_values(
    tmp_path: Path, field: str, replacement: str
) -> None:
    path = tmp_path / f"{field}.toml"
    source = valid_pilot_toml()
    old = next(line for line in source.splitlines() if line.startswith(f"{field} ="))
    path.write_text(source.replace(old, replacement))

    with pytest.raises((ValidationError, ValueError)):
        load_pilot_config(path)


def test_pilot_config_rejects_unknown_toml_keys(tmp_path: Path) -> None:
    path = tmp_path / "unknown.toml"
    path.write_text(valid_pilot_toml() + "unexpected = true\n")

    with pytest.raises(ValidationError):
        load_pilot_config(path)


def test_pilot_config_digest_changes_when_one_byte_changes(tmp_path: Path) -> None:
    path = tmp_path / "pilot.toml"
    path.write_text(valid_pilot_toml())
    original = load_pilot_config_snapshot(path).digest
    path.write_text(valid_pilot_toml() + "# one byte changed\n")

    changed = load_pilot_config_snapshot(path).digest

    assert changed != original
