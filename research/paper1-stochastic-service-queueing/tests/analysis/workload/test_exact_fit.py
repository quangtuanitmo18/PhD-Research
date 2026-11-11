from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from analysis.workload.exact_fit import (
    EXACT_FIT_STATUSES,
    FIXED_LENGTH_SCHEMA,
    FIXED_LENGTH_SCHEMA_V2,
    FixedLengthEntry,
    exact_fit,
    fit_entry,
    write_fixed_length,
    write_fixed_length_v2,
)


def fake_count(text: str) -> int:
    """Fake chat-template counter: 7 overhead tokens + whitespace-separated words."""
    return 7 + len(text.split())


class Recorder:
    def __init__(self, fn):
        self.fn = fn
        self.calls: list[str] = []

    def __call__(self, text: str) -> int:
        self.calls.append(text)
        return self.fn(text)


def skipping_counter(target: int):
    """7 + words, but never returns ``target`` (returns target + 1 instead)."""

    def count(text: str) -> int:
        value = 7 + len(text.split())
        return target + 1 if value == target else value

    return count


def _assert_word_boundary(prompt: str, joined: str) -> None:
    assert prompt == joined[: len(prompt)]
    assert not prompt[-1].isspace()
    if len(prompt) < len(joined):
        assert joined[len(prompt)].isspace()


ORDER = "slice cell order F1|64|TRAIN"

SOURCES = (
    ("u1", "alpha beta gamma delta epsilon"),
    ("u2", "zeta eta theta"),
)


def test_status_names_in_order() -> None:
    assert EXACT_FIT_STATUSES == (
        "EXACT_FIT",
        "INFEASIBLE_MIN_OVERHEAD",
        "SEARCH_BUDGET_EXHAUSTED",
        "TOKENIZER_UNAVAILABLE",
    )


def test_exact_fit_hits_target_single_source() -> None:
    # 7 + 3 words = 10 -> "alpha beta gamma" (hand-derived), only u1 used.
    status, prompt, ids = exact_fit(10, SOURCES, fake_count)
    assert status == "EXACT_FIT"
    assert prompt == "alpha beta gamma"
    assert fake_count(prompt) == 10
    assert ids == ("u1",)
    _assert_word_boundary(prompt, "\n\n".join(t for _, t in SOURCES))


def test_exact_fit_hits_target_with_concatenation() -> None:
    # u1 has 5 words (count 12); target 14 needs 7 words = all of u1 + "zeta eta".
    status, prompt, ids = exact_fit(14, SOURCES, fake_count)
    assert status == "EXACT_FIT"
    assert prompt == "alpha beta gamma delta epsilon\n\nzeta eta"
    assert fake_count(prompt) == 14
    assert ids == ("u1", "u2")
    _assert_word_boundary(prompt, "\n\n".join(t for _, t in SOURCES))


def test_exact_fit_uses_whole_first_source_when_it_matches() -> None:
    # 7 + 5 = 12: the first accumulation candidate is the hit; u2 is not touched.
    status, prompt, ids = exact_fit(12, SOURCES, fake_count)
    assert (status, prompt, ids) == ("EXACT_FIT", "alpha beta gamma delta epsilon", ("u1",))


def test_overhead_infeasible() -> None:
    # count("") = 7: target 7 (equal) and 5 (below) leave no room for text.
    for target in (7, 5):
        assert exact_fit(target, SOURCES, fake_count) == ("INFEASIBLE_MIN_OVERHEAD", None, None)
    # target 8 = overhead + 1 word is feasible.
    assert exact_fit(8, SOURCES, fake_count) == ("EXACT_FIT", "alpha", ("u1",))


def test_tokenizer_unavailable() -> None:
    assert exact_fit(10, SOURCES, None) == ("TOKENIZER_UNAVAILABLE", None, None)
    # Checked first, even for an otherwise infeasible target or empty sources.
    assert exact_fit(0, (), None) == ("TOKENIZER_UNAVAILABLE", None, None)


def test_budget_exhausted_small_budget() -> None:
    rec = Recorder(skipping_counter(10))
    status, prompt, ids = exact_fit(10, SOURCES, rec, max_candidates=5)
    assert (status, prompt, ids) == ("SEARCH_BUDGET_EXHAUSTED", None, None)
    assert len(rec.calls) <= 5


def test_budget_exhausted_sources_run_out() -> None:
    rec = Recorder(skipping_counter(10))
    status, prompt, ids = exact_fit(10, SOURCES, rec, max_candidates=20_000)
    assert (status, prompt, ids) == ("SEARCH_BUDGET_EXHAUSTED", None, None)
    assert 0 < len(rec.calls) <= 20_000


def test_target_beyond_all_text_is_budget_exhausted() -> None:
    # 8 words in total -> max count 15; target 40 is unreachable.
    assert exact_fit(40, SOURCES, fake_count) == ("SEARCH_BUDGET_EXHAUSTED", None, None)


def test_retry_from_next_source() -> None:
    # Counter refuses any candidate containing "alpha": the hit must come from u2 alone.
    def count(text: str) -> int:
        value = 7 + len(text.split())
        return 10_000 if "alpha" in text and value == 9 else value

    status, prompt, ids = exact_fit(9, SOURCES, count)
    assert (status, prompt, ids) == ("EXACT_FIT", "zeta eta", ("u2",))


def test_no_repeated_padding() -> None:
    sources = (("a", "one two"), ("b", "three four five"), ("c", "six"))
    joined = "\n\n".join(t for _, t in sources)
    for target in range(8, 7 + 6 + 1):
        status, prompt, ids = exact_fit(target, sources, fake_count)
        assert status == "EXACT_FIT"
        assert fake_count(prompt) == target
        assert joined.startswith(prompt)
        _assert_word_boundary(prompt, joined)
        # Every word appears at most as often as in the sources: nothing repeated.
        assert len(prompt.split()) == target - 7
        assert prompt.split() == joined.split()[: target - 7]
        # a has 2 words, b 3, c 1 (hand count): ids follow the words actually used.
        k = target - 7
        assert ids == (("a",) if k <= 2 else ("a", "b") if k <= 5 else ("a", "b", "c"))


def test_whitespace_only_source_contributes_no_words() -> None:
    sources = (("blank", "  \n\t "), ("u1", "one two three"))
    assert exact_fit(9, sources, fake_count) == ("EXACT_FIT", "one two", ("u1",))
    sources = (("u1", "one"), ("blank", "   "), ("u2", "two three"))
    status, prompt, ids = exact_fit(9, sources, fake_count)
    assert (status, prompt, ids) == ("EXACT_FIT", "one\n\ntwo", ("u1", "u2"))


def test_prompt_preserves_original_characters_and_ends_at_word_boundary() -> None:
    text = "  Hello,   world!\tHow are  you?\n"
    sources = (("u1", text),)
    status, prompt, ids = exact_fit(9, sources, fake_count)
    assert status == "EXACT_FIT"
    assert prompt == "  Hello,   world!"
    assert ids == ("u1",)
    _assert_word_boundary(prompt, text)
    # Whole text: the candidate ends at the last word, never with trailing whitespace.
    status, prompt, _ = exact_fit(12, sources, fake_count)
    assert prompt == "  Hello,   world!\tHow are  you?"


def test_every_candidate_is_counted_on_a_word_prefix() -> None:
    rec = Recorder(fake_count)
    sources = (("u1", " ".join(f"w{i}" for i in range(200))),)
    status, prompt, _ = exact_fit(7 + 137, sources, rec)
    assert status == "EXACT_FIT"
    assert prompt.split() == [f"w{i}" for i in range(137)]
    joined = sources[0][1]
    assert rec.calls[0] == ""
    for candidate in rec.calls[1:]:
        _assert_word_boundary(candidate, joined)


def test_deterministic() -> None:
    a = exact_fit(14, SOURCES, fake_count)
    b = exact_fit(14, SOURCES, fake_count)
    assert a == b


def test_fit_entry_fills_fields() -> None:
    entry = fit_entry(10, SOURCES, fake_count, 20_000)
    assert entry == FixedLengthEntry(
        target=10,
        status="EXACT_FIT",
        prompt="alpha beta gamma",
        source_unit_ids=("u1",),
        l_tokens=10,
        candidates_evaluated=entry.candidates_evaluated,
    )
    rec = Recorder(fake_count)
    exact_fit(10, SOURCES, rec, max_candidates=20_000)
    assert entry.candidates_evaluated == len(rec.calls) > 0

    exhausted = fit_entry(10, SOURCES, skipping_counter(10), 5)
    assert exhausted.status == "SEARCH_BUDGET_EXHAUSTED"
    assert exhausted.prompt is None and exhausted.source_unit_ids is None
    assert exhausted.l_tokens is None
    assert 0 < exhausted.candidates_evaluated <= 5

    unavailable = fit_entry(10, SOURCES, None, 20_000)
    assert unavailable == FixedLengthEntry(10, "TOKENIZER_UNAVAILABLE", None, None, None, 0)


def test_write_fixed_length(tmp_path: Path) -> None:
    entries = {
        10: fit_entry(10, SOURCES, fake_count, 20_000),
        7: fit_entry(7, SOURCES, fake_count, 20_000),
    }
    out = tmp_path / "fixed" / "fixed-length.json"
    digest = write_fixed_length(entries, out, source_split="TRAIN", source_order=ORDER, extra={"tokenizer": "fake"})
    raw = out.read_bytes()
    assert digest == hashlib.sha256(raw).hexdigest()
    data = json.loads(raw)
    assert data["schema_version"] == FIXED_LENGTH_SCHEMA == "p1a-fixed-length-v1"
    assert data["tokenizer"] == "fake"
    assert data["source_split"] == "TRAIN"
    assert data["source_order"] == ORDER
    assert data["entries"]["10"] == {
        "target": 10,
        "status": "EXACT_FIT",
        "prompt": "alpha beta gamma",
        "source_unit_ids": ["u1"],
        "l_tokens": 10,
        "candidates_evaluated": entries[10].candidates_evaluated,
    }
    assert data["entries"]["7"] == {
        "target": 7,
        "status": "INFEASIBLE_MIN_OVERHEAD",
        "prompt": None,
        "source_unit_ids": None,
        "l_tokens": None,
        "candidates_evaluated": 1,
    }
    # Canonical: sorted keys, compact separators, trailing newline.
    assert raw == (json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    with pytest.raises(FileExistsError):
        write_fixed_length(entries, out, source_split="TRAIN", source_order=ORDER)


def test_write_fixed_length_rejects_colliding_extra(tmp_path: Path) -> None:
    out = tmp_path / "f.json"
    for key in ("schema_version", "entries", "source_split", "source_order"):
        with pytest.raises(ValueError, match=re.escape(key)):
            write_fixed_length({}, out, source_split="TRAIN", source_order=ORDER, extra={key: "x"})
    assert not out.exists()


def test_write_fixed_length_rejects_mismatched_key(tmp_path: Path) -> None:
    out = tmp_path / "f.json"
    with pytest.raises(ValueError):
        write_fixed_length(
            {11: fit_entry(10, SOURCES, fake_count, 20_000)}, out, source_split="TRAIN", source_order=ORDER
        )
    assert not out.exists()


# -- F7: FIXED_LENGTH provenance and argument validation --------------------------------------
def test_write_fixed_length_requires_source_split_and_order(tmp_path: Path) -> None:
    out = tmp_path / "f.json"
    with pytest.raises(TypeError):
        write_fixed_length({}, out)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        write_fixed_length({}, out, source_split="TRAIN")  # type: ignore[call-arg]
    for bad in ("train", "OPEN", "P1A", ""):
        with pytest.raises(ValueError, match="source_split"):
            write_fixed_length({}, out, source_split=bad, source_order=ORDER)
    for bad_order in ("", "   "):
        with pytest.raises(ValueError, match="source_order"):
            write_fixed_length({}, out, source_split="TRAIN", source_order=bad_order)
    assert not out.exists()
    for split in ("TRAIN", "SELECTION", "FINAL", "WARMUP"):
        target = tmp_path / f"{split}.json"
        write_fixed_length({}, target, source_split=split, source_order=ORDER)
        assert json.loads(target.read_bytes())["source_split"] == split


@pytest.mark.parametrize("bad", [0, -1])
def test_exact_fit_rejects_non_positive_budget(bad: int) -> None:
    with pytest.raises(ValueError, match="max_candidates"):
        exact_fit(10, SOURCES, fake_count, max_candidates=bad)
    with pytest.raises(ValueError, match="max_candidates"):
        fit_entry(10, SOURCES, fake_count, bad)


@pytest.mark.parametrize("bad", [True, False, 10.0, "10", None])
def test_exact_fit_rejects_non_int_target(bad: object) -> None:
    with pytest.raises(ValueError, match="target"):
        exact_fit(bad, SOURCES, fake_count)  # type: ignore[arg-type]


# -- Task 12 / Task 3: exact-fit schema v2, per-(L, split) candidate lists with a reserve ---------
def _ok(target: int, *unit_ids: str, prompt: str | None = None) -> FixedLengthEntry:
    return FixedLengthEntry(target, "EXACT_FIT", prompt or f"p-{'-'.join(unit_ids)}", unit_ids, target, 3)


def _failed(target: int, status: str = "SEARCH_BUDGET_EXHAUSTED") -> FixedLengthEntry:
    return FixedLengthEntry(target, status, None, None, None, 20_000)  # type: ignore[arg-type]


def _split_map(split: str, count: int, prefix: str = "P1A-") -> dict[str, str]:
    return {f"{prefix}{split}-{i:03d}": split for i in range(count)}


def _candidates(target: int, split: str, count: int) -> list[FixedLengthEntry]:
    return [_ok(target, f"P1A-{split}-{i:03d}") for i in range(count)]


def test_fixed_length_v2_reserve_rule(tmp_path: Path) -> None:
    # n = 64 -> r = max(5, ceil(6.4)) = 7, n + r = 71; n = 3 -> r = max(5, ceil(0.3)) = 5, n + r = 8.
    split_of_unit = {**_split_map("TRAIN", 71), **_split_map("SELECTION", 8)}
    candidates = {(64, "TRAIN"): _candidates(64, "TRAIN", 71), (256, "SELECTION"): _candidates(256, "SELECTION", 8)}
    out = tmp_path / "v2" / "fixed-length.json"
    digest = write_fixed_length_v2(
        candidates, out, needed={(64, "TRAIN"): 64, (256, "SELECTION"): 3}, split_of_unit=split_of_unit
    )
    raw = out.read_bytes()
    assert digest == hashlib.sha256(raw).hexdigest()
    assert raw == (json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    data = json.loads(raw)
    assert data["schema_version"] == FIXED_LENGTH_SCHEMA_V2 == "p1a-fixed-length-v2"
    block = data["targets"]["64"]["TRAIN"]
    assert (block["needed"], block["reserve"], len(block["entries"])) == (64, 7, 71)
    assert block["source_split"] == "TRAIN"
    small = data["targets"]["256"]["SELECTION"]
    assert (small["needed"], small["reserve"], len(small["entries"])) == (3, 5, 8)
    assert small["entries"][0] == {
        "target": 256,
        "status": "EXACT_FIT",
        "prompt": "p-P1A-SELECTION-000",
        "source_unit_ids": ["P1A-SELECTION-000"],
        "l_tokens": 256,
        "candidates_evaluated": 3,
    }
    assert data["failures"] == []
    # One short of n + r is refused (n = 3 needs 8, 7 given).
    with pytest.raises(ValueError, match="have 7, need 8"):
        write_fixed_length_v2(
            {(256, "SELECTION"): _candidates(256, "SELECTION", 7)},
            tmp_path / "short.json",
            needed={(256, "SELECTION"): 3},
            split_of_unit=split_of_unit,
        )
    assert not (tmp_path / "short.json").exists()


def test_fixed_length_v2_requires_enough_entries(tmp_path: Path) -> None:
    split_of_unit = _split_map("FINAL", 70)
    out = tmp_path / "f.json"
    with pytest.raises(ValueError, match=r"L=64.*FINAL.*have 70, need 71"):
        write_fixed_length_v2(
            {(64, "FINAL"): _candidates(64, "FINAL", 70)}, out, needed={(64, "FINAL"): 64}, split_of_unit=split_of_unit
        )
    # Failures do not count towards n + r: 66 EXACT_FIT + 10 failures is still short.
    padded = _candidates(64, "FINAL", 66) + [_failed(64) for _ in range(10)]
    with pytest.raises(ValueError, match="have 66, need 71"):
        write_fixed_length_v2({(64, "FINAL"): padded}, out, needed={(64, "FINAL"): 64}, split_of_unit=split_of_unit)
    # A needed (L, split) absent from candidates is refused.
    with pytest.raises(ValueError, match=r"L=1024.*WARMUP"):
        write_fixed_length_v2({}, out, needed={(1024, "WARMUP"): 3}, split_of_unit=split_of_unit)
    assert not out.exists()


def test_fixed_length_v2_sources_within_split(tmp_path: Path) -> None:
    split_of_unit = {**_split_map("TRAIN", 8), "P1A-SELECTION-999": "SELECTION"}
    entries = _candidates(64, "TRAIN", 8)
    entries[4] = _ok(64, "P1A-TRAIN-004", "P1A-SELECTION-999")  # second source leaks from SELECTION
    out = tmp_path / "f.json"
    with pytest.raises(ValueError, match=r"L=64.*TRAIN.*P1A-SELECTION-999"):
        write_fixed_length_v2({(64, "TRAIN"): entries}, out, needed={(64, "TRAIN"): 3}, split_of_unit=split_of_unit)
    # A source id unknown to split_of_unit is refused as well.
    entries[4] = _ok(64, "P1A-UNKNOWN-1")
    with pytest.raises(ValueError, match="P1A-UNKNOWN-1"):
        write_fixed_length_v2({(64, "TRAIN"): entries}, out, needed={(64, "TRAIN"): 3}, split_of_unit=split_of_unit)
    assert not out.exists()


def test_fixed_length_v2_write_once(tmp_path: Path) -> None:
    split_of_unit = _split_map("WARMUP", 8)
    args = ({(64, "WARMUP"): _candidates(64, "WARMUP", 8)},)
    out = tmp_path / "f.json"
    write_fixed_length_v2(*args, out, needed={(64, "WARMUP"): 3}, split_of_unit=split_of_unit)
    before = out.read_bytes()
    with pytest.raises(FileExistsError):
        write_fixed_length_v2(*args, out, needed={(64, "WARMUP"): 3}, split_of_unit=split_of_unit)
    assert out.read_bytes() == before


def test_fixed_length_v2_failures_listed_not_counted_and_order_kept(tmp_path: Path) -> None:
    split_of_unit = _split_map("TRAIN", 8)
    ids = [f"P1A-TRAIN-{i:03d}" for i in (5, 2, 7, 0, 3, 6, 1, 4)]  # seeded candidate order, not sorted
    entries: list[FixedLengthEntry] = []
    for position, unit_id in enumerate(ids):
        entries.append(_ok(64, unit_id))
        if position == 2:
            entries.append(_failed(64))
        if position == 5:
            entries.append(_failed(64, "INFEASIBLE_MIN_OVERHEAD"))
    out = tmp_path / "f.json"
    write_fixed_length_v2(
        {(64, "TRAIN"): entries}, out, needed={(64, "TRAIN"): 3}, split_of_unit=split_of_unit, extra={"tokenizer": "fake"}
    )
    data = json.loads(out.read_bytes())
    block = data["targets"]["64"]["TRAIN"]
    assert [e["source_unit_ids"] for e in block["entries"]] == [[u] for u in ids]
    assert all(e["status"] == "EXACT_FIT" for e in block["entries"])
    assert data["failures"] == [
        {"target": 64, "split": "TRAIN", "status": "SEARCH_BUDGET_EXHAUSTED", "unit_ids": []},
        {"target": 64, "split": "TRAIN", "status": "INFEASIBLE_MIN_OVERHEAD", "unit_ids": []},
    ]
    assert data["tokenizer"] == "fake"
    for key in ("schema_version", "targets", "failures"):
        with pytest.raises(ValueError, match=re.escape(key)):
            write_fixed_length_v2(
                {(64, "TRAIN"): entries},
                tmp_path / "x.json",
                needed={(64, "TRAIN"): 3},
                split_of_unit=split_of_unit,
                extra={key: "x"},
            )
    assert not (tmp_path / "x.json").exists()
