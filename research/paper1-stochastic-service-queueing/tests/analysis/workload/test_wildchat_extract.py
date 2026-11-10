from __future__ import annotations

import copy
import dataclasses

from analysis.workload.records import PromptRecord
from analysis.workload.text_norm import normalize_text
from analysis.workload.wildchat_extract import dedupe_exact, extract_first_turn


def _row(**over):
    row = {
        "conversation_hash": "h1",
        "model": "gpt-4",
        "timestamp": "2023-05-01T10:00:00+00:00",
        "conversation": [
            {"role": "user", "content": "Hello there", "language": "English",
             "toxic": False, "redacted": False, "turn_identifier": 101,
             "hashed_ip": "ip1", "state": "X", "country": "US", "header": {}},
            {"role": "assistant", "content": "assistant reply", "language": "English",
             "toxic": False, "redacted": False, "turn_identifier": 102},
            {"role": "user", "content": "second question", "language": "English",
             "toxic": False, "redacted": False, "turn_identifier": 103,
             "hashed_ip": "ip1", "state": "X", "country": "US", "header": {}},
        ],
        "turn": 2,
        "language": "English",
        "toxic": False,
        "redacted": False,
        "hashed_ip": "ip1",
    }
    row.update(over)
    return row


def test_first_user_turn_only():
    rec = extract_first_turn(_row())
    assert rec is not None
    assert rec.text == "Hello there"
    assert rec.source == "wildchat"
    assert rec.l_tokens is None
    assert "assistant reply" not in str(dataclasses.asdict(rec))
    assert "second question" not in str(dataclasses.asdict(rec))


def test_unit_id_uses_turn_identifier_not_conversation_hash():
    a = _row()
    b = copy.deepcopy(a)
    b["conversation"][0]["turn_identifier"] = 999
    ra, rb = extract_first_turn(a), extract_first_turn(b)
    assert ra.unit_id == "wc:101"
    assert rb.unit_id == "wc:999"
    assert ra.unit_id != rb.unit_id


def test_user_key_is_hashed_ip():
    row = _row(hashed_ip="abc")
    assert extract_first_turn(row).user_key == "abc"


def test_filters():
    r = _row()
    r["conversation"][0]["content"] = ""
    assert extract_first_turn(r) is None
    r = _row()
    r["conversation"][0]["content"] = " \n\t "
    assert extract_first_turn(r) is None
    r = _row()
    r["conversation"][0]["language"] = "Russian"
    assert extract_first_turn(r) is None
    assert extract_first_turn(_row(toxic=True)) is None
    assert extract_first_turn(_row(conversation=[])) is None
    only_assistant = _row()
    only_assistant["conversation"] = [only_assistant["conversation"][1]]
    assert extract_first_turn(only_assistant) is None


def test_metadata_fields():
    r = _row()
    r["conversation"][0]["redacted"] = True
    rec = extract_first_turn(r)
    assert rec.redacted is True
    assert rec.model == "gpt-4"
    assert rec.language == "English"
    assert rec.timestamp == "2023-05-01T10:00:00+00:00"


def test_timestamp_datetime_to_iso_utc():
    import datetime as dt

    rec = extract_first_turn(_row(timestamp=dt.datetime(2023, 5, 1, 10, 0, 0, tzinfo=dt.UTC)))
    assert rec.timestamp == "2023-05-01T10:00:00+00:00"


def test_normalize_text():
    assert normalize_text("  Ｈｅｌｌｏ\n\tWORLD ") == "hello world"


def _rec(uid, text, ts):
    return PromptRecord(uid, "wildchat", "u", text, "English", False, "m", ts, None)


def test_dedupe_exact_keeps_earliest():
    recs = [
        _rec("wc:2", "Hello  World", "2023-05-02T00:00:00+00:00"),
        _rec("wc:1", "hello world", "2023-05-01T00:00:00+00:00"),
        _rec("wc:3", "other", "2023-05-03T00:00:00+00:00"),
    ]
    kept, removed = dedupe_exact(recs)
    assert len(kept) == 2 and removed == 1
    assert "wc:1" in {r.unit_id for r in kept}
    assert "wc:2" not in {r.unit_id for r in kept}


def test_string_timestamps_normalized_to_utc():
    assert (
        extract_first_turn(_row(timestamp="2023-05-01T13:00:00+03:00")).timestamp
        == "2023-05-01T10:00:00+00:00"
    )
    assert (
        extract_first_turn(_row(timestamp="2023-05-01T10:00:00Z")).timestamp
        == "2023-05-01T10:00:00+00:00"
    )
    assert (
        extract_first_turn(_row(timestamp="2023-05-01 10:00:00")).timestamp
        == "2023-05-01T10:00:00+00:00"
    )


def test_naive_datetime_is_utc():
    import datetime as dt

    rec = extract_first_turn(_row(timestamp=dt.datetime(2023, 5, 1, 10, 0, 0)))  # noqa: DTZ001
    assert rec.timestamp == "2023-05-01T10:00:00+00:00"


def test_unparseable_timestamp_raises():
    import pytest

    with pytest.raises(ValueError):
        extract_first_turn(_row(timestamp="not a time"))


def test_dedupe_orders_by_instant_across_offsets():
    # 12:00+03:00 is 09:00Z, earlier than 09:30Z although "12" > "09" lexically.
    early = _rec("wc:1", "same", "2023-05-01T12:00:00+03:00")
    late = _rec("wc:2", "same", "2023-05-01T09:30:00Z")
    kept, removed = dedupe_exact([late, early])
    assert removed == 1
    assert kept[0].unit_id == "wc:1"
    assert kept[0].timestamp == "2023-05-01T09:00:00+00:00"


def test_leading_assistant_or_system_turn_skipped():
    for role in ("assistant", "system"):
        r = _row()
        r["conversation"].insert(
            0,
            {"role": role, "content": "assistant reply SECRET", "language": "English",
             "toxic": False, "redacted": False, "turn_identifier": 50},
        )
        rec = extract_first_turn(r)
        assert rec.text == "Hello there"
        assert rec.unit_id == "wc:101"
        assert "SECRET" not in str(dataclasses.asdict(rec))


def test_missing_hashed_ip_is_ineligible():
    assert extract_first_turn(_row(hashed_ip=None)) is None
    assert extract_first_turn(_row(hashed_ip="")) is None


def test_dedupe_is_order_independent():
    import random

    recs = [
        _rec(f"wc:{i}", f"text {i % 4}", f"2023-05-0{1 + i % 3}T00:00:00+00:00")
        for i in range(12)
    ]
    base = dedupe_exact(recs)
    for seed in range(5):
        shuffled = recs[:]
        random.Random(seed).shuffle(shuffled)
        assert dedupe_exact(shuffled) == base
