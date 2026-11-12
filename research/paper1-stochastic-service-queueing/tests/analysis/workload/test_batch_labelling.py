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


class EchoBatchEngine(FakeBatchEngine):
    """Answer encodes the prompt's own index word, so a permutation of results is detectable."""

    def __call__(self, ids_list, *, max_tokens: int, temperature: float) -> list[str]:
        self.batches.append(len(ids_list))
        out = []
        for ids in ids_list:
            text = " ".join(self.tokenizer.vocab[i] for i in ids).split("<|hdr|>user")[-1]
            idx = int(text.split("prompt ")[1].split(" ")[0])
            out.append(["F1", "F2", "F3", "F4", "F5"][idx % 5])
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


def test_runner_batch_results_stay_aligned_and_vault_rows_unchanged(tmp_path, monkeypatch):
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
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"

    def factory(cfg, model_path):
        tok = FakeTokenizer()
        return tok, None, dict(INFO), EchoBatchEngine(tok)

    assert (
        main(
            _args(tmp_path, pool, parts, out, ["P1A", "VAULT-B"], ["--batch-size", "5"]),
            engine_factory=factory,
        )
        == 0
    )
    for part in ("P1A", "VAULT-B"):
        rows = read_checkpoint(out / part / CHECKPOINT_NAME)
        for r in rows:
            idx = int(r["unit_id"].rsplit("-", 1)[1])
            assert r["label"] == ["F1", "F2", "F3", "F4", "F5"][idx % 5], r
    assert all(
        set(r) == {"unit_id", "label", "parse_status"}
        for r in read_checkpoint(out / "VAULT-B" / CHECKPOINT_NAME)
    )
    # a resume with another batch size is refused: bf16 batched inference is not batch-invariant
    with pytest.raises(RuntimeError, match="resume refused: batch_size"):
        main(
            _args(tmp_path, pool, parts, out, ["P1A"], ["--batch-size", "7"]),
            engine_factory=factory,
        )
    runs = [
        json.loads(line) for line in (out / "P1A" / "engine-runs.jsonl").read_bytes().splitlines()
    ]
    assert runs[0]["batch_size"] == 5


def test_compare_checkpoints_counts_only(tmp_path):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"

    def rows(*pairs):
        return "".join(
            json.dumps({"unit_id": u, "label": lab, "raw": lab}) + "\n" for u, lab in pairs
        )

    a.write_text(rows(("u1", "F1"), ("u2", "F2"), ("u3", "F3")))
    b.write_text(rows(("u1", "F1"), ("u2", "F4"), ("u9", "F3")))
    rep = rl.compare_checkpoints(a, b)
    assert rep["n_common"] == 2 and rep["agree"] == 1 and rep["agreement"] == 0.5
    assert rep["confusion_a_vs_b"] == {"F1": {"F1": 1}, "F2": {"F4": 1}}
    assert "u1" not in json.dumps(rep["confusion_a_vs_b"])
    b.write_text('{"unit_id": "u1", "label": "F1"}\n')  # a vault-style row (no raw) is refused
    with pytest.raises(ValueError, match="slice-side"):
        rl.compare_checkpoints(a, b)


def test_load_vllm_with_fake_module(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from analysis.workload.labelling.vllm_backend import MAX_MODEL_LEN, load_vllm

    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    snap = tmp_path / "snapshots" / cfg["model"]["revision"]
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    (blobs / ("a" * 64)).write_bytes(b"w")
    (snap / "model-00001-of-00001.safetensors").symlink_to(blobs / ("a" * 64))
    made = {}

    class FakeLLM:
        def __init__(self, **kw):
            made["kw"] = kw

        def get_tokenizer(self):
            return "tok"

        def generate(self, prompts, params, use_tqdm):
            made["prompts"], made["params"], made["use_tqdm"] = prompts, params, use_tqdm
            return [
                SimpleNamespace(outputs=[SimpleNamespace(text=f"F{len(p['prompt_token_ids'])}")])
                for p in prompts
            ]

    fake_vllm = SimpleNamespace(__version__="0.25.0", LLM=FakeLLM, SamplingParams=lambda **kw: kw)
    fake_torch = SimpleNamespace(
        __version__="2.9.0",
        version=SimpleNamespace(cuda="12.8"),
        cuda=SimpleNamespace(is_available=lambda: True, get_device_name=lambda i: "H100"),
    )
    monkeypatch.setitem(sys.modules, "vllm", fake_vllm)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    tok, engine, info = load_vllm(snap, cfg, expected_vllm_version="0.25.0")
    assert tok == "tok"
    assert made["kw"]["dtype"] == "bfloat16" and made["kw"]["max_model_len"] == MAX_MODEL_LEN
    assert made["kw"]["enable_prefix_caching"] is True and made["kw"]["seed"] == 0
    assert engine([[1, 2], [3, 4, 5]], max_tokens=4, temperature=0.0) == ["F2", "F3"]
    assert (
        made["params"] == {"temperature": 0.0, "max_tokens": 4, "seed": 0}
        and made["use_tqdm"] is False
    )
    assert (
        info["gpu"] == "H100"
        and info["vllm_version"] == "0.25.0"
        and info["model"]["revision"] == cfg["model"]["revision"]
    )
    with pytest.raises(RuntimeError, match="not the expected"):
        load_vllm(snap, cfg, expected_vllm_version="0.24.0")


def test_compare_reports_disagreeing_ids_and_stop_rule(tmp_path, capsys):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"

    def rows(*pairs):
        return "".join(
            json.dumps({"unit_id": u, "label": lab, "raw": lab}) + "\n" for u, lab in pairs
        )

    a.write_text(rows(("u1", "F1"), ("u2", "F2"), ("u3", "F3"), ("u4", "F4")))
    b.write_text(rows(("u1", "F1"), ("u2", "F4"), ("u3", "F3"), ("u4", "F5")))
    rep = rl.compare_checkpoints(a, b)
    assert rep["disagreements"] == [
        {"unit_id": "u2", "a": "F2", "b": "F4"},
        {"unit_id": "u4", "a": "F4", "b": "F5"},
    ]
    # the amendment §1.7 stop rule: exit 1 (and say so) when the floor is not met
    assert main(["compare", "--a", str(a), "--b", str(b), "--min-agree", "4"]) == 1
    out = capsys.readouterr()
    assert "STOP" in out.err and "agree 2 < 4" in out.err
    assert main(["compare", "--a", str(a), "--b", str(b), "--min-agreement", "0.95"]) == 1
    assert "STOP" in capsys.readouterr().err
    assert main(["compare", "--a", str(a), "--b", str(b), "--min-agree", "2"]) == 0
    assert main(["compare", "--a", str(a), "--b", str(b)]) == 0
