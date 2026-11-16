"""``audit_slice`` reads the exact-fit layout ``p1a-fixed-length-v2`` (targets -> split -> block).

Before 2026-11-16 the check only knew the older single-list layout and audited 0 entries of a
v2 file; the exact-fit prompts are what the tokenizer gate counts, so the audit must cover them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import analysis.workload.audit_slice as audit_mod
from analysis.workload.fixed_length_run import run_fixed_length
from analysis.workload.partition import _canonical
from tests.analysis.workload.test_audit_slice import count_words
from tests.analysis.workload.test_audit_slice_label_free import LabelFreeWorld, _run

NEEDED = {"TRAIN": 2, "SELECTION": 2, "FINAL": 2, "WARMUP": 1}


@pytest.fixture(autouse=True)
def _fixed_code_state(monkeypatch):
    monkeypatch.setattr(audit_mod, "code_state", lambda *a, **k: {"commit": "c0ffee", "dirty": []})


def _world_with_fixed(tmp_path: Path) -> dict[str, Path]:
    paths = LabelFreeWorld(tmp_path).build_label_free()
    run_fixed_length(
        paths["slice_dir"] / "slice-manifest.json",
        paths["pool_path"],
        paths["clusters_path"],
        paths["slice_dir"] / "fixed-length.json",
        count_tokens=count_words,
        targets=(64, 256),
        needed=NEEDED,
    )
    return paths


def _edit_fixed(paths: dict[str, Path], mutate) -> None:
    path = paths["slice_dir"] / "fixed-length.json"
    body = json.loads(path.read_bytes())
    mutate(body)
    path.chmod(0o644)
    path.write_bytes(_canonical(body))


def test_clean_v2_exact_fit_file_is_audited_entry_by_entry(tmp_path: Path) -> None:
    paths = _world_with_fixed(tmp_path)
    report = _run(paths, tmp_path / "audit")
    fixed = report["checks"]["fixed_length"]
    assert report["passed"], report["failures"]
    assert fixed["layout"] == "p1a-fixed-length-v2" and fixed["status"] == "PRESENT"
    assert fixed["blocks"] == 8 and fixed["entries"] > 0
    assert fixed["entries"] == sum(fixed["entries_per_block"].values())
    assert fixed["status_counts"]["EXACT_FIT"] >= fixed["entries"]
    for key in ("recount_mismatches", "prefix_violations", "source_split_violations",
                "blocks_below_needed", "duplicate_prompts_in_block", "source_not_in_p1a"):
        assert fixed[key] == 0, key
    bundle = "".join(p.read_text() for p in (tmp_path / "audit").iterdir())
    assert "p-64-" not in bundle


def _longer_prompt(body: dict) -> None:
    body["targets"]["64"]["TRAIN"]["entries"][0]["prompt"] += " extra"


def _cross_split(body: dict) -> None:
    # a FINAL prompt served from the TRAIN block
    body["targets"]["64"]["TRAIN"]["entries"][0] = body["targets"]["64"]["FINAL"]["entries"][0]


def _too_few(body: dict) -> None:
    del body["targets"]["256"]["SELECTION"]["entries"][1:]
    body["targets"]["256"]["SELECTION"]["needed"] = 5


def _duplicate(body: dict) -> None:
    block = body["targets"]["64"]["SELECTION"]["entries"]
    block[1] = dict(block[0])


def _wrong_label(body: dict) -> None:
    body["targets"]["64"]["WARMUP"]["source_split"] = "TRAIN"


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (_longer_prompt, "recount_mismatches"),
        (_cross_split, "source_split_violations"),
        (_too_few, "blocks_below_needed"),
        (_duplicate, "duplicate_prompts_in_block"),
        (_wrong_label, "source_split_valid"),
    ],
)
def test_tampered_v2_exact_fit_file_fails_the_audit(tmp_path: Path, mutate, field) -> None:
    paths = _world_with_fixed(tmp_path)
    _edit_fixed(paths, mutate)
    report = _run(paths, tmp_path / "audit")
    fixed = report["checks"]["fixed_length"]
    assert "fixed_length" in report["failures"]
    assert fixed[field] is False if field == "source_split_valid" else fixed[field] >= 1


def test_v2_file_without_blocks_does_not_pass(tmp_path: Path) -> None:
    paths = _world_with_fixed(tmp_path)
    _edit_fixed(paths, lambda body: body.update(targets={}))
    report = _run(paths, tmp_path / "audit")
    assert report["checks"]["fixed_length"]["passed"] is False
    assert report["checks"]["fixed_length"]["blocks"] == 0
