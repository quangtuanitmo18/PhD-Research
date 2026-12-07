"""Spec v4 S6 steps 1, 2 and 4: schema 1.3.0 parsing and serialisation, the v4 cell table,
execution gates, and the four v4 configs (signed DR-4 sections 1-2; S6 decisions Q2, Q3, Q7)."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from paper1 import nvidia_contract as nc
from paper1.nvidia_contract import ArrivalMode, GenerationMode, Split, expand_runs, load_campaign
from paper1.nvidia_workload import _campaign_from_json

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"
NAMES = ("dev", "dev-3b", "final", "main")


def _raw(name: str) -> dict:
    return tomllib.loads((CONFIGS / f"nvidia-campaign-v4-{name}.toml").read_text(encoding="utf-8"))


def _cell(raw: dict, stage: str, cell_id: str) -> dict:
    return next(c for c in raw["cells"] if c["stage"] == stage and c["cell_id"] == cell_id)


def _parse(raw: dict) -> nc.CampaignConfig:
    return nc._parse_config(raw)


@pytest.mark.parametrize(
    ("name", "runs", "completions", "attempts"),
    # sample-size record 2026-12-04 §2, §4, §9; dev, dev-3b and main by record 1 of 2026-12-07 §7
    # (attempts 1.1 x each target, record 1 §6.1)
    [("dev", 44, 74_550, 82_005), ("dev-3b", 20, 27_000, 29_700),
     ("final", 58, 249_328, 274_256), ("main", 122, 350_878, 385_961)],
)
def test_v4_configs_load_and_match_dr4_counts(name: str, runs: int, completions: int, attempts: int) -> None:
    cfg = load_campaign(CONFIGS / f"nvidia-campaign-v4-{name}.toml")
    plan = expand_runs(cfg)
    assert cfg.schema_version == "1.3.0"
    assert (len(plan), sum(r.completion_target for r in plan), sum(r.attempt_budget for r in plan)) == (
        runs, completions, attempts
    )
    assert cfg.serving.prefix_cache is False
    assert _campaign_from_json(json.loads(cfg.to_json_bytes())) == cfg  # canonical JSON round trip


def test_v4_main_matches_the_dr4_table_stage_by_stage() -> None:
    plan = expand_runs(load_campaign(CONFIGS / "nvidia-campaign-v4-main.toml"))
    runs = Counter(r.stage for r in plan)
    completions: Counter[str] = Counter()
    for r in plan:
        completions[r.stage] += r.completion_target
    # sample-size record 2026-12-04 §2 (K01/K16 cells, E3 sizes and reserve seeds); OPEN-DEV,
    # CL-MIX1-3B and OPEN-DEV-3B by record 1 of 2026-12-07 §7 (§4 K12-3B, §1 and §5a 3B loads, §5a 7B 0.20)
    assert dict(runs) == {"E1": 4, "CL-MIX1": 23, "OPEN-DEV": 17, "E3": 40, "CL-MIX1-3B": 12,
                          "OPEN-DEV-3B": 8, "E5": 12, "E6": 6}
    assert dict(completions) == {"E1": 1_750, "CL-MIX1": 40_800, "OPEN-DEV": 32_000, "E3": 213_328,
                                 "CL-MIX1-3B": 12_000, "OPEN-DEV-3B": 15_000, "E5": 24_000, "E6": 12_000}  # by the signed uniform-cap amendment A4 (2026-11-25) (E1 2 000 -> 1 750)
    final = [r for r in plan if r.split is Split.FINAL]
    assert sum(r.completion_target for r in final) == 249_328  # sample-size record 2026-12-04 §2
    assert {r.stage for r in final} == {"E3", "E5", "E6"}
    assert {r.replicate_seed for r in final} == {11, 29, 47, 83, 89, 97, 103, 107}  # sample-size record 2026-12-04 §2
    assert {r.stage for r in plan} & {"E2", "E4"} == set()
    assert all(r.workload_id != "MIX2" for r in plan)
    by_id = {(r.stage, r.cell_id, r.replicate_seed): r for r in plan}
    k1 = by_id[("CL-MIX1", "K01", 11)]
    assert (k1.arrival_mode, k1.client_concurrency, k1.workload_id, k1.completion_target) == (
        ArrivalMode.SEQUENTIAL, 1, "MIX1", 1_000
    )  # R4.2; sample-size record 2026-12-04 §2 (S1)
    k1s = by_id[("CL-MIX1", "K01-S", 47)]
    assert (k1s.arrival_mode, k1s.client_concurrency, k1s.split, k1s.completion_target) == (
        ArrivalMode.SEQUENTIAL, 1, Split.SELECTION, 800
    )
    assert ("CL-MIX1", "K01", 61) not in by_id and ("CL-MIX1", "K01-S", 61) not in by_id
    assert by_id[("CL-MIX1", "K16", 29)].completion_target == 10_000  # sample-size record 2026-12-04 §2 (S5)
    k16 = by_id[("CL-MIX1", "K16-S", 61)]
    assert (k16.arrival_mode, k16.client_concurrency, k16.split, k16.completion_target) == (
        ArrivalMode.CLOSED_LOOP, 16, Split.SELECTION, 1_000
    )
    e1 = [r for r in plan if r.stage == "E1"]
    assert {(r.input_tokens, r.output_max_tokens) for r in e1} == {(64, 32), (256, 128), (1024, 256), (4096, 1024)}  # by the signed uniform-cap amendment A4 (2026-11-25)
    assert all(r.generation_mode is GenerationMode.FIXED_LENGTH and r.split is Split.TRAIN
               and r.replicate_seed == 11 for r in e1)
    assert {r.cell_id: r.completion_target for r in e1} == {"P02": 500, "P03": 500, "P04": 500, "P05": 250}  # by the signed uniform-cap amendment A4 (2026-11-25)
    assert all(r.split is Split.TRAIN for r in plan if r.model_id == "external3b" and r.stage != "E5")
    assert {r.split for r in plan if r.stage == "OPEN-DEV" and r.cell_id == "RHO092"} == {Split.TRAIN, Split.SELECTION}
    e6 = by_id[("E6", "BURST075", 97)]
    assert (e6.arrival_mode, e6.interarrival_shape, e6.rho_nominal, e6.request_sequence_from) == (
        ArrivalMode.GAMMA_RENEWAL, 0.5, 0.75, "E3/RHO075"
    )
    # sample-size record 2026-12-04 §2, §4
    assert by_id[("E3", "RHO075", 11)].completion_target == 5_000
    assert by_id[("E3", "RHO085", 103)].completion_target == 10_333
    assert by_id[("E3", "RHO020", 97)].completion_target == 1_000


def test_k01_k16_selection_runs_are_the_s_cells() -> None:
    for name in ("dev", "main"):
        plan = expand_runs(load_campaign(CONFIGS / f"nvidia-campaign-v4-{name}.toml"))
        cl = [r for r in plan if r.stage == "CL-MIX1" and r.client_concurrency in (1, 16)]
        assert cl
        assert all(r.cell_id.endswith(nc.V4_SELECTION_CELL_SUFFIX) == (r.split is Split.SELECTION) for r in cl)


SIGNED_E3_RECORD = {  # sample-size record 2026-12-04 §2, §3
    "schema": "p1-e3-final-sizes-v1", "cap": 220_000, "total_completions": 213_328,
    "n_by_cell": {"RHO020": 1_000, "RHO040": 1_000, "RHO060": 1_000, "RHO075": 5_000,
                  "RHO085": 10_333, "RHO092": 10_333},
    "seeds_by_cell": {"RHO020": 6, "RHO040": 6, "RHO060": 6, "RHO075": 6, "RHO085": 8, "RHO092": 8},
}


def test_committed_e3_record_is_the_signed_table_and_bound_by_both_configs() -> None:
    data = (CONFIGS / "nvidia-campaign-v4-e3-final-sizes.json").read_bytes()
    body = json.loads(data)
    assert body == SIGNED_E3_RECORD
    assert data == (json.dumps(body, sort_keys=True, indent=2) + "\n").encode()
    for name in ("final", "main"):
        sizes = _raw(name)["final_sample_size"]
        assert sizes == {"status": "SIGNED", "record": "manifest/e3-final-sizes.json",
                         "record_sha256": hashlib.sha256(data).hexdigest()}


def test_signed_final_config_is_executable_with_the_committed_record(tmp_path: Path) -> None:
    (tmp_path / "manifest").mkdir()
    shutil.copy(CONFIGS / "nvidia-campaign-v4-e3-final-sizes.json", tmp_path / "manifest" / "e3-final-sizes.json")
    nc.require_final_executable(load_campaign(CONFIGS / "nvidia-campaign-v4-final.toml"), tmp_path)
    nc.require_final_executable(load_campaign(CONFIGS / "nvidia-campaign-v4-main.toml"), tmp_path)


@pytest.mark.parametrize(
    ("seeds", "n", "message"),
    [
        ({"RHO020": 8}, {}, "8 seeds only at"),  # reserve seeds outside RHO085/RHO092
        ({"RHO085": 7}, {}, "6 or 8 seeds"),
        ({}, {"RHO075": 4_999}, "outside the signed bounds"),
        ({}, {"RHO085": 20_000, "RHO092": 20_000}, "exceed the 220000 cap"),
    ],
)
def test_load_signed_e3_sizes_checks_seeds_bounds_and_cap(tmp_path: Path, seeds, n, message: str) -> None:
    body = copy.deepcopy(SIGNED_E3_RECORD)
    body["n_by_cell"].update(n)
    body["seeds_by_cell"].update(seeds)
    record = tmp_path / "e3-sizes.json"
    record.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        nc.load_signed_e3_sizes(record, hashlib.sha256(record.read_bytes()).hexdigest())


def test_main_count_is_checked_for_the_signed_main_config() -> None:
    raw = _raw("main")
    # A non-E3 cell that differs is refused earlier by the cell table; an E3 size inside the signed
    # bounds and under the cap passes the cell check and must be stopped by the contract count.
    cell = _cell(raw, "E3", "RHO075")
    cell["completion_target"], cell["attempt_budget"] = 6_000, 6_600  # E3 total 219 328 <= 220 000
    with pytest.raises(ValueError, match="122 runs / 350 878 completions"):  # record 1 of 2026-12-07 §7
        _parse(raw)


def test_record1_cells_in_the_contract_table() -> None:
    """Record 1 of 2026-12-07 (SIGNED 25a7186) §1, §4, §5a: the new TRAIN cells and their sizes."""
    table = nc.v4_cell_table()
    train_only = (nc.SeedSplit(11, Split.TRAIN), nc.SeedSplit(29, Split.TRAIN))
    expected = {
        ("OPEN-DEV", "RHO020"): (0.20, None, 1_000),
        ("OPEN-DEV-3B", "RHO020"): (0.20, None, 1_500),
        ("OPEN-DEV-3B", "RHO040"): (0.40, None, 2_000),
        ("OPEN-DEV-3B", "RHO075"): (0.75, None, 2_000),
        ("OPEN-DEV-3B", "RHO085"): (0.85, None, 2_000),
        ("CL-MIX1-3B", "K12"): (None, 12, 1_000),
    }
    for key, (rho, k, target) in expected.items():
        cell = table[key]
        assert (cell.rho_nominal, cell.client_concurrency, cell.completion_target, cell.attempt_budget,
                cell.seed_splits, cell.workload_id) == (rho, k, target, nc.attempt_budget_for(target),
                                                        train_only, "MIX1"), key
        assert cell.arrival_mode is (ArrivalMode.CLOSED_LOOP if k else ArrivalMode.POISSON_RHO)
    assert sorted(c for s, c in table if s == "CL-MIX1-3B") == ["K01", "K02", "K04", "K08", "K12", "K16"]
    assert sorted(c for s, c in table if s == "OPEN-DEV-3B") == ["RHO020", "RHO040", "RHO075", "RHO085"]
    assert sorted(c for s, c in table if s == "OPEN-DEV") == ["RHO020", "RHO040", "RHO075", "RHO092"]
    assert (nc.V4_MAIN_RUNS, nc.V4_MAIN_COMPLETIONS) == (122, 350_878)  # record 1 §7


def test_attempt_budget_rule() -> None:
    assert [nc.attempt_budget_for(n) for n in (500, 1_000, 2_000, 10_000, 10_333)] == [550, 1_100, 2_200, 11_000, 11_366]


def test_old_schemas_refuse_v4_fields_and_keep_their_bytes() -> None:
    v3 = tomllib.loads((CONFIGS / "nvidia-campaign-v3-dev.toml").read_text(encoding="utf-8"))
    for field, value in (("completion_target", 500), ("attempt_budget", 550), ("interarrival_shape", 0.5),
                         ("request_sequence_from", "E3/RHO075")):
        bad = copy.deepcopy(v3)
        bad["cells"][0][field] = value
        with pytest.raises(ValueError, match="unknown fields"):
            _parse(bad)
    bad = copy.deepcopy(v3)
    bad["reserve_seeds"] = [103, 107]
    with pytest.raises(ValueError, match="requires schema_version 1.3.0"):
        _parse(bad)
    bad = copy.deepcopy(v3)
    bad["cells"][-1]["arrival_mode"] = "GAMMA_RENEWAL"
    with pytest.raises(ValueError, match="GAMMA_RENEWAL requires schema_version 1.3.0"):
        _parse(bad)
    payload = json.loads(load_campaign(CONFIGS / "nvidia-campaign-v3-dev.toml").to_json_bytes())
    assert "reserve_seeds" not in payload and "final_sample_size" not in payload
    assert all(f not in cell for cell in payload["cells"] for f in nc._V4_CELL_FIELDS)
    v4_payload = json.loads(load_campaign(CONFIGS / "nvidia-campaign-v4-final.toml").to_json_bytes())
    assert v4_payload["reserve_seeds"] == [103, 107]
    assert v4_payload["final_sample_size"]["status"] == "SIGNED"  # sample-size record 2026-12-04 §2
    assert all(f in cell for cell in v4_payload["cells"] for f in (*nc._V3_CELL_FIELDS, *nc._V4_CELL_FIELDS))


@pytest.mark.parametrize(
    ("name", "mutate", "message"),
    [
        # a seed outside the record is refused when the cells are parsed ...
        ("final", lambda r: r.__setitem__("seeds", [11, 29, 47, 61, 79, 83]), "subset of the configured seeds"),
        ("dev", lambda r: r.__setitem__("seeds", [11, 29, 47]), "subset of the configured seeds"),
        # ... and a seed list that still covers the cells but is not the recorded one, by the lock
        ("final", lambda r: r.__setitem__("seeds", [11, 29, 47, 83, 89, 97, 61]), "seeds do not match campaign v4"),
        ("dev", lambda r: r.__setitem__("seeds", [29, 11, 47, 61, 79]), "seeds do not match campaign v4"),
        ("final", lambda r: r.__setitem__("reserve_seeds", [103, 109]), "reserve_seeds must be"),
        ("dev", lambda r: r.__setitem__("reserve_seeds", [103, 107]), "belong to v4 campaigns with E3 only"),
        ("final", lambda r: r.pop("final_sample_size"), "needs \\[final_sample_size\\]"),
        ("final", lambda r: r["serving"].__setitem__("prefix_cache", True), "serving configuration is locked"),
        ("final", lambda r: _cell(r, "E3", "RHO075").__setitem__("completion_target", 12_000), "does not match the signed cell table"),
        ("final", lambda r: _cell(r, "E3", "RHO020").__setitem__("attempt_budget", 2_500), "does not match the signed cell table"),
        ("final", lambda r: _cell(r, "E6", "BURST075").__setitem__("interarrival_shape", 1.0), "does not match the signed cell table"),
        ("final", lambda r: _cell(r, "E6", "BURST075").pop("request_sequence_from"), "does not match the signed cell table"),
        ("final", lambda r: _cell(r, "E5", "MIX040").__setitem__("sampling_class", "TAIL"), "does not match the signed cell table"),
        ("final", lambda r: _cell(r, "E3", "RHO092")["seed_splits"].__setitem__("103", "FINAL"), "does not match the signed cell table"),
        ("dev", lambda r: _cell(r, "OPEN-DEV", "RHO092").__setitem__("selection_sampling_class", "TAIL"), "does not match the signed cell table"),
        ("dev", lambda r: _cell(r, "CL-MIX1", "K01").__setitem__("arrival_mode", "CLOSED_LOOP"), "does not match the signed cell table"),
        ("dev", lambda r: _cell(r, "E1", "P02").__setitem__("generation_modes", ["FIXED_LENGTH", "NATURAL_EOS"]), "does not match the signed cell table"),
        ("dev-3b", lambda r: _cell(r, "OPEN-DEV-3B", "RHO075")["seed_splits"].__setitem__("29", "SELECTION"), "does not match the signed cell table"),
        ("dev", lambda r: r["cells"].append({**_cell(r, "OPEN-DEV", "RHO040"), "stage": "E4", "cell_id": "X"}), "final-stage split integrity"),
        ("dev", lambda r: r["cells"].append({**_cell(r, "OPEN-DEV", "RHO040"), "stage": "E2", "cell_id": "Q01"}), "cell set mismatch"),
        ("dev", lambda r: r["cells"].pop(), "cell set mismatch"),
        ("main", lambda r: r.__setitem__("campaign_id", "nvidia-campaign-v4-unknown"), "schema_version and campaign_id are locked"),
    ],
)
def test_v4_refusals(name: str, mutate, message: str) -> None:
    # the final-config cases check the cell table itself, so they run on the PROVISIONAL variant
    raw = _provisional_raw("final") if name == "final" else _raw(name)
    mutate(raw)
    with pytest.raises(ValueError, match=message):
        _parse(raw)


def _provisional_raw(name: str) -> dict:
    """A final or main config with status PROVISIONAL: no record, E3 at V4_E3_FLOORS, six FINAL seeds."""
    raw = _raw(name)
    raw["final_sample_size"] = {"status": "PROVISIONAL"}
    for cell_id, floor in nc.V4_E3_FLOORS.items():
        cell = _cell(raw, "E3", cell_id)
        cell["completion_target"] = floor
        cell["attempt_budget"] = nc.attempt_budget_for(floor)
        cell["seed_splits"] = {str(seed): "FINAL" for seed in nc.V4_FINAL_SEEDS}
    return raw


def _provisional_final_raw() -> dict:
    return _provisional_raw("final")


def _signed(tmp_path: Path, *, n: dict[str, int] | None = None, seeds: dict[str, int] | None = None,
            reserve_at: tuple[str, ...] = ()) -> tuple[dict, Path]:
    n_by_cell = {**nc.V4_E3_FLOORS, **(n or {})}
    seeds_by_cell = {**dict.fromkeys(nc.V4_E3_FLOORS, 6), **(seeds or {})}
    record = tmp_path / "e3-sizes.json"
    record.write_text(json.dumps({"schema": nc.E3_FINAL_SIZES_SCHEMA, "n_by_cell": n_by_cell,
                                  "seeds_by_cell": seeds_by_cell}), encoding="utf-8")
    raw = _raw("final")
    raw["final_sample_size"] = {"status": "SIGNED", "record": record.name,
                                "record_sha256": hashlib.sha256(record.read_bytes()).hexdigest()}
    for cell_id, value in n_by_cell.items():
        cell = _cell(raw, "E3", cell_id)
        cell["completion_target"] = value
        cell["attempt_budget"] = nc.attempt_budget_for(value)
        cell["seed_splits"] = {str(seed): "FINAL" for seed in nc.V4_FINAL_SEEDS}
    for cell_id in reserve_at:
        _cell(raw, "E3", cell_id)["seed_splits"].update({"103": "FINAL", "107": "FINAL"})
    return raw, record


def test_provisional_final_config_loads_but_cannot_be_executed(tmp_path: Path) -> None:
    cfg = _parse(_provisional_final_raw())
    with pytest.raises(ValueError, match="cannot start from a PROVISIONAL config"):
        nc.require_final_executable(cfg, tmp_path)
    with pytest.raises(ValueError, match="cannot start from a PROVISIONAL config"):
        nc.require_final_executable(_parse(_provisional_raw("main")), tmp_path)
    nc.require_final_executable(load_campaign(CONFIGS / "nvidia-campaign-v4-dev.toml"), tmp_path)  # no FINAL stage
    nc.require_final_executable(load_campaign(CONFIGS / "nvidia-campaign-v3-final.toml"), tmp_path)  # not v4


def test_signed_final_config_must_equal_the_record_exactly(tmp_path: Path) -> None:
    sizes = {"RHO075": 10_000, "RHO085": 10_333, "RHO092": 10_333}
    raw, record = _signed(tmp_path, n=sizes)
    cfg = _parse(raw)
    nc.require_final_executable(cfg, tmp_path)
    # sample-size record 2026-12-04 §4: floor 1 000 at RHO020/040/060
    assert sum(r.completion_target for r in expand_runs(cfg) if r.stage == "E3") == 6 * (3_000 + 10_000 + 20_666)

    other = copy.deepcopy(raw)
    cell = _cell(other, "E3", "RHO085")
    cell["completion_target"], cell["attempt_budget"] = 10_000, 11_000
    with pytest.raises(ValueError, match="the signed record has n=10333"):
        nc.require_final_executable(_parse(other), tmp_path)

    record.write_text(record.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="is not the bound sample-size record"):
        nc.require_final_executable(cfg, tmp_path)


def test_signed_bounds_cap_and_reserve_seed_rules(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="outside the signed bounds"):
        _parse(_signed(tmp_path, n={"RHO075": 4_999})[0])  # sample-size record 2026-12-04 §4: RHO075 floor 5 000
    with pytest.raises(ValueError, match="outside the signed bounds"):
        _parse(_signed(tmp_path, n={"RHO020": 20_001})[0])
    with pytest.raises(ValueError, match="exceed the 220000 cap"):
        _parse(_signed(tmp_path, n={"RHO085": 20_000, "RHO092": 20_000})[0])  # 6 * 48 000
    raw, _ = _signed(tmp_path, seeds={"RHO085": 8, "RHO092": 8}, reserve_at=("RHO085", "RHO092"))
    cfg = _parse(raw)
    nc.require_final_executable(cfg, tmp_path)
    plan = expand_runs(cfg)
    assert sorted({r.replicate_seed for r in plan if r.cell_id == "RHO092" and r.stage == "E3"}) == [
        11, 29, 47, 83, 89, 97, 103, 107
    ]
    assert all(r.split is Split.FINAL for r in plan if r.replicate_seed in (103, 107))
    assert len(plan) == 54 + 4
    # reserve seeds elsewhere, or only one of them, are refused
    with pytest.raises(ValueError, match="reserve seeds may be used only by"):
        _parse(_signed(tmp_path, reserve_at=("RHO075",))[0])
    half = _signed(tmp_path)[0]
    _cell(half, "E3", "RHO092")["seed_splits"]["103"] = "FINAL"
    with pytest.raises(ValueError, match="reserve seeds may be used only by"):
        _parse(half)
    # the record activates them but the config does not use them (or the reverse): not executable
    with pytest.raises(ValueError, match="seeds=6; the signed record has n=10000, seeds=8"):
        nc.require_final_executable(_parse(_signed(tmp_path, seeds={"RHO092": 8})[0]), tmp_path)
    e5 = _signed(tmp_path)[0]
    _cell(e5, "E5", "MIX085")["seed_splits"].update({"103": "FINAL", "107": "FINAL"})
    with pytest.raises(ValueError, match="does not match the signed cell table"):
        _parse(e5)


def test_e5_run_needs_the_3b_freeze_receipt(tmp_path: Path) -> None:
    plan = expand_runs(load_campaign(CONFIGS / "nvidia-campaign-v4-final.toml"))
    e5 = next(r for r in plan if r.stage == "E5")
    e3 = next(r for r in plan if r.stage == "E3")
    receipt = tmp_path / "freeze-receipt-3b.json"
    with pytest.raises(ValueError, match="needs the 3B freeze receipt"):
        nc.require_3b_freeze_receipt(e5, None, None)
    with pytest.raises(ValueError, match="needs the 3B freeze receipt"):
        nc.require_3b_freeze_receipt(e5, receipt, "0" * 64)
    receipt.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="3B freeze receipt SHA-256"):
        nc.require_3b_freeze_receipt(e5, receipt, "0" * 64)
    nc.require_3b_freeze_receipt(e5, receipt, hashlib.sha256(b"{}").hexdigest())
    nc.require_3b_freeze_receipt(e3, None, None)  # only E5 is gated
