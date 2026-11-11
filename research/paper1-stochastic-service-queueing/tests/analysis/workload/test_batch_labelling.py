"""Batch path of the labeller and the runner (GPU engines label many prompts per call)."""

from __future__ import annotations

import json

import pytest

from analysis.workload.labelling import run_labelling as rl
from analysis.workload.labelling.labeller import parse_label
from analysis.workload.labelling.mlx_backend import MlxLabeller, load_frozen_config
from analysis.workload.labelling.run_labelling import CHECKPOINT_NAME, main, read_checkpoint
from tests.analysis.workload.test_mlx_backend import (
    CONFIG_PATH,
    INSTRUCTION,
    INSTRUCTION_PATH,
    FakeTokenizer,
)
from tests.analysis.workload.test_run_labelling import INFO, _args, _fixture


class FakeBatchEngine:
    def __init__(self, tokenizer: FakeTokenizer) -> None:
        self.tokenizer = tokenizer
        self.batches: list[int] = []

    def __call__(self, ids_list, *, max_tokens: int, temperature: float) -> list[str]:
        self.batches.append(len(ids_list))
        out = []
        for ids in ids_list:
            text = " ".join(self.tokenizer.vocab[i] for i in ids).split("<|hdr|>user")[-1]
            out.append("F4" if "code" in text else "I am not sure" if "weird" in text else "F1")
        return out


def test_call_many_uses_batch_engine_and_records_per_item() -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    tok = FakeTokenizer()
    batch = FakeBatchEngine(tok)
    lab = MlxLabeller(
        cfg,
        tokenizer=tok,
        engine=None,
        batch_engine=batch,
        instruction_text=INSTRUCTION,
        truncation_limit=12,
    )
    long = " ".join(f"w{i}" for i in range(40))
    results = lab.call_many(INSTRUCTION, ["write code now", "weird <|eot|> thing", long])
    assert batch.batches == [3]
    assert [parse_label(r.raw) for r in results] == ["F4", "OTHER", "F1"]
    assert [r.parse_status for r in results] == ["EXACT", "FALLBACK", "EXACT"]
    assert [r.truncated for r in results] == [False, False, True]
    assert [r.special_token_strings for r in results] == [False, True, False]
    assert lab.stats == {"calls": 3, "truncated": 1, "fallback": 1, "special_token_strings": 1}
    with pytest.raises(ValueError, match="instruction argument"):
        lab.call_many("other", ["x"])
    assert lab.call_many(INSTRUCTION, []) == []
    bad = MlxLabeller(
        cfg,
        tokenizer=tok,
        engine=None,
        batch_engine=lambda ids, **k: ["F1"],
        instruction_text=INSTRUCTION,
    )
    with pytest.raises(ValueError, match="batch engine returned 1 answer"):
        bad.call_many(INSTRUCTION, ["a", "b"])


def test_call_many_falls_back_to_single_engine() -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    tok = FakeTokenizer()
    calls = []

    def engine(ids, *, max_tokens, temperature):
        calls.append(len(ids))
        return "F2"

    lab = MlxLabeller(cfg, tokenizer=tok, engine=engine, instruction_text=INSTRUCTION)
    results = lab.call_many(INSTRUCTION, ["a b", "c"])
    assert len(calls) == 2 and [r.raw for r in results] == ["F2", "F2"]
    assert lab(INSTRUCTION, "d") == "F2"


def test_runner_batches_rows_and_checkpoints_per_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(
        rl,
        "code_state",
        lambda repo_root, paths=("analysis/workload",): {"commit": "deadbeef", "dirty": []},
    )
    monkeypatch.setattr(
        rl,
        "code_identity",
        lambda repo_root, paths=rl.CODE_PATHS: {"trees": {}, "dirty_digest": None},
    )
    pool, parts, _, partition = _fixture(tmp_path)
    out = tmp_path / "labels"
    engines = {}

    def factory(cfg, model_path):
        tok = FakeTokenizer()
        engines["batch"] = FakeBatchEngine(tok)
        return tok, None, dict(INFO), engines["batch"]

    assert (
        main(
            _args(tmp_path, pool, parts, out, ["P1A"], ["--batch-size", "5"]),
            engine_factory=factory,
        )
        == 0
    )
    assert engines["batch"].batches == [5, 5, 2]
    rows = read_checkpoint(out / "P1A" / CHECKPOINT_NAME)
    assert [r["unit_id"] for r in rows] == sorted(u for u, p in partition.items() if p == "P1A")
    assert {r["label"] for r in rows} <= {"F1", "F4", "OTHER"}
    runs = [
        json.loads(line) for line in (out / "P1A" / "engine-runs.jsonl").read_bytes().splitlines()
    ]
    assert runs[0]["batch_size"] == 5 and runs[-1]["done"] == 12
