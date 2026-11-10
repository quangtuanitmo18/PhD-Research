from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from analysis.workload.labelling.labeller import (
    FAMILIES,
    LABELS_SCHEMA,
    check_partition,
    label_units,
    parse_label,
    read_labels,
    vault_family_counts,
    write_labels,
)
from analysis.workload.labelling.reliability import (
    KAPPA_SEED,
    _allocate,
    cohen_kappa,
    draw_hand_sample,
    per_family_precision_recall,
)
from analysis.workload.records import PromptRecord

INSTRUCTION = "Classify the prompt into one of F1, F2, F3, F4, F5, OTHER."


def _rec(unit_id: str, text: str | None = None) -> PromptRecord:
    return PromptRecord(
        unit_id=unit_id,
        source="wildchat",
        user_key=f"user-key-{unit_id}",
        text=text if text is not None else f"prompt text for {unit_id}",
        language="English",
        redacted=False,
        model="gpt-4-0314",
        timestamp="2023-05-01T00:00:00Z",
        l_tokens=123,
    )


class RecordingBackend:
    def __init__(self, answer: str = "F2") -> None:
        self.answer = answer
        self.calls: list[tuple[object, ...]] = []

    def __call__(self, *args: object, **kwargs: object) -> str:
        assert not kwargs, "backend must receive positional (instruction, prompt_text) only"
        self.calls.append(args)
        return self.answer


def _hash(seed: str, unit_id: str) -> str:
    return hashlib.sha256(f"{seed}\x00{unit_id}".encode()).hexdigest()


# --- parse_label ---------------------------------------------------------------------------


def test_families_constant() -> None:
    assert FAMILIES == ("F1", "F2", "F3", "F4", "F5", "OTHER")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("F1", "F1"),
        ("  f3\n", "F3"),
        ("other", "OTHER"),
        ("F4.", "F4"),
        ("F5:", "F5"),
        ("f2 .\n", "F2"),
        ("F1:.", "F1"),
    ],
)
def test_parse_label_accepts_exact_family_with_trailing_punctuation(
    raw: str, expected: str
) -> None:
    assert parse_label(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "F6", "F", "F1 because it is code", "Label: F1", "F1, F2", "F1!", "(F1)", "F 1"],
)
def test_parse_label_falls_back_to_other(raw: str) -> None:
    assert parse_label(raw) == "OTHER"


# --- label_units ---------------------------------------------------------------------------


def test_label_units_returns_parsed_labels_in_full_and_sample_mode() -> None:
    records = [_rec("u1"), _rec("u2")]
    allowed = {"u1": "P1A", "u2": "OPEN"}
    backend = RecordingBackend(" f2.\n")
    assert label_units(records, backend, INSTRUCTION, allowed, mode="sample") == {
        "u1": "F2",
        "u2": "F2",
    }
    assert label_units(records, backend, INSTRUCTION, allowed, mode="full") == {
        "u1": "F2",
        "u2": "F2",
    }


@pytest.mark.parametrize("vault", ["VAULT-B", "VAULT-P2", "VAULT-P3"])
def test_sample_mode_refuses_vault_units(vault: str) -> None:
    records = [_rec("u1"), _rec("u2")]
    allowed = {"u1": "P1A", "u2": vault}
    backend = RecordingBackend()
    with pytest.raises(PermissionError, match=vault):
        label_units(records, backend, INSTRUCTION, allowed, mode="sample")
    # The vault unit never reached the backend (refusal happens before any backend call).
    assert backend.calls == []


def test_full_mode_may_label_vault_units() -> None:
    records = [_rec("u1"), _rec("u2")]
    allowed = {"u1": "P1A", "u2": "VAULT-B"}
    backend = RecordingBackend("F5")
    assert label_units(records, backend, INSTRUCTION, allowed, mode="full") == {
        "u1": "F5",
        "u2": "F5",
    }


def test_unit_missing_from_allowed_partitions_is_an_error() -> None:
    backend = RecordingBackend()
    # F5: an unassigned unit may be a vault unit, so the message carries a count, never the id.
    with pytest.raises(ValueError, match="1 unit") as exc:
        label_units([_rec("u1"), _rec("u2")], backend, INSTRUCTION, {"u1": "P1A"}, mode="full")
    assert "u2" not in str(exc.value)
    assert backend.calls == []


def test_unknown_partition_name_and_mode_are_errors() -> None:
    backend = RecordingBackend()
    with pytest.raises(ValueError, match="P9"):
        label_units([_rec("u1")], backend, INSTRUCTION, {"u1": "P9"}, mode="full")
    with pytest.raises(ValueError, match="mode"):
        label_units([_rec("u1")], backend, INSTRUCTION, {"u1": "P1A"}, mode="all")  # type: ignore[arg-type]
    assert backend.calls == []


def test_duplicate_unit_id_is_an_error() -> None:
    backend = RecordingBackend()
    with pytest.raises(ValueError, match="u1"):
        label_units([_rec("u1"), _rec("u1")], backend, INSTRUCTION, {"u1": "P1A"}, mode="full")


def test_backend_sees_prompt_only() -> None:
    records = [_rec("u1", "Write a haiku about queues."), _rec("u2", "Summarise this text.")]
    allowed = {"u1": "P1A", "u2": "VAULT-P2"}
    backend = RecordingBackend("F1")
    label_units(records, backend, INSTRUCTION, allowed, mode="full")
    assert backend.calls == [
        (INSTRUCTION, "Write a haiku about queues."),
        (INSTRUCTION, "Summarise this text."),
    ]
    forbidden = {"P1A", "VAULT-P2", "VAULT", "user-key-u1", "user-key-u2", "gpt-4-0314", "123"}
    for call in backend.calls:
        assert len(call) == 2
        assert all(isinstance(arg, str) for arg in call)
        for arg in call:
            assert not any(token in arg for token in forbidden)
            assert "assistant" not in arg.lower()


# --- vault_family_counts -------------------------------------------------------------------


def test_vault_family_counts_emits_only_vault_counts() -> None:
    labels = {"a": "F1", "b": "F1", "c": "OTHER", "d": "F3", "e": "F2"}
    unit_partition = {"a": "VAULT-B", "b": "VAULT-B", "c": "VAULT-P3", "d": "P1A", "e": "OPEN"}
    counts = vault_family_counts(labels, unit_partition)
    zero = dict.fromkeys(FAMILIES, 0)
    assert counts == {
        "VAULT-B": {**zero, "F1": 2},
        "VAULT-P2": zero,
        "VAULT-P3": {**zero, "OTHER": 1},
    }
    # Counts only: no unit ids anywhere in the output.
    flat = repr(counts)
    assert not any(f"'{uid}'" in flat for uid in labels)


def test_vault_family_counts_rejects_unknown_unit_or_label() -> None:
    with pytest.raises(ValueError):
        vault_family_counts({"a": "F1"}, {})
    with pytest.raises(ValueError):
        vault_family_counts({"a": "F9"}, {"a": "VAULT-B"})


# --- cohen_kappa ---------------------------------------------------------------------------


def test_cohen_kappa_known_values() -> None:
    a = ["F1", "F2", "F3", "OTHER", "F1"]
    assert cohen_kappa(a, a) == 1.0
    # Textbook 2x2 table: yes/yes 35, yes/no 15, no/yes 15, no/no 35 -> po = 0.7, pe = 0.5.
    rater_a = ["F1"] * 35 + ["F1"] * 15 + ["F2"] * 15 + ["F2"] * 35
    rater_b = ["F1"] * 35 + ["F2"] * 15 + ["F1"] * 15 + ["F2"] * 35
    assert cohen_kappa(rater_a, rater_b) == pytest.approx(0.4)


def test_cohen_kappa_single_category_and_categories_in_one_rater_only() -> None:
    assert cohen_kappa(["F2"] * 4, ["F2"] * 4) == 1.0
    # Union of categories: F3 only appears in rater b. po = 0.5; pe = 0.5*0.25 = 0.125.
    k = cohen_kappa(["F1", "F1", "F2", "F2"], ["F1", "F3", "F2", "F1"])
    po, pe = 0.5, (0.5 * 0.5) + (0.5 * 0.25)
    assert k == pytest.approx((po - pe) / (1 - pe))


def test_cohen_kappa_input_errors() -> None:
    with pytest.raises(ValueError):
        cohen_kappa([], [])
    with pytest.raises(ValueError):
        cohen_kappa(["F1"], ["F1", "F2"])


# --- per_family_precision_recall -----------------------------------------------------------


def test_per_family_precision_recall() -> None:
    gold = ["F1", "F1", "F2", "OTHER"]
    pred = ["F1", "F2", "F2", "F1"]
    result = per_family_precision_recall(gold, pred)
    assert set(result) == set(FAMILIES)
    assert result["F1"] == {"precision": 0.5, "recall": 0.5, "support": 2}
    assert result["F2"] == {"precision": 0.5, "recall": 1.0, "support": 1}
    assert result["OTHER"] == {"precision": 0.0, "recall": 0.0, "support": 1}
    assert result["F5"] == {"precision": 0.0, "recall": 0.0, "support": 0}
    with pytest.raises(ValueError):
        per_family_precision_recall(["F1"], [])


# --- draw_hand_sample ----------------------------------------------------------------------


def _sample_fixture() -> tuple[dict[str, str], dict[str, str]]:
    labels: dict[str, str] = {}
    unit_partition: dict[str, str] = {}
    sizes = {"F1": 600, "F2": 300, "F3": 60, "F4": 30, "F5": 1, "OTHER": 9}
    partitions = ["P1A", "VAULT-B", "OPEN", "VAULT-P2", "VAULT-P3"]
    i = 0
    for fam, size in sizes.items():
        for _ in range(size):
            uid = f"u{i:05d}"
            labels[uid] = fam
            unit_partition[uid] = partitions[i % len(partitions)]
            i += 1
    return labels, unit_partition


def test_hand_sample_excludes_vaults_and_is_seeded() -> None:
    labels, unit_partition = _sample_fixture()
    first = draw_hand_sample(labels, unit_partition, n=100)
    second = draw_hand_sample(dict(reversed(labels.items())), dict(unit_partition), n=100)
    assert first == second
    assert KAPPA_SEED == "paper1-kappa-v1"
    assert first == draw_hand_sample(labels, unit_partition, n=100, seed="paper1-kappa-v1")
    assert len(first) == 100
    assert len(set(first)) == 100
    assert all(unit_partition[u] in {"P1A", "OPEN"} for u in first)
    other_seed = draw_hand_sample(labels, unit_partition, n=100, seed="another-seed")
    assert other_seed != first
    assert all(unit_partition[u] in {"P1A", "OPEN"} for u in other_seed)


def test_hand_sample_stratified_allocation_and_order() -> None:
    labels, unit_partition = _sample_fixture()
    candidates = [u for u in labels if unit_partition[u] in {"P1A", "OPEN"}]
    by_family = {
        f: sorted((u for u in candidates if labels[u] == f), key=lambda u: _hash(KAPPA_SEED, u))
        for f in FAMILIES
    }
    counts = {f: len(v) for f, v in by_family.items()}
    sample = draw_hand_sample(labels, unit_partition, n=100)
    got = {f: sum(1 for u in sample if labels[u] == f) for f in FAMILIES}
    # Every family present among candidates gets at least one unit; absent ones none.
    for fam in FAMILIES:
        if counts[fam]:
            assert got[fam] >= 1
        else:
            assert got[fam] == 0
    # Accepted rule: 1 per present family, then n - k proportional to (size - 1) by largest
    # remainder. Candidate sizes F1 240, F2 120, F3 24, F4 12, F5 1, OTHER 3 (k = 6, 94 left over
    # residuals 239/119/23/11/0/2 of 394): floors 57/28/5/2/0/0, the 2 leftovers go to F4 (.624)
    # and F3 (.487) ahead of OTHER (.477). Plain Hamilton on n would give F1 60.
    assert counts == {"F1": 240, "F2": 120, "F3": 24, "F4": 12, "F5": 1, "OTHER": 3}
    assert got == {"F1": 58, "F2": 29, "F3": 7, "F4": 4, "F5": 1, "OTHER": 1}
    # Within a stratum: a hash-ordered prefix; overall: stratum (FAMILIES order) then hash.
    expected_order = [u for f in FAMILIES for u in by_family[f][: got[f]]]
    assert sample == expected_order


def test_allocate_exact_tie_goes_to_earlier_family() -> None:
    # k = 2, one leftover; equal remainders (.5 each) -> FAMILIES order decides.
    assert _allocate({"F2": 3, "OTHER": 3}, 3) == {"F2": 2, "OTHER": 1}


def test_hand_sample_returns_all_candidates_when_fewer_than_n() -> None:
    labels = {"a": "F1", "b": "F2", "c": "OTHER", "v": "F1"}
    unit_partition = {"a": "P1A", "b": "OPEN", "c": "P1A", "v": "VAULT-B"}
    sample = draw_hand_sample(labels, unit_partition)
    assert sample == ["a", "b", "c"]


def test_hand_sample_rejects_unit_without_partition() -> None:
    with pytest.raises(ValueError):
        draw_hand_sample({"a": "F1"}, {})


# --- F5: vault ids never in exception messages ---------------------------------------------

VAULT_ID = "vault-secret-unit-7"


@pytest.mark.parametrize("vault", ["VAULT-B", "VAULT-P2", "VAULT-P3"])
def test_sample_mode_refusal_names_partition_not_vault_id(vault: str) -> None:
    allowed = {"u1": "P1A", VAULT_ID: vault}
    with pytest.raises(PermissionError) as exc:
        label_units([_rec("u1"), _rec(VAULT_ID)], RecordingBackend(), INSTRUCTION, allowed, mode="sample")
    assert VAULT_ID not in str(exc.value)
    assert vault in str(exc.value) and "1 unit" in str(exc.value)


def test_duplicate_vault_id_not_echoed() -> None:
    with pytest.raises(ValueError, match="1 duplicate unit id") as exc:
        label_units(
            [_rec(VAULT_ID), _rec(VAULT_ID)], RecordingBackend(), INSTRUCTION, {VAULT_ID: "VAULT-B"}, mode="full"
        )
    assert VAULT_ID not in str(exc.value)


def test_unknown_partition_message_has_no_unit_id() -> None:
    with pytest.raises(ValueError, match="VAULT-X") as exc:
        label_units([_rec(VAULT_ID)], RecordingBackend(), INSTRUCTION, {VAULT_ID: "VAULT-X"}, mode="full")
    assert VAULT_ID not in str(exc.value)


def test_vault_family_counts_unknown_family_hides_vault_id() -> None:
    with pytest.raises(ValueError, match="F9") as exc:
        vault_family_counts({VAULT_ID: "F9"}, {VAULT_ID: "VAULT-P2"})
    assert VAULT_ID not in str(exc.value)
    with pytest.raises(ValueError) as exc:
        vault_family_counts({"a": "F1"}, {})
    assert "'a'" not in str(exc.value)


def test_hand_sample_errors_hide_vault_ids() -> None:
    with pytest.raises(ValueError) as exc:
        draw_hand_sample({VAULT_ID: "F9"}, {VAULT_ID: "VAULT-B"})
    assert VAULT_ID not in str(exc.value)
    with pytest.raises(ValueError) as exc:
        draw_hand_sample({VAULT_ID: "F1"}, {VAULT_ID: "P7"})
    assert VAULT_ID not in str(exc.value)
    with pytest.raises(ValueError) as exc:
        draw_hand_sample({VAULT_ID: "F1"}, {})
    assert VAULT_ID not in str(exc.value)


def test_slice_side_ids_may_appear_at_most_five() -> None:
    ids = [f"p1a-{i}" for i in range(8)]
    labels = dict.fromkeys(ids, "F9")
    with pytest.raises(ValueError, match="8 units") as exc:
        vault_family_counts(labels, dict.fromkeys(ids, "P1A"))
    shown = [u for u in ids if u in str(exc.value)]
    assert shown == ids[:5]


def test_check_partition_is_public_and_shared() -> None:
    from analysis.workload.labelling import reliability

    assert check_partition(["a", "b"], {"a": "P1A", "b": "VAULT-B"}) == {"a": "P1A", "b": "VAULT-B"}
    assert not hasattr(reliability, "_check_partition")
    with pytest.raises(ValueError, match="2 units have no partition assignment") as exc:
        check_partition([VAULT_ID, "other"], {})
    assert VAULT_ID not in str(exc.value)


# --- F6: hand labels outside FAMILIES are errors -------------------------------------------


@pytest.mark.parametrize("bad", ["f1", "F 1", "F6", ""])
def test_cohen_kappa_rejects_non_family_label(bad: str) -> None:
    with pytest.raises(ValueError, match=re.escape(f"a[2] = {bad!r}")):
        cohen_kappa(["F1", "F2", bad], ["F1", "F2", "F1"])
    with pytest.raises(ValueError, match=re.escape(f"b[0] = {bad!r}")):
        cohen_kappa(["F1", "F2"], [bad, "F2"])


@pytest.mark.parametrize("bad", ["f1", "F 1"])
def test_precision_recall_rejects_non_family_label(bad: str) -> None:
    with pytest.raises(ValueError, match=re.escape(f"gold[1] = {bad!r}")):
        per_family_precision_recall(["F1", bad], ["F1", "F1"])
    with pytest.raises(ValueError, match=re.escape(f"pred[0] = {bad!r}")):
        per_family_precision_recall(["F1", "F1"], [bad, "F1"])


# --- F1: labels file writer / reader -------------------------------------------------------


def test_write_and_read_labels_round_trip(tmp_path: Path) -> None:
    labels = {"b": "F2", "a": "OTHER", "c": "F5"}
    out = tmp_path / "labels" / "labels.json"
    digest = write_labels(labels, out)
    raw = out.read_bytes()
    assert digest == hashlib.sha256(raw).hexdigest()
    assert LABELS_SCHEMA == "p1a-labels-v1"
    # Canonical JSON: sorted keys, compact separators, trailing newline.
    assert raw == b'{"labels":{"a":"OTHER","b":"F2","c":"F5"},"schema_version":"p1a-labels-v1"}\n'
    assert read_labels(out) == labels
    other = tmp_path / "again.json"
    assert write_labels(dict(reversed(labels.items())), other) == digest
    with pytest.raises(FileExistsError):
        write_labels(labels, out)


def test_write_labels_rejects_non_family(tmp_path: Path) -> None:
    out = tmp_path / "labels.json"
    with pytest.raises(ValueError, match="'f1'") as exc:
        write_labels({VAULT_ID: "f1"}, out)
    assert VAULT_ID not in str(exc.value)
    assert not out.exists()


def test_read_labels_rejects_malformed(tmp_path: Path) -> None:
    cases = {
        "schema.json": {"schema_version": "other", "labels": {}},
        "nolabels.json": {"schema_version": LABELS_SCHEMA},
        "list.json": {"schema_version": LABELS_SCHEMA, "labels": ["F1"]},
        "family.json": {"schema_version": LABELS_SCHEMA, "labels": {VAULT_ID: "F9"}},
    }
    for name, doc in cases.items():
        path = tmp_path / name
        path.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(ValueError) as exc:
            read_labels(path)
        assert VAULT_ID not in str(exc.value)
