"""Task 8 labelling runner: checkpointed, resumable, vault-safe. Fake engine, tiny parquet."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.workload.labelling.labeller import FAMILIES, read_labels
from analysis.workload.labelling.run_labelling import (
    CHECKPOINT_NAME,
    LABELS_MANIFEST_SCHEMA,
    finalize,
    main,
    read_checkpoint,
)
from analysis.workload.partition import PARTITION_SCHEMA, PARTITION_SEED, POOL_MANIFEST_SCHEMA

CONFIG = Path("analysis/workload/labelling/labeller-config-v1.json")
INSTRUCTION = Path("analysis/workload/labelling/instruction-v1.md")
PARTS = ("P1A", "OPEN", "VAULT-B", "VAULT-P2", "VAULT-P3")


class FakeTokenizer:
    def __init__(self) -> None:
        self.vocab: list[str] = []

    def apply_chat_template(self, messages, add_generation_prompt, tokenize):
        return "".join(f"<{m['role']}>{m['content']}<eot>" for m in messages) + "<assistant>"

    def encode(self, text, add_special_tokens=False, split_special_tokens=False):
        ids = []
        for w in text.split(" "):
            if w not in self.vocab:
                self.vocab.append(w)
            ids.append(self.vocab.index(w))
        return ids


class FakeEngine:
    """Answers by a keyword in the text; fails hard after `die_after` calls when set."""

    def __init__(self, tokenizer: FakeTokenizer, die_after: int | None = None) -> None:
        self.tokenizer, self.die_after, self.calls = tokenizer, die_after, 0

    def __call__(self, ids, *, max_tokens, temperature):
        self.calls += 1
        if self.die_after is not None and self.calls > self.die_after:
            raise RuntimeError("simulated crash")
        text = " ".join(self.tokenizer.vocab[i] for i in ids).split("<user>")[-1]
        if "code" in text:
            return "F4"
        if "story" in text:
            return " f3.\n"
        if "weird" in text:
            return "I cannot classify this"
        return "F1"


def _fixture(tmp_path: Path, per_part: int = 12):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    ids, texts, partition = [], [], {}
    for p in PARTS:
        for i in range(per_part):
            u = f"wc:{p.lower()}-{i}"
            kind = ["code", "story", "weird", "fact"][i % 4]
            ids.append(u)
            texts.append(f"{p} prompt {i} about {kind}")
            partition[u] = p
    pool = tmp_path / "pool.parquet"
    pq.write_table(pa.table({"unit_id": ids, "text": texts, "l_tokens": [3] * len(ids)}), pool)
    d = tmp_path / "partitions"
    d.mkdir()
    shas = {}
    for p in PARTS:
        (d / f"{p}.json").write_text(
            json.dumps(
                {
                    "schema_version": PARTITION_SCHEMA,
                    "partition": p,
                    "unit_ids": sorted(u for u, q in partition.items() if q == p),
                }
            )
        )
        shas[f"{p}.json"] = hashlib.sha256((d / f"{p}.json").read_bytes()).hexdigest()
    (d / "pool-manifest.json").write_text(
        json.dumps(
            {
                "schema_version": POOL_MANIFEST_SCHEMA,
                "seed": PARTITION_SEED,
                "partition_sha256": shas,
            }
        )
    )
    return pool, d, dict(zip(ids, texts)), partition


def _factory(engine):
    def make(cfg, model_path):
        tok = FakeTokenizer()
        return (
            tok,
            engine(tok),
            {
                "mlx_version": "0.32.2",
                "mlx_lm_version": "0.32.2",
                "model": {"revision": cfg["model"]["revision"]},
            },
        )

    return make


def _args(tmp_path, pool, parts, out, partitions, extra=()):
    return [
        "run",
        "--pool",
        str(pool),
        "--partitions-dir",
        str(parts),
        "--out-dir",
        str(out),
        "--model-path",
        str(tmp_path / "model"),
        "--repo-root",
        str(tmp_path),
        "--partitions",
        *partitions,
        *extra,
    ]


@pytest.fixture
def clean_tree(monkeypatch):
    monkeypatch.setattr(
        "analysis.workload.labelling.run_labelling.code_state",
        lambda repo_root, paths=("analysis/workload",): {"commit": "deadbeef", "dirty": []},
    )


def test_run_writes_checkpoint_rows_with_raw_only_for_slice_side(tmp_path, clean_tree):
    pool, parts, _texts, partition = _fixture(tmp_path)
    out = tmp_path / "labels"
    rc = main(
        _args(tmp_path, pool, parts, out, ["P1A", "VAULT-B"]), engine_factory=_factory(FakeEngine)
    )
    assert rc == 0
    rows = read_checkpoint(out / "P1A" / CHECKPOINT_NAME)
    assert len(rows) == 12
    assert [r["unit_id"] for r in rows] == sorted(u for u, p in partition.items() if p == "P1A")
    by = {r["unit_id"]: r for r in rows}
    assert by["wc:p1a-0"] == {
        "unit_id": "wc:p1a-0",
        "label": "F4",
        "parse_status": "EXACT",
        "raw": "F4",
        "truncated": False,
        "special_token_strings": False,
    }
    assert by["wc:p1a-1"]["label"] == "F3" and by["wc:p1a-1"]["raw"] == " f3.\n"
    assert by["wc:p1a-2"]["label"] == "OTHER" and by["wc:p1a-2"]["parse_status"] == "FALLBACK"
    vrows = read_checkpoint(out / "VAULT-B" / CHECKPOINT_NAME)
    assert len(vrows) == 12
    assert all("raw" not in r for r in vrows)  # never store model output for vault prompts
    assert set(vrows[0]) == {
        "unit_id",
        "label",
        "parse_status",
        "truncated",
        "special_token_strings",
    }
    # no prompt text anywhere in the output directory
    for f in out.rglob("*"):
        if f.is_file():
            assert "prompt" not in f.read_text(encoding="utf-8")


def test_run_resumes_after_crash_without_duplicates(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    with pytest.raises(RuntimeError, match="simulated crash"):
        main(
            _args(tmp_path, pool, parts, out, ["P1A"]),
            engine_factory=_factory(lambda tok: FakeEngine(tok, die_after=5)),
        )
    partial = read_checkpoint(out / "P1A" / CHECKPOINT_NAME)
    assert len(partial) == 5
    calls = {}

    def factory(cfg, model_path):
        tok = FakeTokenizer()
        eng = FakeEngine(tok)
        calls["engine"] = eng
        return tok, eng, {"mlx_version": "0.32.2", "mlx_lm_version": "0.32.2", "model": {}}

    assert main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=factory) == 0
    assert calls["engine"].calls == 7  # only the remaining prompts were sent
    rows = read_checkpoint(out / "P1A" / CHECKPOINT_NAME)
    assert len(rows) == 12 and len({r["unit_id"] for r in rows}) == 12
    assert rows[:5] == partial
    # a third run does nothing
    assert main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=factory) == 0
    assert calls["engine"].calls == 0


def test_run_refuses_dirty_tree_and_draft_config(tmp_path, monkeypatch):
    pool, parts, _, _ = _fixture(tmp_path)
    monkeypatch.setattr(
        "analysis.workload.labelling.run_labelling.code_state",
        lambda repo_root, paths=("analysis/workload",): {"commit": "x", "dirty": [" M a"]},
    )
    with pytest.raises(RuntimeError, match="dirty"):
        main(
            _args(tmp_path, pool, parts, tmp_path / "o", ["P1A"]),
            engine_factory=_factory(FakeEngine),
        )
    assert not (tmp_path / "o").exists()


def test_run_partition_limit_and_progress(tmp_path, clean_tree, capsys):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    assert (
        main(
            _args(tmp_path, pool, parts, out, ["OPEN"], ["--limit", "3"]),
            engine_factory=_factory(FakeEngine),
        )
        == 0
    )
    assert len(read_checkpoint(out / "OPEN" / CHECKPOINT_NAME)) == 3
    assert "OPEN" in capsys.readouterr().out


def test_finalize_writes_labels_and_manifest_once(tmp_path, clean_tree):
    pool, parts, _, _partition = _fixture(tmp_path)
    out = tmp_path / "labels"
    assert (
        main(
            _args(tmp_path, pool, parts, out, ["P1A", "OPEN", "VAULT-B"]),
            engine_factory=_factory(FakeEngine),
        )
        == 0
    )
    # incomplete partition is refused
    with pytest.raises(ValueError, match="VAULT-P2"):
        finalize(out, parts, pool, ["P1A", "VAULT-P2"], name="x", repo_root=tmp_path)
    shas = finalize(out, parts, pool, ["P1A", "OPEN", "VAULT-B"], name="stage1", repo_root=tmp_path)
    assert set(shas) == {"labels-stage1.json", "labels-stage1-manifest.json"}
    labels = read_labels(out / "labels-stage1.json")
    assert len(labels) == 36 and set(labels.values()) <= set(FAMILIES)
    m = json.loads((out / "labels-stage1-manifest.json").read_text())
    assert m["schema_version"] == LABELS_MANIFEST_SCHEMA
    assert m["partitions"] == ["P1A", "OPEN", "VAULT-B"]
    assert m["labels_sha256"] == shas["labels-stage1.json"]
    assert m["instruction_sha256"] == json.loads(CONFIG.read_text())["instruction"]["sha256"]
    assert m["config_sha256"] == hashlib.sha256(CONFIG.read_bytes()).hexdigest()
    assert m["counts"]["P1A"] == {"F1": 3, "F2": 0, "F3": 3, "F4": 3, "F5": 0, "OTHER": 3}
    assert m["counts"]["VAULT-B"]["F4"] == 3
    assert m["parse_fallback"] == {"P1A": 3, "OPEN": 3, "VAULT-B": 3}
    assert m["truncated"] == {"P1A": 0, "OPEN": 0, "VAULT-B": 0}
    assert m["bindings"]["pool_sha256"] == hashlib.sha256(pool.read_bytes()).hexdigest()
    assert (
        m["bindings"]["pool_manifest_sha256"]
        == hashlib.sha256((parts / "pool-manifest.json").read_bytes()).hexdigest()
    )
    assert m["code_state"] == {"commit": "deadbeef", "dirty": []}
    assert set(m["checkpoint_sha256"]) == {"P1A", "OPEN", "VAULT-B"}
    assert (
        m["engine"]["P1A"]["model"]["revision"]
        == json.loads(CONFIG.read_text())["model"]["revision"]
    )
    with pytest.raises(FileExistsError):
        finalize(out, parts, pool, ["P1A", "OPEN", "VAULT-B"], name="stage1", repo_root=tmp_path)


def test_finalize_cli(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=_factory(FakeEngine))
    rc = main(
        [
            "finalize",
            "--out-dir",
            str(out),
            "--partitions-dir",
            str(parts),
            "--pool",
            str(pool),
            "--partitions",
            "P1A",
            "--name",
            "p1a",
            "--repo-root",
            str(tmp_path),
        ]
    )
    assert rc == 0 and (out / "labels-p1a.json").exists()


def test_run_partition_rejects_unit_missing_from_pool(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    pq = pytest.importorskip("pyarrow.parquet")
    t = pq.read_table(pool)
    pq.write_table(t.slice(1), pool)  # drop the first P1A row
    with pytest.raises(ValueError, match="not in the pool"):
        main(
            _args(tmp_path, pool, parts, tmp_path / "o", ["P1A"]),
            engine_factory=_factory(FakeEngine),
        )
