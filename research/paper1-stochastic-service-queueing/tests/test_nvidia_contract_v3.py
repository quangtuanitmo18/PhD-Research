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


_DIAG16_CELL = (
    "\n[[cells]]\n"
    'stage = "PILOT"\n'
    'cell_id = "DIAG16"\n'
    'model_id = "main7b"\n'
    "input_tokens = 256\n"
    "output_max_tokens = 128\n"
    "client_concurrency = 16\n"
    'generation_modes = ["NATURAL_EOS"]\n'
    'arrival_mode = "CLOSED_LOOP"\n'
    'sampling_class = "ORDINARY"\n'
    'seed_splits = { "11" = "TRAIN" }\n'
)


def _minimal_v3_toml(
    tmp_path: Path,
    *,
    family_mix: str = "ALL_NON_EMPTY",
    workload: str | None = _WORKLOAD_TABLE,
    diag_line: str = "diagnostic = true\n",
) -> Path:
    """Copy the v2 pilot as a 1.2.0 v3 pilot: E1/P02 carries family_mix and a DIAG16 cell is appended.

    Task 2 made the v3 pilot require exactly one diagnostic run (ruling R1), so the diagnostic flag
    sits on the appended DIAG16 cell (Task 1 put it on E2/Q01, which the v3 pilot totals now reject).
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
    ]
    for old, new in replacements:
        assert source.count(old) == 1, old
        source = source.replace(old, new, 1)
    source += _DIAG16_CELL.replace('model_id = "main7b"\n', 'model_id = "main7b"\n' + diag_line, 1)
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
def test_v2_config_bytes_unchanged_by_new_fields(name: str) -> None:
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
    assert by_id["DIAG16"].diagnostic is True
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
    assert {r.diagnostic for r in runs if r.cell_id == "DIAG16"} == {True}
    assert {r.diagnostic for r in runs if r.cell_id != "DIAG16"} == {False}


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
        load_campaign(_minimal_v3_toml(tmp_path, diag_line='diagnostic = "yes"\n'))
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


# ---------------------------------------------------------------------------
# Task 2: v3 validation rules and the four v3 campaign configs.
# ---------------------------------------------------------------------------

_V3_PHASES = ("pilot", "dev", "final", "main")
_LOCKED_SECTIONS = ("hardware", "serving", "generation", "limits", "sampling", "models", "seeds")
_DEV_SEED_SPLITS = (
    (11, "TRAIN"), (29, "TRAIN"), (47, "SELECTION"), (61, "SELECTION"), (79, "SELECTION")
)
_FINAL_SEED_SPLITS = ((11, "FINAL"), (29, "FINAL"), (47, "FINAL"))


def _v3(phase: str):
    return load_campaign(CONFIGS / f"nvidia-campaign-v3-{phase}.toml")


def _v2(phase: str):
    return load_campaign(CONFIGS / f"nvidia-campaign-v2-{phase}.toml")


def _seed_splits(cell) -> tuple[tuple[int, str], ...]:
    return tuple((s.seed, s.split.value) for s in cell.seed_splits)


def _v3_text(phase: str) -> str:
    return (CONFIGS / f"nvidia-campaign-v3-{phase}.toml").read_text(encoding="utf-8")


def _write(tmp_path: Path, text: str, name: str = "campaign.toml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _replace_once(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, old
    return text.replace(old, new, 1)


def _mutate_cell(text: str, stage: str, cell_id: str, old: str, new: str) -> str:
    """Replace ``old`` once inside the single [[cells]] block identified by (stage, cell_id)."""
    key = f'[[cells]]\nstage = "{stage}"\ncell_id = "{cell_id}"\n'
    assert text.count(key) == 1, key
    start = text.index(key)
    end = text.find("[[cells]]", start + len(key))
    end = len(text) if end == -1 else end
    return text[:start] + _replace_once(text[start:end], old, new) + text[end:]


@pytest.mark.parametrize("phase", _V3_PHASES)
def test_v3_configs_share_locked_sections_and_v2_cells(phase: str) -> None:
    v3, v2 = _v3(phase), _v2(phase)
    assert v3.schema_version == "1.2.0"
    assert v3.campaign_id == f"nvidia-campaign-v3-{phase}"
    assert v3.workload == _V3_EXPECTED_WORKLOAD
    assert v3.resolved_contract_mode is v2.resolved_contract_mode
    for name in _LOCKED_SECTIONS:
        assert getattr(v3, name) == getattr(v2, name), name
    v3_cells = {(c.stage, c.cell_id): c for c in v3.cells}
    for cell in v2.cells:
        expected_family_mix = (
            "ALL_NON_EMPTY"
            if cell.stage == "E1" and any(m.value == "NATURAL_EOS" for m in cell.generation_modes)
            else None
        )
        assert v3_cells[(cell.stage, cell.cell_id)] == replace(cell, family_mix=expected_family_mix)


def test_v3_pilot_totals_and_diag16() -> None:
    cfg = _v3("pilot")
    runs = expand_runs(cfg)
    ordinary = [r for r in runs if not r.diagnostic]
    diagnostic = [r for r in runs if r.diagnostic]
    assert len(ordinary) == 30
    assert sum(r.completion_target for r in ordinary) == 6_300
    assert sum(r.attempt_budget for r in ordinary) == 6_930
    assert len(diagnostic) == 1
    (diag,) = diagnostic
    assert (diag.stage, diag.cell_id, diag.model_id) == ("PILOT", "DIAG16", "main7b")
    assert (diag.client_concurrency, diag.input_tokens, diag.output_max_tokens) == (16, 256, 128)
    assert diag.generation_mode.value == "NATURAL_EOS"
    assert diag.arrival_mode.value == "CLOSED_LOOP"
    assert (diag.replicate_seed, diag.split.value) == (11, "TRAIN")
    assert (diag.completion_target, diag.attempt_budget) == (200, 220)
    assert len(runs) == 31
    assert {c.cell_id for c in cfg.cells if c.diagnostic} == {"DIAG16"}


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        # no diagnostic run at all: DIAG16 then falls under the pilot seed-split lock
        ("diagnostic = true\n", "diagnostic = false\n", "DIAG16"),
        # a second seed on the diagnostic cell
        ('seed_splits = { "11" = "TRAIN" }\n', 'seed_splits = { "11" = "TRAIN", "47" = "SELECTION" }\n', "diagnostic"),
        # diagnostic cell parameters are locked
        ("client_concurrency = 16\n", "client_concurrency = 8\n", "diagnostic"),
        ('cell_id = "DIAG16"\n', 'cell_id = "DIAG08"\n', "diagnostic"),
    ],
)
def test_v3_pilot_rejects_bad_diagnostic_cell(tmp_path: Path, old: str, new: str, match: str) -> None:
    mutated = _mutate_cell(_v3_text("pilot"), "PILOT", "DIAG16", old, new)
    with pytest.raises(ValueError, match=match):
        load_campaign(_write(tmp_path, mutated))


def test_v3_pilot_seed_lock_still_applies_to_non_diagnostic_cells(tmp_path: Path) -> None:
    text = _v3_text("pilot")
    p02 = text.index('cell_id = "P02"')
    head, tail = text[:p02], text[p02:]
    tail = tail.replace(
        'seed_splits = { "11" = "TRAIN", "47" = "SELECTION" }', 'seed_splits = { "11" = "TRAIN" }', 1
    )
    with pytest.raises(ValueError, match="seed_splits 11=TRAIN, 47=SELECTION"):
        load_campaign(_write(tmp_path, head + tail))


def test_v3_dev_mix2_cells_ordinary_and_counts() -> None:
    cfg = _v3("dev")
    runs = expand_runs(cfg)
    mix2_cells = [c for c in cfg.cells if c.workload_id == "MIX2"]
    assert {(c.stage, c.cell_id) for c in mix2_cells} == {
        ("OPEN-DEV", "MIX2-RHO075"),
        ("OPEN-DEV", "MIX2-RHO092"),
    }
    for cell in mix2_cells:
        assert cell.model_id == "main7b"
        assert cell.arrival_mode.value == "POISSON_RHO"
        assert _seed_splits(cell) == _DEV_SEED_SPLITS
        assert cell.weights_required == "mix2-weights.json"
    assert {c.cell_id: c.rho_nominal for c in mix2_cells} == {"MIX2-RHO075": 0.75, "MIX2-RHO092": 0.92}
    mix2_runs = [r for r in runs if r.workload_id == "MIX2"]
    assert len(mix2_runs) == 10
    assert all(r.completion_target == 2000 and r.attempt_budget == 2200 for r in mix2_runs)
    assert len(runs) == 135 + 10
    assert not any(r.diagnostic for r in runs)
    # the v2 MIX1 tail rule is unchanged
    mix1_tail = [r for r in runs if r.workload_id == "MIX1" and r.split.value == "SELECTION"
                 and r.rho_nominal is not None and r.rho_nominal >= 0.75]
    assert mix1_tail and all(r.completion_target == 10000 for r in mix1_tail)


def test_v3_dev_rejects_tail_mix2_and_ordinary_mix1(tmp_path: Path) -> None:
    text = _v3_text("dev")
    tail_mix2 = _mutate_cell(
        text, "OPEN-DEV", "MIX2-RHO092", 'sampling_class = "ORDINARY"\n',
        'sampling_class = "ORDINARY"\nselection_sampling_class = "TAIL"\n',
    )
    with pytest.raises(ValueError, match="MIX2"):
        load_campaign(_write(tmp_path, tail_mix2))
    ordinary_mix1 = _mutate_cell(text, "OPEN-DEV", "RHO092", 'selection_sampling_class = "TAIL"\n', "")
    with pytest.raises(ValueError, match="must use TAIL sampling for SELECTION"):
        load_campaign(_write(tmp_path, ordinary_mix1))


def test_v3_final_mix2_tail_only_rho092() -> None:
    cfg = _v3("final")
    runs = expand_runs(cfg)
    mix2 = {c.cell_id: c for c in cfg.cells if c.workload_id == "MIX2"}
    assert set(mix2) == {"MIX2-RHO075", "MIX2-RHO092"}
    assert all(c.stage == "E3" and _seed_splits(c) == _FINAL_SEED_SPLITS for c in mix2.values())
    assert mix2["MIX2-RHO075"].sampling_class.value == "ORDINARY"
    assert mix2["MIX2-RHO092"].sampling_class.value == "TAIL"
    assert len(runs) == 51 + 6
    assert sum(r.completion_target for r in runs) == 174_000 + 3 * 2000 + 3 * 10000
    assert sum(r.attempt_budget for r in runs) == 191_400 + 3 * 2200 + 3 * 11000
    assert all(r.split.value == "FINAL" for r in runs)


@pytest.mark.parametrize(
    ("cell_id", "old", "new"),
    [
        ("MIX2-RHO092", 'sampling_class = "TAIL"\n', 'sampling_class = "ORDINARY"\n'),
        ("MIX2-RHO075", 'sampling_class = "ORDINARY"\n', 'sampling_class = "TAIL"\n'),
    ],
)
def test_v3_final_rejects_wrong_mix2_sampling(tmp_path: Path, cell_id: str, old: str, new: str) -> None:
    mutated = _mutate_cell(_v3_text("final"), "E3", cell_id, old, new)
    with pytest.raises(ValueError, match="MIX2"):
        load_campaign(_write(tmp_path, mutated))


def test_v3_main_run_count_202() -> None:
    cfg = _v3("main")
    runs = expand_runs(cfg)
    assert len(runs) == 186 + 16 == 202
    assert len([r for r in runs if r.workload_id == "MIX2"]) == 16
    mix2 = {(c.stage, c.cell_id): c for c in cfg.cells if c.workload_id == "MIX2"}
    assert set(mix2) == {
        ("OPEN-DEV", "MIX2-RHO075"), ("OPEN-DEV", "MIX2-RHO092"),
        ("E3", "MIX2-RHO075"), ("E3", "MIX2-RHO092"),
    }
    assert all(_seed_splits(mix2[("OPEN-DEV", cid)]) == _DEV_SEED_SPLITS for cid in ("MIX2-RHO075", "MIX2-RHO092"))
    assert all(_seed_splits(mix2[("E3", cid)]) == _FINAL_SEED_SPLITS for cid in ("MIX2-RHO075", "MIX2-RHO092"))
    tail_mix2 = {(r.stage, r.cell_id) for r in runs if r.workload_id == "MIX2" and r.completion_target == 10000}
    assert tail_mix2 == {("E3", "MIX2-RHO092")}
    # main = dev ∪ final cells
    assert {(c.stage, c.cell_id) for c in cfg.cells} == (
        {(c.stage, c.cell_id) for c in _v3("dev").cells} | {(c.stage, c.cell_id) for c in _v3("final").cells}
    )


def test_open_loop_workload_id_mix1_or_mix2_only(tmp_path: Path) -> None:
    mix3 = _mutate_cell(_v3_text("dev"), "OPEN-DEV", "MIX2-RHO075", 'workload_id = "MIX2"', 'workload_id = "MIX3"')
    with pytest.raises(ValueError, match="MIX1 or MIX2"):
        load_campaign(_write(tmp_path, mix3))
    # v2 (1.1.0) open-loop cells still accept MIX1 only
    v2 = (CONFIGS / "nvidia-campaign-v2-dev.toml").read_text(encoding="utf-8")
    v2_mix2 = _mutate_cell(v2, "OPEN-DEV", "RHO040", 'workload_id = "MIX1"', 'workload_id = "MIX2"')
    with pytest.raises(ValueError, match="must carry MIX1"):
        load_campaign(_write(tmp_path, v2_mix2))


@pytest.mark.parametrize("phase", ["dev", "final", "main"])
def test_v3_diagnostic_cells_only_in_pilot(tmp_path: Path, phase: str) -> None:
    stage = "E3" if phase == "final" else "OPEN-DEV"
    mutated = _mutate_cell(
        _v3_text(phase), stage, "MIX2-RHO075", 'model_id = "main7b"\n', 'model_id = "main7b"\ndiagnostic = true\n'
    )
    with pytest.raises(ValueError, match="diagnostic"):
        load_campaign(_write(tmp_path, mutated))


@pytest.mark.parametrize("phase", _V3_PHASES)
def test_v3_config_round_trip_through_campaign_from_json(phase: str) -> None:
    from paper1.nvidia_workload import _campaign_from_json

    cfg = _v3(phase)
    again = _campaign_from_json(json.loads(cfg.to_json_bytes()))
    assert again == cfg
    assert again.to_json_bytes() == cfg.to_json_bytes()
    if phase != "pilot":
        assert any(c.weights_required == "mix2-weights.json" for c in again.cells)


@pytest.mark.parametrize("phase", _V3_PHASES)
def test_schema_1_2_0_rejects_v2_campaign_ids(phase: str) -> None:
    from paper1.nvidia_contract import _expected_contract_mode

    with pytest.raises(ValueError, match="locked"):
        _expected_contract_mode("1.2.0", f"nvidia-campaign-v2-{phase}")


def test_typed_check_rejects_non_cellconfig_cell_with_value_error() -> None:
    for cfg in (_v2("pilot"), load_campaign(CONFIGS / "nvidia-campaign-v2-main.toml")):
        bad = replace(cfg, cells=({"stage": "E1"},) + cfg.cells[1:])
        with pytest.raises(ValueError, match="typed immutable"):
            _validate_typed_immutable_config(bad)
