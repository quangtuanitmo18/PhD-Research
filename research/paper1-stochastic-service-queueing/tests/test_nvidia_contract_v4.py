"""Spec v4 S6: contract schema 1.3.0 (campaign v4).

Step 0: digests of the v3 (schema 1.2.0) configs, captured on commit 003620d before any change
to the contract for 1.3.0. They must not move: a new field on ``CellConfig`` / ``CampaignConfig``
/ ``RunPlan`` that leaks into the 1.2.0 serialisation would change them.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from paper1.nvidia_contract import _canonical_cells_bytes, expand_runs, load_campaign

CONFIGS = Path(__file__).resolve().parents[1] / "configs"

# name -> (sha256 of the TOML file, sha256 of to_json_bytes(), sha256 of _canonical_cells_bytes(),
#          runs, completion targets, attempt budgets)
V3_PINS: dict[str, tuple[str, str, str, int, int, int]] = {
    "nvidia-campaign-v3-pilot.toml": (
        "5620f2d7be76f0326bbffbb28851d71aed9a224ec96a1c25acabd42b124899cf",
        "062bb5cf6c5bf15db16686d8835f61684cec7e65d38f7bd75ba043e23fd84365",
        "7e67bc81149becf2d0ec6fb85cec2d066b177ae3ec45ff9369136bb1aaf285ae",
        31, 6_500, 7_150,
    ),
    "nvidia-campaign-v3-dev.toml": (
        "f1e750a14ebdd76b11b700538776aec1f22d8fe83a3fe0cf7c611e658ef1a2d5",
        "42184f224f8e070c618eb917aaf216ef9f124b9af53c86fdea4e2d9d52ff1791",
        "5c57faeda2de1f1829cd0bf70b675796f2b9bd825db2378d0440a668c5b1ede0",
        145, 338_000, 371_800,
    ),
    "nvidia-campaign-v3-final.toml": (
        "53f446307077f039f3b1e2fcd3091d56b3d7741239e54d5fc2a92ce3ece0237e",
        "d4b46ca39ae1a844778a04b6cd833dc500479e31b27cb340280d223ce5dbd7ff",
        "5cf12465e7a4371f5c754311966f75d55e470a64a2647e4e3bdfc825994ed1bb",
        57, 210_000, 231_000,
    ),
    "nvidia-campaign-v3-main.toml": (
        "6ebcfb3763b481eeaad3b4baf883192b42f559f32d7ae24a94517c0dc225368a",
        "1ef628cc48e8e0f033c3181c04c50856edd9e993c3530ba023f37e894854e839",
        "582c5bd714c814db9f130a826799258892f4071e9b4bd482812aaa31ca2318be",
        202, 548_000, 602_800,
    ),
}


@pytest.mark.parametrize("name", sorted(V3_PINS))
def test_v3_config_file_bytes_runs_and_serialisation_are_unchanged(name: str) -> None:
    file_sha, config_sha, cells_sha, n_runs, completions, attempts = V3_PINS[name]
    path = CONFIGS / name
    assert hashlib.sha256(path.read_bytes()).hexdigest() == file_sha
    cfg = load_campaign(path)
    assert cfg.schema_version == "1.2.0"
    assert hashlib.sha256(cfg.to_json_bytes()).hexdigest() == config_sha
    assert hashlib.sha256(_canonical_cells_bytes(cfg)).hexdigest() == cells_sha
    runs = expand_runs(cfg)
    assert len(runs) == n_runs
    assert sum(run.completion_target for run in runs) == completions
    assert sum(run.attempt_budget for run in runs) == attempts


def test_v3_run_ids_are_unchanged() -> None:
    """The run id keys every prompt and schedule stream; pin the full list by digest."""
    digests = {}
    for name in sorted(V3_PINS):
        ids = "\n".join(run.run_id for run in expand_runs(load_campaign(CONFIGS / name)))
        digests[name] = hashlib.sha256(ids.encode("utf-8")).hexdigest()
    assert digests == V3_RUN_ID_DIGESTS


V3_RUN_ID_DIGESTS: dict[str, str] = {
    "nvidia-campaign-v3-dev.toml": "0f32b543dc7182c8c08233709d1d47721ee31d231a66ad27ed12373050d22f86",
    "nvidia-campaign-v3-final.toml": "c8c0cd476a4ae2e417335d59744c3157f85af44ad08ebd47870f90d0c0d39c04",
    "nvidia-campaign-v3-main.toml": "d411e65f761635792ec4f9a3d46eed1eaba2ae32bed96ae7f522d84f1207e195",
    "nvidia-campaign-v3-pilot.toml": "1bd67f139b0ba3bdefe2a3bd1ea71a365e5242f644d405980d8fa9e93cd6a50d",
}
