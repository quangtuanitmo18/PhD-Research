"""Task 8 labelling runner: checkpointed, resumable, vault-safe. Fake engine, tiny parquet."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.workload.labelling import run_labelling as rl
from analysis.workload.labelling.labeller import FAMILIES, read_labels
from analysis.workload.labelling.run_labelling import (
    CHECKPOINT_NAME,
    LABELS_MANIFEST_SCHEMA,
    LOCK_NAME,
    RUNS_NAME,
    finalize,
    main,
    read_checkpoint,
    read_runs,
    truncate_partial_line,
)
from analysis.workload.partition import PARTITION_SCHEMA, PARTITION_SEED, POOL_MANIFEST_SCHEMA

CONFIG = Path("analysis/workload/labelling/labeller-config-v1.json")
PARTS = ("P1A", "OPEN", "VAULT-B", "VAULT-P2", "VAULT-P3")
INFO = {"mlx_version": "0.32.2", "mlx_lm_version": "0.32.2", "model": {"revision": "r"}}
PARTIAL = b'{"unit_id": "wc:p1a-4", "lab'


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
    """Answers by a keyword in the user text; raises after `die_after` calls when set."""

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
    return pool, d, dict(zip(ids, texts, strict=True)), partition


def _factory(engine=FakeEngine, info=INFO):
    def make(cfg, model_path):
        tok = FakeTokenizer()
        return tok, engine(tok), dict(info)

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


CODE_ID = {"trees": {"analysis/workload": "t1", "src/paper1": "t2"}, "dirty_digest": None}


def _state(commit="deadbeef", dirty=()):
    return lambda repo_root, paths=("analysis/workload",): {"commit": commit, "dirty": list(dirty)}


def _code(trees=None, dirty_digest=None):
    return lambda repo_root, paths=rl.CODE_PATHS: {
        "trees": trees or CODE_ID["trees"],
        "dirty_digest": dirty_digest,
    }


@pytest.fixture
def clean_tree(monkeypatch):
    monkeypatch.setattr(rl, "code_state", _state())
    monkeypatch.setattr(rl, "code_identity", _code())


def test_run_writes_checkpoint_rows_with_raw_only_for_slice_side(tmp_path, clean_tree):
    pool, parts, texts, partition = _fixture(tmp_path)
    out = tmp_path / "labels"
    assert (
        main(_args(tmp_path, pool, parts, out, ["P1A", "VAULT-B"]), engine_factory=_factory()) == 0
    )
    rows = read_checkpoint(out / "P1A" / CHECKPOINT_NAME)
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
    assert all(set(r) == {"unit_id", "label", "parse_status"} for r in vrows)  # vault rule 5
    for f in out.rglob("*"):
        if f.is_file():
            body = f.read_text(encoding="utf-8")
            assert not any(t in body for t in texts.values())
    runs = read_runs(out / "P1A" / RUNS_NAME)
    assert [r["event"] for r in runs] == ["start", "end"]
    assert (
        runs[0]["labeller"]["instruction_sha256"]
        == json.loads(CONFIG.read_text())["instruction"]["sha256"]
    )
    assert runs[0]["engine"] == INFO and runs[0]["code_state"] == {
        "commit": "deadbeef",
        "dirty": [],
    }
    assert runs[0]["code_identity"] == CODE_ID
    # per-partition deltas, not process totals; vault end record carries no statistics
    assert runs[1] == {
        "event": "end",
        "session": runs[0]["session"],
        "done": 12,
        "cache": None,
        "stats": {"calls": 12, "truncated": 0, "fallback": 3, "special_token_strings": 0},
    }
    vruns = read_runs(out / "VAULT-B" / RUNS_NAME)
    assert vruns[1] == {"event": "end", "session": runs[0]["session"], "done": 12, "cache": None}
    assert not (out / "P1A" / LOCK_NAME).exists()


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
    assert not (out / "P1A" / LOCK_NAME).exists()  # the lock is released on failure
    calls = {}

    def factory(cfg, model_path):
        tok = FakeTokenizer()
        calls["engine"] = FakeEngine(tok)
        return tok, calls["engine"], dict(INFO)

    assert main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=factory) == 0
    assert calls["engine"].calls == 7  # only the remaining prompts were sent
    rows = read_checkpoint(out / "P1A" / CHECKPOINT_NAME)
    assert len(rows) == 12 and len({r["unit_id"] for r in rows}) == 12
    assert rows[:5] == partial
    assert main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=factory) == 0
    assert calls["engine"].calls == 0


def test_resume_truncates_partial_trailing_line(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    main(_args(tmp_path, pool, parts, out, ["P1A"], ["--limit", "4"]), engine_factory=_factory())
    ckpt = out / "P1A" / CHECKPOINT_NAME
    with ckpt.open("ab") as fh:
        fh.write(PARTIAL)
    assert truncate_partial_line(ckpt) == len(PARTIAL)
    assert truncate_partial_line(ckpt) == 0
    with ckpt.open("ab") as fh:
        fh.write(PARTIAL)
    assert main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=_factory()) == 0
    rows = read_checkpoint(ckpt)
    assert len(rows) == 12 and len({r["unit_id"] for r in rows}) == 12
    assert all(json.loads(line) for line in ckpt.read_bytes().splitlines())
    starts = [r for r in read_runs(out / "P1A" / RUNS_NAME) if r["event"] == "start"]
    assert [r["dropped_bytes"] for r in starts] == [0, len(PARTIAL)]


def test_resume_refuses_different_identity_and_concurrent_lock(tmp_path, clean_tree, monkeypatch):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    main(_args(tmp_path, pool, parts, out, ["P1A"], ["--limit", "2"]), engine_factory=_factory())
    other = _factory(info={**INFO, "mlx_lm_version": "0.31.0"})
    with pytest.raises(RuntimeError, match="resume refused: engine"):
        main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=other)
    # a commit elsewhere in the repository does not block the resume; a code-tree change does
    monkeypatch.setattr(rl, "code_state", _state(commit="other"))
    monkeypatch.setattr(
        rl, "code_identity", _code(trees={"analysis/workload": "t9", "src/paper1": "t2"})
    )
    with pytest.raises(RuntimeError, match="resume refused: code_identity"):
        main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=_factory())
    monkeypatch.setattr(rl, "code_identity", _code())
    (out / "P1A" / LOCK_NAME).write_text("123")
    with pytest.raises(RuntimeError, match="another run"):
        main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=_factory())
    (out / "P1A" / LOCK_NAME).unlink()
    assert main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=_factory()) == 0


def test_vault_unit_missing_from_pool_is_not_named(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    pq = pytest.importorskip("pyarrow.parquet")
    t = pq.read_table(pool)
    keep = [i for i, u in enumerate(t["unit_id"].to_pylist()) if u != "wc:vault-b-0"]
    pq.write_table(t.take(keep), pool)
    with pytest.raises(ValueError) as err:
        main(_args(tmp_path, pool, parts, tmp_path / "o", ["VAULT-B"]), engine_factory=_factory())
    assert "wc:vault-b-0" not in str(err.value) and "ids withheld" in str(err.value)


def test_run_partition_rejects_unit_missing_from_pool(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    pq = pytest.importorskip("pyarrow.parquet")
    t = pq.read_table(pool)
    pq.write_table(t.slice(1), pool)  # drop the first P1A row
    with pytest.raises(ValueError, match="not in the pool"):
        main(_args(tmp_path, pool, parts, tmp_path / "o", ["P1A"]), engine_factory=_factory())


def test_real_engine_branch_uses_prefix_cache(tmp_path, clean_tree, monkeypatch):
    tok = FakeTokenizer()
    calls = {}
    monkeypatch.setattr(rl, "load_model", lambda path, cfg: ("model", tok, dict(INFO)))

    def fake_build_engine(model, tokenizer, *, prefix_ids=None, api=None):
        calls["prefix_ids"] = list(prefix_ids or [])
        info = {"prefix_tokens": len(calls["prefix_ids"]), "cache_hits": 0, "cache_misses": 0}

        def engine(ids, *, max_tokens, temperature):
            info["cache_hits"] += 1
            return "F1"

        return engine, info

    monkeypatch.setattr(rl, "build_engine", fake_build_engine)
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    assert main(_args(tmp_path, pool, parts, out, ["OPEN"])) == 0
    assert len(calls["prefix_ids"]) > 5
    runs = read_runs(out / "OPEN" / RUNS_NAME)
    assert runs[-1]["cache"] == {
        "prefix_tokens": len(calls["prefix_ids"]),
        "cache_hits": 12,
        "cache_misses": 0,
    }


def test_run_refuses_dirty_tree(tmp_path, monkeypatch):
    pool, parts, _, _ = _fixture(tmp_path)
    monkeypatch.setattr(rl, "code_state", _state(commit="x", dirty=[" M a"]))
    monkeypatch.setattr(rl, "code_identity", _code(dirty_digest="d"))
    with pytest.raises(RuntimeError, match="dirty"):
        main(_args(tmp_path, pool, parts, tmp_path / "o", ["P1A"]), engine_factory=_factory())
    assert not (tmp_path / "o").exists()
    with pytest.raises(RuntimeError, match="only accepted with --limit"):
        main(
            _args(tmp_path, pool, parts, tmp_path / "o", ["P1A"], ["--allow-dirty"]),
            engine_factory=_factory(),
        )
    assert (
        main(
            _args(
                tmp_path, pool, parts, tmp_path / "o", ["P1A"], ["--allow-dirty", "--limit", "2"]
            ),
            engine_factory=_factory(),
        )
        == 0
    )


def test_code_identity_tracks_code_tree_and_dirty_contents(tmp_path):
    import subprocess

    top = tmp_path / "repo"
    repo = top / "research" / "project"  # the project is a subdirectory of the repository
    (repo / "analysis" / "workload").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    env = {
        "PATH": "/usr/bin:/bin",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    (repo / "analysis" / "workload" / "a.py").write_text("x = 1\n")
    (repo / "README.md").write_text("doc\n")
    subprocess.run(["git", "-C", str(top), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(top), "commit", "-q", "-m", "one"], check=True, env=env)
    base = rl.code_identity(repo)
    assert set(base["trees"]) == {"analysis/workload"} and base["dirty_digest"] is None
    (repo / "README.md").write_text("doc2\n")
    subprocess.run(["git", "-C", str(top), "commit", "-q", "-am", "docs"], check=True, env=env)
    assert rl.code_identity(repo) == base  # a docs-only commit does not change the identity
    (repo / "analysis" / "workload" / "a.py").write_text("x = 2\n")
    d1 = rl.code_identity(repo)
    assert d1["trees"] == base["trees"] and d1["dirty_digest"]
    (repo / "analysis" / "workload" / "a.py").write_text("x = 3\n")
    assert rl.code_identity(repo)["dirty_digest"] != d1["dirty_digest"]  # a further edit changes it
    (repo / "analysis" / "workload" / "new.py").write_text("y\n")
    d2 = rl.code_identity(repo)
    assert d2["dirty_digest"] not in (None, d1["dirty_digest"])
    (repo / "analysis" / "workload" / "new.py").write_text("z\n")
    assert rl.code_identity(repo)["dirty_digest"] != d2["dirty_digest"]  # untracked contents count


def test_runs_file_tolerates_partial_record_and_finalize_respects_lock(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    main(_args(tmp_path, pool, parts, out, ["P1A"], ["--limit", "6"]), engine_factory=_factory())
    with (out / "P1A" / RUNS_NAME).open("ab") as fh:
        fh.write(b'{"event": "sta')
    assert main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=_factory()) == 0
    assert [r["event"] for r in read_runs(out / "P1A" / RUNS_NAME)] == [
        "start",
        "end",
        "start",
        "end",
    ]
    (out / "P1A" / LOCK_NAME).write_text("1")
    with pytest.raises(RuntimeError, match="holds this partition"):
        finalize(out, parts, pool, ["P1A"], name="x", repo_root=tmp_path)
    (out / "P1A" / LOCK_NAME).unlink()
    assert finalize(out, parts, pool, ["P1A"], name="x", repo_root=tmp_path)


def test_run_partition_limit_and_progress(tmp_path, clean_tree, capsys):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    assert (
        main(
            _args(tmp_path, pool, parts, out, ["OPEN"], ["--limit", "3"]), engine_factory=_factory()
        )
        == 0
    )
    assert len(read_checkpoint(out / "OPEN" / CHECKPOINT_NAME)) == 3
    assert "OPEN" in capsys.readouterr().out


def test_finalize_writes_labels_and_manifest_once(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    assert (
        main(
            _args(tmp_path, pool, parts, out, ["P1A", "OPEN", "VAULT-B", "VAULT-P2"]),
            engine_factory=_factory(),
        )
        == 0
    )
    with pytest.raises(ValueError, match="VAULT-P3"):
        finalize(out, parts, pool, ["VAULT-B", "VAULT-P3"], name="x", repo_root=tmp_path)
    with pytest.raises(ValueError, match="not both"):
        finalize(out, parts, pool, ["P1A", "VAULT-B"], name="x", repo_root=tmp_path)
    vm = finalize(out, parts, pool, ["VAULT-B", "VAULT-P2"], name="vaults", repo_root=tmp_path)
    assert set(vm) == {"labels-vaults.json", "labels-vaults-manifest.json"}
    v = json.loads((out / "labels-vaults-manifest.json").read_text())
    assert v["kind"] == "vault" and v["flags"] == {} and v["parse_fallback"] == {"vaults_pooled": 6}
    assert v["counts"]["VAULT-B"] == {"F1": 3, "F2": 0, "F3": 3, "F4": 3, "F5": 0, "OTHER": 3}
    shas = finalize(out, parts, pool, ["P1A", "OPEN"], name="stage1", repo_root=tmp_path)
    assert set(shas) == {"labels-stage1.json", "labels-stage1-manifest.json"}
    labels = read_labels(out / "labels-stage1.json")
    assert len(labels) == 24 and set(labels.values()) <= set(FAMILIES)
    m = json.loads((out / "labels-stage1-manifest.json").read_text())
    assert m["schema_version"] == LABELS_MANIFEST_SCHEMA and m["kind"] == "slice-side"
    assert m["partitions"] == ["P1A", "OPEN"]
    assert m["labels_sha256"] == shas["labels-stage1.json"]
    assert m["instruction_sha256"] == json.loads(CONFIG.read_text())["instruction"]["sha256"]
    assert m["config_sha256"] == hashlib.sha256(CONFIG.read_bytes()).hexdigest()
    assert m["counts"]["P1A"] == {"F1": 3, "F2": 0, "F3": 3, "F4": 3, "F5": 0, "OTHER": 3}
    assert m["parse_fallback"] == {"P1A": 3, "OPEN": 3}
    assert m["flags"] == {
        "P1A": {"truncated": 0, "special_token_strings": 0},
        "OPEN": {"truncated": 0, "special_token_strings": 0},
    }
    assert (
        m["labeller"]["P1A"]["prefix_ids_sha256"]
        and m["run_code_state"]["P1A"]["commit"] == "deadbeef"
    )
    assert m["engine"]["OPEN"] == INFO and m["run_code_identity"]["P1A"] == CODE_ID
    assert m["batch_size"] == {"P1A": 1, "OPEN": 1} and m["extra"] is None
    assert [r["event"] for r in m["sessions"]["P1A"]] == ["start", "end"]
    assert m["bindings"]["pool_sha256"] == hashlib.sha256(pool.read_bytes()).hexdigest()
    assert (
        m["bindings"]["pool_manifest_sha256"]
        == hashlib.sha256((parts / "pool-manifest.json").read_bytes()).hexdigest()
    )
    assert m["code_state"] == {"commit": "deadbeef", "dirty": []}
    assert set(m["checkpoint_sha256"]) == {"P1A", "OPEN"}
    with pytest.raises(FileExistsError):
        finalize(out, parts, pool, ["P1A", "OPEN"], name="stage1", repo_root=tmp_path)


def test_finalize_refuses_duplicate_rows_and_vault_raw(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    main(_args(tmp_path, pool, parts, out, ["P1A", "VAULT-B"]), engine_factory=_factory())
    ckpt = out / "P1A" / CHECKPOINT_NAME
    first = ckpt.read_bytes().splitlines()[0] + b"\n"
    with ckpt.open("ab") as fh:
        fh.write(first)
    with pytest.raises(ValueError, match="1 duplicate row"):
        finalize(out, parts, pool, ["P1A"], name="d", repo_root=tmp_path)
    vck = out / "VAULT-B" / CHECKPOINT_NAME
    rows = [json.loads(line) for line in vck.read_bytes().splitlines()]
    rows[0]["raw"] = "F4"
    vck.write_bytes(b"".join(json.dumps(r).encode() + b"\n" for r in rows))
    with pytest.raises(ValueError, match="beyond"):
        finalize(out, parts, pool, ["VAULT-B"], name="v", repo_root=tmp_path)


def test_finalize_cli(tmp_path, clean_tree):
    pool, parts, _, _ = _fixture(tmp_path)
    out = tmp_path / "labels"
    main(_args(tmp_path, pool, parts, out, ["P1A"]), engine_factory=_factory())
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
