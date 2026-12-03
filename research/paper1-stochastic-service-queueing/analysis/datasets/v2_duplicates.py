"""Duplicate, similarity, and provenance audit for Paper 1 synthetic workload datasets."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from analysis.datasets.v2_loader import _DictAccessMixin, extract_prompt_text


@dataclass(frozen=True, slots=True)
class HashMismatchRecord(_DictAccessMixin):
    """Record of a prompt whose stored prompt_sha256 differs from computed text hash."""

    prompt_id: str
    model_id: str
    split: str
    expected_sha256: str
    computed_sha256: str


@dataclass(frozen=True, slots=True)
class CrossSplitDuplicateRecord(_DictAccessMixin):
    """Record of a cross-split duplicate text, hash, group, or variant between distinct splits."""

    prompt_id_a: str
    prompt_id_b: str
    split_a: str
    split_b: str
    sha256: str
    model_id_a: str
    model_id_b: str
    classification: str = "INTEGRITY_DEFECT"


@dataclass(frozen=True, slots=True)
class WithinModelDuplicateRecord(_DictAccessMixin):
    """Record of an unexpected duplicate text or hash within the same model."""

    prompt_id_a: str
    prompt_id_b: str
    model_id: str
    split: str
    sha256: str


@dataclass(frozen=True, slots=True)
class ContentGroupSummary(_DictAccessMixin):
    """Breakdown and dimensional balance assessment of prompt bank content groups."""

    total_groups: int
    groups_per_split: Mapping[str, int]
    groups_per_task: Mapping[str, int]
    prompts_per_group: Mapping[str, int]
    is_balanced: bool


@dataclass(frozen=True, slots=True)
class JaccardPairRecord(_DictAccessMixin):
    """Pairwise Jaccard similarity scan record matching PROJECT.md interface contract."""

    pair_id: str
    prompt_id_a: str
    prompt_id_b: str
    split_a: str
    split_b: str
    task_class_a: str
    task_class_b: str
    target_a: int
    target_b: int
    jaccard_5gram: float
    threshold_band: str
    classification: str


@dataclass(frozen=True, slots=True)
class DuplicateAuditResult(_DictAccessMixin):
    """Comprehensive duplicate, similarity, and provenance audit result."""

    unique_utf8_texts: int
    unique_hashes_global: int
    unique_hashes_per_model: Mapping[str, int]
    cross_split_duplicates: list[dict[str, Any]]
    high_similarity_pairs: list[JaccardPairRecord]
    is_duplicate_clean: bool
    total_prompts_checked: int = 0
    content_groups_count: int = 0
    cross_model_shared_prompts: int = 0
    hash_mismatches: tuple[HashMismatchRecord, ...] = ()
    within_model_duplicates: tuple[WithinModelDuplicateRecord, ...] = ()
    content_group_summary: ContentGroupSummary | None = None
    similarity_counts_by_threshold: Mapping[str, int] = field(default_factory=dict)
    similarity_counts_by_band: Mapping[str, int] = field(default_factory=dict)

    @property
    def jaccard_threshold_counts(self) -> Mapping[str, int]:
        return self.similarity_counts_by_threshold

    @property
    def jaccard_band_counts(self) -> Mapping[str, int]:
        return self.similarity_counts_by_band

    def to_dict(self) -> dict[str, Any]:
        d = _DictAccessMixin.to_dict(self)
        d["high_similarity_pairs_count"] = len(self.high_similarity_pairs)
        d["hash_mismatches"] = [m.to_dict() for m in self.hash_mismatches]
        d["within_model_duplicates"] = [w.to_dict() for w in self.within_model_duplicates]
        return d


def compute_prompt_hash(text: str) -> str:
    """Computes lowercase 64-character SHA-256 digest of UTF-8 encoded text string."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_character_5grams(text: str) -> set[str]:
    """Extracts contiguous 5-character substrings from UTF-8 text."""
    if len(text) < 5:
        return set()
    return {text[i : i + 5] for i in range(len(text) - 4)}


def compute_jaccard_similarity(
    a: set[str] | str,
    b: set[str] | str | None = None,
    *,
    text_a: str | None = None,
    text_b: str | None = None,
    grams_a: set[str] | None = None,
    grams_b: set[str] | None = None,
) -> float:
    """Computes character 5-gram Jaccard similarity."""
    if isinstance(a, set):
        s_a = a
        s_b = b if isinstance(b, set) else (grams_b if grams_b is not None else set())
        t_a, t_b = text_a, text_b
    else:
        t_a = str(a)
        t_b = str(b) if b is not None else (text_b if text_b is not None else "")
        s_a = grams_a if grams_a is not None else extract_character_5grams(t_a)
        s_b = grams_b if grams_b is not None else extract_character_5grams(t_b)

    len_a, len_b = len(s_a), len(s_b)
    if len_a == 0 and len_b == 0:
        return (1.0 if t_a == t_b else 0.0) if (t_a is not None and t_b is not None) else 0.0
    if len_a == 0 or len_b == 0:
        return 0.0

    inter = sum(1 for item in (s_a if len_a <= len_b else s_b) if item in (s_b if len_a <= len_b else s_a))
    union = len_a + len_b - inter
    if union == 0:
        return (1.0 if t_a == t_b else 0.0) if (t_a is not None and t_b is not None) else 0.0
    return inter / union


def classify_similarity_pair(
    p_a: Mapping[str, Any],
    p_b: Mapping[str, Any],
    sim: float,
) -> str:
    """Classifies a high-similarity prompt pair as template limitation or integrity defect."""
    split_a, split_b = p_a.get("split"), p_b.get("split")
    if split_a is not None and split_b is not None and split_a != split_b:
        return "INTEGRITY_DEFECT"

    task_a, task_b = p_a.get("task_class"), p_b.get("task_class")
    if task_a is not None and task_b is not None and task_a != task_b:
        return "INTEGRITY_DEFECT"

    model_a, model_b = p_a.get("model_id"), p_b.get("model_id")
    target_a, target_b = p_a.get("expected_input_tokens"), p_b.get("expected_input_tokens")
    if (
        model_a is not None
        and model_a == model_b
        and target_a is not None
        and target_a == target_b
        and p_a.get("prompt_id") != p_b.get("prompt_id")
        and sim >= 0.9999
    ):
        return "INTEGRITY_DEFECT"
    return "SYNTHETIC_TEMPLATE_DESIGN_LIMITATION"


def get_threshold_band(sim: float) -> str:
    """Maps similarity value to highest qualifying sensitivity band."""
    if sim >= 0.90:
        return "0.90"
    return "0.85" if sim >= 0.85 else "0.75"


def scan_jaccard_similarity(
    prompts: Sequence[Mapping[str, Any]],
    *,
    min_threshold: float = 0.75,
    jaccard_thresholds: tuple[float, ...] = (0.75, 0.85, 0.90),
) -> tuple[list[JaccardPairRecord], Mapping[str, int], Mapping[str, int]]:
    """Optimized pairwise character 5-gram Jaccard similarity scan."""
    n = len(prompts)
    extracted = [(p, extract_prompt_text(p)) for p in prompts]
    grams_and_lens = [(g := extract_character_5grams(t), len(g), t) for _, t in extracted]

    pairs: list[JaccardPairRecord] = []
    threshold_counts: dict[str, int] = {"0.75": 0, "0.85": 0, "0.90": 0}
    band_counts: dict[str, int] = {"0.75": 0, "0.85": 0, "0.90": 0}

    for i in range(n):
        p_a, t_a = extracted[i]
        g_a, l_a, _ = grams_and_lens[i]
        if l_a == 0:
            continue
        min_l, max_l = l_a * min_threshold, l_a / min_threshold
        for j in range(i + 1, n):
            p_b, t_b = extracted[j]
            g_b, l_b, _ = grams_and_lens[j]
            if l_b < min_l or l_b > max_l:
                continue

            inter = sum(1 for item in (g_a if l_a <= l_b else g_b) if item in (g_b if l_a <= l_b else g_a))
            union = l_a + l_b - inter
            sim = (1.0 if t_a == t_b else 0.0) if union == 0 else inter / union

            if sim >= min_threshold:
                for label, cutoff in (("0.75", 0.75), ("0.85", 0.85), ("0.90", 0.90)):
                    if sim >= cutoff:
                        threshold_counts[label] += 1
                band = get_threshold_band(sim)
                band_counts[band] += 1

                pid_a, pid_b = str(p_a.get("prompt_id", "")), str(p_b.get("prompt_id", ""))
                first_p, second_p = (p_a, p_b) if pid_a <= pid_b else (p_b, p_a)
                pairs.append(
                    JaccardPairRecord(
                        pair_id=f"{first_p.get('prompt_id')}:{second_p.get('prompt_id')}",
                        prompt_id_a=str(first_p.get("prompt_id", "")),
                        prompt_id_b=str(second_p.get("prompt_id", "")),
                        split_a=str(first_p.get("split", "")),
                        split_b=str(second_p.get("split", "")),
                        task_class_a=str(first_p.get("task_class", "")),
                        task_class_b=str(second_p.get("task_class", "")),
                        target_a=int(first_p.get("expected_input_tokens", 0)),
                        target_b=int(second_p.get("expected_input_tokens", 0)),
                        jaccard_5gram=round(sim, 6),
                        threshold_band=band,
                        classification=classify_similarity_pair(p_a, p_b, sim),
                    )
                )

    pairs.sort(key=lambda r: r.pair_id)
    return pairs, threshold_counts, band_counts


def audit_duplicates(
    prompts: Sequence[Mapping[str, Any]],
    *,
    jaccard_thresholds: tuple[float, ...] = (0.75, 0.85, 0.90),
    jaccard_model: str | None = "main7b",
    min_threshold: float = 0.75,
) -> DuplicateAuditResult:
    """Full duplicate, similarity, and provenance audit for v2 synthetic prompt datasets."""
    unique_texts: set[str] = set()
    unique_hashes_global: set[str] = set()
    model_hashes: dict[str, set[str]] = defaultdict(set)
    hash_to_prompts: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    split_to_hashes: dict[str, set[str]] = defaultdict(set)
    group_to_prompts: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    variant_to_prompts: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    hash_mismatches: list[HashMismatchRecord] = []
    within_model_dupes: list[WithinModelDuplicateRecord] = []
    group_counts: Counter[str] = Counter()
    groups_by_split: Counter[str] = Counter()
    groups_by_task: Counter[str] = Counter()
    seen_groups: set[str] = set()

    for p in prompts:
        text = extract_prompt_text(p)
        unique_texts.add(text)
        h = compute_prompt_hash(text)
        unique_hashes_global.add(h)

        pid = str(p.get("prompt_id", ""))
        model = str(p.get("model_id", ""))
        split = str(p.get("split", ""))
        task = str(p.get("task_class", ""))
        stored_hash = p.get("prompt_sha256")

        if stored_hash is not None and stored_hash != h:
            hash_mismatches.append(
                HashMismatchRecord(
                    prompt_id=pid,
                    model_id=model,
                    split=split,
                    expected_sha256=str(stored_hash),
                    computed_sha256=h,
                )
            )

        if model:
            if h in model_hashes[model]:
                for prev in hash_to_prompts[h]:
                    if prev.get("model_id") == model and prev.get("prompt_id") != pid:
                        within_model_dupes.append(
                            WithinModelDuplicateRecord(
                                prompt_id_a=str(prev.get("prompt_id", "")),
                                prompt_id_b=pid,
                                model_id=model,
                                split=split,
                                sha256=h,
                            )
                        )
            model_hashes[model].add(h)

        if split:
            split_to_hashes[split].add(h)
        hash_to_prompts[h].append(p)

        gid = p.get("prompt_group_id")
        if gid:
            gid_str = str(gid)
            group_counts[gid_str] += 1
            group_to_prompts[gid_str].append(p)
            if gid_str not in seen_groups:
                seen_groups.add(gid_str)
                if split:
                    groups_by_split[split] += 1
                if task:
                    groups_by_task[task] += 1

        vid = p.get("variant_id")
        if vid:
            variant_to_prompts[str(vid)].append(p)

    cross_split_duplicates: list[dict[str, Any]] = []
    seen_cross_split_pairs: set[tuple[str, str]] = set()

    def _record_cross_split(
        p_a: Mapping[str, Any], p_b: Mapping[str, Any], split_a: str, split_b: str, sha: str
    ) -> None:
        key = (str(p_a.get("prompt_id", "")), str(p_b.get("prompt_id", "")))
        if key not in seen_cross_split_pairs and (key[1], key[0]) not in seen_cross_split_pairs:
            seen_cross_split_pairs.add(key)
            cross_split_duplicates.append(
                CrossSplitDuplicateRecord(
                    prompt_id_a=key[0],
                    prompt_id_b=key[1],
                    split_a=split_a,
                    split_b=split_b,
                    sha256=sha,
                    model_id_a=str(p_a.get("model_id", "")),
                    model_id_b=str(p_b.get("model_id", "")),
                ).to_dict()
            )

    splits = list(split_to_hashes.keys())
    for i in range(len(splits)):
        for j in range(i + 1, len(splits)):
            for oh in split_to_hashes[splits[i]] & split_to_hashes[splits[j]]:
                p_a = next(p for p in hash_to_prompts[oh] if p.get("split") == splits[i])
                p_b = next(p for p in hash_to_prompts[oh] if p.get("split") == splits[j])
                _record_cross_split(p_a, p_b, splits[i], splits[j], oh)

    for bucket_map in (group_to_prompts, variant_to_prompts):
        for rows in bucket_map.values():
            distinct_splits = sorted({str(r.get("split", "")) for r in rows if r.get("split")})
            if len(distinct_splits) > 1:
                p_a = next(r for r in rows if str(r.get("split", "")) == distinct_splits[0])
                p_b = next(r for r in rows if str(r.get("split", "")) == distinct_splits[1])
                _record_cross_split(
                    p_a, p_b, distinct_splits[0], distinct_splits[1],
                    compute_prompt_hash(extract_prompt_text(p_a)),
                )

    models_list = list(model_hashes.keys())
    cross_model_shared = (
        len(set.intersection(*(model_hashes[m] for m in models_list)))
        if len(models_list) >= 2
        else 0
    )

    group_summary = ContentGroupSummary(
        total_groups=len(group_counts),
        groups_per_split=dict(groups_by_split),
        groups_per_task=dict(groups_by_task),
        prompts_per_group=dict(group_counts),
        is_balanced=(len(set(group_counts.values())) <= 1) if group_counts else True,
    )

    def _sig(p: Mapping[str, Any]) -> tuple[Any, Any, Any, str]:
        return (
            p.get("split"),
            p.get("task_class"),
            p.get("expected_input_tokens"),
            compute_prompt_hash(extract_prompt_text(p)),
        )

    if jaccard_model is not None and any(p.get("model_id") == jaccard_model for p in prompts):
        primary_signatures = {_sig(p) for p in prompts if p.get("model_id") == jaccard_model}
        jaccard_subset = [
            p for p in prompts
            if p.get("model_id") == jaccard_model or _sig(p) not in primary_signatures
        ]
    else:
        jaccard_subset = list(prompts)

    effective_min = min(min_threshold, min(jaccard_thresholds)) if jaccard_thresholds else min_threshold
    high_sim_pairs, thresh_counts, band_counts = scan_jaccard_similarity(
        jaccard_subset,
        min_threshold=effective_min,
        jaccard_thresholds=jaccard_thresholds,
    )

    is_duplicate_clean = (
        len(cross_split_duplicates) == 0
        and len(hash_mismatches) == 0
        and len(within_model_dupes) == 0
        and all(p.classification != "INTEGRITY_DEFECT" for p in high_sim_pairs)
    )

    return DuplicateAuditResult(
        unique_utf8_texts=len(unique_texts),
        unique_hashes_global=len(unique_hashes_global),
        unique_hashes_per_model={m: len(h) for m, h in model_hashes.items()},
        cross_split_duplicates=cross_split_duplicates,
        high_similarity_pairs=high_sim_pairs,
        is_duplicate_clean=is_duplicate_clean,
        total_prompts_checked=len(prompts),
        content_groups_count=len(group_counts),
        cross_model_shared_prompts=cross_model_shared,
        hash_mismatches=tuple(hash_mismatches),
        within_model_duplicates=tuple(within_model_dupes),
        content_group_summary=group_summary,
        similarity_counts_by_threshold=thresh_counts,
        similarity_counts_by_band=band_counts,
    )
