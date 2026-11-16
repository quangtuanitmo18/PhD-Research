"""Rule R-XF1 (signed 2026-11-16): the exact-fit builder drops a candidate whose prompt text
repeats an earlier entry of the same block; and ``refit`` rebuilds only ``fixed-length.json``."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import analysis.workload.slice_pack as sp
import analysis.workload.slice_pack_label_free as lf
from analysis.workload.fixed_length_run import build_candidates
from paper1.nvidia_workload import load_slice_assets_v4
from tests.analysis.workload.test_slice_pack import _state
from tests.analysis.workload.test_slice_pack_label_free import LabelFreeFixture, _run

SPLIT_NEEDED = {"TRAIN": 3}


def count_words(text: str) -> int:
    return len(text.split())


def _sources(texts: list[str]) -> dict[str, list[tuple[str, str]]]:
    return {"TRAIN": [(f"u{i}", text) for i, text in enumerate(texts)]}


def test_duplicate_text_is_dropped_and_the_walk_continues() -> None:
    # Eight sources of 6 words; sources 0, 2 and 5 share their first 4 words.
    same = "alpha beta gamma delta"
    texts = [f"{same} x{i} y{i}" if i in (0, 2, 5) else f"w{i}a w{i}b w{i}c w{i}d w{i}e w{i}f" for i in range(8)]
    dropped: dict = {}
    candidates, _failures = build_candidates(
        (4,), _sources(texts), count_words, needed=SPLIT_NEEDED, window=1, duplicates_dropped=dropped
    )
    kept = candidates[(4, "TRAIN")]
    prompts = [entry.prompt for entry in kept]
    assert len(prompts) == len(set(prompts))
    assert prompts.count(same) == 1
    assert [entry.source_unit_ids for entry in kept] == [("u0",), ("u1",), ("u3",), ("u4",), ("u6",), ("u7",)]
    assert dropped[(4, "TRAIN")] == 2  # u2 and u5 repeat the text kept from u0
    assert all(entry.status == "EXACT_FIT" for entry in kept)


def test_without_duplicates_nothing_changes() -> None:
    texts = [f"w{i}a w{i}b w{i}c w{i}d w{i}e" for i in range(10)]
    dropped: dict = {}
    a, _ = build_candidates((4,), _sources(texts), count_words, needed=SPLIT_NEEDED, window=1,
                            duplicates_dropped=dropped)
    b, _ = build_candidates((4,), _sources(texts), count_words, needed=SPLIT_NEEDED, window=1)
    assert a == b and dropped == {(4, "TRAIN"): 0}


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(sp, "code_state", _state())


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_refit_changes_only_fixed_length_json(tmp_path: Path, clean, capsys) -> None:
    fx = LabelFreeFixture(tmp_path / "world")
    old = tmp_path / "slice"
    assert _run(fx, old) == 0
    capsys.readouterr()
    new = tmp_path / "slice-refit"
    argv = ["refit", "--slice-dir", str(old), "--pool", str(fx.pool), "--clusters", str(fx.clusters_path),
            "--out-dir", str(new), "--repo-root", str(fx.root)]
    from tests.analysis.workload.test_slice_pack import FIXED_OPTIONS, fake_count

    # other exact-fit options than the first build: only fixed-length.json may differ
    options = {**FIXED_OPTIONS, "needed": {"TRAIN": 2, "SELECTION": 1, "FINAL": 1, "WARMUP": 1}}
    assert lf.main(argv, count_tokens=fake_count, fixed_length_options=options) == 0
    printed = capsys.readouterr().out
    for name in ("slice-manifest.json", "coverage-report.json", "pool-texts.jsonl", "P1A.json"):
        assert _sha(old / name) == _sha(new / name), name
        assert f"{name}  IDENTICAL" in printed
    assert _sha(old / "fixed-length.json") != _sha(new / "fixed-length.json")
    assert "fixed-length.json  CHANGED" in printed and "wc:" not in printed
    assets = load_slice_assets_v4(new)
    assert json.loads((new / "fixed-length.json").read_bytes())["duplicate_texts_dropped"] == {}
    assert assets.fixed_length["targets"]["32"]["TRAIN"]["needed"] == 2
    with pytest.raises(FileExistsError):
        lf.main(argv, count_tokens=fake_count, fixed_length_options=options)
