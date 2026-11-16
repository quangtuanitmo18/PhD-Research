"""``recount-pool`` (P1) and the whole pass-1 hand-over on a synthetic pool: export P1A texts,
count them with the gate's function, draw and pack the slice from the engine lengths, build the
asset tree, and let the tokenizer gate ``recount-slice`` recount it (decisions of 2026-11-16).

Offline; a word-counting tokenizer stands in for Qwen (not tokenizer evidence)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import analysis.workload.slice_pack as sp
import analysis.workload.slice_pack_label_free as lf
from analysis.workload import engine_lengths as el
from paper1 import nvidia_commands as cmds
from paper1.nvidia_commands import recount_pool, recount_slice
from paper1.nvidia_workload import load_slice_assets_v4
from tests.analysis.workload.test_slice_pack import Fixture, _state
from tests.test_nvidia_release_v2 import _expectations, _snapshot_dir
from tests.test_nvidia_workload_v4 import build_v4

MARKS = (64, 256, 1024, 4096)
OVERHEAD = 7  # tokens the fake chat template adds


class WordTokenizer:
    """Chat-template stand-in: 7 control tokens plus one token per whitespace-separated word."""

    def apply_chat_template(self, messages, **kwargs):
        assert kwargs["tools"] is None and kwargs["add_generation_prompt"] is True
        return list(range(OVERHEAD + len(messages[0]["content"].split())))


def word_count(text: str) -> int:
    return OVERHEAD + len(text.split())


class EnginePool(Fixture):
    """P1A prompts whose text really has the stated number of tokens under ``WordTokenizer``,
    except ``shifted`` prompts per mark whose pool length is one token off across a bin edge."""

    def __init__(self, tmp_path: Path, *, per_mark: int = 300, shifted: int = 5) -> None:
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.root = tmp_path
        self.rows, self.clusters = [], []
        self.partition, self.labels_slice, self.labels_vault = {}, {}, {}
        self.true_len: dict[str, int] = {}
        n = 0
        for target in MARKS:
            for i in range(per_mark):
                uid = f"wc:p1a-{n:05d}"
                # the pool (host side) says "top edge of the bin"; the text is one token longer
                pool_len = {64: 85, 256: 341, 1024: 1365, 4096: 5461}[target] if i < shifted else target
                true_len = pool_len + 1 if i < shifted else target
                self._add_len(uid, f"pu-{n}", "P1A", pool_len, true_len)
                n += 1
        for part in ("VAULT-B", "VAULT-P2", "VAULT-P3", "OPEN"):
            for i in range(3):
                uid = f"wc:zz-{part.lower()}-{i}"
                self._add_len(uid, f"pu-{uid}", part, 64, 64)
        self.vault_ids = sorted(u for u, p in self.partition.items() if p.startswith("VAULT-"))
        self._write()

    def _add_len(self, uid: str, pu: str, part: str, pool_len: int, true_len: int) -> None:
        self._add(uid, pu, part, pool_len, "F1")
        tag = uid.replace(":", "_")
        self.rows[-1]["text"] = " ".join([tag] + ["w"] * (true_len - OVERHEAD - 1))
        self.true_len[uid] = true_len


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(sp, "code_state", _state())


def _probe(snap: Path) -> dict:
    return _expectations(snap, empty_content_tokens=OVERHEAD, pinned_sentence_tokens=OVERHEAD + 9)


def _export_and_recount(fx: EnginePool, tmp_path: Path, **kwargs):
    texts = tmp_path / "private" / "p1a-texts.jsonl"
    exported = el.export_p1a_texts(fx.pool, fx.parts_dir, texts, repo_root=fx.root / "no-repo")
    snap = _snapshot_dir(tmp_path)
    out_dir = tmp_path / "recount-out"
    code, body = recount_pool(
        input_path=texts, snapshot_dir=snap, out_dir=out_dir, tokenizer=WordTokenizer(),
        probe_expectations=kwargs.pop("probe_expectations", _probe(snap)),
        image_id="sha256:" + "e" * 64, **kwargs,
    )
    return texts, exported, snap, out_dir, code, body


def test_recount_pool_counts_with_the_gate_function_and_binds_its_input(tmp_path, capsys):
    fx = EnginePool(tmp_path / "world")
    texts, exported, _snap, out_dir, code, body = _export_and_recount(fx, tmp_path)
    assert code == 0 and body["verdict"] == "PASS"
    assert body["counting_function"] == "paper1.tokenization.count_chat_input_tokens"
    assert body["input_sha256"] == exported["sha256"] == hashlib.sha256(texts.read_bytes()).hexdigest()
    assert body["input_rows"] == exported["rows"] == 4 * 300
    lengths_bytes = (out_dir / "engine-lengths.jsonl").read_bytes()
    assert body["engine_lengths_sha256"] == hashlib.sha256(lengths_bytes).hexdigest()
    rows = [json.loads(line) for line in lengths_bytes.decode().splitlines()]
    assert [r["unit_id"] for r in rows] == sorted(r["unit_id"] for r in rows)
    assert {r["unit_id"]: r["l_tokens"] for r in rows} == {
        u: n for u, n in fx.true_len.items() if fx.partition[u] == "P1A"
    }
    manifest_text = (out_dir / "recount-pool-manifest.json").read_text()
    assert "wc:" not in manifest_text and "wc_" not in manifest_text
    printed = capsys.readouterr()
    assert "wc:" not in printed.out + printed.err
    # write-once: a second recount into the same directory refuses and changes nothing
    with pytest.raises(FileExistsError):
        recount_pool(input_path=texts, snapshot_dir=tmp_path / "tok-snapshot", out_dir=out_dir,
                     tokenizer=WordTokenizer(), probe_expectations=_probe(tmp_path / "tok-snapshot"))


def test_recount_pool_writes_no_lengths_when_the_r1_probe_fails(tmp_path):
    fx = EnginePool(tmp_path / "world", per_mark=70, shifted=0)
    snap_probe = _expectations(_snapshot_dir(tmp_path / "p"), empty_content_tokens=29)
    _texts, _exp, _snap, out_dir, code, body = _export_and_recount(
        fx, tmp_path, probe_expectations=snap_probe
    )
    assert code == 2 and body["verdict"] == "STOP_R1" and body["engine_lengths_sha256"] is None
    assert not (out_dir / "engine-lengths.jsonl").exists()
    assert (out_dir / "recount-pool-manifest.json").is_file()


@pytest.mark.parametrize(
    ("lines", "match"),
    [
        (['{"unit_id": "a", "text": "x"}', '{"unit_id": "a", "text": "y"}'], "1 duplicate"),
        (['{"unit_id": "a", "text": ""}'], "1 malformed"),
        (['{"unit_id": "a", "text": "x", "l_tokens": 3}'], "1 malformed"),
        (["not json"], "1 malformed"),
        ([], "no rows"),
    ],
)
def test_recount_pool_refuses_malformed_input_without_naming_rows(tmp_path, lines, match, capsys):
    source = tmp_path / "in.jsonl"
    source.write_text("\n".join(lines) + "\n", encoding="utf-8")
    snap = _snapshot_dir(tmp_path)
    code = cmds.campaign_main(
        ["recount-pool", "--input", str(source), "--snapshot", str(snap), "--out-dir", str(tmp_path / "o")]
    )
    assert code == 4
    err = capsys.readouterr().err
    assert "recount-pool refused" in err and match in err
    assert not (tmp_path / "o").exists()


def test_pass_1_chain_slice_from_engine_lengths_then_the_gate_reproduces_them(tmp_path, clean, capsys):
    """Export -> recount-pool -> pack from the engine lengths -> asset tree -> recount-slice.

    Five prompts per mark sit on the top bin edge in the pool but are one token longer for the
    engine: they leave their bin, the slice does not contain them, and the tokenizer gate then
    finds every bank prompt at exactly its recorded length (no pending drop)."""
    fx = EnginePool(tmp_path / "world")
    texts, _exp, snap, out_dir, code, _body = _export_and_recount(fx, tmp_path)
    assert code == 0
    slice_dir = tmp_path / "slice"
    argv = [
        "run", "--pool", str(fx.pool), "--partitions-dir", str(fx.parts_dir),
        "--clusters", str(fx.clusters_path), "--out-dir", str(slice_dir),
        "--engine-lengths", str(out_dir / "engine-lengths.jsonl"),
        "--recount-manifest", str(out_dir / "recount-pool-manifest.json"),
        "--repo-root", str(fx.root),
    ]
    assert lf.main(argv, count_tokens=word_count, fixed_length_options={
        "targets": MARKS, "needed": {"TRAIN": 3, "SELECTION": 3, "FINAL": 3, "WARMUP": 3}}) == 0
    printed = capsys.readouterr().out
    assert "20 changed, 20 changed L bin" in printed
    manifest = json.loads((slice_dir / "slice-manifest.json").read_bytes())
    comparison = manifest["engine_lengths"]["comparison_with_pool_lengths"]
    assert comparison["bin_moves"] == {"1024->none": 5, "256->none": 5, "4096->none": 5, "64->none": 5}
    assert manifest["engine_lengths"]["image_id"] == "sha256:" + "e" * 64
    assert manifest["bindings"]["recount_manifest_sha256"] == hashlib.sha256(
        (out_dir / "recount-pool-manifest.json").read_bytes()
    ).hexdigest()
    assets = load_slice_assets_v4(slice_dir)
    served = {u for ids in assets.cells().values() for u in ids}
    shifted = {u for u, n in fx.true_len.items() if fx.partition[u] == "P1A" and n not in MARKS}
    assert len(shifted) == 20 and not shifted & served and len(served) == 4 * 295
    assert all(row["l_tokens"] == fx.true_len[u] for u, row in assets.texts.items())
    coverage = json.loads((slice_dir / "coverage-report.json").read_bytes())
    assert coverage["excluded"] == {"l_tokens_none": 0, "out_of_bin": 20}
    # the split of a prompt does not depend on the lengths
    pool_only = el.compare_lengths({}, {})
    assert pool_only["prompts"] == 0

    # pass 2: the asset tree built from this slice, recounted by the gate with the same tokenizer
    tree, _tok, _ = build_v4(tmp_path, "dev-3b", slice_dir=slice_dir)
    code, body = recount_slice(
        assets_dir=tree.root, snapshot_dir=snap, out_path=tmp_path / "gate.json",
        tokenizer=WordTokenizer(), probe_expectations=_probe(snap),
    )
    assert code == 0 and body["verdict"] == "PASS", body["thresholds"]
    assert body["recount"]["exact_match_rate"] == 1.0
    assert body["recount"]["pending_drop_count"] == 0 == body["recount"]["pending_drop_count_final"]
    # the hand-over file is deleted after the recount; nothing else refers to its path
    texts.unlink()
    assert load_slice_assets_v4(slice_dir).manifest["bindings"]["engine_lengths_sha256"]


def test_split_membership_does_not_depend_on_the_engine_lengths(tmp_path, clean):
    """R3.2: only L-bin membership follows the engine lengths; ``split_of_unit`` is the same
    whether the slice is drawn from the pool lengths or from shifted engine lengths."""
    from dataclasses import replace

    from analysis.workload.partition import load_partition_ids
    from analysis.workload.slice_label_free import draw_slice_label_free
    from analysis.workload.slice_pack import _p1a_records

    fx = EnginePool(tmp_path / "world", per_mark=120)
    p1a = load_partition_ids(fx.parts_dir, "P1A")
    records, unit_map = _p1a_records(fx.pool, fx.clusters_path, p1a)
    by_pool = draw_slice_label_free(records, unit_map, p1a)
    by_engine = draw_slice_label_free(
        [replace(r, l_tokens=fx.true_len[r.unit_id]) for r in records], unit_map, p1a
    )
    assert by_pool.split_of_unit == by_engine.split_of_unit
    assert by_pool.counts != by_engine.counts


def test_recount_pool_reads_a_text_with_unicode_line_separators(tmp_path):
    source = tmp_path / "in.jsonl"
    text = "alpha\u2028beta\u0085gamma delta"
    source.write_text(json.dumps({"unit_id": "a", "text": text}, ensure_ascii=False) + "\n", encoding="utf-8")
    snap = _snapshot_dir(tmp_path)
    code, body = recount_pool(
        input_path=source, snapshot_dir=snap, out_dir=tmp_path / "o", tokenizer=WordTokenizer(),
        probe_expectations=_probe(snap),
    )
    assert code == 0 and body["input_rows"] == 1
    row = json.loads((tmp_path / "o" / "engine-lengths.jsonl").read_text())
    assert row == {"l_tokens": OVERHEAD + len(text.split()), "unit_id": "a"}

