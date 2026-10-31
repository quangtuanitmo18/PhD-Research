from pathlib import Path

import pytest
from pydantic import ValidationError

from paper1.protocol import ProtocolConfig, load_protocol


def test_protocol_v1_matches_approved_design() -> None:
    protocol = load_protocol(Path("configs/protocol-v1.toml"))
    assert protocol.schema_version == "1.0.0"
    assert protocol.mac_pilot.input_lengths == [64, 256, 1024, 4096]
    assert protocol.mac_pilot.output_max_lengths == [32, 128, 512]
    assert protocol.nvidia_main.input_lengths == [32, 64, 128, 256, 512, 1024, 2048, 4096]
    assert protocol.nvidia_main.optional_input_lengths == [8192]
    assert protocol.nvidia_main.output_max_lengths == [16, 32, 64, 128, 256, 512, 1024]
    assert protocol.controlled_concurrency == [1, 2, 4, 8, 16]
    assert protocol.target_rho == [0.20, 0.40, 0.60, 0.75, 0.85, 0.92]
    assert protocol.seeds == [11, 29, 47]


def test_protocol_rejects_inadequate_tail_sample() -> None:
    valid = load_protocol(Path("configs/protocol-v1.toml")).model_dump()
    valid["tail_cell_completions"] = 1999
    with pytest.raises(ValidationError):
        ProtocolConfig.model_validate(valid)


@pytest.mark.parametrize("field", [
    "mean_relative_error_max",
    "p95_relative_error_max",
    "p99_relative_error_max",
    "deadline_probability_absolute_error_max",
])
@pytest.mark.parametrize("value", [-0.01, float("inf"), float("nan")])
def test_protocol_rejects_non_finite_or_negative_adequacy_thresholds(
    field: str, value: float
) -> None:
    valid = load_protocol(Path("configs/protocol-v1.toml")).model_dump()
    valid["adequacy"][field] = value

    with pytest.raises(ValidationError):
        ProtocolConfig.model_validate(valid)


def test_toml_protocol_rejects_non_finite_adequacy_threshold(tmp_path: Path) -> None:
    source = Path("configs/protocol-v1.toml").read_text()
    protocol_path = tmp_path / "protocol.toml"
    protocol_path.write_text(source.replace("p99_relative_error_max = 0.20", "p99_relative_error_max = inf"))

    with pytest.raises(ValidationError):
        load_protocol(protocol_path)
