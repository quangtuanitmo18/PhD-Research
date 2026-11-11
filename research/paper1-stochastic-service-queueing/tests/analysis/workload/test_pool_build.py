from __future__ import annotations

import hashlib
import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from analysis.workload.pool_build import (
    build_pool,
    classify_drop,
    qwen_count_tokens,
    with_token_counts,
)
from analysis.workload.provenance import PINNED_PYARROW, WILDCHAT_REVISION
from analysis.workload.records import PromptRecord
from analysis.workload.wildchat_extract import extract_first_turn
from paper1.tokenization import count_chat_input_tokens


@pytest.fixture(autouse=True)
def _pin_pyarrow_to_installed(monkeypatch, request):
    """.venv has pyarrow 25.x; the real pin is exercised only by the *_real_pin test."""
    if "real_pin" not in request.node.name:
        monkeypatch.setattr("analysis.workload.provenance.PINNED_PYARROW", pa.__version__)


SNAPSHOT = (
    Path(__file__).resolve().parents[3] / "environment/nvidia/release-assets-v1/snapshots/main7b"
)


def _rec(uid: str, text: str) -> PromptRecord:
    return PromptRecord(
        unit_id=uid, source="wildchat", user_key="ip", text=text, language="English",
        redacted=False, model="gpt-4", timestamp="2023-05-01T10:00:00+00:00", l_tokens=None,
    )


def _turn(text, *, role="user", lang="English", tid=1):
    return {
        "content": text, "language": lang, "role": role, "redacted": False,
        "toxic": False, "turn_identifier": tid,
    }


def _write_parquet(path: Path, rows=None) -> None:
    ts = lambda h: datetime(2023, 5, 1, h, tzinfo=UTC)
    rows = rows or [
        ("m1", ts(1), False, "ipA", [_turn("Explain queueing theory", tid=1),
                                     _turn("SECRET ASSISTANT TEXT", role="assistant", tid=2)]),
        ("m2", ts(2), False, "ipB", [_turn("Write a poem about the sea today", tid=3)]),
        ("m3", ts(3), False, "ipC", [_turn("Hi!", tid=4)]),
        ("m4", ts(4), False, "ipD", [_turn("explain   QUEUEING theory", tid=5)]),  # dup of row 1
        ("m5", ts(5), True, "ipE", [_turn("bad words", tid=6)]),  # toxic
    ]
    conv_type = pa.list_(pa.struct([
        ("content", pa.string()), ("language", pa.string()), ("role", pa.string()),
        ("redacted", pa.bool_()), ("toxic", pa.bool_()), ("turn_identifier", pa.int64()),
    ]))
    table = pa.table({
        "model": [r[0] for r in rows],
        "timestamp": pa.array([r[1] for r in rows], type=pa.timestamp("us", tz="UTC")),
        "toxic": [r[2] for r in rows],
        "hashed_ip": [r[3] for r in rows],
        "conversation": pa.array([r[4] for r in rows], type=conv_type),
    })
    pq.write_table(table, path)


def _drop_rows():
    ts = lambda h: datetime(2023, 5, 1, h, tzinfo=UTC)
    return [
        ("m", ts(1), False, "ip1", [_turn("Good prompt one", tid=1)]),
        ("m", ts(2), False, "ip2", [_turn("good   PROMPT one", tid=2)]),  # duplicate
        ("m", ts(3), False, "ip3", [_turn("assistant only", role="assistant", tid=3)]),
        ("m", ts(4), False, "ip4", [_turn("   ", tid=4)]),
        ("m", ts(5), False, "ip5", [_turn("Bonjour le monde", lang="French", tid=5)]),
        ("m", ts(6), True, "ip6", [_turn("toxic one", tid=6)]),
        ("m", ts(7), False, "", [_turn("no ip", tid=7)]),
    ]


def test_drop_accounting(tmp_path):
    src = tmp_path / "in.parquet"
    _write_parquet(src, _drop_rows())
    s = build_pool([src], lambda t: 1, tmp_path / "out")
    assert s.drops == {
        "toxic": 1, "missing_hashed_ip": 1, "no_user_turn": 1, "empty_text": 1, "non_english": 1,
    }
    assert s.exact_duplicates_removed == 1 and s.rows_kept == 1 and s.rows_read == 7
    assert s.rows_read == s.rows_kept + s.exact_duplicates_removed + sum(s.drops.values())


def test_classify_drop_none_iff_extracted():
    rows = []
    for i, (m, t, tox, ip, conv) in enumerate(_drop_rows()):
        rows.append({"model": m, "timestamp": t, "toxic": tox, "hashed_ip": ip,
                     "conversation": conv})
    assert len(rows) == 7
    for row in rows:
        assert (classify_drop(row) is None) == (extract_first_turn(row) is not None)


def test_refuses_existing_summary_alone(tmp_path):
    src = tmp_path / "in.parquet"
    _write_parquet(src)
    out = tmp_path / "out"
    out.mkdir()
    (out / "pool-summary.json").write_text("{}")
    with pytest.raises(FileExistsError):
        build_pool([src], lambda t: 1, out)
    assert not (out / "pool.parquet").exists()
    assert sorted(p.name for p in out.iterdir()) == ["pool-summary.json"]


def test_build_twice_identical_bytes(tmp_path):
    src = tmp_path / "in.parquet"
    _write_parquet(src)
    build_pool([src], lambda t: len(t.split()), tmp_path / "a")
    build_pool([src], lambda t: len(t.split()), tmp_path / "b")
    for name in ("pool.parquet", "pool-summary.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    data = json.loads((tmp_path / "a" / "pool-summary.json").read_text())
    assert data["pyarrow_version"] == pa.__version__
    assert data["parquet_write_settings"]["compression"] == "zstd"
    assert sorted(p.name for p in (tmp_path / "a").iterdir()) == ["pool-summary.json", "pool.parquet"]


def test_template_contract(fake_tokenizer):
    out = with_token_counts(
        [_rec("wc:1", "hello world")], lambda t: count_chat_input_tokens(fake_tokenizer, t)
    )
    assert len(out) == 1
    messages, kwargs = fake_tokenizer.calls[0]
    assert messages == [{"role": "user", "content": "hello world"}]
    assert kwargs == {
        "tools": None, "tokenize": True, "add_generation_prompt": True, "return_dict": False,
    }


def test_l_tokens_set_from_counter():
    out = with_token_counts(
        [_rec("wc:1", "a b c"), _rec("wc:2", "x")], lambda t: len(t.split()) + 7
    )
    assert [r.l_tokens for r in out] == [10, 8]


def test_build_pool_from_tiny_parquet(tmp_path):
    src = tmp_path / "in.parquet"
    _write_parquet(src)
    out_dir = tmp_path / "out"
    summary = build_pool([src], lambda t: len(t.split()) + 7, out_dir)
    table = pq.read_table(out_dir / "pool.parquet")
    assert table.num_rows == 3
    assert table.column_names == [
        "unit_id", "source", "user_key", "text", "language", "redacted", "model",
        "timestamp", "l_tokens",
    ]
    ids = table.column("unit_id").to_pylist()
    assert ids == sorted(ids)
    assert "SECRET ASSISTANT TEXT" not in json.dumps(table.to_pydict())
    assert all(v is not None for v in table.column("l_tokens").to_pylist())
    raw = (out_dir / "pool-summary.json").read_bytes()
    data = json.loads(raw)
    assert raw == (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
    assert data["rows_read"] == 5
    assert data["rows_kept"] == 3
    assert data["exact_duplicates_removed"] == 1
    assert data["drops"]["toxic"] == 1
    assert sum(data["drops"].values()) == 1
    assert data["pool_sha256"] == hashlib.sha256((out_dir / "pool.parquet").read_bytes()).hexdigest()
    assert summary.rows_kept == 3 and summary.pool_sha256 == data["pool_sha256"]


def test_build_pool_refuses_existing_output(tmp_path):
    src = tmp_path / "in.parquet"
    _write_parquet(src)
    out_dir = tmp_path / "out"
    build_pool([src], lambda t: 1, out_dir)
    with pytest.raises(FileExistsError):
        build_pool([src], lambda t: 1, out_dir)


def test_short_text_single_shingle_ready(tmp_path):
    src = tmp_path / "in.parquet"
    _write_parquet(src)
    build_pool([src], lambda t: len(t.split()) + 7, tmp_path / "out")
    rows = pq.read_table(tmp_path / "out" / "pool.parquet").to_pylist()
    short = [r for r in rows if r["text"] == "Hi!"]
    assert len(short) == 1 and short[0]["l_tokens"] == 8


def test_qwen_counter_matches_retained_snapshot():
    """With transformers installed the retained snapshot counts the pinned sentence as 39
    (tokenizer-gate R1 probe); without it the counter fails at import, never silently."""
    if importlib.util.find_spec("transformers") is None:
        with pytest.raises(ImportError):
            qwen_count_tokens(SNAPSHOT)
        return
    count = qwen_count_tokens(SNAPSHOT)
    # Observed value from the retained snapshot (not tuned): see task-2 report.
    assert count("The quick brown fox jumps over the lazy dog.") == EXPECTED_QWEN_COUNT
    assert count("") == 29


EXPECTED_QWEN_COUNT = 39  # observed in .venv-workload (empty prompt = 29 template tokens)


def test_pool_summary_inputs_and_revision(tmp_path):
    a, b = tmp_path / "b-part.parquet", tmp_path / "a-part.parquet"
    _write_parquet(a)
    _write_parquet(b, _drop_rows())
    build_pool([a, b], lambda t: 1, tmp_path / "out")
    data = json.loads((tmp_path / "out" / "pool-summary.json").read_text())
    assert [i["name"] for i in data["inputs"]] == ["a-part.parquet", "b-part.parquet"]
    for item in data["inputs"]:
        assert set(item) == {"name", "sha256"}
        assert "/" not in item["name"]
        assert item["sha256"] == hashlib.sha256((tmp_path / item["name"]).read_bytes()).hexdigest()
    assert data["source_revision"] == WILDCHAT_REVISION
    assert str(tmp_path) not in json.dumps(data)


def test_pool_source_revision_override(tmp_path):
    src = tmp_path / "in.parquet"
    _write_parquet(src)
    build_pool([src], lambda t: 1, tmp_path / "out", source_revision="deadbeef")
    data = json.loads((tmp_path / "out" / "pool-summary.json").read_text())
    assert data["source_revision"] == "deadbeef"


def test_build_pool_rejects_wrong_pyarrow_before_any_work(tmp_path, monkeypatch):
    monkeypatch.setattr("analysis.workload.provenance.PINNED_PYARROW", "0.0.0")
    src = tmp_path / "in.parquet"
    _write_parquet(src)
    with pytest.raises(RuntimeError):
        build_pool([src], lambda t: 1, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_build_pool_real_pin(tmp_path):
    src = tmp_path / "in.parquet"
    _write_parquet(src)
    if pa.__version__ == PINNED_PYARROW:
        summary = build_pool([src], lambda t: 1, tmp_path / "out")
        assert summary.pyarrow_version == PINNED_PYARROW
    else:
        with pytest.raises(RuntimeError):
            build_pool([src], lambda t: 1, tmp_path / "out")
        assert not (tmp_path / "out").exists()
