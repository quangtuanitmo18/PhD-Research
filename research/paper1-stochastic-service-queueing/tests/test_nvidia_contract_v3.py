"""Campaign contract schema 1.2.0 (v3) fields: parsing only, v1/v2 bytes unchanged (Task 12, Task 1)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from paper1.nvidia_contract import (
    ContractMode,
    WorkloadRef,
    _canonical_cells_bytes,
    _parse_cell,
    _validate_typed_immutable_config,
    expand_runs,
    load_campaign,
)

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"

# Current behaviour pinned at 7f93904 BEFORE the 1.2.0 fields were added:
# (sha256(to_json_bytes()), sha256(_canonical_cells_bytes())).
_EXISTING_CONFIG_DIGESTS: dict[str, tuple[str, str]] = {
    "nvidia-campaign-v1.toml": (
        "c14cff61c8193d80e76bf797cdb962edf6e8ebe4b07c81ed970f862b10645097",
        "a86423ef6eb108492211d38d8081ac6782cd225b9d94bcf833cd457e7c2d989a",
    ),
    "nvidia-campaign-v2-pilot.toml": (
        "3fb4ab0aebfa1646170928d2effd8c1ca258dbb4cff58d9a9a52d0cf0710d241",
        "fcd9d32cd0eb62b469ac1e8a5fe640431b367ff5415b025e9b3d8f911fd1028a",
    ),
    "nvidia-campaign-v2-dev.toml": (
        "51fa14db52e08b83bff39dc2b8dfe295f0f0f79d4fb24a6f203caa258c04dac5",
        "41bce279c89b26371a4ae2ae91120c03ab4d50ec88a94d945062bc38af1b973b",
    ),
    "nvidia-campaign-v2-main.toml": (
        "d01e04712142a613bcbac73e5296ea4e78510edbf6c3fc30edb6491baaf71e4e",
        "054e0d17c803f10d25a56392d73d32b43a10523db397a839df14616d72476910",
    ),
    "nvidia-campaign-v2-final.toml": (
        "e570add89cde4477078cdc645390290a6ecf07fba372ccc2dc386fbe796d9f1d",
        "50c5944530e150008440a6abd960d937a5766eee55bf5f3492f43698fc6b8970",
    ),
}

_WORKLOAD_TABLE = (
    "[workload]\n"
    'assets = "release-assets-v2"\n'
    'prompt_bank = "workloads/prompt-bank-v2.jsonl"\n'
    'slice_dir = "slice"\n\n'
)
_V3_EXPECTED_WORKLOAD = WorkloadRef(
    assets="release-assets-v2",
    prompt_bank="workloads/prompt-bank-v2.jsonl",
    slice_dir="slice",
)
_NEW_FIELDS = ("family_mix", "diagnostic", "weights_required")


def _mutated_campaign(tmp_path: Path, name: str, old: str, new: str) -> Path:
    source = (CONFIGS / name).read_text(encoding="utf-8")
    assert old in source
    path = tmp_path / "campaign.toml"
    path.write_text(source.replace(old, new, 1), encoding="utf-8")
    return path


def _minimal_v3_toml(
    tmp_path: Path,
    *,
    family_mix: str = "ALL_NON_EMPTY",
    workload: str | None = _WORKLOAD_TABLE,
    extra_q01: str = "diagnostic = true\n",
) -> Path:
    """Copy the v2 pilot as a 1.2.0 v3 pilot; cells unchanged so the existing pilot validation passes.

    The v3 pilot cell list itself (DIAG16, MIX2 rules) is Task 2; here E1/P02 carries family_mix and
    E2/Q01 carries diagnostic.
    """
    source = (CONFIGS / "nvidia-campaign-v2-pilot.toml").read_text(encoding="utf-8")
    replacements = [
        ('schema_version = "1.1.0"', 'schema_version = "1.2.0"'),
        ('campaign_id = "nvidia-campaign-v2-pilot"', 'campaign_id = "nvidia-campaign-v3-pilot"'),
        ("[hardware]\n", (workload or "") + "[hardware]\n"),
        (
            'cell_id = "P02"\nmodel_id = "main7b"\n',
            f'cell_id = "P02"\nmodel_id = "main7b"\nfamily_mix = "{family_mix}"\n',
        ),
        (
            'cell_id = "Q01"\nmodel_id = "main7b"\n',
            'cell_id = "Q01"\nmodel_id = "main7b"\n' + extra_q01,
        ),
    ]
    for old, new in replacements:
        assert source.count(old) == 1, old
        source = source.replace(old, new, 1)
    path = tmp_path / "nvidia-campaign-v3-pilot.toml"
    path.write_text(source, encoding="utf-8")
    return path


def _raw_cell(**overrides: object) -> dict[str, object]:
    cell: dict[str, object] = {
        "stage": "OPEN-DEV",
        "cell_id": "MIX2-RHO075",
        "model_id": "main7b",
        "workload_id": "MIX2",
        "rho_nominal": 0.75,
        "generation_modes": ["NATURAL_EOS"],
        "arrival_mode": "POISSON_RHO",
        "sampling_class": "ORDINARY",
        "seed_splits": {"11": "TRAIN", "47": "SELECTION"},
    }
    cell.update(overrides)
    return cell


@pytest.mark.parametrize("name", sorted(_EXISTING_CONFIG_DIGESTS))
def test_existing_configs_bytes_unchanged_by_new_fields(name: str) -> None:
    cfg = load_campaign(CONFIGS / name)
    config_sha, cells_sha = _EXISTING_CONFIG_DIGESTS[name]
    config_bytes = cfg.to_json_bytes()
    assert hashlib.sha256(config_bytes).hexdigest() == config_sha
    assert hashlib.sha256(_canonical_cells_bytes(cfg)).hexdigest() == cells_sha
    assert cfg.workload is None
    assert all(
        c.family_mix is None and c.diagnostic is False and c.weights_required is None
        for c in cfg.cells
    )
    payload = json.loads(config_bytes)
    assert "workload" not in payload
    assert all(field not in cell for cell in payload["cells"] for field in _NEW_FIELDS)
    assert all(
        run.family_mix is None and run.diagnostic is False and run.weights_required is None
        for run in expand_runs(cfg)
    )


def test_v3_fields_parse_and_default(tmp_path: Path) -> None:
    cfg = load_campaign(_minimal_v3_toml(tmp_path))
    assert cfg.schema_version == "1.2.0"
    assert cfg.campaign_id == "nvidia-campaign-v3-pilot"
    assert cfg.resolved_contract_mode is ContractMode.PILOT_ONLY
    assert cfg.workload == _V3_EXPECTED_WORKLOAD
    by_id = {c.cell_id: c for c in cfg.cells}
    assert by_id["P02"].family_mix == "ALL_NON_EMPTY"
    assert by_id["Q01"].diagnostic is True
    assert by_id["P03"].family_mix is None and by_id["P03"].diagnostic is False
    assert all(c.weights_required is None for c in cfg.cells)  # no MIX2 cell in the pilot copy
    payload = json.loads(cfg.to_json_bytes())
    assert payload["workload"] == {
        "assets": "release-assets-v2",
        "prompt_bank": "workloads/prompt-bank-v2.jsonl",
        "slice_dir": "slice",
    }
    assert payload["cells"][0]["cell_id"] == "P02"
    assert payload["cells"][0]["family_mix"] == "ALL_NON_EMPTY"
    cells_payload = json.loads(_canonical_cells_bytes(cfg))
    assert all(set(_NEW_FIELDS) <= set(cell) for cell in cells_payload)
    runs = expand_runs(cfg)
    assert {r.family_mix for r in runs if r.cell_id == "P02"} == {"ALL_NON_EMPTY"}
    assert {r.diagnostic for r in runs if r.cell_id == "Q01"} == {True}
    assert {r.diagnostic for r in runs if r.cell_id != "Q01"} == {False}


@pytest.mark.parametrize(
    ("campaign_id", "mode"),
    [
        ("nvidia-campaign-v3-pilot", ContractMode.PILOT_ONLY),
        ("nvidia-campaign-v3-dev", ContractMode.DEVELOPMENT),
        ("nvidia-campaign-v3-final", ContractMode.FINAL),
        ("nvidia-campaign-v3-main", ContractMode.FULL_STUDY),
    ],
)
def test_v3_contract_mode_table(campaign_id: str, mode: ContractMode) -> None:
    from paper1.nvidia_contract import _expected_contract_mode

    assert _expected_contract_mode("1.2.0", campaign_id) is mode
    with pytest.raises(ValueError, match="locked"):
        _expected_contract_mode("1.1.0", campaign_id)


def test_parse_cell_sets_weights_required_for_mix2_only() -> None:
    seeds = (11, 47)
    mix2 = _parse_cell(_raw_cell(), seeds, 0, schema_version="1.2.0")
    assert mix2.weights_required == "mix2-weights.json"
    assert mix2.family_mix is None and mix2.diagnostic is False
    assert mix2.seed_splits[0].seed == 11  # subset seed_splits allowed in 1.2.0
    mix1 = _parse_cell(_raw_cell(workload_id="MIX1"), seeds, 0, schema_version="1.2.0")
    assert mix1.weights_required is None
    # canonical JSON round-trip carries weights_required back in; it must match the derived value
    again = _parse_cell(
        _raw_cell(weights_required="mix2-weights.json"), seeds, 0, schema_version="1.2.0"
    )
    assert again == mix2
    with pytest.raises(ValueError, match="weights_required"):
        _parse_cell(_raw_cell(weights_required="other.json"), seeds, 0, schema_version="1.2.0")
    with pytest.raises(ValueError, match="weights_required"):
        _parse_cell(
            _raw_cell(workload_id="MIX1", weights_required="mix2-weights.json"),
            seeds,
            0,
            schema_version="1.2.0",
        )
    with pytest.raises(ValueError, match="seed_splits"):
        _parse_cell(_raw_cell(seed_splits={"99": "TRAIN"}), seeds, 0, schema_version="1.2.0")


def test_v3_rejects_unknown_family_mix_and_bad_types(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="family_mix"):
        load_campaign(_minimal_v3_toml(tmp_path, family_mix="RANDOM"))
    with pytest.raises(ValueError, match="diagnostic"):
        load_campaign(_minimal_v3_toml(tmp_path, extra_q01='diagnostic = "yes"\n'))
    with pytest.raises(ValueError, match="workload"):
        load_campaign(_minimal_v3_toml(tmp_path, workload=None))
    with pytest.raises(ValueError, match="workload"):
        load_campaign(
            _minimal_v3_toml(tmp_path, workload=_WORKLOAD_TABLE.replace('slice_dir = "slice"\n', ""))
        )
    with pytest.raises(ValueError, match="workload"):
        load_campaign(
            _minimal_v3_toml(tmp_path, workload=_WORKLOAD_TABLE + "[workload.extra]\n")
        )


@pytest.mark.parametrize("name", ["nvidia-campaign-v2-main.toml", "nvidia-campaign-v2-pilot.toml"])
@pytest.mark.parametrize(
    "fragment",
    ['family_mix = "ALL_NON_EMPTY"', "diagnostic = false", 'weights_required = "mix2-weights.json"'],
)
def test_v2_rejects_new_cell_fields(tmp_path: Path, name: str, fragment: str) -> None:
    path = _mutated_campaign(tmp_path, name, "[[cells]]\n", f"[[cells]]\n{fragment}\n")
    with pytest.raises(ValueError, match="unknown"):
        load_campaign(path)


@pytest.mark.parametrize("name", ["nvidia-campaign-v2-main.toml", "nvidia-campaign-v1.toml"])
def test_pre_v3_rejects_workload_table(tmp_path: Path, name: str) -> None:
    path = _mutated_campaign(tmp_path, name, "[hardware]\n", _WORKLOAD_TABLE + "[hardware]\n")
    with pytest.raises(ValueError, match="unknown"):
        load_campaign(path)


def test_v2_dataclass_with_new_fields_is_rejected_not_silently_dropped() -> None:
    cfg = load_campaign(CONFIGS / "nvidia-campaign-v2-pilot.toml")
    first = cfg.cells[0]
    for bad in (
        replace(cfg, workload=_V3_EXPECTED_WORKLOAD),
        replace(cfg, cells=(replace(first, family_mix="ALL_NON_EMPTY"),) + cfg.cells[1:]),
        replace(cfg, cells=(replace(first, diagnostic=True),) + cfg.cells[1:]),
        replace(cfg, cells=(replace(first, weights_required="mix2-weights.json"),) + cfg.cells[1:]),
    ):
        with pytest.raises(ValueError, match="typed immutable"):
            _validate_typed_immutable_config(bad)


def test_v3_typed_check_rejects_wrong_field_types(tmp_path: Path) -> None:
    cfg = load_campaign(_minimal_v3_toml(tmp_path))
    first = cfg.cells[0]
    for bad in (
        replace(cfg, workload={"assets": "release-assets-v2"}),
        replace(cfg, workload=None),
        replace(cfg, cells=(replace(first, family_mix="RANDOM"),) + cfg.cells[1:]),
        replace(cfg, cells=(replace(first, diagnostic=1),) + cfg.cells[1:]),
        replace(cfg, cells=(replace(first, weights_required="mix2-weights.json"),) + cfg.cells[1:]),
    ):
        with pytest.raises(ValueError, match="typed immutable"):
            _validate_typed_immutable_config(bad)


def test_v3_canonical_json_round_trip(tmp_path: Path) -> None:
    from paper1.nvidia_workload import _campaign_from_json

    cfg = load_campaign(_minimal_v3_toml(tmp_path))
    again = _campaign_from_json(json.loads(cfg.to_json_bytes()))
    assert again == cfg
    assert again.to_json_bytes() == cfg.to_json_bytes()
    v2 = load_campaign(CONFIGS / "nvidia-campaign-v2-main.toml")
    assert _campaign_from_json(json.loads(v2.to_json_bytes())).to_json_bytes() == v2.to_json_bytes()
