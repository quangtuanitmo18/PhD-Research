"""Read-only, write-once audit of the frozen Paper A slice (plan Task 11; Part-A-style bundle).

``audit_slice`` reads the slice (``slice-manifest.json``, ``coverage-report.json`` and, if present,
``fixed-length.json``), the sealed partition set (through ``load_partition_ids``, which verifies
each manifest's SHA-256), ``pool.parquet`` and ``clusters.parquet``, runs the named checks below
and writes ``report.json``, ``report.md`` and ``provenance.json`` with ``write_once``. A failed
check does not raise: the bundle is still written with ``passed: false`` so that the evidence of a
failed audit is kept. Malformed inputs (a manifest SHA mismatch, a missing file) do raise.

Checks (each a pure ``check_<name>`` function): ``cardinality``, ``distinct_prompts``,
``cross_split_exact_dup``, ``cross_split_near_dup``, ``partition_membership``, ``sealed_inputs``
(pool and clusters SHA-256 equal the pool-manifest's; optionally the pool-manifest SHA-256 equals
the recorded one), ``token_recount``,
``transformers_recount``, ``context_limit``, ``fixed_length``, ``bindings`` (the slice manifest's
``bindings`` equal the SHA-256 of P1A.json, pool-manifest.json, the labels file and
clusters.parquet) and ``rederivation`` (``draw_slice`` re-run from the P1A pool records, the labels
and the clusters' partition units reproduces the manifest's cells and split_of_unit and the
coverage report byte for byte).

Privacy: reports never contain prompt text, user keys, cluster ids or vault / OPEN / excluded unit
ids. Only P1A unit ids may appear, as at most ``MAX_EXAMPLES`` examples of a failed check; an
example id is shown only if it is a member of the verified P1A manifest. No pyarrow pin is required
(read-only); the installed version is recorded in ``provenance.json``.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import fields, replace
from pathlib import Path
from typing import Any, Final

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from analysis.workload.engine_lengths import load_engine_lengths
from analysis.workload.exact_fit import EXACT_FIT_STATUSES, SOURCE_SEPARATOR
from analysis.workload.labelling.labeller import read_labels
from analysis.workload.partition import (
    PARTITION_SHARES,
    POOL_MANIFEST_NAME,
    _canonical,
    load_partition_ids,
)
from analysis.workload.provenance import code_state, sha256_file
from analysis.workload.records import PromptRecord
from analysis.workload.seal import EXCLUDED_SCHEMA, EXCLUDED_UNITS_NAME
from analysis.workload.slice_label_free import (
    BINDING_KEYS_V2,
    SLICE_SCHEMA_V2,
    coverage_gates,
    coverage_report_body_v2,
    draw_slice_label_free,
    slice_manifest_body_v2,
)
from analysis.workload.slice_p1a import (
    BINDING_KEYS,
    COVERAGE_REPORT_NAME,
    H1_SPLITS,
    L_BINS,
    MIN_PROMPTS,
    SLICE_FAMILIES,
    SLICE_MANIFEST_NAME,
    SLICE_SCHEMA,
    SPLITS,
    coverage_report_body,
    draw_slice,
    slice_manifest_body,
)
from analysis.workload.text_norm import normalize_text
from paper1.nvidia_raw_evidence import write_once

AUDIT_SCHEMA: Final = "p1a-slice-audit-v1"
PROVENANCE_SCHEMA: Final = "p1a-slice-audit-provenance-v1"
# The v2 campaign grid (L_target, M), verified against configs/nvidia-campaign-v2-*.toml.
V2_GRID_CELLS: Final = (
    (32, 16),
    (64, 32),
    (64, 1024),
    (128, 64),
    (256, 128),
    (1024, 256),
    (2048, 512),
    (4096, 512),
)
CONTEXT_LIMIT: Final = 8192
MAX_EXAMPLES: Final = 5
FIXED_LENGTH_NAME: Final = "fixed-length.json"
REPORT_NAME: Final = "report.json"
REPORT_MD_NAME: Final = "report.md"
PROVENANCE_NAME: Final = "provenance.json"
_PROJECT_ROOT: Final = Path(__file__).resolve().parents[2]
_VAULTS: Final = tuple(name for name, _ in PARTITION_SHARES if name.startswith("VAULT-"))
CHECK_ORDER: Final = (
    "cardinality",
    "distinct_prompts",
    "cross_split_exact_dup",
    "cross_split_near_dup",
    "partition_membership",
    "sealed_inputs",
    "token_recount",
    "transformers_recount",
    "context_limit",
    "fixed_length",
    "bindings",
    "rederivation",
)

Cells = dict[tuple[str, int, str], list[str]]


def _examples(ids: Iterable[str], p1a: frozenset[str]) -> list[str]:
    """Up to MAX_EXAMPLES sorted ids, restricted to verified P1A members (never vault ids)."""
    return sorted(u for u in set(ids) if u in p1a)[:MAX_EXAMPLES]


# Family slot of a label-free cell (manifest key ``L|split``); the family-independent checks
# only use the L bin, the split and the ids.
LABEL_FREE_FAMILY: Final = "*"


def is_label_free(manifest: Mapping[str, Any]) -> bool:
    return manifest.get("schema_version") == SLICE_SCHEMA_V2


def parse_cells(manifest: Mapping[str, Any]) -> Cells:
    """``cells`` of a slice manifest keyed ``(family, L, split)``; a malformed key raises.

    A label-free manifest (``p1a-slice-v2``, keys ``L|split``) gets ``LABEL_FREE_FAMILY``."""
    out: Cells = {}
    label_free = is_label_free(manifest)
    for key, ids in manifest["cells"].items():
        if label_free:
            target, split = key.split("|")
            family = LABEL_FREE_FAMILY
        else:
            family, target, split = key.split("|")
        out[(family, int(target), split)] = list(ids)
    return out


def _memberships(cells: Cells) -> list[tuple[str, str]]:
    """Every (unit_id, split) occurrence in the slice, in manifest order."""
    return [(uid, split) for (_, _, split), ids in cells.items() for uid in ids]


def _span(memberships: Sequence[tuple[str, str]], key_of: Mapping[str, str]) -> tuple[int, set[str]]:
    """Keys whose slice units lie in more than one split; also the unit ids involved."""
    splits: dict[str, set[str]] = {}
    units: dict[str, set[str]] = {}
    for uid, split in memberships:
        key = key_of.get(uid)
        if key is None:
            continue
        splits.setdefault(key, set()).add(split)
        units.setdefault(key, set()).add(uid)
    bad = [k for k, s in splits.items() if len(s) > 1]
    return len(bad), set().union(*(units[k] for k in bad)) if bad else set()


# -- checks ----------------------------------------------------------------------------------
def check_cardinality(manifest: Mapping[str, Any], coverage: Mapping[str, Any]) -> dict[str, Any]:
    cells = parse_cells(manifest)
    counts = coverage.get("counts") or {}
    empty = sorted([str(f), int(t)] for f, t in coverage.get("empty") or [])
    empty_set = {(f, t) for f, t in empty}
    recomputed_empty = sorted(
        [f, int(t)]
        for key, c in counts.items()
        for f, t in [key.split("|")]
        if any(c.get(s, 0) < MIN_PROMPTS for s in H1_SPLITS)
    )
    expected_pairs = {(f, t) for f in SLICE_FAMILIES for t in L_BINS}
    covered_pairs = {(k.split("|")[0], int(k.split("|")[1])) for k in counts}
    unknown_keys = sorted(
        f"{f}|{t}|{s}" for f, t, s in cells if f not in SLICE_FAMILIES or t not in L_BINS or s not in SPLITS
    )
    empty_with_cells = sorted(f"{f}|{t}|{s}" for f, t, s in cells if (f, t) in empty_set)
    missing_splits: list[str] = []
    below_min: list[str] = []
    mismatches: list[str] = []
    for f, t in sorted(expected_pairs - empty_set):
        for s in SPLITS:
            key = f"{f}|{t}|{s}"
            if (f, t, s) not in cells:
                missing_splits.append(key)
                continue
            n = len(cells[(f, t, s)])
            if s in H1_SPLITS and n < MIN_PROMPTS:
                below_min.append(key)
            if (counts.get(f"{f}|{t}") or {}).get(s) != n:
                mismatches.append(key)
    constants_match = (
        manifest.get("schema_version") == SLICE_SCHEMA
        and manifest.get("min_prompts") == MIN_PROMPTS
        and manifest.get("l_bins") == {str(t): list(b) for t, b in L_BINS.items()}
        and coverage.get("min_prompts") == MIN_PROMPTS
    )
    passed = (
        constants_match
        and not unknown_keys
        and not empty_with_cells
        and not missing_splits
        and not below_min
        and not mismatches
        and covered_pairs == expected_pairs
        and recomputed_empty == empty
    )
    return {
        "passed": passed,
        "cells": {f"{f}|{t}|{s}": len(ids) for (f, t, s), ids in sorted(cells.items())},
        "cell_count": len(cells),
        "empty": empty,
        "empty_count": len(empty),
        "empty_consistent": recomputed_empty == empty,
        "coverage_pairs_complete": covered_pairs == expected_pairs,
        "constants_match": constants_match,
        "unknown_cell_keys": unknown_keys,
        "empty_with_cells": empty_with_cells,
        "missing_splits": missing_splits,
        "below_min": below_min,
        "coverage_mismatches": mismatches,
    }


def check_cardinality_label_free(
    manifest: Mapping[str, Any], coverage: Mapping[str, Any]
) -> dict[str, Any]:
    """Label-free slice: cells ``(L, split)`` against the coverage counts, EMPTY bins, the R3.11
    repeat subsets (a prefix of each cell of the signed size) and the two recorded DR-3 gates.

    Passing means the files are consistent; the gate verdicts themselves are reported
    (``r3_3_passed``, ``r3_12_passed``) and a failing R3.3 gate fails the check, because MIX1
    cannot then be served as designed. A failing R3.12 gate is a stated limitation.
    """
    from analysis.workload.slice_label_free import repeat_count

    cells = {(t, s): ids for (_f, t, s), ids in parse_cells(manifest).items()}
    counts = coverage.get("counts") or {}
    empty = sorted(int(t) for t in coverage.get("empty_bins") or [])
    recomputed_empty = sorted(
        int(t) for t, c in counts.items() if any(c.get(s, 0) < MIN_PROMPTS for s in H1_SPLITS)
    )
    unknown_keys = sorted(f"{t}|{s}" for t, s in cells if t not in L_BINS or s not in SPLITS)
    empty_with_cells = sorted(f"{t}|{s}" for t, s in cells if t in empty)
    missing_splits: list[str] = []
    below_min: list[str] = []
    mismatches: list[str] = []
    for t in sorted(set(L_BINS) - set(empty)):
        for s in SPLITS:
            key = f"{t}|{s}"
            if (t, s) not in cells:
                missing_splits.append(key)
                continue
            n = len(cells[(t, s)])
            if s in H1_SPLITS and n < MIN_PROMPTS:
                below_min.append(key)
            if (counts.get(str(t)) or {}).get(s) != n:
                mismatches.append(key)
    repeat = manifest.get("repeat_subset")
    repeat = repeat if isinstance(repeat, Mapping) else {}
    repeat_bad = sorted(
        f"{t}|{s}"
        for (t, s), ids in cells.items()
        if list(repeat.get(f"{t}|{s}", ())) != ids[: repeat_count(len(ids))]
    ) + sorted(k for k in repeat if tuple(k.split("|")) not in {(str(t), s) for t, s in cells})
    gates = coverage.get("gates")
    gates = gates if isinstance(gates, Mapping) else {}
    floor = gates.get("r3_3_cell_floor") if isinstance(gates.get("r3_3_cell_floor"), Mapping) else {}
    train = gates.get("r3_12_train_prompts_per_mark")
    train = train if isinstance(train, Mapping) else {}
    constants_match = (
        manifest.get("mode") == "LABEL_FREE"
        and manifest.get("min_prompts") == MIN_PROMPTS
        and manifest.get("l_bins") == {str(t): list(b) for t, b in L_BINS.items()}
        and coverage.get("min_prompts") == MIN_PROMPTS
    )
    passed = (
        constants_match
        and not unknown_keys
        and not empty_with_cells
        and not missing_splits
        and not below_min
        and not mismatches
        and not repeat_bad
        and {int(t) for t in counts} == set(L_BINS)
        and recomputed_empty == empty
        and floor.get("passed") is True
    )
    return {
        "passed": passed,
        "mode": "LABEL_FREE",
        "cells": {f"{t}|{s}": len(ids) for (t, s), ids in sorted(cells.items())},
        "cell_count": len(cells),
        "empty": [[LABEL_FREE_FAMILY, t] for t in empty],
        "empty_count": len(empty),
        "empty_consistent": recomputed_empty == empty,
        "coverage_pairs_complete": {int(t) for t in counts} == set(L_BINS),
        "constants_match": constants_match,
        "unknown_cell_keys": unknown_keys,
        "empty_with_cells": empty_with_cells,
        "missing_splits": missing_splits,
        "below_min": below_min,
        "coverage_mismatches": mismatches,
        "repeat_subset_mismatches": repeat_bad,
        "r3_3_passed": floor.get("passed"),
        "r3_3_failing": floor.get("failing"),
        "r3_12_passed": train.get("passed"),
        "r3_12_failing": train.get("failing"),
        "r3_12_train_prompts": train.get("distinct_train_prompts"),
    }


def check_distinct_prompts(cells: Cells, p1a: frozenset[str]) -> dict[str, Any]:
    occurrences = Counter(uid for ids in cells.values() for uid in ids)
    dups = [u for u, n in occurrences.items() if n > 1]
    per_split: dict[str, set[str]] = {s: set() for s in SPLITS}
    for (_, _, split), ids in cells.items():
        per_split.setdefault(split, set()).update(ids)
    out: dict[str, Any] = {
        "passed": not dups,
        "total_occurrences": sum(occurrences.values()),
        "distinct_prompts": len(occurrences),
        "per_split": {s: len(ids) for s, ids in sorted(per_split.items())},
        "duplicate_ids": len(dups),
    }
    if dups:
        out["examples"] = _examples(dups, p1a)
    return out


def check_cross_split_exact_dup(
    cells: Cells, texts: Mapping[str, str], p1a: frozenset[str]
) -> dict[str, Any]:
    memberships = _memberships(cells)
    norm = {uid: normalize_text(texts[uid]) for uid, _ in memberships if uid in texts}
    spanning, units = _span(memberships, norm)
    missing = len({uid for uid, _ in memberships} - texts.keys())
    out: dict[str, Any] = {
        "passed": spanning == 0 and missing == 0,
        "spanning_texts": spanning,
        "missing_text": missing,
    }
    if spanning:
        out["examples"] = _examples(units, p1a)
    return out


def check_cross_split_near_dup(
    cells: Cells,
    cluster_of: Mapping[str, str],
    partition_unit_of: Mapping[str, str],
    user_of: Mapping[str, str],
    p1a: frozenset[str],
) -> dict[str, Any]:
    memberships = _memberships(cells)
    slice_ids = {uid for uid, _ in memberships}
    cluster_span, c_units = _span(memberships, cluster_of)
    pu_span, p_units = _span(memberships, partition_unit_of)
    user_span, u_units = _span(memberships, user_of)
    missing_clusters = len(slice_ids - cluster_of.keys())
    missing_users = len(slice_ids - user_of.keys())
    passed = not (cluster_span or pu_span or user_span or missing_clusters or missing_users)
    out: dict[str, Any] = {
        "passed": passed,
        "cluster_id_span": cluster_span,
        "partition_unit_id_span": pu_span,
        "user_key_span": user_span,
        "missing_in_clusters": missing_clusters,
        "missing_user_key": missing_users,
    }
    if cluster_span or pu_span or user_span:
        out["examples"] = _examples(c_units | p_units | u_units, p1a)
    return out


def check_partition_membership(
    slice_ids: frozenset[str],
    p1a: frozenset[str],
    vaults: Mapping[str, frozenset[str]],
    open_ids: frozenset[str],
    excluded: frozenset[str],
) -> dict[str, Any]:
    """Counts only: an id outside P1A may be a vault id and is never echoed."""
    not_in_p1a = len(slice_ids - p1a)
    vault_overlap = {name: len(slice_ids & ids) for name, ids in sorted(vaults.items())}
    open_overlap = len(slice_ids & open_ids)
    excluded_overlap = len(slice_ids & excluded)
    passed = not (not_in_p1a or any(vault_overlap.values()) or open_overlap or excluded_overlap)
    return {
        "passed": passed,
        "slice_prompts": len(slice_ids),
        "p1a_prompts": len(p1a),
        "not_in_p1a": not_in_p1a,
        "vault_overlap": vault_overlap,
        "open_overlap": open_overlap,
        "excluded_overlap": excluded_overlap,
    }


def check_sealed_inputs(
    pool_manifest: Mapping[str, Any],
    pool_sha256: str,
    clusters_sha256: str,
    pool_manifest_sha256: str,
    expected_pool_manifest_sha256: str | None,
) -> dict[str, Any]:
    """Bind pool.parquet and clusters.parquet to the sealed pool-manifest (as ``verify_sealed``).

    The pool-manifest itself is anchored only when ``expected_pool_manifest_sha256`` is given;
    otherwise ``NOT_CHECKED`` (``audit_slice`` allows that only with ``allow_unanchored=True`` and
    records it in ``open_items``: pair the audit with ``verify_sealed``).
    """
    pool_ok = pool_manifest.get("pool_sha256") == pool_sha256
    clusters_ok = pool_manifest.get("clusters_sha256") == clusters_sha256
    if expected_pool_manifest_sha256 is None:
        anchor = "NOT_CHECKED"
    else:
        anchor = "MATCH" if pool_manifest_sha256 == expected_pool_manifest_sha256 else "MISMATCH"
    return {
        "passed": pool_ok and clusters_ok and anchor != "MISMATCH",
        "pool_sha256_matches": pool_ok,
        "clusters_sha256_matches": clusters_ok,
        "pool_manifest_sha256": anchor,
    }


def _recount(
    slice_ids: Iterable[str],
    texts: Mapping[str, str],
    l_tokens: Mapping[str, int | None],
    count_tokens: Callable[[str], int],
) -> tuple[int, list[str]]:
    recounted, bad = 0, []
    for uid in sorted(slice_ids):
        if uid not in texts:
            continue
        recounted += 1
        if count_tokens(texts[uid]) != l_tokens.get(uid):
            bad.append(uid)
    return recounted, bad


def check_token_recount(
    cells: Cells,
    texts: Mapping[str, str],
    l_tokens: Mapping[str, int | None],
    count_tokens: Callable[[str], int],
    p1a: frozenset[str],
) -> dict[str, Any]:
    slice_ids = {uid for ids in cells.values() for uid in ids}
    missing = len(slice_ids - texts.keys())
    recounted, mismatched = _recount(slice_ids, texts, l_tokens, count_tokens)
    out_of_bin: set[str] = set()
    for (_, target, _), ids in cells.items():
        lo, hi = L_BINS.get(target, (1, 0))
        for uid in ids:
            n = l_tokens.get(uid)
            if uid in texts and (n is None or not lo <= n <= hi):
                out_of_bin.add(uid)
    passed = not (missing or mismatched or out_of_bin)
    out: dict[str, Any] = {
        "passed": passed,
        "recounted": recounted,
        "mismatches": len(mismatched),
        "out_of_bin": len(out_of_bin),
        "missing_in_pool": missing,
    }
    if mismatched or out_of_bin:
        out["examples"] = _examples(set(mismatched) | out_of_bin, p1a)
    return out


def check_transformers_recount(
    cells: Cells,
    texts: Mapping[str, str],
    l_tokens: Mapping[str, int | None],
    transformers_count_tokens: Callable[[str], int] | None,
    p1a: frozenset[str],
) -> dict[str, Any]:
    """``NOT_INSTALLED`` is reported, never silently passed; it is an open item, not a failure."""
    if transformers_count_tokens is None:
        return {"passed": True, "status": "NOT_INSTALLED"}
    slice_ids = {uid for ids in cells.values() for uid in ids}
    recounted, mismatched = _recount(slice_ids, texts, l_tokens, transformers_count_tokens)
    out: dict[str, Any] = {
        "passed": not mismatched,
        "status": "RECOUNTED",
        "recounted": recounted,
        "mismatches": len(mismatched),
    }
    if mismatched:
        out["examples"] = _examples(mismatched, p1a)
    return out


def check_context_limit(
    grid: Sequence[tuple[int, int]] = V2_GRID_CELLS,
    l_bins: Mapping[int, tuple[int, int]] = L_BINS,
    limit: int = CONTEXT_LIMIT,
) -> dict[str, Any]:
    """``L_BINS[L][1] + M <= limit`` for every (L, M) of the grid (L = bin upper edge)."""
    pairs = {f"{target}|{m}": l_bins[target][1] + m for target, m in grid}
    violations = [key for key, total in pairs.items() if total > limit]
    return {"passed": not violations, "limit": limit, "pairs": pairs, "violations": violations}


def _is_word_boundary_prefix(prompt: str, joined: str) -> bool:
    """``prompt`` is a prefix of ``joined`` that ends on the last character of a word."""
    if not prompt or prompt[-1].isspace() or joined[: len(prompt)] != prompt:
        return False
    return len(prompt) == len(joined) or joined[len(prompt)].isspace()


def fixed_length_source_ids(doc: Mapping[str, Any] | None) -> set[str]:
    """Every ``source_unit_ids`` member of the EXACT_FIT entries of a fixed-length document."""
    if doc is None:
        return set()
    if doc.get("schema_version") == FIXED_LENGTH_V2_SCHEMA:
        return {
            uid
            for _target, _split, block in _fixed_blocks_v2(doc)
            for entry in block.get("entries") or []
            if isinstance(entry, Mapping) and entry.get("status") == "EXACT_FIT"
            for uid in entry.get("source_unit_ids") or []
        }
    return {
        uid
        for entry in (doc.get("entries") or {}).values()
        if entry.get("status") == "EXACT_FIT"
        for uid in entry.get("source_unit_ids") or []
    }


FIXED_LENGTH_V2_SCHEMA: Final = "p1a-fixed-length-v2"


def _fixed_blocks_v2(doc: Mapping[str, Any]) -> list[tuple[str, str, Mapping[str, Any]]]:
    """(target key, split, block) of a ``p1a-fixed-length-v2`` document, sorted."""
    targets = doc.get("targets")
    if not isinstance(targets, Mapping):
        return []
    blocks = []
    for target_key, by_split in sorted(targets.items(), key=lambda kv: str(kv[0])):
        if isinstance(by_split, Mapping):
            for split, block in sorted(by_split.items()):
                if isinstance(block, Mapping):
                    blocks.append((str(target_key), str(split), block))
    return blocks


def check_fixed_length_v2(
    doc: Mapping[str, Any],
    count_tokens: Callable[[str], int],
    p1a: frozenset[str],
    source_texts: Mapping[str, str],
    split_of_source: Mapping[str, str],
) -> dict[str, Any]:
    """Audit a ``p1a-fixed-length-v2`` document (``targets`` -> split -> block of entries).

    Per block: the target is an L bin and the split a slice split; ``source_split`` equals the
    block's split; there are at least ``needed`` entries; every entry is ``EXACT_FIT`` for the
    block's target, recounts to exactly the target with ``count_tokens``, records that length,
    is a word-boundary prefix of its joined P1A sources, and **every source prompt belongs to
    the block's split** (``split_of_source``, from the slice's ``split_of_unit``); no prompt
    text occurs twice in a block. Counts only; nothing echoes a prompt or an id.
    """
    blocks = _fixed_blocks_v2(doc)
    status_counts = dict.fromkeys(EXACT_FIT_STATUSES, 0)
    for failure in doc.get("failures") or []:
        status = failure.get("status") if isinstance(failure, Mapping) else None
        if status in status_counts:
            status_counts[status] += 1
    entries_total = unknown_status = key_mismatch = recount_bad = l_tokens_bad = prefix_bad = 0
    bad_blocks = split_label_bad = blocks_short = duplicate_prompts = split_violations = 0
    source_ids: set[str] = set()
    per_block: dict[str, int] = {}
    for target_key, split, block in blocks:
        entries = block.get("entries")
        needed = block.get("needed")
        if (
            not target_key.isdigit()
            or int(target_key) not in L_BINS
            or split not in SPLITS
            or not isinstance(entries, list)
            or type(needed) is not int
        ):
            bad_blocks += 1
            continue
        target = int(target_key)
        per_block[f"{target}|{split}"] = len(entries)
        if block.get("source_split") != split:
            split_label_bad += 1
        if len(entries) < needed:
            blocks_short += 1
        seen_prompts: set[str] = set()
        for entry in entries:
            entries_total += 1
            status = entry.get("status") if isinstance(entry, Mapping) else None
            if status not in status_counts:
                unknown_status += 1
                continue
            status_counts[status] += 1
            if status != "EXACT_FIT" or entry.get("target") != target:
                key_mismatch += 1
                continue
            prompt = entry.get("prompt")
            if not isinstance(prompt, str) or count_tokens(prompt) != target:
                recount_bad += 1
            if entry.get("l_tokens") != target:
                l_tokens_bad += 1
            if isinstance(prompt, str):
                duplicate_prompts += prompt in seen_prompts
                seen_prompts.add(prompt)
            ids = list(entry.get("source_unit_ids") or [])
            source_ids.update(ids)
            readable = bool(ids) and all(uid in p1a and uid in source_texts for uid in ids)
            joined = SOURCE_SEPARATOR.join(source_texts[uid] for uid in ids) if readable else ""
            if not (readable and isinstance(prompt, str) and _is_word_boundary_prefix(prompt, joined)):
                prefix_bad += 1
            if any(split_of_source.get(uid) != split for uid in ids):
                split_violations += 1
    not_in_p1a = len(source_ids - p1a)
    passed = bool(blocks) and not (
        bad_blocks
        or split_label_bad
        or blocks_short
        or unknown_status
        or key_mismatch
        or recount_bad
        or l_tokens_bad
        or prefix_bad
        or duplicate_prompts
        or split_violations
        or not_in_p1a
    )
    return {
        "passed": passed,
        "status": "PRESENT",
        "layout": FIXED_LENGTH_V2_SCHEMA,
        "blocks": len(blocks),
        "entries": entries_total,
        "entries_per_block": per_block,
        "source_split": "PER_BLOCK",
        "source_split_valid": not split_label_bad,
        "status_counts": status_counts,
        "unknown_status": unknown_status,
        "malformed_blocks": bad_blocks,
        "blocks_below_needed": blocks_short,
        "target_key_mismatches": key_mismatch,
        "recount_mismatches": recount_bad,
        "l_tokens_mismatches": l_tokens_bad,
        "prefix_violations": prefix_bad,
        "duplicate_prompts_in_block": duplicate_prompts,
        "source_split_violations": split_violations,
        "source_not_in_p1a": not_in_p1a,
    }


def check_fixed_length(
    doc: Mapping[str, Any] | None,
    count_tokens: Callable[[str], int],
    p1a: frozenset[str],
    source_texts: Mapping[str, str] | None = None,
    split_of_source: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Audit ``fixed-length.json`` (either layout; ``p1a-fixed-length-v2`` is delegated to
    :func:`check_fixed_length_v2`, which also needs ``split_of_source``).

    ``source_texts`` maps slice-side (P1A) source ids to their pool text; ids outside P1A are never
    read. For every EXACT_FIT entry the prompt must be a word-boundary prefix of
    ``"\n\n".join(source texts)``; an entry whose sources cannot all be read counts as a
    ``prefix_violation`` too (it cannot be verified).
    """
    if doc is None:
        return {"passed": True, "status": "ABSENT"}
    source_texts = source_texts or {}
    if doc.get("schema_version") == FIXED_LENGTH_V2_SCHEMA:
        return check_fixed_length_v2(doc, count_tokens, p1a, source_texts, split_of_source or {})
    entries: Mapping[str, Any] = doc.get("entries") or {}
    status_counts = dict.fromkeys(EXACT_FIT_STATUSES, 0)
    unknown_status = key_mismatch = recount_bad = l_tokens_bad = prefix_bad = 0
    source_ids: set[str] = set()
    for key, entry in sorted(entries.items()):
        status = entry.get("status")
        if status not in status_counts:
            unknown_status += 1
            continue
        status_counts[status] += 1
        if str(entry.get("target")) != key:
            key_mismatch += 1
        if status != "EXACT_FIT":
            continue
        target = entry.get("target")
        prompt = entry.get("prompt")
        if not isinstance(prompt, str) or count_tokens(prompt) != target:
            recount_bad += 1
        if entry.get("l_tokens") != target:
            l_tokens_bad += 1
        ids = list(entry.get("source_unit_ids") or [])
        source_ids.update(ids)
        readable = bool(ids) and all(uid in p1a and uid in source_texts for uid in ids)
        joined = SOURCE_SEPARATOR.join(source_texts[uid] for uid in ids) if readable else ""
        if not (readable and isinstance(prompt, str) and _is_word_boundary_prefix(prompt, joined)):
            prefix_bad += 1
    not_in_p1a = len(source_ids - p1a)
    source_split = doc.get("source_split")
    split_ok = source_split in SPLITS
    passed = (
        doc.get("schema_version") == "p1a-fixed-length-v1"
        and split_ok
        and not (unknown_status or key_mismatch or recount_bad or l_tokens_bad or not_in_p1a or prefix_bad)
    )
    return {
        "passed": passed,
        "status": "PRESENT",
        "entries": len(entries),
        # A free-form or invalid value is never echoed (it could carry text); only a split name.
        "source_split": source_split if split_ok else "INVALID",
        "source_split_valid": split_ok,
        "status_counts": status_counts,
        "unknown_status": unknown_status,
        "target_key_mismatches": key_mismatch,
        "recount_mismatches": recount_bad,
        "l_tokens_mismatches": l_tokens_bad,
        "prefix_violations": prefix_bad,
        "source_not_in_p1a": not_in_p1a,
    }


def check_bindings(
    manifest: Mapping[str, Any],
    actual: Mapping[str, str],
    keys: Sequence[str] = BINDING_KEYS,
) -> dict[str, Any]:
    """Every binding key of the manifest equals the actual SHA-256 of its input file.

    ``keys`` are ``BINDING_KEYS`` for a labelled slice and ``BINDING_KEYS_V2`` (no labels file)
    for a label-free one, where any other recorded key is a failure (``unexpected``)."""
    recorded = manifest.get("bindings")
    recorded = recorded if isinstance(recorded, Mapping) else {}
    missing = sorted(k for k in keys if k not in recorded)
    matches = {k: recorded.get(k) == actual[k] for k in keys}
    result = {"passed": not missing and all(matches.values()), "matches": matches, "missing": missing}
    if tuple(keys) != tuple(BINDING_KEYS):
        result["unexpected"] = sorted(set(recorded) - set(keys))
        result["passed"] = result["passed"] and not result["unexpected"]
    return result


def check_rederivation_label_free(
    manifest: Mapping[str, Any],
    coverage_bytes: bytes,
    records: Iterable[PromptRecord],
    unit_map: Mapping[str, str],
    p1a: frozenset[str],
) -> dict[str, Any]:
    """Re-run ``draw_slice_label_free`` with the manifest's ``seed`` and compare canonical bytes
    of the cells, ``split_of_unit``, the repeat subsets and the coverage report (gates included).
    No labels are read."""
    seed = manifest.get("seed")
    if not isinstance(seed, str):
        return {"passed": False, "status": "NO_SEED"}
    try:
        result = draw_slice_label_free(records, unit_map, p1a, seed=seed)
    except ValueError:
        return {"passed": False, "status": "ERROR"}
    expected = slice_manifest_body_v2(result, dict.fromkeys(BINDING_KEYS_V2, "0" * 64))
    got_cells = manifest.get("cells")
    got_cells = got_cells if isinstance(got_cells, Mapping) else {}
    cells_match = _canonical(expected["cells"]) == _canonical(got_cells)
    split_match = _canonical(expected["split_of_unit"]) == _canonical(manifest.get("split_of_unit"))
    repeat_match = _canonical(expected["repeat_subset"]) == _canonical(manifest.get("repeat_subset"))
    coverage_match = _canonical(coverage_report_body_v2(result)) == coverage_bytes
    keys = set(expected["cells"]) | set(got_cells)
    differing = sum(1 for k in keys if expected["cells"].get(k) != got_cells.get(k))
    gates = coverage_gates(result)
    return {
        "passed": cells_match and split_match and repeat_match and coverage_match,
        "status": "REDERIVED",
        "cells_match": cells_match,
        "split_of_unit_match": split_match,
        "repeat_subset_match": repeat_match,
        "coverage_match": coverage_match,
        "differing_cell_keys": differing,
        "rederived_r3_3_passed": gates["r3_3_cell_floor"]["passed"],
        "rederived_r3_12_passed": gates["r3_12_train_prompts_per_mark"]["passed"],
    }


def check_rederivation(
    manifest: Mapping[str, Any],
    coverage_bytes: bytes,
    records: Iterable[PromptRecord],
    labels: Mapping[str, str],
    unit_map: Mapping[str, str],
    p1a: frozenset[str],
) -> dict[str, Any]:
    """Re-run ``draw_slice`` with the manifest's ``seed`` and compare canonical bytes.

    Cells and split_of_unit are compared with the manifest's; the coverage report with the file's
    bytes. A ``draw_slice`` error is a failure (status ``ERROR``, no message: it could name ids).
    """
    seed = manifest.get("seed")
    if not isinstance(seed, str):
        return {"passed": False, "status": "NO_SEED"}
    try:
        result = draw_slice(records, labels, unit_map, p1a, seed=seed)
    except ValueError:
        return {"passed": False, "status": "ERROR"}
    expected = slice_manifest_body(result, dict.fromkeys(BINDING_KEYS, "0" * 64))
    got_cells = manifest.get("cells")
    got_cells = got_cells if isinstance(got_cells, Mapping) else {}
    cells_match = _canonical(expected["cells"]) == _canonical(got_cells)
    split_match = _canonical(expected["split_of_unit"]) == _canonical(manifest.get("split_of_unit"))
    coverage_match = _canonical(coverage_report_body(result)) == coverage_bytes
    keys = set(expected["cells"]) | set(got_cells)
    differing = sum(1 for k in keys if expected["cells"].get(k) != got_cells.get(k))
    return {
        "passed": cells_match and split_match and coverage_match,
        "status": "REDERIVED",
        "cells_match": cells_match,
        "split_of_unit_match": split_match,
        "coverage_match": coverage_match,
        "differing_cell_keys": differing,
    }


# -- report rendering ------------------------------------------------------------------------
_KEY_FIELDS: Final = {
    "cardinality": ("cell_count", "empty_count", "below_min", "coverage_mismatches"),
    "distinct_prompts": ("distinct_prompts", "duplicate_ids", "per_split"),
    "cross_split_exact_dup": ("spanning_texts", "missing_text"),
    "cross_split_near_dup": ("cluster_id_span", "partition_unit_id_span", "user_key_span"),
    "sealed_inputs": ("pool_sha256_matches", "clusters_sha256_matches", "pool_manifest_sha256"),
    "partition_membership": ("slice_prompts", "not_in_p1a", "vault_overlap", "open_overlap", "excluded_overlap"),
    "token_recount": ("recounted", "mismatches", "out_of_bin", "missing_in_pool"),
    "transformers_recount": ("status", "recounted", "mismatches"),
    "context_limit": ("limit", "violations"),
    "bindings": ("matches", "missing"),
    "rederivation": ("status", "cells_match", "split_of_unit_match", "coverage_match", "differing_cell_keys"),
    "fixed_length": (
        "status",
        "blocks",
        "entries",
        "blocks_below_needed",
        "source_split_violations",
        "duplicate_prompts_in_block",
        "source_split",
        "status_counts",
        "recount_mismatches",
        "prefix_violations",
        "source_not_in_p1a",
    ),
}


def _fmt(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(", ", ": "))
    return str(value)


def render_markdown(report: Mapping[str, Any]) -> str:
    checks = report["checks"]
    lines = [
        "# Paper A slice audit",
        "",
        f"Schema: `{report['schema_version']}`. Overall: **{'PASSED' if report['passed'] else 'FAILED'}**.",
        "",
        "| Check | Passed | Key counts |",
        "|---|---|---|",
    ]
    for name in CHECK_ORDER:
        c = checks[name]
        fields = "; ".join(f"{k}: {_fmt(c[k])}" for k in _KEY_FIELDS[name] if k in c)
        lines.append(f"| {name} | {'yes' if c['passed'] else 'NO'} | {fields.replace('|', '/')} |")
    lines += ["", "## Failures", ""]
    lines += [f"- {name}" for name in report["failures"]] or ["- none"]
    empty = checks["cardinality"]["empty"]
    lines += ["", f"## EMPTY (family, L) cells ({len(empty)})", ""]
    lines += [f"- {f}, L={t}" for f, t in empty] or ["- none"]
    lines += ["", "## Context limit (L bin upper edge + M)", ""]
    lines += [f"- {k.replace('|', ', M=')}: {v}" for k, v in checks["context_limit"]["pairs"].items()]
    tr = checks["transformers_recount"]
    lines += ["", "## transformers recount", "", f"Status: `{tr['status']}`."]
    lines += ["", "## Open items", ""]
    lines += [f"- {item}" for item in report["open_items"]] or ["- none"]
    return "\n".join(lines) + "\n"


def open_items(checks: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Items the audit could not close; written to report.json and rendered in report.md."""
    items: list[str] = []
    if checks["transformers_recount"]["status"] == "NOT_INSTALLED":
        items.append(
            "transformers recount NOT_INSTALLED: l_tokens were recounted only with the injected "
            "counter; a transformers recount is still open."
        )
    if checks["sealed_inputs"]["pool_manifest_sha256"] == "NOT_CHECKED":
        items.append(
            "pool-manifest.json SHA-256 not anchored (allow_unanchored=True, no expected value "
            "given): pair this audit with verify_sealed against the recorded pool-manifest SHA-256 "
            "(see provenance.json)."
        )
    if checks["fixed_length"]["status"] == "ABSENT":
        items.append("fixed-length.json absent: FIXED_LENGTH prompts were not audited.")
    return items


# -- orchestration ---------------------------------------------------------------------------
def _read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_slice_columns(path: Path, ids: frozenset[str], columns: list[str]) -> dict[str, list[Any]]:
    table = pq.read_table(path, columns=columns)
    mask = pc.is_in(table.column("unit_id"), value_set=pa.array(sorted(ids), type=pa.string()))
    return table.filter(mask).to_pydict()


def audit_slice(
    slice_dir: Path,
    partitions_dir: Path,
    pool_path: Path,
    clusters_path: Path,
    count_tokens: Callable[[str], int],
    out_dir: Path,
    *,
    labels_path: Path | None = None,
    count_tokens_id: str,
    transformers_count_tokens: Callable[[str], int] | None = None,
    transformers_count_tokens_id: str | None = None,
    repo_root: Path | None = None,
    expected_pool_manifest_sha256: str | None = None,
    allow_unanchored: bool = False,
    engine_lengths_path: Path | None = None,
    recount_manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Run every check, write the bundle once into ``out_dir``, return the report dict.

    ``count_tokens_id`` / ``transformers_count_tokens_id`` are free-form identities of the two
    recount counters (e.g. tokenizer snapshot path + SHA-256), recorded in provenance.json. Raised
    before any read or write: ``expected_pool_manifest_sha256=None`` without
    ``allow_unanchored=True``; a ``transformers_count_tokens`` without an id, or with the same id as
    ``count_tokens`` ("recount counters must differ"). ``out_dir`` existing and non-empty, or any
    target already present, raises ``FileExistsError`` before anything is written.
    """
    if expected_pool_manifest_sha256 is None and not allow_unanchored:
        raise ValueError(
            "expected_pool_manifest_sha256 is required; pass allow_unanchored=True to run with the "
            "pool-manifest anchor NOT_CHECKED (recorded as an open item)"
        )
    if not isinstance(count_tokens_id, str) or not count_tokens_id.strip():
        raise ValueError("count_tokens_id must be a non-empty identity string")
    if transformers_count_tokens is not None:
        if not isinstance(transformers_count_tokens_id, str) or not transformers_count_tokens_id.strip():
            raise ValueError("transformers_count_tokens_id is required when transformers_count_tokens is given")
        if transformers_count_tokens_id == count_tokens_id:
            raise ValueError(
                "recount counters must differ: transformers_count_tokens_id equals count_tokens_id"
            )
    slice_dir, partitions_dir = Path(slice_dir), Path(partitions_dir)
    # A label-free slice (p1a-slice-v2) is audited without any labels file; a labelled one needs it.
    label_free = is_label_free(_read_json(slice_dir / SLICE_MANIFEST_NAME))
    if label_free and labels_path is not None:
        raise ValueError("a label-free slice (p1a-slice-v2) is audited without a labels file")
    if not label_free and labels_path is None:
        raise ValueError("labels_path is required for a labelled slice (p1a-slice-v1)")
    if labels_path is not None:
        labels_path = Path(labels_path)
    # A label-free slice is drawn from the engine lengths (DR-3 R3.2): both files are required.
    if label_free and (engine_lengths_path is None or recount_manifest_path is None):
        raise ValueError(
            "a label-free slice is audited with engine_lengths_path and recount_manifest_path"
        )
    if not label_free and (engine_lengths_path is not None or recount_manifest_path is not None):
        raise ValueError("engine lengths apply to a label-free slice (p1a-slice-v2) only")
    pool_path, clusters_path, out_dir = Path(pool_path), Path(clusters_path), Path(out_dir)
    targets = [out_dir / n for n in (REPORT_NAME, REPORT_MD_NAME, PROVENANCE_NAME)]
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"refusing to write the audit into a non-empty directory: {out_dir}")
    for target in targets:
        if os.path.lexists(target):
            raise FileExistsError(f"refusing to overwrite existing file: {target}")

    inputs: dict[str, str] = {}

    def read_input(path: Path) -> Any:
        inputs[path.name] = sha256_file(path)
        return _read_json(path)

    manifest = read_input(slice_dir / SLICE_MANIFEST_NAME)
    coverage = read_input(slice_dir / COVERAGE_REPORT_NAME)
    coverage_bytes = (slice_dir / COVERAGE_REPORT_NAME).read_bytes()
    fixed_path = slice_dir / FIXED_LENGTH_NAME
    fixed_doc = read_input(fixed_path) if fixed_path.exists() else None

    pool_manifest = read_input(partitions_dir / POOL_MANIFEST_NAME)
    parts: dict[str, frozenset[str]] = {}
    for name, _ in PARTITION_SHARES:
        parts[name] = load_partition_ids(partitions_dir, name)  # SHA-verified; ids only
        inputs[f"{name}.json"] = sha256_file(partitions_dir / f"{name}.json")
    excluded_doc = read_input(partitions_dir / EXCLUDED_UNITS_NAME)
    if excluded_doc.get("schema_version") != EXCLUDED_SCHEMA or not isinstance(excluded_doc.get("unit_ids"), list):
        raise ValueError(f"{EXCLUDED_UNITS_NAME} has an unexpected schema_version or no unit_ids list")
    excluded = frozenset(excluded_doc["unit_ids"])
    p1a = parts["P1A"]

    cells = parse_cells(manifest)
    slice_ids = frozenset(uid for ids in cells.values() for uid in ids)
    pool_sha256, clusters_sha256 = sha256_file(pool_path), sha256_file(clusters_path)
    inputs[pool_path.name] = pool_sha256
    inputs[clusters_path.name] = clusters_sha256
    pool = _read_slice_columns(pool_path, slice_ids, ["unit_id", "user_key", "text", "l_tokens"])
    clusters = _read_slice_columns(clusters_path, slice_ids, ["unit_id", "cluster_id", "partition_unit_id"])
    if len(set(pool["unit_id"])) != len(pool["unit_id"]):
        raise ValueError("duplicate unit_id in the pool")
    if len(set(clusters["unit_id"])) != len(clusters["unit_id"]):
        raise ValueError("duplicate unit_id in the clusters file")
    texts = dict(zip(pool["unit_id"], pool["text"], strict=True))
    l_tokens = dict(zip(pool["unit_id"], pool["l_tokens"], strict=True))
    user_of = dict(zip(pool["unit_id"], pool["user_key"], strict=True))
    cluster_of = dict(zip(clusters["unit_id"], clusters["cluster_id"], strict=True))
    pu_of = dict(zip(clusters["unit_id"], clusters["partition_unit_id"], strict=True))
    # FIXED_LENGTH sources: only slice-side (P1A) ids are ever read from the pool.
    fixed_sources = frozenset(fixed_length_source_ids(fixed_doc) & p1a)
    fixed_rows = _read_slice_columns(pool_path, fixed_sources, ["unit_id", "text"]) if fixed_sources else None
    fixed_texts = dict(zip(fixed_rows["unit_id"], fixed_rows["text"], strict=True)) if fixed_rows else {}
    # Split of every exact-fit source prompt, through its partition unit (a source need not be
    # a cell prompt: it may lie outside every L bin).
    fixed_split_of_source: dict[str, str] = {}
    if fixed_sources:
        fixed_units = _read_slice_columns(clusters_path, fixed_sources, ["unit_id", "partition_unit_id"])
        unit_split = manifest.get("split_of_unit")
        unit_split = unit_split if isinstance(unit_split, Mapping) else {}
        for unit_id, pu in zip(fixed_units["unit_id"], fixed_units["partition_unit_id"], strict=True):
            if pu in unit_split:
                fixed_split_of_source[unit_id] = unit_split[pu]

    # Re-derivation inputs: every P1A pool record, the labels and the P1A partition units.
    labels: dict[str, str] = {}
    if labels_path is not None:
        inputs[labels_path.name] = sha256_file(labels_path)
        labels = read_labels(labels_path)
    record_fields = [f.name for f in fields(PromptRecord)]
    p1a_rows = _read_slice_columns(pool_path, p1a, record_fields)
    p1a_records = [
        PromptRecord(**dict(zip(record_fields, values, strict=True)))
        for values in zip(*(p1a_rows[name] for name in record_fields), strict=True)
    ]
    counter_vs_engine: int | None = None
    if label_free:
        engine = load_engine_lengths(Path(engine_lengths_path), Path(recount_manifest_path), p1a)
        inputs[Path(engine_lengths_path).name] = engine.engine_lengths_sha256
        inputs[Path(recount_manifest_path).name] = engine.recount_manifest_sha256
        # The slice was drawn from the engine lengths; every check below uses them too.
        p1a_records = [replace(r, l_tokens=engine.lengths[r.unit_id]) for r in p1a_records]
        l_tokens = {u: engine.lengths.get(u) for u in l_tokens}
    p1a_units = _read_slice_columns(clusters_path, p1a, ["unit_id", "partition_unit_id"])
    p1a_unit_map = dict(zip(p1a_units["unit_id"], p1a_units["partition_unit_id"], strict=True))
    actual_bindings = {
        "p1a_sha256": inputs["P1A.json"],
        "pool_manifest_sha256": inputs[POOL_MANIFEST_NAME],
        "clusters_sha256": clusters_sha256,
    }
    if labels_path is not None:
        actual_bindings["labels_sha256"] = inputs[labels_path.name]
    if label_free:
        actual_bindings.update(engine.bindings())

    checks: dict[str, dict[str, Any]] = {
        "cardinality": (
            check_cardinality_label_free(manifest, coverage)
            if label_free
            else check_cardinality(manifest, coverage)
        ),
        "distinct_prompts": check_distinct_prompts(cells, p1a),
        "cross_split_exact_dup": check_cross_split_exact_dup(cells, texts, p1a),
        "cross_split_near_dup": check_cross_split_near_dup(cells, cluster_of, pu_of, user_of, p1a),
        "partition_membership": check_partition_membership(
            slice_ids,
            p1a,
            {name: parts[name] for name in _VAULTS},
            parts["OPEN"],
            excluded,
        ),
        "sealed_inputs": check_sealed_inputs(
            pool_manifest,
            pool_sha256,
            clusters_sha256,
            inputs[POOL_MANIFEST_NAME],
            expected_pool_manifest_sha256,
        ),
        "token_recount": check_token_recount(cells, texts, l_tokens, count_tokens, p1a),
        "transformers_recount": check_transformers_recount(
            cells, texts, l_tokens, transformers_count_tokens, p1a
        ),
        "context_limit": check_context_limit(),
        "fixed_length": check_fixed_length(
            fixed_doc, count_tokens, p1a, fixed_texts, fixed_split_of_source
        ),
        "bindings": (
            check_bindings(manifest, actual_bindings, BINDING_KEYS_V2)
            if label_free
            else check_bindings(manifest, actual_bindings)
        ),
        "rederivation": (
            check_rederivation_label_free(manifest, coverage_bytes, p1a_records, p1a_unit_map, p1a)
            if label_free
            else check_rederivation(manifest, coverage_bytes, p1a_records, labels, p1a_unit_map, p1a)
        ),
    }
    if label_free:
        # The engine length is authoritative (R3.2). A difference from the host-side counter
        # is reported, not failed; bin membership by the engine length is what must hold.
        recount = checks["token_recount"]
        counter_vs_engine = recount["mismatches"]
        recount["counter_vs_engine_mismatches"] = counter_vs_engine
        recount["passed"] = not (recount["missing_in_pool"] or recount["out_of_bin"])
    failures = [name for name in CHECK_ORDER if not checks[name]["passed"]]
    report: dict[str, Any] = {
        "schema_version": AUDIT_SCHEMA,
        "passed": not failures,
        "checks": checks,
        "failures": failures,
        "open_items": open_items(checks),
    }
    if label_free:
        report["slice_schema_version"] = SLICE_SCHEMA_V2
        if counter_vs_engine:
            report["open_items"].append(
                f"{counter_vs_engine} slice prompt(s) are counted differently by the host-side "
                "counter and by the engine; the engine length is used (DR-3 R3.2)."
            )
        if checks["cardinality"].get("r3_12_passed") is False:
            report["open_items"].append(
                "R3.12 gate not met (fewer than 200 TRAIN prompts at a MIX1 mark): stated "
                "limitation, no prompt is added."
            )
    state = code_state(_PROJECT_ROOT if repo_root is None else Path(repo_root))
    provenance = {
        "schema_version": PROVENANCE_SCHEMA,
        "inputs": dict(sorted(inputs.items())),
        "pyarrow_version": pa.__version__,
        "count_tokens_id": count_tokens_id,
        "transformers_count_tokens_id": (
            transformers_count_tokens_id if transformers_count_tokens is not None else None
        ),
        "code_state": {"commit": state["commit"], "dirty": list(state["dirty"])},
        "report_schema_version": AUDIT_SCHEMA,
    }
    report_bytes = _canonical(report)
    write_once(out_dir / REPORT_NAME, report_bytes)
    write_once(out_dir / REPORT_MD_NAME, render_markdown(report).encode("utf-8"))
    write_once(out_dir / PROVENANCE_NAME, _canonical(provenance))
    return json.loads(report_bytes)
