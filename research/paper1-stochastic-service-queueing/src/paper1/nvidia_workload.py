"""Frozen offline prompt and schedule assets for the locked NVIDIA campaign.

This module never downloads a model or invokes inference. Synthetic adapters are
accepted only when explicitly labelled as fixtures. A real local snapshot loads
its tokenizer from its verified path with offline, no-remote-code settings.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import random
import shutil
import stat
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Literal

from paper1.nvidia_contract import (
    MIX1_OUTPUT_CAP,  # noqa: F401 (re-exported: nvidia_workload.MIX1_OUTPUT_CAP)
    MIX1_REQUIRED_MARKS,
    V3_MIX1_MARKS,
    V3_SCHEMA_VERSION,
    V4_SCHEMA_VERSION,
    ArrivalMode,
    CampaignConfig,
    GenerationMode,
    RunPlan,
    Split,
    _parse_config,
    canonical_json_bytes,
    expand_runs,
)
from paper1.nvidia_release import (
    _open_directory,
    _rename_no_replace,
    package_release_sources,
)
from paper1.tokenization import ChatTokenizer, count_chat_input_tokens

TaskClass = Literal["SYNTHETIC_RETRIEVAL", "BOUNDED_SUMMARIZATION", "TEXT_CONTINUATION"]
SnapshotRole = Literal["TOKENIZER_INPUT", "LICENSE", "REVISION"]
SnapshotProvenance = Literal["SYNTHETIC_FIXTURE", "LOCAL_TOKENIZER_SNAPSHOT"]
_TASK_CLASSES: tuple[TaskClass, ...] = (
    "SYNTHETIC_RETRIEVAL",
    "BOUNDED_SUMMARIZATION",
    "TEXT_CONTINUATION",
)
_SPLITS = ("TRAIN", "SELECTION", "FINAL", "WARMUP")
# Campaign v4 MIX1 marks: one output cap for all four L bins (signed uniform-cap amendment A1,
# 2026-11-25). The v1-v3 paths (synthetic bank, family-weighted MIX1/MIX2) keep their own marks.
_MIX_MARKS = MIX1_REQUIRED_MARKS
_MIX_MARKS_V3 = V3_MIX1_MARKS
_VARIANTS_PER_CLASS = 8
_MAX_CONTENT_REPETITIONS = 8192
_OPEN_MODES = frozenset(
    {ArrivalMode.POISSON_RHO, ArrivalMode.PERIODIC_POISSON, ArrivalMode.GAMMA_RENEWAL}
)
UNIT_EXPONENTIAL_STREAM = "unit-exponential"
UNIT_GAMMA_STREAM = "unit-gamma"


def unit_increments(
    run_id: str,
    phase: str,
    arrival_mode: ArrivalMode,
    interarrival_shape: float | None = None,
) -> Iterator[float]:
    """Unit-mean inter-arrival increments of one open-loop run and phase.

    Poisson cells (and every warm-up) draw Exp(1) from the stream ``(run_id, phase,
    "unit-exponential")``, exactly as before schema 1.3.0. The MEASUREMENT phase of a
    ``GAMMA_RENEWAL`` run (DR-4 R4.9b) draws Gamma(shape alpha, scale 1 / alpha) from the separate
    stream ``(run_id, phase, "unit-gamma")``: mean 1 and squared coefficient of variation
    1 / alpha, so after the mapping offset = integrated / (rho * lambda_cap) the mean
    inter-arrival time is 1 / lambda. alpha = 1 is the exponential law.
    """
    if arrival_mode is ArrivalMode.GAMMA_RENEWAL and phase == "MEASUREMENT":
        if interarrival_shape is None or not interarrival_shape > 0.0:
            raise ValueError(f"{run_id}: GAMMA_RENEWAL needs a positive interarrival_shape")
        rng = random.Random(_seed(run_id, phase, UNIT_GAMMA_STREAM))
        alpha = float(interarrival_shape)
        while True:
            yield rng.gammavariate(alpha, 1.0 / alpha)
    rng = random.Random(_seed(run_id, phase, UNIT_EXPONENTIAL_STREAM))
    while True:
        yield rng.expovariate(1.0)
_MODEL_WEIGHT_SUFFIXES = (".safetensors", ".bin", ".pt", ".pth", ".gguf")
_IDENTITIES = {
    "TRAIN": ("amber", "cloud", "coal", "delta", "ember", "gold", "hill", "iron"),
    "SELECTION": ("iris", "lake", "leaf", "moon", "nova", "opal", "peak", "pond"),
    "FINAL": ("rain", "river", "rock", "root", "rose", "ruby", "sand", "umber"),
    "WARMUP": ("brook", "elm", "fern", "seed", "snow", "star", "tree", "vale"),
}
_TASK_PREFIXES = {
    "SYNTHETIC_RETRIEVAL": "Fact",
    "BOUNDED_SUMMARIZATION": "Sum",
    "TEXT_CONTINUATION": "Next",
}
_CONTENT_UNITS = {
    "SYNTHETIC_RETRIEVAL": " fact",
    "BOUNDED_SUMMARIZATION": " note",
    "TEXT_CONTINUATION": " word",
}
_MANIFEST_FIELDS = frozenset(
    {
        "schema_version",
        "campaign_sha256",
        "tokenizer_validation",
        "tokenizer_label",
        "tokenizer_input_receipt",
        "full_weights_verified",
        "production_main_assets",
        "repeated_prompts_within_split",
        "prompt_bank_policy",
        "attempt_counts",
        "run_inventory_sha256",
        "snapshot_inputs",
        "source_inventory",
        "source_inventory_digest",
        "lock_inventory",
        "known_limitations",
        "files",
    }
)
_PROMPT_BANK_POLICY = {
    "version": "nvidia-prompt-bank-v2",
    "variants_per_class_target_split_model": _VARIANTS_PER_CLASS,
    "selection": "balanced_24_item_class_variant_cycle_then_seeded_shuffle",
    "max_content_repetitions": _MAX_CONTENT_REPETITIONS,
}
_KNOWN_LIMITATIONS = [
    "Repeated prompts within each protected split are intentional and are not IID samples.",
    "Eight deterministic variants per class reduce variant-zero collapse but remain one synthetic family.",
    "Tokenizer-input validation is not model-weight, inference, GPU, or rental qualification.",
]


@dataclass(frozen=True, slots=True)
class SnapshotFile:
    path: str
    role: SnapshotRole
    sha256: str


@dataclass(frozen=True, slots=True)
class SnapshotPath:
    path: Path
    tokenizer: ChatTokenizer | None
    provenance_kind: SnapshotProvenance
    revision: str
    files: tuple[SnapshotFile, ...]


@dataclass(frozen=True, slots=True)
class AssetBuildConfig:
    campaign: CampaignConfig
    source_root: Path
    source_allowlist: tuple[str, ...]
    tokenizer_label: str
    # Schema 1.2.0 only: directory holding the six Paper A slice files (and mix2-weights.json).
    slice_dir: Path | None = None
    # Campaign v4 FINAL only (record 1 of 2026-12-07 §9.1): the DEV opening campaign config of every
    # model, from which the labelled capacity-measurement set inside FINAL's assets is built.
    capacity_sources: tuple[CampaignConfig, ...] = ()


@dataclass(frozen=True, slots=True)
class AssetManifest:
    root: Path
    manifest_path: Path
    manifest_sha256: str
    campaign_path: Path
    prompt_bank_path: Path
    measurement_closed_path: Path
    measurement_open_path: Path
    warmup_closed_path: Path
    warmup_open_path: Path
    tokenizer_validation: str
    repeated_prompts_within_split: bool
    file_hashes: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class VerificationReport:
    ok: bool
    errors: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScheduleManifest:
    root: Path
    manifest_path: Path
    schedule_path: Path
    schedule_sha256: str
    manifest_sha256: str
    row_count: int
    source_asset_manifest_sha256: str


@dataclass(frozen=True, slots=True)
class PromptSpecRecord:
    request_id: str
    prompt_id: str
    prompt_text: str
    input_tokens: int
    output_tokens_max: int
    generation_mode: str = "FIXED_LENGTH"
    scheduled_offset_s: float | None = None
    integrated_intensity_draw: float | None = None
    task_class: str | None = None
    split: str | None = None
    l_bin: int | None = None
    family: str | None = None
    prompt_source: str | None = None


@dataclass(frozen=True, slots=True)
class WorkloadBundle:
    run_id: str
    model_id: str
    cell_id: str
    phase: str
    generation_mode: str
    prompts: tuple[PromptSpecRecord, ...]
    warmup_prompts: tuple[PromptSpecRecord, ...] = ()
    # record 1 of 2026-12-07 §9.2: "CAPACITY_MEASUREMENT" on the bundles of FINAL's capacity set, else None
    label: str | None = None


# ---- v3 slice assets (Paper A slice p1a-v1) ----
# The slice files are read by schema name; src/paper1 never imports analysis.workload (spec §7.9).
# Copied from analysis/workload/slice_p1a.py (SLICE_SCHEMA, COVERAGE_SCHEMA, L_BINS,
# SLICE_FAMILIES, SLICE_MANIFEST_NAME, COVERAGE_REPORT_NAME, BINDING_KEYS) and
# analysis/workload/exact_fit.py (schema "p1a-fixed-length-v2", RESERVE_MIN, RESERVE_FRACTION) and
# analysis/workload/partition.py (partition file schema "pool-partition-v1"); keep in step with those
# sources.
_SLICE_SCHEMA = "p1a-slice-v1"
_COVERAGE_SCHEMA = "p1a-coverage-v1"
_FIXED_LENGTH_V2_SCHEMA = "p1a-fixed-length-v2"
_MIX1_WEIGHTS_SCHEMA = "p1a-mix1-weights-v1"
_PARTITION_SCHEMA = "pool-partition-v1"
_FIXED_RESERVE_MIN = 5
_FIXED_RESERVE_FRACTION = 0.10
_SLICE_L_BINS: dict[int, tuple[int, int]] = {
    32: (24, 42),
    64: (48, 85),
    128: (96, 170),
    256: (192, 341),
    1024: (768, 1365),
    2048: (1536, 2730),
    4096: (3072, 5461),
}
_SLICE_FAMILIES = ("F1", "F2", "F3", "F4", "F5")
_SLICE_BINDING_KEYS = ("p1a_sha256", "pool_manifest_sha256", "labels_sha256", "clusters_sha256")
_SLICE_MANIFEST_KEYS = frozenset(
    {
        "schema_version",
        "seed",
        "split_seed",
        "split_shares",
        "l_bins",
        "min_prompts",
        "mix_marks",
        "split_of_unit",
        "cells",
        "bindings",
    }
)
_SLICE_MANIFEST_NAME = "slice-manifest.json"
_COVERAGE_REPORT_NAME = "coverage-report.json"
_FIXED_LENGTH_NAME = "fixed-length.json"
_MIX1_WEIGHTS_NAME = "mix1-weights.json"
_POOL_TEXTS_NAME = "pool-texts.jsonl"
# Id-only P1A partition file (ruling R10), bound by slice-manifest bindings["p1a_sha256"].
_P1A_NAME = "P1A.json"
_POOL_TEXT_KEYS = frozenset({"unit_id", "text", "l_tokens", "family"})
_EXACT_FIT_ENTRY_KEYS = frozenset(
    {"status", "target", "l_tokens", "prompt", "source_unit_ids", "candidates_evaluated"}
)
_MIX1_WEIGHT_TOLERANCE = 1e-9
PROMPT_SOURCE_SLICE = "p1a-v1"
PROMPT_SOURCE_EXACT_FIT = "exact-fit"


@dataclass(frozen=True, slots=True)
class SliceAssets:
    """The slice files of a v3 asset build (P1A.json is checked, not kept), see ``load_slice_assets``."""

    manifest: dict
    coverage: dict
    fixed_length: dict
    mix1_weights: dict
    texts: dict[str, dict]

    def cells(self) -> dict[tuple[str, int, str], tuple[str, ...]]:
        """Ordered prompt ids per (family, L, split), parsed from the manifest's ``cells``."""
        return {
            _parse_cell_key(key): tuple(ids) for key, ids in self.manifest["cells"].items()
        }


def _parse_cell_key(key: object) -> tuple[str, int, str]:
    parts = key.split("|") if type(key) is str else []
    if len(parts) != 3 or parts[0] not in _SLICE_FAMILIES or parts[2] not in _SPLITS:
        raise ValueError(f"slice-manifest cell key {key!r} is not 'family|L|split'")
    if not parts[1].isdigit() or int(parts[1]) not in _SLICE_L_BINS:
        raise ValueError(f"slice-manifest cell key {key!r} names an unknown L bin")
    return parts[0], int(parts[1]), parts[2]


def _reject_vault(value: object, context: str, *, text_key: str | None = None) -> None:
    """Refuse any string containing "VAULT" (partition labels); defence in depth only.

    Real vault unit ids do not contain the word; vault exclusion is enforced by the P1A
    membership check. ``text_key`` exempts the value of that one top-level key (a prompt body).
    """
    if type(value) is str:
        if "VAULT" in value:
            raise ValueError(f"{context}: VAULT reference {value!r} in slice assets")
    elif isinstance(value, Mapping):
        for key, item in value.items():
            _reject_vault(key, context)
            if text_key is None or key != text_key:
                _reject_vault(item, context)
    elif isinstance(value, list):
        for item in value:
            _reject_vault(item, context)


def _load_p1a_ids(path: Path, manifest: Mapping[str, object]) -> frozenset[str]:
    if not os.path.lexists(path):
        raise ValueError(f"{_P1A_NAME}: missing from the slice directory")
    raw = _read_regular_bytes(path)
    bindings = _require_dict(manifest["bindings"], f"{_SLICE_MANIFEST_NAME} bindings")
    if hashlib.sha256(raw).hexdigest() != bindings["p1a_sha256"]:
        raise ValueError(f"{_P1A_NAME}: sha256 does not match slice-manifest p1a_sha256")
    body = _require_dict(json.loads(raw), _P1A_NAME)
    _require_schema(body, _PARTITION_SCHEMA, _P1A_NAME)
    ids = body.get("unit_ids")
    if (
        body.get("partition") != "P1A"
        or not isinstance(ids, list)
        or not all(type(u) is str and u for u in ids)
    ):
        raise ValueError(f"{_P1A_NAME}: must be the P1A partition with a unit_ids string list")
    _reject_vault(body, _P1A_NAME)
    return frozenset(ids)


def _require_dict(value: object, context: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{context} must be a JSON object")  # noqa: TRY004
    return value


def _require_schema(body: dict, expected: str, name: str) -> None:
    if body.get("schema_version") != expected:
        raise ValueError(
            f"{name}: schema_version {body.get('schema_version')!r} is not {expected!r}"
        )


def _strict_int(value: object) -> bool:
    return type(value) is int


def _load_slice_manifest(path: Path) -> dict:
    body = _require_dict(_read_json(path), _SLICE_MANIFEST_NAME)
    _require_schema(body, _SLICE_SCHEMA, _SLICE_MANIFEST_NAME)
    missing = sorted(_SLICE_MANIFEST_KEYS - body.keys())
    if missing:
        raise ValueError(f"{_SLICE_MANIFEST_NAME}: missing keys {missing}")
    _reject_vault(body, _SLICE_MANIFEST_NAME)
    bindings = _require_dict(body["bindings"], f"{_SLICE_MANIFEST_NAME} bindings")
    if set(bindings) != set(_SLICE_BINDING_KEYS) or not all(
        _valid_sha256(bindings[key]) for key in _SLICE_BINDING_KEYS
    ):
        raise ValueError(
            f"{_SLICE_MANIFEST_NAME}: bindings must be exactly {list(_SLICE_BINDING_KEYS)} "
            "as lower-case SHA-256 hex"
        )
    l_bins = {str(t): list(b) for t, b in _SLICE_L_BINS.items()}
    if body["l_bins"] != l_bins:
        raise ValueError(f"{_SLICE_MANIFEST_NAME}: l_bins differ from the p1a-v1 bins")
    split_of_unit = _require_dict(body["split_of_unit"], f"{_SLICE_MANIFEST_NAME} split_of_unit")
    for unit, split in split_of_unit.items():
        if split not in _SPLITS:
            raise ValueError(f"{_SLICE_MANIFEST_NAME}: partition unit {unit!r} has split {split!r}")
    cells = _require_dict(body["cells"], f"{_SLICE_MANIFEST_NAME} cells")
    seen: dict[str, str] = {}
    for key, ids in cells.items():
        _parse_cell_key(key)
        if not isinstance(ids, list) or not all(type(i) is str and i for i in ids):
            raise ValueError(f"{_SLICE_MANIFEST_NAME}: cell {key!r} must list prompt id strings")
        for unit_id in ids:
            if unit_id in seen:
                raise ValueError(
                    f"{_SLICE_MANIFEST_NAME}: prompt {unit_id!r} listed in cells "
                    f"{seen[unit_id]!r} and {key!r}"
                )
            seen[unit_id] = key
    return body


def _load_coverage(path: Path, cells: Mapping[tuple[str, int, str], tuple[str, ...]]) -> dict:
    body = _require_dict(_read_json(path), _COVERAGE_REPORT_NAME)
    _require_schema(body, _COVERAGE_SCHEMA, _COVERAGE_REPORT_NAME)
    _reject_vault(body, _COVERAGE_REPORT_NAME)
    empty_raw = body.get("empty")
    if not isinstance(empty_raw, list):
        raise ValueError(f"{_COVERAGE_REPORT_NAME}: 'empty' must be a list of [family, L]")  # noqa: TRY004
    empty: set[tuple[str, int]] = set()
    for pair in empty_raw:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or pair[0] not in _SLICE_FAMILIES
            or not _strict_int(pair[1])
            or pair[1] not in _SLICE_L_BINS
        ):
            raise ValueError(f"{_COVERAGE_REPORT_NAME}: malformed EMPTY cell {pair!r}")
        empty.add((pair[0], pair[1]))
    present: dict[tuple[str, int], set[str]] = {}
    for family, target, split in cells:
        present.setdefault((family, target), set()).add(split)
    for family in _SLICE_FAMILIES:
        for target in _SLICE_L_BINS:
            splits = present.get((family, target), set())
            if (family, target) in empty:
                if splits:
                    raise ValueError(
                        f"slice cell {family}|{target} is declared EMPTY but has prompts"
                    )
            elif splits != set(_SPLITS):
                raise ValueError(
                    f"slice cell {family}|{target} is not EMPTY but lacks splits "
                    f"{sorted(set(_SPLITS) - splits)}"
                )
    return body


def _load_pool_texts(
    path: Path, cell_of: Mapping[str, tuple[str, int, str]]
) -> dict[str, dict]:
    raw = _read_regular_bytes(path).decode("utf-8")
    lines = raw.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    texts: dict[str, dict] = {}
    for number, line in enumerate(lines, start=1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{_POOL_TEXTS_NAME} line {number}: not JSON") from exc
        if not isinstance(row, dict) or set(row) != _POOL_TEXT_KEYS:
            raise ValueError(
                f"{_POOL_TEXTS_NAME} line {number}: keys must be exactly {sorted(_POOL_TEXT_KEYS)}"
            )
        _reject_vault(row, _POOL_TEXTS_NAME, text_key="text")
        unit_id = row["unit_id"]
        if type(unit_id) is not str or not unit_id:
            raise ValueError(f"{_POOL_TEXTS_NAME} line {number}: unit_id must be a string")
        if unit_id in texts:
            raise ValueError(f"{_POOL_TEXTS_NAME}: duplicate row for {unit_id!r}")
        if unit_id not in cell_of:
            raise ValueError(f"{_POOL_TEXTS_NAME}: {unit_id!r} is in no slice cell")
        family, target, _split = cell_of[unit_id]
        if type(row["text"]) is not str or not row["text"]:
            raise ValueError(f"{_POOL_TEXTS_NAME}: {unit_id!r} has an empty text")
        if row["family"] != family:
            raise ValueError(
                f"{_POOL_TEXTS_NAME}: {unit_id!r} family {row['family']!r} differs from its "
                f"cell family {family!r}"
            )
        lo, hi = _SLICE_L_BINS[target]
        l_tokens = row["l_tokens"]
        if not _strict_int(l_tokens) or not lo <= l_tokens <= hi:
            raise ValueError(
                f"{_POOL_TEXTS_NAME}: {unit_id!r} l_tokens {l_tokens!r} outside the bin "
                f"[{lo}, {hi}] of L = {target}"
            )
        texts[unit_id] = row
    missing = sorted(set(cell_of) - texts.keys())
    if missing:
        raise ValueError(f"{_POOL_TEXTS_NAME}: no text row for cell prompts {missing[:5]}")
    return texts


def _fixed_length_reserve(needed: int) -> int:
    # analysis/workload/exact_fit.py fixed_length_reserve: max(5, ceil(0.10 * needed)).
    return max(_FIXED_RESERVE_MIN, math.ceil(_FIXED_RESERVE_FRACTION * needed))


def _load_fixed_length_v2(
    path: Path, cell_of: Mapping[str, tuple[str, int, str]], p1a_ids: frozenset[str]
) -> dict:
    body = _require_dict(_read_json(path), _FIXED_LENGTH_NAME)
    _require_schema(body, _FIXED_LENGTH_V2_SCHEMA, _FIXED_LENGTH_NAME)
    _reject_vault({k: v for k, v in body.items() if k != "targets"}, _FIXED_LENGTH_NAME)
    if not isinstance(body.get("failures", []), list):
        raise ValueError(f"{_FIXED_LENGTH_NAME}: failures must be a list")  # noqa: TRY004
    targets = _require_dict(body.get("targets"), f"{_FIXED_LENGTH_NAME} targets")
    for l_key, by_split in targets.items():
        if type(l_key) is not str or not l_key.isdigit() or int(l_key) not in _SLICE_L_BINS:
            raise ValueError(f"{_FIXED_LENGTH_NAME}: target key {l_key!r} is not a slice L bin")
        target = int(l_key)
        for split, block in _require_dict(by_split, f"{_FIXED_LENGTH_NAME} {l_key}").items():
            where = f"{_FIXED_LENGTH_NAME} [{l_key}][{split}]"
            if split not in _SPLITS:
                raise ValueError(f"{where}: unknown split")
            block = _require_dict(block, where)
            _reject_vault({k: v for k, v in block.items() if k != "entries"}, where)
            if not (
                _strict_int(block.get("needed"))
                and block["needed"] >= 1
                and _strict_int(block.get("reserve"))
                and block.get("source_split") == split
                and isinstance(block.get("entries"), list)
            ):
                raise ValueError(f"{where}: needs needed >= 1, reserve, source_split, entries")
            needed, reserve = block["needed"], block["reserve"]
            if reserve != _fixed_length_reserve(needed):
                raise ValueError(
                    f"{where}: reserve {reserve} != max(5, ceil(0.10 * {needed}))"
                )
            if len(block["entries"]) < needed + reserve:
                raise ValueError(
                    f"{where}: {len(block['entries'])} entries < needed {needed} + reserve {reserve}"
                )
            seen_sources: set[tuple[str, ...]] = set()
            for index, entry in enumerate(block["entries"]):
                _reject_vault(entry, f"{where} entry {index}", text_key="prompt")
                if (
                    not isinstance(entry, dict)
                    or set(entry) != _EXACT_FIT_ENTRY_KEYS
                    or entry["status"] != "EXACT_FIT"
                    or entry["target"] != target
                    or not _strict_int(entry["l_tokens"])
                    or entry["l_tokens"] != target
                    or type(entry["prompt"]) is not str
                    or not entry["prompt"]
                    or not _strict_int(entry["candidates_evaluated"])
                    or not isinstance(entry["source_unit_ids"], list)
                    or not entry["source_unit_ids"]
                    or not all(type(u) is str and u for u in entry["source_unit_ids"])
                ):
                    raise ValueError(f"{where} entry {index}: not a valid EXACT_FIT entry")
                sources = tuple(entry["source_unit_ids"])
                if sources in seen_sources:
                    raise ValueError(f"{where} entry {index}: duplicate source_unit_ids {sources}")
                seen_sources.add(sources)
                for unit_id in sources:
                    if unit_id not in p1a_ids:
                        raise ValueError(
                            f"{where} entry {index}: source {unit_id!r} is not a P1A unit"
                        )
                    if unit_id in cell_of and cell_of[unit_id][2] != split:
                        raise ValueError(
                            f"{where} entry {index}: source {unit_id!r} belongs to split "
                            f"{cell_of[unit_id][2]!r}"
                        )
    return body


def _load_mix1_weights(
    path: Path,
    manifest_sha256: str,
    manifest: Mapping[str, object],
    empty: set[tuple[str, int]],
) -> dict:
    body = _require_dict(_read_json(path), _MIX1_WEIGHTS_NAME)
    _require_schema(body, _MIX1_WEIGHTS_SCHEMA, _MIX1_WEIGHTS_NAME)
    _reject_vault(body, _MIX1_WEIGHTS_NAME)
    bindings = _require_dict(body.get("bindings"), f"{_MIX1_WEIGHTS_NAME} bindings")
    manifest_bindings = _require_dict(manifest["bindings"], f"{_SLICE_MANIFEST_NAME} bindings")
    if bindings.get("slice_manifest_sha256") != manifest_sha256:
        raise ValueError(f"{_MIX1_WEIGHTS_NAME}: slice_manifest_sha256 does not match the manifest")
    if bindings.get("labels_sha256") != manifest_bindings["labels_sha256"]:
        raise ValueError(f"{_MIX1_WEIGHTS_NAME}: labels_sha256 does not match the manifest")
    _require_dict(body.get("family_shares_pool"), f"{_MIX1_WEIGHTS_NAME} family_shares_pool")
    marks = _require_dict(body.get("marks"), f"{_MIX1_WEIGHTS_NAME} marks")
    expected = {f"{target}|{out}" for target, out in _MIX_MARKS_V3}
    if set(marks) != expected:
        raise ValueError(f"{_MIX1_WEIGHTS_NAME}: marks must be exactly {sorted(expected)}")
    for target, out in _MIX_MARKS_V3:
        mark = f"{target}|{out}"
        weights = _require_dict(marks[mark], f"{_MIX1_WEIGHTS_NAME} mark {mark}")
        non_empty = {f for f in _SLICE_FAMILIES if (f, target) not in empty}
        bad = sorted(set(weights) - non_empty)
        if bad:
            raise ValueError(
                f"{_MIX1_WEIGHTS_NAME}: mark {mark} weights families {bad} that are EMPTY or unknown"
            )
        if set(weights) != non_empty:
            raise ValueError(
                f"{_MIX1_WEIGHTS_NAME}: mark {mark} lacks non-EMPTY families "
                f"{sorted(non_empty - set(weights))}"
            )
        if not all(_finite_nonnegative(w) and type(w) is not bool for w in weights.values()):
            raise ValueError(f"{_MIX1_WEIGHTS_NAME}: mark {mark} weights must be finite and >= 0")
        total = math.fsum(weights.values())
        if abs(total - 1.0) > _MIX1_WEIGHT_TOLERANCE:
            raise ValueError(f"{_MIX1_WEIGHTS_NAME}: mark {mark} weights sum to {total!r}, not 1")
    return body


def load_slice_assets(slice_dir: Path) -> SliceAssets:
    """Read and cross-check the six slice files (schemas, bindings, ids, bins, weights).

    Refuses (``ValueError``) a schema mismatch, a missing ``P1A.json`` or one whose sha256 is not
    the manifest's ``p1a_sha256`` binding, a cell prompt or exact-fit source that is not a P1A
    unit (this is what excludes vault prompts), a "VAULT" string anywhere outside prompt bodies
    (defence in depth), a prompt id in two cells, a cell prompt without a text row, a text row in no
    cell or outside its cell's L bin or family, an EMPTY/non-EMPTY inconsistency between the
    coverage report and the cells, malformed or duplicate exact-fit entries, an exact-fit block
    shorter than needed + reserve or whose reserve is not max(5, ceil(0.10 * needed)), a source
    listed in a cell of another split, and MIX1 weights that are unbound, name an EMPTY family
    for a mark or do not sum to 1 within 1e-9 over its non-EMPTY families.
    """
    slice_dir = Path(slice_dir)
    manifest_path = slice_dir / _SLICE_MANIFEST_NAME
    manifest = _load_slice_manifest(manifest_path)
    cells = {_parse_cell_key(k): tuple(v) for k, v in manifest["cells"].items()}
    cell_of = {unit_id: key for key, ids in cells.items() for unit_id in ids}
    p1a_ids = _load_p1a_ids(slice_dir / _P1A_NAME, manifest)
    outside = sorted(set(cell_of) - p1a_ids)
    if outside:
        raise ValueError(f"{_SLICE_MANIFEST_NAME}: cell prompts not in P1A: {outside[:5]}")
    coverage = _load_coverage(slice_dir / _COVERAGE_REPORT_NAME, cells)
    empty = {(f, t) for f, t in coverage["empty"]}
    fixed_length = _load_fixed_length_v2(slice_dir / _FIXED_LENGTH_NAME, cell_of, p1a_ids)
    mix1_weights = _load_mix1_weights(
        slice_dir / _MIX1_WEIGHTS_NAME, _sha256_regular(manifest_path), manifest, empty
    )
    texts = _load_pool_texts(slice_dir / _POOL_TEXTS_NAME, cell_of)
    return SliceAssets(
        manifest=manifest,
        coverage=coverage,
        fixed_length=fixed_length,
        mix1_weights=mix1_weights,
        texts=texts,
    )


def build_prompt_bank_v2(
    assets: SliceAssets, *, output_max_by_l: Mapping[int, int]
) -> list[dict]:
    """One row per slice prompt and per exact-fit entry, sorted by ``prompt_id``.

    ``output_max_by_l`` maps each L (bin target or exact-fit target) to the largest output
    budget among the campaign cells with that ``input_tokens``; a missing L raises.
    """

    def output_max(target: int) -> int:
        if target not in output_max_by_l:
            raise ValueError(f"output_max_by_l has no entry for L = {target}")
        return output_max_by_l[target]

    rows: list[dict] = []
    for (family, target, split), ids in assets.cells().items():
        for unit_id in ids:
            text_row = assets.texts[unit_id]
            text = text_row["text"]
            rows.append(
                {
                    "prompt_id": unit_id,
                    "prompt_text": text,
                    "input_tokens": text_row["l_tokens"],
                    "l_bin": target,
                    "family": family,
                    "split": split,
                    "prompt_source": PROMPT_SOURCE_SLICE,
                    "output_tokens_max": output_max(target),
                    "target_l": None,
                    "source_unit_ids": None,
                    "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                }
            )
    for l_key, by_split in assets.fixed_length["targets"].items():
        target = int(l_key)
        for split, block in by_split.items():
            for index, entry in enumerate(block["entries"]):
                text = entry["prompt"]
                rows.append(
                    {
                        "prompt_id": _exact_fit_prompt_id(target, split, index),
                        "prompt_text": text,
                        "input_tokens": target,
                        "l_bin": target,
                        "family": None,
                        "split": split,
                        "prompt_source": PROMPT_SOURCE_EXACT_FIT,
                        "output_tokens_max": output_max(target),
                        "target_l": target,
                        "source_unit_ids": list(entry["source_unit_ids"]),
                        "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    }
                )
    rows.sort(key=lambda row: row["prompt_id"])
    for previous, current in itertools.pairwise(rows):
        if previous["prompt_id"] == current["prompt_id"]:
            raise ValueError(f"duplicate prompt_id {current['prompt_id']!r} in prompt bank v2")
    return rows


def _exact_fit_prompt_id(target: int, split: str, index: int) -> str:
    """Bank id of the ``index``-th stored entry of the exact-fit block ``(target, split)``."""
    return f"xf-{target}-{split}-{index:03d}"


def prompt_bank_v2_sha256(rows: Sequence[Mapping[str, object]]) -> str:
    """SHA-256 of the canonical JSONL bytes (one canonical object per line, trailing newline)."""
    return hashlib.sha256(b"".join(canonical_json_bytes(dict(row)) for row in rows)).hexdigest()


# ---- end v3 slice assets ----


def load_workload_bundles_from_dir(
    root: Path,
    *,
    schedule_dir: Path | None = None,
) -> dict[str, WorkloadBundle]:
    """Load prepared per-run workload bundles from an offline asset tree or workload directory."""
    root = Path(root)
    workloads_dir = root / "workloads"
    if not workloads_dir.is_dir():
        if (root / "workload" / "workloads").is_dir():
            workloads_dir = root / "workload" / "workloads"
        elif (root / "workload").is_dir():
            workloads_dir = root / "workload"
        else:
            workloads_dir = root

    bank_v2_path = workloads_dir / "prompt-bank-v2.jsonl"
    bank_v2 = bank_v2_path.is_file()
    prompt_bank_path = bank_v2_path if bank_v2 else workloads_dir / "prompt-bank.json"
    if not prompt_bank_path.is_file():
        return {}

    if bank_v2:
        # Prompt bank v2 (schema 1.2.0): JSONL rows carry l_bin, family and prompt_source.
        raw_prompts = []
        with _open_regular(bank_v2_path, "r") as handle:
            for line in handle:
                if line.strip():
                    raw_prompts.append(json.loads(line))
    else:
        raw_prompts = _read_json(prompt_bank_path)
    if not isinstance(raw_prompts, list):
        raise TypeError(f"prompt-bank.json at {prompt_bank_path} must be a list")

    prompt_map: dict[str, dict[str, object]] = {}
    for row in raw_prompts if bank_v2 else ():
        if (
            not isinstance(row, dict)
            or type(row.get("prompt_id")) is not str
            or type(row.get("prompt_text")) is not str
        ):
            raise ValueError(f"invalid prompt row in {prompt_bank_path}")
        prompt_map[row["prompt_id"]] = {
            "prompt_text": row["prompt_text"],
            "input_tokens": int(row["input_tokens"]),
            "output_tokens_max": int(row["output_tokens_max"]),
            "model_id": "",
            "task_class": None,
            "split": str(row["split"]),
            "l_bin": None if row.get("l_bin") is None else int(row["l_bin"]),
            "family": None if row.get("family") is None else str(row["family"]),
            "prompt_source": (
                None if row.get("prompt_source") is None else str(row["prompt_source"])
            ),
        }
    for row in () if bank_v2 else raw_prompts:
        if not isinstance(row, dict) or type(row.get("prompt_id")) is not str:
            raise ValueError(f"invalid prompt row in {prompt_bank_path}")
        messages = row.get("messages")
        if (
            isinstance(messages, list)
            and len(messages) >= 1
            and isinstance(messages[0], dict)
            and type(messages[0].get("content")) is str
        ):
            text = str(messages[0]["content"])
        elif type(row.get("prompt_text")) is str:
            text = str(row["prompt_text"])
        else:
            raise ValueError(f"prompt {row['prompt_id']} missing messages[0].content")
        prompt_map[row["prompt_id"]] = {
            "prompt_text": text,
            "input_tokens": int(row["expected_input_tokens"]),
            "output_tokens_max": int(row["output_tokens_max"]),
            "model_id": str(row.get("model_id", "")),
            "task_class": str(row.get("task_class", "")),
            "split": str(row.get("split", "")),
        }

    run_meta: dict[str, tuple[str, str, str]] = {}
    campaign_path = workloads_dir / "campaign.json"
    if campaign_path.is_file():
        campaign = _campaign_from_json(_read_json(campaign_path))
        for r in expand_runs(campaign):
            run_meta[r.run_id] = (
                r.cell_id,
                r.model_id,
                r.generation_mode.value,
            )

    concrete_offsets: dict[tuple[str, str, int], float] = {}
    sched_candidates = []
    if schedule_dir is not None:
        sched_candidates.append(Path(schedule_dir) / "concrete-open-loop-schedules.jsonl")
    sched_candidates.extend(
        [
            root / "concrete-open-loop-schedules.jsonl",
            root / "workload" / "concrete-open-loop-schedules.jsonl",
            workloads_dir / "concrete-open-loop-schedules.jsonl",
        ]
    )
    for cand in sched_candidates:
        if cand.is_file() and not cand.is_symlink():
            with _open_regular(cand, "r") as handle:
                for line in handle:
                    s_text = line.strip()
                    if not s_text:
                        continue
                    s_row = json.loads(s_text)
                    if isinstance(s_row, dict) and "scheduled_offset_s" in s_row:
                        key = (
                            str(s_row.get("phase", "MEASUREMENT")),
                            str(s_row.get("run_id", "")),
                            int(s_row.get("attempt_index", 0)),
                        )
                        concrete_offsets[key] = float(s_row["scheduled_offset_s"])
            break

    meas_by_run: dict[str, list[PromptSpecRecord]] = {}
    warm_by_run: dict[str, list[PromptSpecRecord]] = {}
    inventory_files = (
        ("MEASUREMENT", workloads_dir / "measurement-closed-inventory.jsonl"),
        ("MEASUREMENT", workloads_dir / "measurement-open-skeleton.jsonl"),
        ("WARMUP", workloads_dir / "warmup-closed-inventory.jsonl"),
        ("WARMUP", workloads_dir / "warmup-open-skeleton.jsonl"),
    )
    for default_phase, inv_path in inventory_files:
        if not inv_path.is_file():
            continue
        with _open_regular(inv_path, "r") as handle:
            for line in handle:
                s_text = line.strip()
                if not s_text:
                    continue
                row = json.loads(s_text)
                if not isinstance(row, dict):
                    continue
                run_id = str(row["run_id"])
                phase = str(row.get("phase", default_phase))
                attempt_idx = int(row["attempt_index"])
                pid = str(row["prompt_id"])
                if pid not in prompt_map:
                    raise ValueError(f"inventory references unknown prompt_id={pid!r}")
                pinfo = prompt_map[pid]
                cell_id, model_id, gen_mode = run_meta.get(
                    run_id,
                    (run_id, str(pinfo["model_id"]), "FIXED_LENGTH"),
                )
                in_tok = int(row.get("input_tokens", pinfo["input_tokens"]))
                out_tok = int(row.get("output_tokens_max", pinfo["output_tokens_max"]))
                offset_s = concrete_offsets.get((phase, run_id, attempt_idx))
                if offset_s is None and "scheduled_offset_s" in row and row["scheduled_offset_s"] is not None:
                    offset_s = float(row["scheduled_offset_s"])
                integrated = (
                    float(row["integrated_intensity_draw"])
                    if row.get("integrated_intensity_draw") is not None
                    else None
                )
                if bank_v2:
                    # input_tokens from the bank row, output_tokens_max from the inventory row.
                    rec = PromptSpecRecord(
                        request_id=str(row["request_id"]),
                        prompt_id=pid,
                        prompt_text=str(pinfo["prompt_text"]),
                        input_tokens=int(pinfo["input_tokens"]),
                        output_tokens_max=int(row["output_tokens_max"]),
                        generation_mode=gen_mode,
                        scheduled_offset_s=offset_s,
                        integrated_intensity_draw=integrated,
                        task_class=None,
                        split=str(row.get("split", pinfo["split"])),
                        l_bin=pinfo["l_bin"],
                        family=pinfo["family"],
                        prompt_source=pinfo["prompt_source"],
                    )
                else:
                    rec = PromptSpecRecord(
                        request_id=str(row["request_id"]),
                        prompt_id=pid,
                        prompt_text=str(pinfo["prompt_text"]),
                        input_tokens=in_tok,
                        output_tokens_max=out_tok,
                        generation_mode=gen_mode,
                        scheduled_offset_s=offset_s,
                        integrated_intensity_draw=integrated,
                        task_class=str(row.get("task_class", pinfo["task_class"])),
                        split=str(row.get("split", pinfo["split"])),
                    )
                if phase == "WARMUP":
                    warm_by_run.setdefault(run_id, []).append(rec)
                else:
                    meas_by_run.setdefault(run_id, []).append(rec)

    bundles: dict[str, WorkloadBundle] = {}
    all_run_ids = sorted(set(meas_by_run) | set(warm_by_run))
    for run_id in all_run_ids:
        cell_id, model_id, gen_mode = run_meta.get(run_id, (run_id, "", "FIXED_LENGTH"))
        meas_list = meas_by_run.get(run_id, [])
        warm_list = warm_by_run.get(run_id, [])
        if not model_id and (meas_list or warm_list):
            first_pid = (meas_list[0] if meas_list else warm_list[0]).prompt_id
            model_id = str(prompt_map[first_pid]["model_id"])
        bundles[run_id] = WorkloadBundle(
            run_id=run_id,
            model_id=model_id,
            cell_id=cell_id,
            phase="MEASUREMENT",
            generation_mode=gen_mode,
            prompts=tuple(meas_list),
            warmup_prompts=tuple(warm_list),
        )
    return bundles



def load_capacity_measurement_bundles(root: Path) -> dict[str, WorkloadBundle]:
    """Record 1 of 2026-12-07 §9.1-9.2: the labelled capacity bundles of a FINAL-only v4 tree, keyed by the
    DEV source run id ({} when the tree has none).

    The records are built as ``load_workload_bundles_from_dir`` builds a v2-bank bundle; every bundle has
    ``label`` CAPACITY_MEASUREMENT. A row whose label is not that, or whose prompt is not TRAIN in the
    tree's prompt bank, is refused. These bundles are never merged into the run bundles of the tree.
    """
    root = Path(root)
    workloads_dir = root / "workloads"
    if not workloads_dir.is_dir():
        if (root / "workload" / "workloads").is_dir():
            workloads_dir = root / "workload" / "workloads"
        elif (root / "workload").is_dir():
            workloads_dir = root / "workload"
        else:
            workloads_dir = root
    inventory = workloads_dir / CAPACITY_MEASUREMENT_INVENTORY_NAME
    if not os.path.lexists(inventory):
        return {}
    bank: dict[str, dict[str, object]] = {}
    with _open_regular(workloads_dir / _PROMPT_BANK_V2_NAME, "r") as handle:
        for line in handle.read().split("\n"):
            if line.strip():
                row = json.loads(line)
                bank[str(row["prompt_id"])] = row
    run_meta: dict[str, tuple[str, str]] = {}
    sources_dir = workloads_dir / CAPACITY_SOURCES_DIRNAME
    for path in sorted(sources_dir.glob("*.json")) if sources_dir.is_dir() else ():
        for run in expand_runs(_campaign_from_json(json.loads(_read_regular_bytes(path)))):
            run_meta[run.run_id] = (run.cell_id, run.generation_mode.value)
    by_run: dict[str, list[PromptSpecRecord]] = {}
    models: dict[str, str] = {}
    with _open_regular(inventory, "r") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            pid = str(row["prompt_id"])
            prompt = bank.get(pid)
            if row.get("label") != CAPACITY_MEASUREMENT_LABEL:
                raise ValueError(f"capacity measurement row without the {CAPACITY_MEASUREMENT_LABEL} label")
            if prompt is None or prompt.get("split") != "TRAIN" or row.get("split") != "TRAIN":
                raise ValueError(f"capacity measurement prompt {pid!r} is not a TRAIN prompt of the bank")
            run_id = str(row["run_id"])
            if run_id not in run_meta:
                raise ValueError(f"capacity measurement run {run_id!r} is not a run of a source campaign")
            models[run_id] = str(row["model_id"])
            by_run.setdefault(run_id, []).append(
                PromptSpecRecord(
                    request_id=str(row["request_id"]),
                    prompt_id=pid,
                    prompt_text=str(prompt["prompt_text"]),
                    input_tokens=int(prompt["input_tokens"]),
                    output_tokens_max=int(row["output_tokens_max"]),
                    generation_mode=run_meta[run_id][1],
                    scheduled_offset_s=None,
                    integrated_intensity_draw=(
                        float(row["integrated_intensity_draw"])
                        if row.get("integrated_intensity_draw") is not None
                        else None
                    ),
                    task_class=None,
                    split="TRAIN",
                    l_bin=None if prompt.get("l_bin") is None else int(prompt["l_bin"]),
                    family=None,
                    prompt_source=None if prompt.get("prompt_source") is None else str(prompt["prompt_source"]),
                )
            )
    return {
        run_id: WorkloadBundle(
            run_id=run_id,
            model_id=models[run_id],
            cell_id=run_meta[run_id][0],
            phase="MEASUREMENT",
            generation_mode=run_meta[run_id][1],
            prompts=tuple(records),
            label=CAPACITY_MEASUREMENT_LABEL,
        )
        for run_id, records in sorted(by_run.items())
    }


def build_assets(
    config: AssetBuildConfig,
    snapshot_paths: Mapping[str, SnapshotPath],
    destination: Path,
    *,
    dropped_prompt_ids: frozenset[str] = frozenset(),
) -> AssetManifest:
    """Build deterministic offline assets with an atomic no-replace publication.

    A schema 1.2.0 campaign builds the v3 workload from ``config.slice_dir`` (see
    ``_build_assets_v3``); ``dropped_prompt_ids`` names exact-fit and bin prompt ids removed by
    the tokenizer-gate R3 recount. Older schemas take the v1 path unchanged.
    """
    if getattr(config, "campaign", None) is not None and (
        getattr(config.campaign, "schema_version", None) == V3_SCHEMA_VERSION
    ):
        return _build_assets_v3(
            config, snapshot_paths, destination, dropped_prompt_ids=dropped_prompt_ids
        )
    if getattr(config, "campaign", None) is not None and (
        getattr(config.campaign, "schema_version", None) == V4_SCHEMA_VERSION
    ):
        return _build_assets_v4(
            config, snapshot_paths, destination, dropped_prompt_ids=dropped_prompt_ids
        )
    if getattr(config, "slice_dir", None) is not None or dropped_prompt_ids:
        raise ValueError("slice_dir and dropped_prompt_ids apply to schema 1.2.0 campaigns only")
    tokenizers, snapshot_inputs = _validate_inputs(config, snapshot_paths, destination)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    parent_fd = _open_directory(destination.parent)
    staging: Path | None = None
    try:
        staging = Path(
            tempfile.mkdtemp(prefix=f".{destination.name}.staging-", dir=destination.parent)
        )
        staging_identity = staging.lstat()
        prompt_rows = _prompt_rows(config.campaign, tokenizers)
        _write_json(staging / "workloads" / "campaign.json", json.loads(config.campaign.to_json_bytes()))
        _write_json(staging / "workloads" / "prompt-bank.json", prompt_rows)
        for model_id, snapshot in sorted(snapshot_paths.items()):
            retained_root = staging / "snapshots" / model_id
            _retain_snapshot_files(snapshot, retained_root)
            snapshot_inputs[model_id]["retained_root"] = (
                Path("snapshots") / model_id
            ).as_posix()
        snapshot_inventory_digest = _snapshot_inventory_digest(snapshot_inputs)
        tokenizer_receipt = {
            "schema_version": "nvidia-tokenizer-input-receipt-v1",
            "label": config.tokenizer_label,
            "snapshot_inventory_sha256": snapshot_inventory_digest,
            "snapshot_inputs": snapshot_inputs,
        }
        tokenizer_receipt_path = staging / "workloads" / "tokenizer-input-receipt.json"
        _write_json(tokenizer_receipt_path, tokenizer_receipt)
        source_inventory = package_release_sources(
            config.source_root, config.source_allowlist, staging / "source"
        )

        runs = expand_runs(config.campaign)
        counts: dict[str, int] = {}
        run_hashes: dict[str, dict[str, str]] = {"MEASUREMENT": {}, "WARMUP": {}}
        inventory_specs = (
            (
                "MEASUREMENT_CLOSED",
                staging / "workloads" / "measurement-closed-inventory.jsonl",
                "MEASUREMENT",
                False,
            ),
            (
                "MEASUREMENT_OPEN",
                staging / "workloads" / "measurement-open-skeleton.jsonl",
                "MEASUREMENT",
                True,
            ),
            (
                "WARMUP_CLOSED",
                staging / "workloads" / "warmup-closed-inventory.jsonl",
                "WARMUP",
                False,
            ),
            (
                "WARMUP_OPEN",
                staging / "workloads" / "warmup-open-skeleton.jsonl",
                "WARMUP",
                True,
            ),
        )
        for name, path, phase, open_loop in inventory_specs:
            count, hashes = _write_attempts(
                path, runs, prompt_rows, phase=phase, open_loop=open_loop
            )
            counts[name] = count
            run_hashes[phase].update(hashes)

        expected_measurement = (
            369_600
            if config.campaign.schema_version == "1.0.0"
            else sum(r.attempt_budget for r in runs)
        )
        expected_warmup = (
            58_080
            if config.campaign.schema_version == "1.0.0"
            else sum(r.warmup_attempt_ceiling for r in runs)
        )
        if counts["MEASUREMENT_CLOSED"] + counts["MEASUREMENT_OPEN"] != expected_measurement:
            raise ValueError(
                f"measurement inventory does not retain {expected_measurement} attempts"
            )
        if counts["WARMUP_CLOSED"] + counts["WARMUP_OPEN"] != expected_warmup:
            raise ValueError(
                f"warmup inventory does not retain {expected_warmup} potential attempts"
            )

        hashes = _inventory_hashes(staging)
        provenance_kinds = {item["provenance_kind"] for item in snapshot_inputs.values()}
        if len(provenance_kinds) != 1:
            raise ValueError("mixed synthetic and local tokenizer snapshots are unsupported")
        synthetic = provenance_kinds == {"SYNTHETIC_FIXTURE"}
        manifest = {
            "schema_version": "2.0.0",
            "campaign_sha256": hashlib.sha256(config.campaign.to_json_bytes()).hexdigest(),
            "tokenizer_validation": (
                "SYNTHETIC_FIXTURE_ONLY" if synthetic else "LOCAL_TOKENIZER_INPUTS_CHECKED"
            ),
            "tokenizer_label": config.tokenizer_label,
            "full_weights_verified": False,
            "production_main_assets": False,
            "repeated_prompts_within_split": True,
            "tokenizer_input_receipt": {
                "path": tokenizer_receipt_path.relative_to(staging).as_posix(),
                "sha256": _sha256_regular(tokenizer_receipt_path),
                "label": config.tokenizer_label,
                "snapshot_inventory_sha256": snapshot_inventory_digest,
            },
            "prompt_bank_policy": _PROMPT_BANK_POLICY,
            "attempt_counts": counts
            | {"MEASUREMENT": expected_measurement, "WARMUP_POTENTIAL": expected_warmup},
            "run_inventory_sha256": run_hashes,
            "snapshot_inputs": snapshot_inputs,
            "source_inventory": [asdict(item) for item in source_inventory.files],
            "source_inventory_digest": source_inventory.build_code_sha256,
            "lock_inventory": list(source_inventory.lock_files),
            "known_limitations": _KNOWN_LIMITATIONS,
            "files": hashes,
        }
        _write_json(staging / "manifest.json", manifest)
        _publish_staging(staging, destination, parent_fd, staging_identity)
        staging = None
    except Exception:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging)
        raise
    finally:
        os.close(parent_fd)
    return _load_manifest(destination)


# ---- v3 prompt assignment (schema 1.2.0, Paper A slice) ----
_PROMPT_BANK_POLICY_V2 = {
    "version": "nvidia-prompt-bank-v3-p1a",
    "selection": "seeded_prefix_per_family_bin_split",
    "family_mix_isolated": "ALL_NON_EMPTY_EQUAL",
}
_KNOWN_LIMITATIONS_V2 = [
    (
        "Prompts repeat within a run when its attempts exceed a (family, L bin, split) slice "
        "cell; they cycle in the stored seeded-prefix order and never cross splits."
    ),
    "EMPTY (family, L bin) slice cells are never served; see empty_cells.",
    (
        "Prompts dropped by the tokenizer-gate R3 recount are absent from the bank and never "
        "served; see dropped_prompt_ids and dropped_prompts."
    ),
    (
        "Exact-fit FIXED_LENGTH prompts cycle over the first `needed` non-dropped entries of "
        "each (target, split) block."
    ),
    "Tokenizer-input validation is not model-weight, inference, GPU, or rental qualification.",
]
# Ruling R16: the v3 asset manifest schema; verify_assets dispatches on it.
_MANIFEST_SCHEMA_V2 = "2.1.0"
_MANIFEST_FIELDS_V2 = _MANIFEST_FIELDS | frozenset(
    {
        "slice_bindings",
        "prompt_bank_v2_sha256",
        "mix1_weights_sha256",
        "mix2_weights_sha256",
        "tokenizer_equivalent",
        "empty_cells",
        "dropped_prompt_ids",
        # Ruling R25: R3 drops of FINAL prompts, kept apart from TRAIN/SELECTION/WARMUP ids.
        "dropped_prompt_ids_final",
        "dropped_prompts",
        "exact_fit_replacements",
        # Ruling R26 (spec section 2.4): MIX2 cells are BLOCKED_UNTIL_WEIGHTS, not a refusal.
        "mix2_status",
        "mix2_blocked_run_ids",
    }
)
_PROMPT_BANK_V2_NAME = "prompt-bank-v2.jsonl"
_PROMPT_BANK_V2_KEYS = frozenset(
    {
        "prompt_id",
        "prompt_text",
        "input_tokens",
        "l_bin",
        "family",
        "split",
        "prompt_source",
        "output_tokens_max",
        "target_l",
        "source_unit_ids",
        "prompt_sha256",
    }
)
_INVENTORY_SPECS_V2: tuple[tuple[str, str, Literal["MEASUREMENT", "WARMUP"], bool], ...] = (
    ("MEASUREMENT_CLOSED", "measurement-closed-inventory.jsonl", "MEASUREMENT", False),
    ("MEASUREMENT_OPEN", "measurement-open-skeleton.jsonl", "MEASUREMENT", True),
    ("WARMUP_CLOSED", "warmup-closed-inventory.jsonl", "WARMUP", False),
    ("WARMUP_OPEN", "warmup-open-skeleton.jsonl", "WARMUP", True),
)
_MIX2_WEIGHTS_NAME = "mix2-weights.json"
# Ruling R26: mix2_status values. ENABLED: mix2-weights.json is in the slice; NOT_REQUIRED: no
# run needs it; BLOCKED_UNTIL_WEIGHTS: runs need it and it is absent, so they are not built.
MIX2_ENABLED = "ENABLED"
MIX2_NOT_REQUIRED = "NOT_REQUIRED"
MIX2_BLOCKED = "BLOCKED_UNTIL_WEIGHTS"
MIX2_FREEZE_RECORD_HINT = (
    "mix2-weights.json comes only from the MIX2 freeze record (spec section 2.4, ruling R26); "
    "rebuild the assets with it in the slice"
)


def mix2_gate_v2(
    runs: Sequence[RunPlan], weights_present: bool
) -> tuple[str, list[str], tuple[RunPlan, ...]]:
    """Ruling R26: (mix2_status, sorted blocked run ids, the runs that are built)."""
    required = sorted({run.weights_required for run in runs if run.weights_required})
    if any(name != _MIX2_WEIGHTS_NAME for name in required):
        raise ValueError(f"unsupported weights_required {required}")
    if weights_present:
        return MIX2_ENABLED, [], tuple(runs)
    if not required:
        return MIX2_NOT_REQUIRED, [], tuple(runs)
    blocked = sorted(run.run_id for run in runs if run.weights_required)
    return MIX2_BLOCKED, blocked, tuple(run for run in runs if not run.weights_required)
_SLICE_COPY_NAMES = (
    _P1A_NAME,
    _COVERAGE_REPORT_NAME,
    _FIXED_LENGTH_NAME,
    _MIX1_WEIGHTS_NAME,
    _POOL_TEXTS_NAME,
    _SLICE_MANIFEST_NAME,
)
_ISOLATED_FAMILY_MIXES = frozenset({None, "ALL_NON_EMPTY"})
# Ruling R12: output budget per L for prompt bank v2, fixed from the MAIN v3 cell table (max
# output_max_tokens over cells with that input_tokens, merged with the MIX marks) so that every
# phase (pilot included) builds the full seven-bin bank. Pinned against the config by a test.
_V3_OUTPUT_MAX_BY_L = MappingProxyType(
    {32: 16, 64: 1024, 128: 64, 256: 128, 1024: 256, 2048: 512, 4096: 512}
)
# Ruling R4(c) of the tokenizer gate: after R3 drops, a non-EMPTY cell keeps >= 64 prompts in
# every served TRAIN / SELECTION / FINAL split (copied from analysis/workload/slice_p1a.py).
_MIN_PROMPTS = 64
# Ruling R17 (Task 6 review): listed recount / inventory-scan errors per model or scan.
_V2_ERROR_CAP = 50
_TOKENIZER_FILE_NAMES = ("merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json")


@dataclass(frozen=True, slots=True)
class _V3Context:
    """Everything the v3 attempt rows are drawn from (read-only)."""

    bank: Mapping[str, Mapping[str, object]]
    cells: Mapping[tuple[str, int, str], tuple[str, ...]]
    non_empty: Mapping[int, tuple[str, ...]]
    fixed_active: Mapping[tuple[int, str], tuple[str, ...]]
    mix_weights: Mapping[str, Mapping[str, Mapping[str, float]]]
    # Schema 1.3.0 only (defaults leave the v3 rows unchanged): label-free cells are keyed
    # (_LABEL_FREE_KEY, L, split), rows carry no family, and a run named here takes its request
    # sequence from another run of the same campaign (E6 note of 2026-11-15).
    label_free: bool = False
    sequence_source: Mapping[str, RunPlan] = MappingProxyType({})


def _exact_fit_active_v2(
    fixed_length: Mapping[str, object],
    dropped: frozenset[str],
    served_splits: frozenset[str],
) -> tuple[dict[tuple[int, str], tuple[str, ...]], list[dict[str, str | None]]]:
    """Per (target, split): the first ``needed`` entries not dropped, plus the replacement log.

    An exhausted block (fewer than ``needed`` usable entries) raises in a served split; in an
    unserved split it is logged instead (a drop with no replacement has ``prompt_id_used`` None),
    as unserved bin cells are (review N2).
    """
    active: dict[tuple[int, str], tuple[str, ...]] = {}
    replacements: list[dict[str, str | None]] = []
    for l_key, by_split in sorted(fixed_length["targets"].items(), key=lambda kv: int(kv[0])):
        target = int(l_key)
        for split, block in sorted(by_split.items()):
            ids = [_exact_fit_prompt_id(target, split, i) for i in range(len(block["entries"]))]
            needed = block["needed"]
            usable = [i for i in ids if i not in dropped]
            if len(usable) < needed and split in served_splits:
                raise ValueError(
                    f"exact-fit block {target}|{split} exhausted: {len(usable)} usable entries "
                    f"after dropping {len(ids) - len(usable)}, needed {needed}"
                )
            chosen = usable[:needed]
            original = ids[:needed]
            lost = [i for i in original if i in dropped]
            used: list[str | None] = [i for i in chosen if i not in original]
            used.extend([None] * (len(lost) - len(used)))
            replacements.extend(
                {"block": f"{target}|{split}", "prompt_id_dropped": old, "prompt_id_used": new}
                for old, new in zip(lost, used, strict=True)
            )
            active[(target, split)] = tuple(chosen)
    return active, replacements


def _select_natural_eos_v2(
    run: RunPlan, ctx: _V3Context, *, phase: str, split: str
) -> Iterator[tuple[str, int]]:
    """Ruling R5: equal weights over the bin's non-EMPTY families in a seeded cycle."""
    target = run.input_tokens
    families = list(ctx.non_empty.get(target, ()))
    if not families:
        raise ValueError(f"{run.run_id}: L bin {target} has no non-EMPTY slice family")
    random.Random(_seed(run.run_id, phase, "family-cycle")).shuffle(families)
    pointers = dict.fromkeys(families, 0)
    index = 0
    while True:
        family = families[index % len(families)]
        ids = _cell_ids_v2(ctx, family, target, split, run)
        yield ids[pointers[family] % len(ids)], run.output_max_tokens
        pointers[family] += 1
        index += 1


def _select_fixed_length_v2(
    run: RunPlan, ctx: _V3Context, *, split: str
) -> Iterator[tuple[str, int]]:
    """The next active EXACT_FIT entry of the (target, split) block, cycling."""
    ids = ctx.fixed_active.get((run.input_tokens, split))
    if not ids:
        raise ValueError(
            f"{run.run_id}: no exact-fit block for target {run.input_tokens} split {split}"
        )
    index = 0
    while True:
        yield ids[index % len(ids)], run.output_max_tokens
        index += 1


def _select_mix_v2(
    run: RunPlan, ctx: _V3Context, *, phase: str, split: str
) -> Iterator[tuple[str, int]]:
    """Mark uniform over the four MIX marks, family by the mark's frozen weights."""
    weights = ctx.mix_weights.get(run.workload_id)
    if weights is None:
        raise ValueError(f"{run.run_id}: no weights for workload {run.workload_id}")
    mark_rng = random.Random(_seed(run.run_id, phase, "mix-marks"))
    family_rng = random.Random(_seed(run.run_id, phase, "mix-family"))
    pointers: dict[tuple[str, int], int] = {}
    while True:
        target, output = _mark_for(run, mark_rng, _MIX_MARKS_V3)
        mark = weights[f"{target}|{output}"]
        families = sorted(mark)
        family = family_rng.choices(families, weights=[mark[f] for f in families], k=1)[0]
        ids = _cell_ids_v2(ctx, family, target, split, run)
        position = pointers.get((family, target), 0)
        pointers[(family, target)] = position + 1
        yield ids[position % len(ids)], output


def _cell_ids_v2(
    ctx: _V3Context, family: str, target: int, split: str, run: RunPlan
) -> tuple[str, ...]:
    ids = ctx.cells.get((family, target, split))
    if not ids:
        raise ValueError(f"{run.run_id}: slice cell {family}|{target}|{split} is empty or absent")
    return ids


def _selector_v2(
    run: RunPlan, ctx: _V3Context, *, phase: str, split: str
) -> Iterator[tuple[str, int]]:
    if run.input_tokens is not None:
        if run.output_max_tokens is None or run.family_mix not in _ISOLATED_FAMILY_MIXES:
            raise ValueError(f"{run.run_id}: unsupported isolated cell for the v3 workload")
        if run.generation_mode is GenerationMode.FIXED_LENGTH:
            return _select_fixed_length_v2(run, ctx, split=split)
        return _select_natural_eos_v2(run, ctx, phase=phase, split=split)
    if run.workload_id in {"MIX1", "MIX2"} and run.generation_mode is GenerationMode.NATURAL_EOS:
        return _select_mix_v2(run, ctx, phase=phase, split=split)
    raise ValueError(f"{run.run_id}: no v3 prompt rule for this cell")


def _iter_attempt_rows_v2(
    runs: Sequence[RunPlan],
    ctx: _V3Context,
    *,
    phase: Literal["MEASUREMENT", "WARMUP"],
    open_loop: bool,
) -> Iterator[dict[str, object]]:
    """v3 attempt rows: v1 row layout minus task_class/variant_id, plus l_bin/family/source."""
    for run in runs:
        if (run.arrival_mode in _OPEN_MODES) != open_loop:
            continue
        attempts = run.attempt_budget if phase == "MEASUREMENT" else run.warmup_attempt_ceiling
        split = run.split.value if phase == "MEASUREMENT" else "WARMUP"
        source = ctx.sequence_source.get(run.run_id, run)
        make_selector = _selector_v4 if ctx.label_free else _selector_v2
        selector = make_selector(source, ctx, phase=phase, split=split)
        # A run that reuses another run's requests also reuses its warm-up arrivals. Its
        # MEASUREMENT arrivals are the source's too when both runs have the same arrival mode
        # and nominal load (the sampler-off run of pilot v4: the two runs then differ in nothing
        # that is sent or when); otherwise they stay on its own stream (E6: "unit-gamma").
        arrivals_of = (
            source
            if source is not run and (phase == "WARMUP" or reuses_arrival_schedule(run, source))
            else run
        )
        increments = unit_increments(
            arrivals_of.run_id, phase, arrivals_of.arrival_mode, arrivals_of.interarrival_shape
        )
        gamma_measurement = run.arrival_mode is ArrivalMode.GAMMA_RENEWAL and phase == "MEASUREMENT"
        cumulative = 0.0
        for index in range(attempts):
            prompt_id, output_max = next(selector)
            prompt = ctx.bank[prompt_id]
            if prompt["split"] != split:
                raise ValueError(f"{run.run_id}: prompt {prompt_id} crosses into split {split}")
            row: dict[str, object] = {
                "phase": phase,
                "run_id": run.run_id,
                "attempt_index": index,
                "request_id": f"{run.run_id}-{phase.lower()}-{index:05d}",
                "split": split,
                "input_tokens": prompt["input_tokens"],
                "l_bin": prompt["l_bin"],
                "family": prompt["family"],
                "output_tokens_max": output_max,
                "prompt_id": prompt_id,
                "prompt_source": prompt["prompt_source"],
                "arrival_mode": run.arrival_mode.value,
            } if not ctx.label_free else {
                "phase": phase,
                "run_id": run.run_id,
                "attempt_index": index,
                "request_id": f"{run.run_id}-{phase.lower()}-{index:05d}",
                "split": split,
                "input_tokens": prompt["input_tokens"],
                "l_bin": prompt["l_bin"],
                "output_tokens_max": output_max,
                "prompt_id": prompt_id,
                "prompt_source": prompt["prompt_source"],
                "arrival_mode": run.arrival_mode.value,
            }
            if open_loop:
                increment = next(increments)
                cumulative += increment
                if gamma_measurement:
                    row["unit_rate_gamma_increment"] = increment
                    row["interarrival_shape"] = run.interarrival_shape
                else:
                    row["unit_rate_exponential_increment"] = increment
                row["integrated_intensity_draw"] = cumulative
                if run.arrival_mode is ArrivalMode.PERIODIC_POISSON:
                    row["schedule_mapping"] = (
                        "E4_MEASUREMENT_PIECEWISE_0_2_1_0"
                        if phase == "MEASUREMENT"
                        else "E4_WARMUP_STEADY_0_6"
                    )
                else:
                    row["schedule_mapping"] = "RHO_LAMBDA_CAP"
            else:
                row["schedule_mapping"] = (
                    "CLOSED_LOOP_INVENTORY"
                    if run.arrival_mode is ArrivalMode.CLOSED_LOOP
                    else "SEQUENTIAL_INVENTORY"
                )
            yield row


def _write_attempts_v2(
    path: Path,
    runs: Sequence[RunPlan],
    ctx: _V3Context,
    *,
    phase: Literal["MEASUREMENT", "WARMUP"],
    open_loop: bool,
) -> tuple[int, dict[str, str]]:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    run_hashes: dict[str, str] = {}
    with path.open("xb") as handle:
        for run in runs:
            if (run.arrival_mode in _OPEN_MODES) != open_loop:
                continue
            digest = hashlib.sha256()
            for row in _iter_attempt_rows_v2((run,), ctx, phase=phase, open_loop=open_loop):
                encoded = canonical_json_bytes(row)
                handle.write(encoded)
                digest.update(encoded)
                count += 1
            run_hashes[run.run_id] = digest.hexdigest()
    return count, run_hashes


def _prompt_rows_v2(campaign: CampaignConfig, assets: SliceAssets) -> list[dict]:
    rows = build_prompt_bank_v2(assets, output_max_by_l=_V3_OUTPUT_MAX_BY_L)
    for row in rows:
        if row["input_tokens"] + row["output_tokens_max"] > campaign.serving.max_model_len:
            raise ValueError(f"prompt {row['prompt_id']} exceeds max_model_len with its output")
    return rows


def _partition_dropped_v2(
    dropped: frozenset[str], bank: Mapping[str, Mapping[str, object]]
) -> tuple[frozenset[str], frozenset[str]]:
    """Split R3 drops into exact-fit ids and bin (slice) prompt ids; unknown ids raise."""
    unknown = sorted(d for d in dropped if d not in bank)
    if unknown:
        raise ValueError(f"dropped_prompt_ids names unknown prompt ids {unknown[:5]}")
    exact = frozenset(d for d in dropped if bank[d]["prompt_source"] == PROMPT_SOURCE_EXACT_FIT)
    return exact, dropped - exact


def _drop_bin_prompts_v2(
    cells: Mapping[tuple[str, int, str], tuple[str, ...]],
    dropped: frozenset[str],
    served_splits: frozenset[str],
) -> tuple[dict[tuple[str, int, str], tuple[str, ...]], dict[str, int]]:
    """R3 for bin prompts: skip dropped ids in each cell's seeded order; R4(c) floor per cell."""
    kept: dict[tuple[str, int, str], tuple[str, ...]] = {}
    counts: dict[str, int] = {}
    for (family, target, split), ids in sorted(cells.items()):
        remaining = tuple(i for i in ids if i not in dropped)
        key = f"{family}|{target}|{split}"
        if len(remaining) != len(ids):
            counts[key] = len(ids) - len(remaining)
        if split in served_splits:
            floor = 1 if split == "WARMUP" else _MIN_PROMPTS
            if len(remaining) < floor:
                raise ValueError(
                    f"slice cell {key} keeps {len(remaining)} prompts after R3 drops, "
                    f"fewer than {floor}: the tokenizer-gate R4(c) floor applies to every bin "
                    f"of a served split, and split {split} is served"
                )
        kept[(family, target, split)] = remaining
    return kept, counts


def _served_splits_v2(runs: Sequence[RunPlan]) -> frozenset[str]:
    """The runs' measurement splits, plus WARMUP when any run has warm-up attempts."""
    return frozenset(run.split.value for run in runs) | (
        frozenset({"WARMUP"}) if any(run.warmup_attempt_ceiling for run in runs) else frozenset()
    )


def _tokenizer_equivalent_v2(snapshot_inputs: Mapping[str, Mapping[str, object]]) -> bool:
    """R15: tokenizer files present in the snapshots have identical SHA-256 across models."""
    digests = {
        model_id: {
            row["path"]: row["sha256"]
            for row in record["files"]
            if row["path"] in _TOKENIZER_FILE_NAMES
        }
        for model_id, record in snapshot_inputs.items()
    }
    first = next(iter(digests.values()), {})
    if not first or any(value != first for value in digests.values()):
        raise ValueError(
            "schema 1.2.0 serves one prompt bank to every model: retained tokenizer files "
            f"({', '.join(_TOKENIZER_FILE_NAMES)}) must be present and identical across models"
        )
    return True


def _build_assets_v3(
    config: AssetBuildConfig,
    snapshot_paths: Mapping[str, SnapshotPath],
    destination: Path,
    *,
    dropped_prompt_ids: frozenset[str],
) -> AssetManifest:
    """Schema 1.2.0: prompt bank v2 and the four inventories from the Paper A slice.

    Everything that can refuse (inputs, slice files, MIX2 weights, exact-fit exhaustion, every
    attempt's prompt) is checked before the staging directory is created.
    """
    if type(config) is not AssetBuildConfig or config.slice_dir is None:
        raise ValueError("schema 1.2.0 campaigns require AssetBuildConfig.slice_dir")
    if type(dropped_prompt_ids) is not frozenset or not all(
        type(item) is str for item in dropped_prompt_ids
    ):
        raise ValueError("dropped_prompt_ids must be a frozenset of prompt ids")
    slice_dir = Path(config.slice_dir)
    mix2_path = slice_dir / _MIX2_WEIGHTS_NAME
    # Ruling R26: without mix2-weights.json the MIX2 runs are skipped (BLOCKED_UNTIL_WEIGHTS);
    # every later use of ``runs`` (served splits, dry run, inventories, totals) sees only built runs.
    mix2_status, mix2_blocked, runs = mix2_gate_v2(
        expand_runs(config.campaign), mix2_path.is_file()
    )
    tokenizers, snapshot_inputs = _validate_inputs(config, snapshot_paths, destination)
    del tokenizers  # sealed l_tokens are served; the R0-R2 recount is separate (Task 6)
    tokenizer_equivalent = _tokenizer_equivalent_v2(snapshot_inputs)
    assets = load_slice_assets(slice_dir)
    empty = {(family, target) for family, target in assets.coverage["empty"]}
    mix_weights: dict[str, Mapping[str, Mapping[str, float]]] = {
        "MIX1": assets.mix1_weights["marks"]
    }
    mix2_sha256: str | None = None
    if mix2_path.is_file():
        manifest_sha = _sha256_regular(slice_dir / _SLICE_MANIFEST_NAME)
        mix_weights["MIX2"] = _load_mix1_weights(mix2_path, manifest_sha, assets.manifest, empty)[
            "marks"
        ]
        mix2_sha256 = _sha256_regular(mix2_path)
    full_rows = _prompt_rows_v2(config.campaign, assets)
    dropped_exact, dropped_bin = _partition_dropped_v2(
        dropped_prompt_ids, {row["prompt_id"]: row for row in full_rows}
    )
    full_split = {row["prompt_id"]: row["split"] for row in full_rows}
    # Dropped prompts leave the bank; the manifest lists them (dropped_prompt_ids, and the FINAL
    # ones under dropped_prompt_ids_final, ruling R25).
    prompt_rows = [row for row in full_rows if row["prompt_id"] not in dropped_prompt_ids]
    bank = {row["prompt_id"]: row for row in prompt_rows}
    served_splits = _served_splits_v2(runs)
    fixed_active, replacements = _exact_fit_active_v2(
        assets.fixed_length, dropped_exact, served_splits
    )
    cells, dropped_per_cell = _drop_bin_prompts_v2(assets.cells(), dropped_bin, served_splits)
    ctx = _V3Context(
        bank=bank,
        cells=cells,
        non_empty={
            target: tuple(f for f in _SLICE_FAMILIES if (f, target) not in empty)
            for target in _SLICE_L_BINS
        },
        fixed_active=fixed_active,
        mix_weights=mix_weights,
    )
    for phase in ("MEASUREMENT", "WARMUP"):
        for open_loop in (False, True):
            for _row in _iter_attempt_rows_v2(runs, ctx, phase=phase, open_loop=open_loop):
                pass
    copy_names = (*_SLICE_COPY_NAMES, *((_MIX2_WEIGHTS_NAME,) if mix2_sha256 else ()))
    slice_bytes = {name: _read_regular_bytes(slice_dir / name) for name in copy_names}

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    parent_fd = _open_directory(destination.parent)
    staging: Path | None = None
    try:
        staging = Path(
            tempfile.mkdtemp(prefix=f".{destination.name}.staging-", dir=destination.parent)
        )
        staging_identity = staging.lstat()
        workloads = staging / "workloads"
        _write_json(workloads / "campaign.json", json.loads(config.campaign.to_json_bytes()))
        bank_path = workloads / _PROMPT_BANK_V2_NAME
        with bank_path.open("xb") as handle:
            for row in prompt_rows:
                handle.write(canonical_json_bytes(row))
        (workloads / "slice").mkdir()
        for name, contents in slice_bytes.items():
            with (workloads / "slice" / name).open("xb") as handle:
                handle.write(contents)
        for model_id, snapshot in sorted(snapshot_paths.items()):
            _retain_snapshot_files(snapshot, staging / "snapshots" / model_id)
            snapshot_inputs[model_id]["retained_root"] = (Path("snapshots") / model_id).as_posix()
        snapshot_inventory_digest = _snapshot_inventory_digest(snapshot_inputs)
        tokenizer_receipt_path = workloads / "tokenizer-input-receipt.json"
        _write_json(
            tokenizer_receipt_path,
            {
                "schema_version": "nvidia-tokenizer-input-receipt-v1",
                "label": config.tokenizer_label,
                "snapshot_inventory_sha256": snapshot_inventory_digest,
                "snapshot_inputs": snapshot_inputs,
            },
        )
        source_inventory = package_release_sources(
            config.source_root, config.source_allowlist, staging / "source"
        )
        counts: dict[str, int] = {}
        run_hashes: dict[str, dict[str, str]] = {"MEASUREMENT": {}, "WARMUP": {}}
        for name, filename, phase, open_loop in _INVENTORY_SPECS_V2:
            count, hashes = _write_attempts_v2(
                workloads / filename, runs, ctx, phase=phase, open_loop=open_loop
            )
            counts[name] = count
            run_hashes[phase].update(hashes)
        expected_measurement = sum(run.attempt_budget for run in runs)
        expected_warmup = sum(run.warmup_attempt_ceiling for run in runs)
        if counts["MEASUREMENT_CLOSED"] + counts["MEASUREMENT_OPEN"] != expected_measurement:
            raise ValueError(f"measurement inventory does not retain {expected_measurement} attempts")
        if counts["WARMUP_CLOSED"] + counts["WARMUP_OPEN"] != expected_warmup:
            raise ValueError(f"warmup inventory does not retain {expected_warmup} potential attempts")

        provenance_kinds = {item["provenance_kind"] for item in snapshot_inputs.values()}
        if len(provenance_kinds) != 1:
            raise ValueError("mixed synthetic and local tokenizer snapshots are unsupported")
        synthetic = provenance_kinds == {"SYNTHETIC_FIXTURE"}
        manifest = {
            "schema_version": _MANIFEST_SCHEMA_V2,
            "campaign_sha256": hashlib.sha256(config.campaign.to_json_bytes()).hexdigest(),
            "tokenizer_validation": (
                "SYNTHETIC_FIXTURE_ONLY" if synthetic else "LOCAL_TOKENIZER_INPUTS_CHECKED"
            ),
            "tokenizer_label": config.tokenizer_label,
            "full_weights_verified": False,
            "production_main_assets": False,
            "repeated_prompts_within_split": True,
            "tokenizer_input_receipt": {
                "path": tokenizer_receipt_path.relative_to(staging).as_posix(),
                "sha256": _sha256_regular(tokenizer_receipt_path),
                "label": config.tokenizer_label,
                "snapshot_inventory_sha256": snapshot_inventory_digest,
            },
            "prompt_bank_policy": _PROMPT_BANK_POLICY_V2,
            "prompt_bank_v2_sha256": prompt_bank_v2_sha256(prompt_rows),
            "slice_bindings": dict(assets.manifest["bindings"])
            | {"slice_manifest_sha256": _sha256_regular(slice_dir / _SLICE_MANIFEST_NAME)},
            "mix1_weights_sha256": _sha256_regular(slice_dir / _MIX1_WEIGHTS_NAME),
            "mix2_weights_sha256": mix2_sha256,
            "mix2_status": mix2_status,
            "mix2_blocked_run_ids": mix2_blocked,
            "empty_cells": [list(item) for item in assets.coverage["empty"]],
            "tokenizer_equivalent": tokenizer_equivalent,
            "dropped_prompt_ids": sorted(
                d for d in dropped_prompt_ids if full_split[d] != "FINAL"
            ),
            "dropped_prompt_ids_final": sorted(
                d for d in dropped_prompt_ids if full_split[d] == "FINAL"
            ),
            "dropped_prompts": dropped_per_cell,
            "exact_fit_replacements": replacements,
            "attempt_counts": counts
            | {"MEASUREMENT": expected_measurement, "WARMUP_POTENTIAL": expected_warmup},
            "run_inventory_sha256": run_hashes,
            "snapshot_inputs": snapshot_inputs,
            "source_inventory": [asdict(item) for item in source_inventory.files],
            "source_inventory_digest": source_inventory.build_code_sha256,
            "lock_inventory": list(source_inventory.lock_files),
            "known_limitations": _KNOWN_LIMITATIONS_V2,
            "files": _inventory_hashes(staging),
        }
        _write_json(staging / "manifest.json", manifest)
        _publish_staging(staging, destination, parent_fd, staging_identity)
        staging = None
    except Exception:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging)
        raise
    finally:
        os.close(parent_fd)
    return _load_manifest(destination)


# ---- v3 asset verification (manifest schema 2.1.0) ----


def _v2_step(errors: list[str], label: str, function, *args):
    """Run one verifier step; record (never raise) its failure so later checks still run (N1)."""
    try:
        return function(*args)
    except Exception as error:  # noqa: BLE001 - untrusted verifier must report, not crash
        errors.append(f"{label}: {type(error).__name__}: {error}")
        return None


def _check_manifest_header_v2(raw: Mapping[str, object], errors: list[str]) -> None:
    errors.extend(manifest_field_set_errors(raw))  # dispatched on schema 2.1.0
    if raw.get("full_weights_verified") is not False:
        errors.append("Task2 must never claim full model weights verified")
    if raw.get("production_main_assets") is not False:
        errors.append("Task2 assets must remain non-production until later gates")
    if raw.get("repeated_prompts_within_split") is not True:
        errors.append("repeated prompt policy must remain true")
    if raw.get("prompt_bank_policy") != _PROMPT_BANK_POLICY_V2:
        errors.append("prompt bank policy is not the v3 prompt bank v2 policy")
    if raw.get("known_limitations") != _KNOWN_LIMITATIONS_V2:
        errors.append("known limitations metadata mismatch")
    for key in ("dropped_prompt_ids", "dropped_prompt_ids_final"):
        dropped = raw.get(key)
        if (
            not isinstance(dropped, list)
            or not all(type(item) is str for item in dropped)
            or dropped != sorted(set(dropped))
        ):
            errors.append(f"{key} must be a sorted list of unique prompt ids")


def _load_campaign_v2(root: Path, raw: Mapping[str, object], errors: list[str]) -> CampaignConfig:
    campaign_bytes = _read_regular_bytes(root / "workloads" / "campaign.json")
    campaign = _campaign_from_json(json.loads(campaign_bytes))
    if campaign_bytes != campaign.to_json_bytes():
        errors.append("campaign is not canonical")
    if hashlib.sha256(campaign_bytes).hexdigest() != raw.get("campaign_sha256"):
        errors.append("campaign checksum provenance mismatch")
    if campaign.schema_version != V3_SCHEMA_VERSION:
        errors.append(
            f"v2 assets require a schema {V3_SCHEMA_VERSION} campaign, "
            f"found {campaign.schema_version}"
        )
    return campaign


def _read_bank_v2(root: Path, raw: Mapping[str, object], errors: list[str]) -> list[dict]:
    """Re-read prompt-bank-v2.jsonl: recomputed sha256, canonical lines, sorted unique ids."""
    data = _read_regular_bytes(root / "workloads" / _PROMPT_BANK_V2_NAME)
    if hashlib.sha256(data).hexdigest() != raw.get("prompt_bank_v2_sha256"):
        errors.append(
            f"prompt_bank_v2_sha256 does not match workloads/{_PROMPT_BANK_V2_NAME}"
        )
    rows: list[dict] = []
    for number, line in enumerate(data.decode("utf-8").splitlines(keepends=True), start=1):
        row = json.loads(line)
        if not isinstance(row, dict) or set(row) != _PROMPT_BANK_V2_KEYS:
            raise ValueError(f"{_PROMPT_BANK_V2_NAME} line {number}: bank row schema mismatch")
        if line.encode("utf-8") != canonical_json_bytes(row):
            errors.append(f"{_PROMPT_BANK_V2_NAME} line {number}: not canonical JSON")
        rows.append(row)
    ids = [row["prompt_id"] for row in rows]
    if ids != sorted(set(ids)):
        errors.append(f"{_PROMPT_BANK_V2_NAME}: prompt ids are not sorted and unique")
    return rows


def _check_bank_rows_v2(
    rows: Sequence[Mapping[str, object]], campaign: CampaignConfig | None, errors: list[str]
) -> None:
    """Every bank row: slice rows inside their L bin (inclusive), exact-fit rows exactly target_l."""
    for row in rows:
        prompt_id = row["prompt_id"]
        tokens, l_bin = row["input_tokens"], row["l_bin"]
        if type(prompt_id) is not str or "VAULT" in prompt_id:
            errors.append(f"VAULT or malformed prompt id {prompt_id!r} in the prompt bank")
            continue
        if row["split"] not in _SPLITS:
            errors.append(f"prompt {prompt_id}: unknown split {row['split']!r}")
        if not _strict_int(tokens) or not _strict_int(l_bin) or l_bin not in _SLICE_L_BINS:
            errors.append(f"prompt {prompt_id}: input_tokens/l_bin are not a slice L bin count")
            continue
        text = row["prompt_text"]
        if type(text) is not str or row["prompt_sha256"] != hashlib.sha256(
            text.encode("utf-8")
        ).hexdigest():
            errors.append(f"prompt {prompt_id}: prompt_sha256 does not match prompt_text")
        if row["prompt_source"] == PROMPT_SOURCE_SLICE:
            lo, hi = _SLICE_L_BINS[l_bin]
            if not lo <= tokens <= hi:
                errors.append(
                    f"prompt {prompt_id}: input_tokens {tokens} outside the bin [{lo}, {hi}] "
                    f"of L = {l_bin}"
                )
            if row["family"] not in _SLICE_FAMILIES or row["target_l"] is not None:
                errors.append(f"prompt {prompt_id}: slice row family/target_l malformed")
        elif row["prompt_source"] == PROMPT_SOURCE_EXACT_FIT:
            if tokens != row["target_l"] or l_bin != row["target_l"]:
                errors.append(
                    f"prompt {prompt_id}: exact-fit input_tokens {tokens} (l_bin {l_bin}) "
                    f"!= target_l {row['target_l']}"
                )
            if row["family"] is not None:
                errors.append(f"prompt {prompt_id}: exact-fit row carries a family")
        else:
            errors.append(f"prompt {prompt_id}: unknown prompt_source {row['prompt_source']!r}")
        if row["output_tokens_max"] != _V3_OUTPUT_MAX_BY_L[l_bin]:
            errors.append(f"prompt {prompt_id}: output_tokens_max is not the R12 value")
        if campaign is not None and (
            _strict_int(row["output_tokens_max"])
            and tokens + row["output_tokens_max"] > campaign.serving.max_model_len
        ):
            errors.append(f"prompt {prompt_id}: exceeds max_model_len with its output")


def _check_slice_bindings_v2(root: Path, raw: Mapping[str, object], errors: list[str]) -> None:
    """Manifest bindings against the copied slice files.

    ``slice_bindings.slice_manifest_sha256`` <-> slice/slice-manifest.json;
    ``slice_bindings.p1a_sha256`` <-> slice/P1A.json; the other three ``slice_bindings`` keys
    (pool_manifest, labels, clusters) <-> the copied slice manifest's own ``bindings``;
    ``mix1_weights_sha256`` <-> slice/mix1-weights.json; ``mix2_weights_sha256`` <->
    slice/mix2-weights.json (null exactly when absent). coverage-report.json, fixed-length.json
    and pool-texts.jsonl have no binding key: they are bound by ``files`` and by the bank rebuild.
    """
    slice_dir = root / "workloads" / "slice"
    present = {path.name for path in _walk_regular_files(slice_dir)}
    expected = set(_SLICE_COPY_NAMES) | ({_MIX2_WEIGHTS_NAME} & present)
    if present != expected:
        errors.append(
            f"workloads/slice holds {sorted(present)}, expected {sorted(expected)}"
        )
    bindings = raw.get("slice_bindings")
    if not isinstance(bindings, dict) or set(bindings) != {
        *_SLICE_BINDING_KEYS,
        "slice_manifest_sha256",
    }:
        errors.append("slice_bindings schema mismatch")
        bindings = {}
    manifest_path = slice_dir / _SLICE_MANIFEST_NAME
    if bindings.get("slice_manifest_sha256") != _sha256_regular(manifest_path):
        errors.append(
            f"slice_bindings.slice_manifest_sha256 does not match workloads/slice/"
            f"{_SLICE_MANIFEST_NAME}"
        )
    if bindings.get("p1a_sha256") != _sha256_regular(slice_dir / _P1A_NAME):
        errors.append(f"slice_bindings.p1a_sha256 does not match workloads/slice/{_P1A_NAME}")
    copied = _read_json(manifest_path)
    copied_bindings = copied.get("bindings") if isinstance(copied, dict) else None
    if not isinstance(copied_bindings, dict) or any(
        bindings.get(key) != copied_bindings.get(key) for key in _SLICE_BINDING_KEYS
    ):
        errors.append(
            f"slice_bindings differ from the bindings of workloads/slice/{_SLICE_MANIFEST_NAME}"
        )
    if raw.get("mix1_weights_sha256") != _sha256_regular(slice_dir / _MIX1_WEIGHTS_NAME):
        errors.append(
            f"mix1_weights_sha256 does not match workloads/slice/{_MIX1_WEIGHTS_NAME}"
        )
    mix2_path = slice_dir / _MIX2_WEIGHTS_NAME
    expected_mix2 = _sha256_regular(mix2_path) if _MIX2_WEIGHTS_NAME in present else None
    if raw.get("mix2_weights_sha256") != expected_mix2:
        errors.append(
            "mix2_weights_sha256 must be null without workloads/slice/mix2-weights.json and "
            "its sha256 with it"
        )


def _rebuild_context_v2(
    root: Path,
    raw: Mapping[str, object],
    campaign: CampaignConfig,
    bank_rows: Sequence[Mapping[str, object]] | None,
    errors: list[str],
    runs: Sequence[RunPlan],
) -> _V3Context:
    """Rebuild the bank and the assignment context from the copied slice files and the drops.

    ``runs`` are the built runs (ruling R26: BLOCKED_UNTIL_WEIGHTS MIX2 runs filtered out).
    """
    slice_dir = root / "workloads" / "slice"
    assets = load_slice_assets(slice_dir)
    empty = [list(item) for item in assets.coverage["empty"]]
    if raw.get("empty_cells") != empty:
        errors.append("empty_cells differ from the copied coverage report")
    full_rows = _prompt_rows_v2(campaign, assets)
    full_bank = {row["prompt_id"]: row for row in full_rows}
    dropped_raw = raw.get("dropped_prompt_ids")
    dropped_final_raw = raw.get("dropped_prompt_ids_final")
    non_final = frozenset(dropped_raw) if isinstance(dropped_raw, list) else frozenset()
    final = frozenset(dropped_final_raw) if isinstance(dropped_final_raw, list) else frozenset()
    dropped = non_final | final
    dropped_exact, dropped_bin = _partition_dropped_v2(dropped, full_bank)
    misfiled = sorted(
        [d for d in non_final if full_bank[d]["split"] == "FINAL"]
        + [d for d in final if full_bank[d]["split"] != "FINAL"]
    )
    if misfiled:
        errors.append(
            "dropped_prompt_ids_final must hold exactly the FINAL drops (ruling R25): "
            f"{len(misfiled)} misfiled ids"
        )
    rebuilt = [row for row in full_rows if row["prompt_id"] not in dropped]
    if bank_rows is not None:
        on_disk = {row["prompt_id"] for row in bank_rows}
        leaked = sorted(dropped & on_disk)
        if leaked:
            errors.append(f"dropped prompt ids present in the prompt bank: {leaked[:5]}")
        differing = sorted(
            {row["prompt_id"] for row in rebuilt}.symmetric_difference(on_disk)
            | {
                row["prompt_id"]
                for row, disk in zip(rebuilt, bank_rows, strict=False)
                if row != disk
            }
        )
        if len(rebuilt) != len(bank_rows) or differing:
            errors.append(
                "prompt bank v2 differs from the bank rebuilt from the copied slice files: "
                f"{differing[:5]}"
            )
    served = _served_splits_v2(runs)
    fixed_active, replacements = _exact_fit_active_v2(assets.fixed_length, dropped_exact, served)
    if raw.get("exact_fit_replacements") != replacements:
        errors.append("exact_fit_replacements are not re-derived from dropped_prompt_ids")
    cells, dropped_per_cell = _drop_bin_prompts_v2(assets.cells(), dropped_bin, served)
    if raw.get("dropped_prompts") != dropped_per_cell:
        errors.append("dropped_prompts are not re-derived from dropped_prompt_ids")
    empty_pairs = {(family, target) for family, target in assets.coverage["empty"]}
    mix_weights: dict[str, Mapping[str, Mapping[str, float]]] = {
        "MIX1": assets.mix1_weights["marks"]
    }
    mix2_path = slice_dir / _MIX2_WEIGHTS_NAME
    if mix2_path.is_file():
        mix_weights["MIX2"] = _load_mix1_weights(
            mix2_path, _sha256_regular(slice_dir / _SLICE_MANIFEST_NAME), assets.manifest, empty_pairs
        )["marks"]
    bank_source = bank_rows if bank_rows is not None else rebuilt
    return _V3Context(
        bank={row["prompt_id"]: row for row in bank_source},
        cells=cells,
        non_empty={
            target: tuple(f for f in _SLICE_FAMILIES if (f, target) not in empty_pairs)
            for target in _SLICE_L_BINS
        },
        fixed_active=fixed_active,
        mix_weights=mix_weights,
    )


def _check_mix2_gate_v2(
    root: Path, raw: Mapping[str, object], campaign: CampaignConfig, errors: list[str]
) -> tuple[RunPlan, ...]:
    """Ruling R26: re-derive mix2_status / mix2_blocked_run_ids; return the built runs."""
    weights_present = (root / "workloads" / "slice" / _MIX2_WEIGHTS_NAME).is_file()
    status, blocked, runs = mix2_gate_v2(expand_runs(campaign), weights_present)
    if raw.get("mix2_status") != status:
        errors.append(
            f"mix2_status {raw.get('mix2_status')!r} is not the re-derived {status!r}"
        )
    if raw.get("mix2_blocked_run_ids") != blocked:
        errors.append("mix2_blocked_run_ids are not re-derived from the campaign and the slice")
    return runs


def _recount_bank_v2(
    rows: Sequence[Mapping[str, object]],
    tokenizers: Mapping[str, ChatTokenizer],
    errors: list[str],
) -> None:
    """Every bank row recounted with every model's tokenizer must equal its input_tokens.

    At most ``_V2_ERROR_CAP`` mismatches are listed per model, then one summary error (R17).
    """
    for model_id, tokenizer in sorted(tokenizers.items()):
        mismatches = 0
        for row in rows:
            observed = count_chat_input_tokens(tokenizer, row["prompt_text"])
            if observed != row["input_tokens"]:
                mismatches += 1
                if mismatches <= _V2_ERROR_CAP:
                    errors.append(
                        f"token recount mismatch for {row['prompt_id']} with the {model_id} "
                        f"tokenizer: bank input_tokens {row['input_tokens']}, recounted {observed}"
                    )
        if mismatches > _V2_ERROR_CAP:
            errors.append(
                f"token recount: {mismatches} mismatches with the {model_id} tokenizer, "
                f"first {_V2_ERROR_CAP} listed"
            )


def _scan_inventories_v2(
    root: Path,
    runs: Sequence[RunPlan],
    bank: Mapping[str, Mapping[str, object]],
    errors: list[str],
) -> None:
    """No vault id; every row's prompt belongs to the run's split (WARMUP rows: WARMUP only).

    At most ``_V2_ERROR_CAP`` scan errors are listed, then one summary error (R17).
    """
    found: list[str] = []
    _scan_inventory_rows_v2(root, runs, bank, found)
    errors.extend(found[:_V2_ERROR_CAP])
    if len(found) > _V2_ERROR_CAP:
        errors.append(f"inventory scan: {len(found)} errors, first {_V2_ERROR_CAP} listed")


def _scan_inventory_rows_v2(
    root: Path,
    runs: Sequence[RunPlan],
    bank: Mapping[str, Mapping[str, object]],
    errors: list[str],
) -> None:
    split_of_run = {run.run_id: run.split.value for run in runs}
    for _name, filename, phase, _open_loop in _INVENTORY_SPECS_V2:
        with _open_regular(root / "workloads" / filename, "r") as handle:
            for number, line in enumerate(handle, start=1):
                row = json.loads(line)
                prompt_id, run_id = row.get("prompt_id"), row.get("run_id")
                where = f"{filename} line {number}"
                if type(prompt_id) is not str or "VAULT" in prompt_id:
                    errors.append(f"VAULT or malformed prompt id {prompt_id!r} at {where}")
                    continue
                if run_id not in split_of_run:
                    errors.append(f"{where}: unknown run {run_id!r}")
                    continue
                expected = "WARMUP" if phase == "WARMUP" else split_of_run[run_id]
                actual = bank[prompt_id]["split"] if prompt_id in bank else None
                if actual is None:
                    errors.append(f"{where}: prompt {prompt_id} is not in the prompt bank")
                elif actual != expected or row.get("split") != expected:
                    errors.append(
                        f"split leak: {where} of run {run_id} ({phase}, split {expected}) "
                        f"serves prompt {prompt_id} of split {actual} (row split "
                        f"{row.get('split')})"
                    )


def _replay_rows_v2(path: Path, expected: Iterator[dict[str, object]]) -> tuple[int, dict[str, str]]:
    """Byte-identical replay of one v3 inventory against the regenerated rows."""
    digests: dict[str, hashlib._Hash] = {}
    count = 0
    with _open_regular(path, "r") as handle:
        for expected_row in expected:
            line = handle.readline()
            if not line:
                raise ValueError(f"semantic replay missing row in {path.name}")
            actual = json.loads(line)
            if actual != expected_row or line.encode("utf-8") != canonical_json_bytes(actual):
                raise ValueError(
                    f"semantic replay row mismatch in {path.name} at {expected_row['request_id']}"
                )
            digests.setdefault(expected_row["run_id"], hashlib.sha256()).update(
                line.encode("utf-8")
            )
            count += 1
        if handle.readline():
            raise ValueError(f"semantic replay found extra row in {path.name}")
    return count, {run_id: digest.hexdigest() for run_id, digest in digests.items()}


def _replay_inventories_v2(
    root: Path,
    raw: Mapping[str, object],
    runs: Sequence[RunPlan],
    ctx: _V3Context,
    errors: list[str],
) -> None:
    counts: dict[str, int] = {}
    hashes: dict[str, dict[str, str]] = {"MEASUREMENT": {}, "WARMUP": {}}
    complete = True
    for name, filename, phase, open_loop in _INVENTORY_SPECS_V2:
        result = _v2_step(
            errors,
            f"semantic replay of {filename} failed",
            _replay_rows_v2,
            root / "workloads" / filename,
            _iter_attempt_rows_v2(runs, ctx, phase=phase, open_loop=open_loop),
        )
        if result is None:
            complete = False
            continue
        counts[name] = result[0]
        hashes[phase].update(result[1])
    if not complete:
        return
    expected_measurement = sum(run.attempt_budget for run in runs)
    expected_warmup = sum(run.warmup_attempt_ceiling for run in runs)
    if raw.get("attempt_counts") != counts | {
        "MEASUREMENT": expected_measurement,
        "WARMUP_POTENTIAL": expected_warmup,
    }:
        errors.append("semantic replay attempt counts mismatch")
    if counts["MEASUREMENT_CLOSED"] + counts["MEASUREMENT_OPEN"] != expected_measurement:
        errors.append("semantic replay measurement total mismatch")
    if counts["WARMUP_CLOSED"] + counts["WARMUP_OPEN"] != expected_warmup:
        errors.append("semantic replay warmup total mismatch")
    if hashes != raw.get("run_inventory_sha256"):
        errors.append("semantic replay per-run hashes mismatch")


def _verify_assets_v2(
    root: Path,
    raw: Mapping[str, object],
    synthetic_tokenizers: Mapping[str, ChatTokenizer] | None,
    errors: list[str],
) -> None:
    """Manifest schema 2.1.0 (v3 assets): every check runs and every failure is collected.

    Token recounts use the retained snapshot tokenizers, or the injected
    ``synthetic_tokenizers`` for synthetic fixtures (the same hook as the v1 verifier).
    """
    _check_manifest_header_v2(raw, errors)
    _v2_step(errors, "file inventory", _verify_file_inventory, root, raw.get("files"), errors)
    campaign = _v2_step(errors, "campaign", _load_campaign_v2, root, raw, errors)
    bank_rows = _v2_step(errors, "prompt bank v2", _read_bank_v2, root, raw, errors)
    if bank_rows is not None:
        _check_bank_rows_v2(bank_rows, campaign, errors)
    _v2_step(errors, "slice bindings", _check_slice_bindings_v2, root, raw, errors)
    ctx = None
    runs: tuple[RunPlan, ...] | None = None
    if campaign is not None:
        runs = _v2_step(errors, "MIX2 gate", _check_mix2_gate_v2, root, raw, campaign, errors)
    if campaign is not None and runs is not None:
        ctx = _v2_step(
            errors,
            "slice rebuild",
            _rebuild_context_v2,
            root,
            raw,
            campaign,
            bank_rows,
            errors,
            runs,
        )
        tokenizers = _v2_step(
            errors,
            "retained snapshots",
            _validate_retained_snapshots,
            root,
            raw,
            campaign,
            synthetic_tokenizers,
        )
        if tokenizers is not None and bank_rows is not None:
            _v2_step(errors, "token recount", _recount_bank_v2, bank_rows, tokenizers, errors)
    equivalent = _v2_step(
        errors, "tokenizer equivalence", _tokenizer_equivalent_v2, raw.get("snapshot_inputs")
    )
    if raw.get("tokenizer_equivalent") is not equivalent:
        errors.append("tokenizer_equivalent is not re-derived from the retained snapshot digests")
    _v2_step(errors, "tokenizer input receipt", _verify_tokenizer_receipt, root, raw)
    _v2_step(errors, "source inventory", _verify_source_inventory, root, raw, errors)
    if campaign is not None and runs is not None:
        bank = (
            {row["prompt_id"]: row for row in bank_rows}
            if bank_rows is not None
            else (dict(ctx.bank) if ctx is not None else {})
        )
        if bank:
            _v2_step(errors, "inventory scan", _scan_inventories_v2, root, runs, bank, errors)
        if ctx is not None:
            _replay_inventories_v2(root, raw, runs, ctx, errors)


# ---- end v3 prompt assignment ----


def verify_assets(
    manifest: AssetManifest,
    *,
    synthetic_tokenizers: Mapping[str, ChatTokenizer] | None = None,
    snapshot_paths: Mapping[str, SnapshotPath] | None = None,
) -> VerificationReport:
    """Independently re-hash and semantically replay one untrusted asset tree."""
    errors: list[str] = []
    try:
        synthetic_tokenizers = _resolve_synthetic_tokenizers(
            synthetic_tokenizers, snapshot_paths, errors
        )
        loaded = _load_manifest(manifest.root)
        if loaded.manifest_sha256 != manifest.manifest_sha256:
            errors.append("root manifest descriptor hash mismatch")
        if loaded != manifest:
            errors.append("manifest object does not match on-disk manifest")
        raw = _read_json(manifest.root / "manifest.json")
        if isinstance(raw, dict) and raw.get("schema_version") == _MANIFEST_SCHEMA_V2:
            _verify_assets_v2(manifest.root, raw, synthetic_tokenizers, errors)
            return VerificationReport(not errors, tuple(errors))
        if isinstance(raw, dict) and raw.get("schema_version") == _MANIFEST_SCHEMA_V4:
            _verify_assets_v4(manifest.root, raw, synthetic_tokenizers, errors)
            return VerificationReport(not errors, tuple(errors))
        if set(raw) != _MANIFEST_FIELDS or raw.get("schema_version") != "2.0.0":
            errors.append("manifest schema mismatch")
        if raw.get("full_weights_verified") is not False:
            errors.append("Task2 must never claim full model weights verified")
        if raw.get("production_main_assets") is not False:
            errors.append("Task2 assets must remain non-production until later gates")
        if raw.get("repeated_prompts_within_split") is not True:
            errors.append("repeated prompt policy must remain true")
        if raw.get("prompt_bank_policy") != _PROMPT_BANK_POLICY:
            errors.append("prompt bank policy is not the locked Task2 policy")
        if raw.get("known_limitations") != _KNOWN_LIMITATIONS:
            errors.append("known limitations metadata mismatch")
        _verify_file_inventory(manifest.root, raw.get("files"), errors)

        campaign_bytes = _read_regular_bytes(manifest.root / "workloads" / "campaign.json")
        campaign_raw = json.loads(campaign_bytes)
        campaign = _campaign_from_json(campaign_raw)
        if campaign_bytes != campaign.to_json_bytes():
            errors.append("campaign is not canonical")
        if hashlib.sha256(campaign_bytes).hexdigest() != raw.get("campaign_sha256"):
            errors.append("campaign checksum provenance mismatch")

        prompts = _read_json(manifest.root / "workloads" / "prompt-bank.json")
        if not isinstance(prompts, list):
            raise TypeError("prompt bank must be a list")
        _validate_prompt_rows(prompts, campaign)
        tokenizers = _validate_retained_snapshots(
            manifest.root, raw, campaign, synthetic_tokenizers
        )
        _verify_prompt_token_counts(prompts, tokenizers)
        _verify_tokenizer_receipt(manifest.root, raw)
        _verify_source_inventory(manifest.root, raw, errors)
        runs = expand_runs(campaign)
        replay_specs = (
            (manifest.measurement_closed_path, "MEASUREMENT", False),
            (manifest.measurement_open_path, "MEASUREMENT", True),
            (manifest.warmup_closed_path, "WARMUP", False),
            (manifest.warmup_open_path, "WARMUP", True),
        )
        replay_counts: dict[str, int] = {}
        replay_hashes: dict[str, dict[str, str]] = {"MEASUREMENT": {}, "WARMUP": {}}
        for path, phase, open_loop in replay_specs:
            count, hashes = _replay_inventory(
                path, runs, prompts, phase=phase, open_loop=open_loop
            )
            replay_counts[f"{phase}_{'OPEN' if open_loop else 'CLOSED'}"] = count
            replay_hashes[phase].update(hashes)
        if replay_counts != {
            key: raw["attempt_counts"][key]
            for key in (
                "MEASUREMENT_CLOSED",
                "MEASUREMENT_OPEN",
                "WARMUP_CLOSED",
                "WARMUP_OPEN",
            )
        }:
            errors.append("semantic replay attempt counts mismatch")
        expected_measurement = (
            369_600
            if campaign.schema_version == "1.0.0"
            else sum(r.attempt_budget for r in runs)
        )
        expected_warmup = (
            58_080
            if campaign.schema_version == "1.0.0"
            else sum(r.warmup_attempt_ceiling for r in runs)
        )
        if replay_counts["MEASUREMENT_CLOSED"] + replay_counts["MEASUREMENT_OPEN"] != expected_measurement:
            errors.append("semantic replay measurement total mismatch")
        if replay_counts["WARMUP_CLOSED"] + replay_counts["WARMUP_OPEN"] != expected_warmup:
            errors.append("semantic replay warmup total mismatch")
        if replay_hashes != raw.get("run_inventory_sha256"):
            errors.append("semantic replay per-run hashes mismatch")
    except Exception as error:  # noqa: BLE001 - untrusted verifier must report, not crash
        errors.append(f"semantic replay verification failed: {type(error).__name__}: {error}")
    return VerificationReport(not errors, tuple(errors))


def freeze_schedules(
    manifest: AssetManifest,
    lambda_caps: Mapping[str, float],
    destination: Path,
    *,
    synthetic_tokenizers: Mapping[str, ChatTokenizer] | None = None,
    snapshot_paths: Mapping[str, SnapshotPath] | None = None,
) -> ScheduleManifest:
    """Map frozen unit-intensity draws to absolute offsets after calibration."""
    verification = verify_assets(
        manifest,
        synthetic_tokenizers=synthetic_tokenizers,
        snapshot_paths=snapshot_paths,
    )
    if not verification.ok:
        raise ValueError("asset verification must pass before schedule freeze")
    campaign = _campaign_from_json(_read_json(manifest.campaign_path))
    model_ids = {model.model_id for model in campaign.models}
    active_model_ids = {run.model_id for run in expand_runs(campaign)}
    required_models = model_ids if campaign.schema_version == "1.0.0" else active_model_ids
    if (
        not isinstance(lambda_caps, Mapping)
        or not required_models.issubset(set(lambda_caps))
        or not set(lambda_caps).issubset(model_ids)
        or any(not _finite_positive(value) for value in lambda_caps.values())
    ):
        raise ValueError("lambda_caps must define one finite positive value per model")
    destination = Path(destination)
    if os.path.lexists(destination):
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    parent_fd = _open_directory(destination.parent)
    staging: Path | None = None
    try:
        staging = Path(
            tempfile.mkdtemp(prefix=f".{destination.name}.staging-", dir=destination.parent)
        )
        identity = staging.lstat()
        schedule_path = staging / "concrete-open-loop-schedules.jsonl"
        run_lookup = {run.run_id: run for run in expand_runs(campaign)}
        # Ruling R26: no schedule (hence no authorization) may cover a BLOCKED_UNTIL_WEIGHTS run.
        blocked_raw = _read_json(manifest.manifest_path).get("mix2_blocked_run_ids") or []
        blocked_runs = frozenset(str(item) for item in blocked_raw)
        row_count = 0
        phase_counts: dict[str, int] = {}
        run_schedule_digests: dict[str, dict[str, hashlib._Hash]] = {}
        schedule_path.parent.mkdir(parents=True, exist_ok=True)
        with schedule_path.open("xb") as target:
            for source_path in (manifest.measurement_open_path, manifest.warmup_open_path):
                with _open_regular(source_path, "r") as source:
                    for line in source:
                        row = json.loads(line)
                        if row["run_id"] in blocked_runs:
                            raise ValueError(
                                f"schedule freeze refused: MIX2 run {row['run_id']} is "
                                f"{MIX2_BLOCKED}; {MIX2_FREEZE_RECORD_HINT}"
                            )
                        run = run_lookup[row["run_id"]]
                        lambda_cap = float(lambda_caps[run.model_id])
                        integrated = float(row["integrated_intensity_draw"])
                        frozen = _concrete_schedule_row(row, run, integrated, lambda_cap)
                        encoded = canonical_json_bytes(frozen)
                        target.write(encoded)
                        phase = frozen["phase"]
                        phase_counts[phase] = phase_counts.get(phase, 0) + 1
                        digest = run_schedule_digests.setdefault(phase, {}).setdefault(
                            frozen["run_id"], hashlib.sha256()
                        )
                        digest.update(encoded)
                        row_count += 1
        schedule_sha256 = _sha256_regular(schedule_path)
        schedule_manifest = {
            "schema_version": "1.0.0",
            "source_asset_manifest_sha256": manifest.manifest_sha256,
            "lambda_caps": {key: float(lambda_caps[key]) for key in sorted(lambda_caps)},
            "row_count": row_count,
            "phase_counts": dict(sorted(phase_counts.items())),
            "run_schedule_sha256": {
                phase: {
                    run_id: digest.hexdigest()
                    for run_id, digest in sorted(digests.items())
                }
                for phase, digests in sorted(run_schedule_digests.items())
            },
            "schedule_sha256": schedule_sha256,
            "mapping_version": "nvidia-absolute-schedule-v1",
        }
        _write_json(staging / "manifest.json", schedule_manifest)
        _publish_staging(staging, destination, parent_fd, identity)
        staging = None
    except Exception:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging)
        raise
    finally:
        os.close(parent_fd)
    return ScheduleManifest(
        root=destination,
        manifest_path=destination / "manifest.json",
        schedule_path=destination / "concrete-open-loop-schedules.jsonl",
        schedule_sha256=schedule_sha256,
        manifest_sha256=_sha256_regular(destination / "manifest.json"),
        row_count=row_count,
        source_asset_manifest_sha256=manifest.manifest_sha256,
    )


def map_e4_integrated_intensity(integrated_intensity: float, *, lambda_cap: float) -> float:
    """Map E4 measurement draws through its frozen 0.2/1.0 periodic intensity."""
    if not _finite_nonnegative(integrated_intensity) or not _finite_positive(lambda_cap):
        raise ValueError("integrated intensity and lambda_cap must be finite")
    target = integrated_intensity / lambda_cap
    cycles, remaining = divmod(target, 12.0)  # 10*0.2 + 10*1.0
    if remaining <= 2.0:
        return cycles * 20.0 + remaining / 0.2
    return cycles * 20.0 + 10.0 + (remaining - 2.0)


def _validate_inputs(
    config: AssetBuildConfig,
    snapshots: Mapping[str, SnapshotPath],
    destination: Path,
) -> tuple[dict[str, ChatTokenizer], dict[str, dict[str, object]]]:
    if type(config) is not AssetBuildConfig or type(config.campaign) is not CampaignConfig:
        raise ValueError("AssetBuildConfig with a locked CampaignConfig is required")
    runs = expand_runs(config.campaign)
    if config.campaign.schema_version == "1.0.0" and (
        len(runs) != 132 or sum(run.attempt_budget for run in runs) != 369_600
    ):
        raise ValueError("campaign does not retain the fixed core inventory")
    if type(config.tokenizer_label) is not str or not config.tokenizer_label:
        raise ValueError("tokenizer label is required")
    models = {model.model_id: model for model in config.campaign.models}
    if set(snapshots) != set(models):
        raise ValueError("local snapshot paths must match configured model aliases")
    if os.path.lexists(destination):
        raise FileExistsError(destination)

    tokenizers: dict[str, ChatTokenizer] = {}
    inventory: dict[str, dict[str, object]] = {}
    for model_id, snapshot in sorted(snapshots.items()):
        if type(snapshot) is not SnapshotPath or type(snapshot.files) is not tuple:
            raise ValueError("SnapshotPath values with immutable file inventories are required")
        if snapshot.provenance_kind not in {"SYNTHETIC_FIXTURE", "LOCAL_TOKENIZER_SNAPSHOT"}:
            raise ValueError("snapshot provenance kind is invalid")
        if type(snapshot.revision) is not str or not snapshot.revision:
            raise ValueError("snapshot revision is required")
        if (
            snapshot.provenance_kind == "LOCAL_TOKENIZER_SNAPSHOT"
            and snapshot.tokenizer is not None
        ):
            raise ValueError("LOCAL_TOKENIZER_SNAPSHOT loads its own tokenizer from verified files")
        root_fd = _open_directory(snapshot.path)
        os.close(root_fd)
        file_rows = _validate_snapshot_files(snapshot)

        if snapshot.provenance_kind == "SYNTHETIC_FIXTURE":
            if snapshot.tokenizer is None or not hasattr(snapshot.tokenizer, "apply_chat_template"):
                raise ValueError("synthetic fixtures require a supplied tokenizer adapter")
            tokenizer = snapshot.tokenizer
            adapter_provenance = _synthetic_adapter_provenance(tokenizer)
        else:
            if snapshot.revision != models[model_id].revision:
                raise ValueError("local tokenizer snapshot revision must match campaign revision")
            tokenizer, adapter_provenance = _load_local_tokenizer(snapshot.path)
        tokenizers[model_id] = tokenizer
        inventory[model_id] = {
            "configured_repository_id": models[model_id].repository_id,
            "configured_revision": models[model_id].revision,
            "snapshot_revision": snapshot.revision,
            "provenance_kind": snapshot.provenance_kind,
            "full_weights_verified": False,
            "adapter_provenance": adapter_provenance,
            "files": file_rows,
        }
    return tokenizers, inventory


def _retain_snapshot_files(snapshot: SnapshotPath, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for item in sorted(snapshot.files, key=lambda value: value.path):
        relative = _safe_relative(item.path, "snapshot file")
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(_read_regular_bytes(snapshot.path / relative))


def _snapshot_inventory_digest(value: object) -> str:
    if not isinstance(value, dict):
        raise TypeError("snapshot inventory must be an object")
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def _validate_snapshot_files(snapshot: SnapshotPath) -> list[dict[str, object]]:
    if any(type(item) is not SnapshotFile for item in snapshot.files):
        raise ValueError("snapshot files must contain SnapshotFile values")
    paths = [item.path for item in snapshot.files]
    roles = {item.role for item in snapshot.files}
    if len(paths) != len(set(paths)) or not {"TOKENIZER_INPUT", "LICENSE", "REVISION"} <= roles:
        raise ValueError("snapshot requires unique tokenizer, license, and revision file inventory")
    if any(item.role not in {"TOKENIZER_INPUT", "LICENSE", "REVISION"} for item in snapshot.files):
        raise ValueError("snapshot file role is invalid")
    visible_nonweight = {
        path.relative_to(snapshot.path).as_posix()
        for path in _walk_regular_files(snapshot.path)
        if not path.name.lower().endswith(_MODEL_WEIGHT_SUFFIXES)
    }
    if set(paths) != visible_nonweight:
        raise ValueError("snapshot descriptor must bind the exact non-weight file inventory")
    rows: list[dict[str, object]] = []
    revision_contents: list[str] = []
    for item in sorted(snapshot.files, key=lambda value: value.path):
        relative = _safe_relative(item.path, "snapshot file")
        if not _valid_sha256(item.sha256):
            raise ValueError("snapshot file SHA256 is malformed")
        path = snapshot.path / relative
        digest = _sha256_regular(path)
        if digest != item.sha256:
            raise ValueError(f"snapshot file hash mismatch: {item.path}")
        if item.role == "REVISION":
            revision_contents.append(_read_regular_bytes(path).decode("utf-8").strip())
        rows.append(asdict(item) | {"size_bytes": path.stat(follow_symlinks=False).st_size})
    if revision_contents != [snapshot.revision]:
        raise ValueError("snapshot revision file must exactly bind the declared revision")
    return rows


def _load_local_tokenizer(path: Path) -> tuple[ChatTokenizer, dict[str, object]]:
    try:
        import transformers
        from transformers import AutoTokenizer
    except ImportError as error:
        raise RuntimeError(
            "LOCAL_TOKENIZER_SNAPSHOT requires an already-installed transformers runtime"
        ) from error
    try:
        tokenizer = AutoTokenizer.from_pretrained(
            str(path), local_files_only=True, trust_remote_code=False
        )
    except Exception as error:
        raise RuntimeError("verified local tokenizer could not be loaded offline") from error
    template = getattr(tokenizer, "chat_template", None)
    if type(template) is not str or not template:
        raise ValueError("local tokenizer must expose a non-empty chat_template")
    return tokenizer, {
        "loader": "AutoTokenizer.from_pretrained",
        "library": "transformers",
        "version": transformers.__version__,
        "local_files_only": True,
        "trust_remote_code": False,
        "adapter_class": type(tokenizer).__qualname__,
        "chat_template_sha256": hashlib.sha256(template.encode("utf-8")).hexdigest(),
    }


def _synthetic_adapter_provenance(tokenizer: ChatTokenizer) -> dict[str, object]:
    if not hasattr(tokenizer, "apply_chat_template"):
        raise ValueError("synthetic fixtures require a supplied tokenizer adapter")
    return {
        "loader": "supplied_synthetic_fixture_adapter",
        "library": type(tokenizer).__module__,
        "version": None,
        "adapter_class": type(tokenizer).__qualname__,
        "chat_template_sha256": None,
    }


def _resolve_synthetic_tokenizers(
    synthetic_tokenizers: Mapping[str, ChatTokenizer] | None,
    snapshot_paths: Mapping[str, SnapshotPath] | None,
    errors: list[str],
) -> Mapping[str, ChatTokenizer] | None:
    if synthetic_tokenizers is not None and snapshot_paths is not None:
        errors.append("provide synthetic_tokenizers or snapshot_paths, not both")
        return synthetic_tokenizers
    if snapshot_paths is None:
        return synthetic_tokenizers
    resolved: dict[str, ChatTokenizer] = {}
    for model_id, snapshot in snapshot_paths.items():
        if type(snapshot) is not SnapshotPath or snapshot.provenance_kind != "SYNTHETIC_FIXTURE":
            errors.append("snapshot_paths may provide only explicit synthetic fixture adapters")
            continue
        if snapshot.tokenizer is None:
            errors.append(f"synthetic snapshot {model_id} has no explicit tokenizer adapter")
            continue
        resolved[model_id] = snapshot.tokenizer
    return resolved


def _validate_retained_snapshots(
    root: Path,
    raw: Mapping[str, object],
    campaign: CampaignConfig,
    synthetic_tokenizers: Mapping[str, ChatTokenizer] | None,
) -> dict[str, ChatTokenizer]:
    value = raw.get("snapshot_inputs")
    model_ids = {model.model_id for model in campaign.models}
    if not isinstance(value, dict) or set(value) != model_ids:
        raise ValueError("snapshot manifest model inventory mismatch")
    if synthetic_tokenizers is not None and set(synthetic_tokenizers) != model_ids:
        raise ValueError("synthetic tokenizer adapters must match configured model aliases")

    tokenizers: dict[str, ChatTokenizer] = {}
    derived_rows: dict[str, dict[str, object]] = {}
    for model in campaign.models:
        model_id = model.model_id
        row = value[model_id]
        if not isinstance(row, dict):
            raise TypeError("snapshot manifest row must be an object")
        expected_fields = {
            "configured_repository_id",
            "configured_revision",
            "snapshot_revision",
            "provenance_kind",
            "full_weights_verified",
            "adapter_provenance",
            "files",
            "retained_root",
        }
        if set(row) != expected_fields:
            raise ValueError("snapshot manifest metadata schema mismatch")
        if row["full_weights_verified"] is not False:
            raise ValueError("snapshot manifest cannot claim full weights")
        if row["configured_repository_id"] != model.repository_id:
            raise ValueError("snapshot configured repository mismatch")
        if row["configured_revision"] != model.revision:
            raise ValueError("snapshot configured revision mismatch")
        if row["provenance_kind"] not in {"SYNTHETIC_FIXTURE", "LOCAL_TOKENIZER_SNAPSHOT"}:
            raise ValueError("snapshot provenance missing")
        retained_name = f"snapshots/{model_id}"
        if row["retained_root"] != retained_name:
            raise ValueError("snapshot retained root mismatch")
        retained_root = root / _safe_relative(row["retained_root"], "retained snapshot")
        files = row["files"]
        if not isinstance(files, list) or any(not isinstance(item, dict) for item in files):
            raise ValueError("snapshot file inventory malformed")
        if any(set(item) != {"path", "role", "sha256", "size_bytes"} for item in files):
            raise ValueError("snapshot file metadata schema mismatch")
        if [item["path"] for item in files] != sorted(item["path"] for item in files):
            raise ValueError("snapshot file inventory must be sorted")
        if len({item["path"] for item in files}) != len(files):
            raise ValueError("snapshot file inventory contains duplicates")
        if {item["role"] for item in files} != {"TOKENIZER_INPUT", "LICENSE", "REVISION"}:
            raise ValueError("snapshot manifest role inventory mismatch")
        actual_files = {
            path.relative_to(retained_root).as_posix(): path
            for path in _walk_regular_files(retained_root)
        }
        if set(actual_files) != {item["path"] for item in files}:
            raise ValueError("retained snapshot file inventory mismatch")
        revision_values: list[str] = []
        checked_files: list[dict[str, object]] = []
        for item in files:
            relative = _safe_relative(item["path"], "snapshot file")
            if item["role"] not in {"TOKENIZER_INPUT", "LICENSE", "REVISION"}:
                raise ValueError("snapshot file role is invalid")
            if not _valid_sha256(item["sha256"]):
                raise ValueError("snapshot file SHA256 is malformed")
            path = retained_root / relative
            digest = _sha256_regular(path)
            size_bytes = path.stat(follow_symlinks=False).st_size
            if digest != item["sha256"] or size_bytes != item["size_bytes"]:
                raise ValueError(f"retained snapshot file hash mismatch: {item['path']}")
            if item["role"] == "REVISION":
                revision_values.append(_read_regular_bytes(path).decode("utf-8").strip())
            checked_files.append(dict(item))
        if len(revision_values) != 1 or revision_values[0] != row["snapshot_revision"]:
            raise ValueError("retained snapshot revision is not bound")

        provenance = row["provenance_kind"]
        if provenance == "SYNTHETIC_FIXTURE":
            if synthetic_tokenizers is None:
                raise ValueError(
                    "synthetic verification requires explicit synthetic_tokenizers"
                )
            tokenizer = synthetic_tokenizers[model_id]
            adapter_provenance = _synthetic_adapter_provenance(tokenizer)
        else:
            if row["snapshot_revision"] != model.revision:
                raise ValueError("local tokenizer snapshot revision must match campaign revision")
            tokenizer, adapter_provenance = _load_local_tokenizer(retained_root)
        if row["adapter_provenance"] != adapter_provenance:
            raise ValueError("snapshot adapter provenance mismatch")
        tokenizers[model_id] = tokenizer
        derived_rows[model_id] = {
            "configured_repository_id": model.repository_id,
            "configured_revision": model.revision,
            "snapshot_revision": row["snapshot_revision"],
            "provenance_kind": provenance,
            "full_weights_verified": False,
            "adapter_provenance": adapter_provenance,
            "files": checked_files,
            "retained_root": retained_name,
        }

    if value != derived_rows:
        raise ValueError("snapshot manifest metadata is not derived from retained inputs")
    expected_status = _tokenizer_validation_for(derived_rows)
    if raw.get("tokenizer_validation") != expected_status:
        raise ValueError("tokenizer validation status is not derived from retained inputs")
    return tokenizers


def _tokenizer_validation_for(rows: Mapping[str, Mapping[str, object]]) -> str:
    kinds = {row["provenance_kind"] for row in rows.values()}
    if kinds == {"SYNTHETIC_FIXTURE"}:
        return "SYNTHETIC_FIXTURE_ONLY"
    if kinds == {"LOCAL_TOKENIZER_SNAPSHOT"}:
        return "LOCAL_TOKENIZER_INPUTS_CHECKED"
    raise ValueError("mixed tokenizer provenance is unsupported")


def _verify_prompt_token_counts(
    prompts: Sequence[dict[str, object]], tokenizers: Mapping[str, ChatTokenizer]
) -> None:
    for row in prompts:
        model_id = row["model_id"]
        if model_id not in tokenizers:
            raise ValueError(f"missing tokenizer for prompt model {model_id}")
        messages = row["messages"]
        if (
            not isinstance(messages, list)
            or len(messages) != 1
            or not isinstance(messages[0], dict)
            or messages[0].get("role") != "user"
            or type(messages[0].get("content")) is not str
        ):
            raise ValueError("prompt messages must contain one user message")
        observed = count_chat_input_tokens(tokenizers[model_id], messages[0]["content"])
        if observed != row["expected_input_tokens"]:
            raise ValueError(
                f"token count mismatch for {row['prompt_id']}: "
                f"expected {row['expected_input_tokens']}, observed {observed}"
            )


def _verify_tokenizer_receipt(root: Path, raw: Mapping[str, object]) -> None:
    descriptor = raw.get("tokenizer_input_receipt")
    expected_fields = {"path", "sha256", "label", "snapshot_inventory_sha256"}
    if not isinstance(descriptor, dict) or set(descriptor) != expected_fields:
        raise ValueError("tokenizer input receipt metadata schema mismatch")
    if descriptor["path"] != "workloads/tokenizer-input-receipt.json":
        raise ValueError("tokenizer input receipt path mismatch")
    if not _valid_sha256(descriptor["sha256"]):
        raise ValueError("tokenizer input receipt hash is malformed")
    receipt_path = root / _safe_relative(descriptor["path"], "tokenizer input receipt")
    if _sha256_regular(receipt_path) != descriptor["sha256"]:
        raise ValueError("tokenizer input receipt hash mismatch")
    receipt = _read_json(receipt_path)
    if not isinstance(receipt, dict) or set(receipt) != {
        "schema_version",
        "label",
        "snapshot_inventory_sha256",
        "snapshot_inputs",
    }:
        raise ValueError("tokenizer input receipt schema mismatch")
    if receipt["schema_version"] != "nvidia-tokenizer-input-receipt-v1":
        raise ValueError("tokenizer input receipt version mismatch")
    if receipt["label"] != descriptor["label"] or receipt["label"] != raw.get("tokenizer_label"):
        raise ValueError("tokenizer label is not bound by the input receipt")
    if receipt["snapshot_inputs"] != raw.get("snapshot_inputs"):
        raise ValueError("tokenizer input receipt snapshot inventory mismatch")
    digest = _snapshot_inventory_digest(receipt["snapshot_inputs"])
    if receipt["snapshot_inventory_sha256"] != digest or descriptor["snapshot_inventory_sha256"] != digest:
        raise ValueError("tokenizer input receipt digest mismatch")


def _verify_source_inventory(root: Path, raw: Mapping[str, object], errors: list[str]) -> None:
    source_root = root / "source"
    actual_rows = [
        {
            "path": path.relative_to(source_root).as_posix(),
            "sha256": _sha256_regular(path),
            "size_bytes": path.stat(follow_symlinks=False).st_size,
        }
        for path in _walk_regular_files(source_root)
    ]
    actual_rows.sort(key=lambda row: row["path"])
    if raw.get("source_inventory") != actual_rows:
        errors.append("source inventory is not derived from retained source bytes")
    expected_locks = [
        row["path"]
        for row in actual_rows
        if PurePosixPath(row["path"]).name.lower().endswith(".lock")
        or PurePosixPath(row["path"]).name.lower()
        in {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"}
    ]
    if raw.get("lock_inventory") != expected_locks:
        errors.append("lock inventory is not derived from retained source bytes")
    digest = hashlib.sha256(canonical_json_bytes(actual_rows)).hexdigest()
    if raw.get("source_inventory_digest") != digest:
        errors.append("source inventory digest mismatch")


def _prompt_rows(
    campaign: CampaignConfig, tokenizers: Mapping[str, ChatTokenizer]
) -> list[dict[str, object]]:
    targets = sorted({value for run in expand_runs(campaign) for value in _targets_for_run(run)})
    rows: list[dict[str, object]] = []
    for model_id, tokenizer in sorted(tokenizers.items()):
        counter = lambda prompt, current=tokenizer: count_chat_input_tokens(current, prompt)
        for split in _SPLITS:
            for task_class in _TASK_CLASSES:
                output_by_target = {
                    target: max(_outputs_for_target(campaign, target)) for target in targets
                }
                for variant_index, identity in enumerate(_IDENTITIES[split]):
                    fitted = _fit_variant_targets(
                        targets, split, task_class, identity, counter
                    )
                    group = f"{split.lower()}-{task_class.lower()}-{identity}-group-v1"
                    variant = (
                        f"{split.lower()}-{task_class.lower()}-{identity}-v{variant_index:02d}"
                    )
                    for target in targets:
                        text, repetitions = fitted[target]
                        output_max = output_by_target[target]
                        if target + output_max > campaign.serving.max_model_len:
                            raise ValueError(f"target {target} exceeds context validation")
                        prompt_id = f"{model_id}-{variant}-lin-{target}"
                        rows.append(
                            {
                                "prompt_id": prompt_id,
                                "model_id": model_id,
                                "split": split,
                                "task_class": task_class,
                                "variant_index": variant_index,
                                "variant_id": variant,
                                "prompt_group_id": group,
                                "template_identity": identity,
                                "content_unit": _CONTENT_UNITS[task_class],
                                "content_repetitions": repetitions,
                                "max_content_repetitions": _MAX_CONTENT_REPETITIONS,
                                "messages": [{"role": "user", "content": text}],
                                "expected_input_tokens": target,
                                "output_tokens_max": output_max,
                                "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                            }
                        )
    _validate_prompt_rows(rows, campaign)
    return rows


def _fit_variant_targets(
    targets: Sequence[int],
    split: str,
    task_class: TaskClass,
    identity: str,
    count_tokens,
) -> dict[int, tuple[str, int]]:
    base = f"{_TASK_PREFIXES[task_class]}:{identity}"
    unit = _CONTENT_UNITS[task_class]
    cache: dict[int, int] = {}

    def count(repetitions: int) -> int:
        if repetitions not in cache:
            value = count_tokens(base + unit * repetitions)
            if type(value) is not int or value < 0:
                raise ValueError("token counter must return a non-negative integer")
            cache[repetitions] = value
        return cache[repetitions]

    result: dict[int, tuple[str, int]] = {}
    previous = 0
    for target in sorted(targets):
        if count(0) > target:
            raise ValueError(
                f"target {target} cannot retain {split}/{task_class}/{identity} semantics"
            )
        low, high = previous, max(1, previous)
        while high < _MAX_CONTENT_REPETITIONS and count(high) < target:
            low, high = high, min(_MAX_CONTENT_REPETITIONS, high * 2)
        left, right = low, high
        while left <= right:
            middle = (left + right) // 2
            if count(middle) < target:
                left = middle + 1
            else:
                right = middle - 1
        candidates = range(max(0, left - 8), min(_MAX_CONTENT_REPETITIONS, left + 8) + 1)
        found = next((value for value in candidates if count(value) == target), None)
        if found is None:
            found = next(
                (
                    value
                    for value in range(_MAX_CONTENT_REPETITIONS + 1)
                    if count(value) == target
                ),
                None,
            )
        if found is None:
            raise ValueError(
                f"target {target} unreachable for {split}/{task_class}/{identity} within "
                f"{_MAX_CONTENT_REPETITIONS} content repetitions"
            )
        result[target] = (base + unit * found, found)
        previous = found
    return result


def _write_attempts(
    path: Path,
    runs: Sequence[RunPlan],
    prompts: Sequence[dict[str, object]],
    *,
    phase: Literal["MEASUREMENT", "WARMUP"],
    open_loop: bool,
) -> tuple[int, dict[str, str]]:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    run_hashes: dict[str, str] = {}
    with path.open("xb") as handle:
        for run in runs:
            if (run.arrival_mode in _OPEN_MODES) != open_loop:
                continue
            digest = hashlib.sha256()
            for row in _iter_attempt_rows((run,), prompts, phase=phase, open_loop=open_loop):
                encoded = canonical_json_bytes(row)
                handle.write(encoded)
                digest.update(encoded)
                count += 1
            run_hashes[run.run_id] = digest.hexdigest()
    return count, run_hashes


def _iter_attempt_rows(
    runs: Sequence[RunPlan],
    prompts: Sequence[dict[str, object]],
    *,
    phase: Literal["MEASUREMENT", "WARMUP"],
    open_loop: bool,
) -> Iterator[dict[str, object]]:
    prompt_lookup = {
        (
            row["model_id"],
            row["split"],
            row["task_class"],
            row["expected_input_tokens"],
            row["variant_index"],
        ): (row["prompt_id"], row["variant_id"])
        for row in prompts
    }
    cycle = tuple(
        (task_class, variant_index)
        for variant_index in range(_VARIANTS_PER_CLASS)
        for task_class in _TASK_CLASSES
    )
    for run in runs:
        if (run.arrival_mode in _OPEN_MODES) != open_loop:
            continue
        attempts = run.attempt_budget if phase == "MEASUREMENT" else run.warmup_attempt_ceiling
        assignments = list(cycle * ((attempts + len(cycle) - 1) // len(cycle)))[:attempts]
        random.Random(_seed(run.run_id, phase, "class-variants")).shuffle(assignments)
        mark_rng = random.Random(_seed(run.run_id, phase, "mix-marks"))
        schedule_rng = random.Random(_seed(run.run_id, phase, "unit-exponential"))
        cumulative = 0.0
        split = run.split.value if phase == "MEASUREMENT" else "WARMUP"
        for index, (task_class, variant_index) in enumerate(assignments):
            input_tokens, output_max = _mark_for(run, mark_rng, _MIX_MARKS_V3)
            prompt_id, variant_id = prompt_lookup[
                (run.model_id, split, task_class, input_tokens, variant_index)
            ]
            row: dict[str, object] = {
                "phase": phase,
                "run_id": run.run_id,
                "attempt_index": index,
                "request_id": f"{run.run_id}-{phase.lower()}-{index:05d}",
                "split": split,
                "task_class": task_class,
                "variant_id": variant_id,
                "input_tokens": input_tokens,
                "output_tokens_max": output_max,
                "prompt_id": prompt_id,
                "arrival_mode": run.arrival_mode.value,
            }
            if open_loop:
                increment = schedule_rng.expovariate(1.0)
                cumulative += increment
                row["unit_rate_exponential_increment"] = increment
                row["integrated_intensity_draw"] = cumulative
                if run.arrival_mode is ArrivalMode.PERIODIC_POISSON:
                    row["schedule_mapping"] = (
                        "E4_MEASUREMENT_PIECEWISE_0_2_1_0"
                        if phase == "MEASUREMENT"
                        else "E4_WARMUP_STEADY_0_6"
                    )
                else:
                    row["schedule_mapping"] = "RHO_LAMBDA_CAP"
            else:
                row["schedule_mapping"] = (
                    "CLOSED_LOOP_INVENTORY"
                    if run.arrival_mode is ArrivalMode.CLOSED_LOOP
                    else "SEQUENTIAL_INVENTORY"
                )
            yield row


def _replay_inventory(
    path: Path,
    runs: Sequence[RunPlan],
    prompts: Sequence[dict[str, object]],
    *,
    phase: Literal["MEASUREMENT", "WARMUP"],
    open_loop: bool,
) -> tuple[int, dict[str, str]]:
    expected = _iter_attempt_rows(runs, prompts, phase=phase, open_loop=open_loop)
    digests: dict[str, hashlib._Hash] = {}
    count = 0
    with _open_regular(path, "r") as handle:
        for expected_row in expected:
            line = handle.readline()
            if not line:
                raise ValueError(f"semantic replay missing row in {path.name}")
            actual = json.loads(line)
            if actual != expected_row or line.encode("utf-8") != canonical_json_bytes(actual):
                raise ValueError(f"semantic replay row mismatch in {path.name}")
            digest = digests.setdefault(expected_row["run_id"], hashlib.sha256())
            digest.update(line.encode("utf-8"))
            count += 1
        if handle.readline():
            raise ValueError(f"semantic replay found extra row in {path.name}")
    return count, {run_id: digest.hexdigest() for run_id, digest in digests.items()}


def _validate_prompt_rows(
    rows: Sequence[dict[str, object]], campaign: CampaignConfig
) -> None:
    expected_targets = sorted(
        {value for run in expand_runs(campaign) for value in _targets_for_run(run)}
    )
    expected_count = (
        len(campaign.models)
        * len(_SPLITS)
        * len(_TASK_CLASSES)
        * len(expected_targets)
        * _VARIANTS_PER_CLASS
    )
    if len(rows) != expected_count or any(not isinstance(row, dict) for row in rows):
        raise ValueError("prompt bank cardinality mismatch")
    identifiers: set[str] = set()
    observed_keys: set[tuple[object, ...]] = set()
    for row in rows:
        required = {
            "prompt_id",
            "model_id",
            "split",
            "task_class",
            "variant_index",
            "variant_id",
            "prompt_group_id",
            "template_identity",
            "content_unit",
            "content_repetitions",
            "max_content_repetitions",
            "messages",
            "expected_input_tokens",
            "output_tokens_max",
            "prompt_sha256",
        }
        if set(row) != required:
            raise ValueError("prompt row schema mismatch")
        model_id, split, task_class = row["model_id"], row["split"], row["task_class"]
        variant_index, target = row["variant_index"], row["expected_input_tokens"]
        if (
            model_id not in {model.model_id for model in campaign.models}
            or split not in _SPLITS
            or task_class not in _TASK_CLASSES
            or type(variant_index) is not int
            or not 0 <= variant_index < _VARIANTS_PER_CLASS
            or target not in expected_targets
        ):
            raise ValueError("prompt identity dimensions are invalid")
        identity = _IDENTITIES[split][variant_index]
        group = f"{split.lower()}-{task_class.lower()}-{identity}-group-v1"
        variant = f"{split.lower()}-{task_class.lower()}-{identity}-v{variant_index:02d}"
        prompt_id = f"{model_id}-{variant}-lin-{target}"
        repetitions = row["content_repetitions"]
        if type(repetitions) is not int or not 0 <= repetitions <= _MAX_CONTENT_REPETITIONS:
            raise ValueError("prompt content repetition bound is invalid")
        text = f"{_TASK_PREFIXES[task_class]}:{identity}" + _CONTENT_UNITS[task_class] * repetitions
        if (
            row["template_identity"] != identity
            or row["prompt_group_id"] != group
            or row["variant_id"] != variant
            or row["prompt_id"] != prompt_id
            or row["content_unit"] != _CONTENT_UNITS[task_class]
            or row["max_content_repetitions"] != _MAX_CONTENT_REPETITIONS
            or row["messages"] != [{"role": "user", "content": text}]
            or row["prompt_sha256"] != hashlib.sha256(text.encode("utf-8")).hexdigest()
            or row["output_tokens_max"] != max(_outputs_for_target(campaign, target))
            or target + row["output_tokens_max"] > campaign.serving.max_model_len
        ):
            raise ValueError("prompt semantic identity mismatch")
        if prompt_id in identifiers:
            raise ValueError("duplicate deterministic prompt IDs")
        identifiers.add(prompt_id)
        observed_keys.add((model_id, split, task_class, target, variant_index))
    if len(observed_keys) != expected_count:
        raise ValueError("prompt bank dimensions are incomplete")
    for left, right in (("TRAIN", "SELECTION"), ("TRAIN", "FINAL"), ("SELECTION", "FINAL")):
        for field in ("prompt_group_id", "variant_id", "prompt_sha256"):
            left_values = {row[field] for row in rows if row["split"] == left}
            right_values = {row[field] for row in rows if row["split"] == right}
            if left_values & right_values:
                raise ValueError("related prompt identity or text leakage across protected splits")


def _validate_snapshot_manifest(value: object, campaign: CampaignConfig) -> None:
    if not isinstance(value, dict) or set(value) != {model.model_id for model in campaign.models}:
        raise ValueError("snapshot manifest model inventory mismatch")
    for model in campaign.models:
        row = value[model.model_id]
        if not isinstance(row, dict) or row.get("full_weights_verified") is not False:
            raise ValueError("snapshot manifest cannot claim full weights")
        if row.get("configured_revision") != model.revision:
            raise ValueError("snapshot configured revision mismatch")
        if row.get("provenance_kind") not in {
            "SYNTHETIC_FIXTURE",
            "LOCAL_TOKENIZER_SNAPSHOT",
        }:
            raise ValueError("snapshot provenance missing")
        files = row.get("files")
        if not isinstance(files, list) or not {item.get("role") for item in files} >= {
            "TOKENIZER_INPUT",
            "LICENSE",
            "REVISION",
        }:
            raise ValueError("snapshot manifest role inventory mismatch")


def _concrete_schedule_row(
    row: Mapping[str, object], run: RunPlan, integrated: float, lambda_cap: float
) -> dict[str, object]:
    if row["phase"] == "WARMUP" and run.arrival_mode is ArrivalMode.PERIODIC_POISSON:
        absolute_rate = 0.6 * lambda_cap
        offset = integrated / absolute_rate
        rule = "E4_WARMUP_STEADY_0_6"
    elif run.arrival_mode is ArrivalMode.PERIODIC_POISSON:
        absolute_rate = None
        offset = map_e4_integrated_intensity(integrated, lambda_cap=lambda_cap)
        rule = "E4_MEASUREMENT_PIECEWISE_0_2_1_0"
    else:
        if run.rho_nominal is None:
            raise ValueError("open-loop run is missing rho_nominal")
        absolute_rate = run.rho_nominal * lambda_cap
        offset = integrated / absolute_rate
        rule = "RHO_LAMBDA_CAP"
    return {
        "phase": row["phase"],
        "run_id": row["run_id"],
        "attempt_index": row["attempt_index"],
        "request_id": row["request_id"],
        "model_id": run.model_id,
        "lambda_cap": lambda_cap,
        "rho_nominal": run.rho_nominal,
        "absolute_rate": absolute_rate,
        "integrated_intensity_draw": integrated,
        "scheduled_offset_s": offset,
        "schedule_mapping": rule,
    }


def _mark_for(
    run: RunPlan, rng: random.Random, marks: Sequence[tuple[int, int]]
) -> tuple[int, int]:
    """The run's fixed (L, output) pair, else a mark drawn uniformly from ``marks``."""
    if run.input_tokens is not None and run.output_max_tokens is not None:
        return run.input_tokens, run.output_max_tokens
    return marks[rng.randrange(len(marks))]


def _targets_for_run(run: RunPlan) -> tuple[int, ...]:
    """v1 synthetic bank only (keeps the v1-v3 marks)."""
    return (run.input_tokens,) if run.input_tokens is not None else tuple(mark[0] for mark in _MIX_MARKS_V3)


def _outputs_for_target(campaign: CampaignConfig, target: int) -> tuple[int, ...]:
    """v1 synthetic bank only (keeps the v1-v3 marks)."""
    values = [run.output_max_tokens for run in expand_runs(campaign) if run.input_tokens == target]
    values.extend(output for input_tokens, output in _MIX_MARKS_V3 if input_tokens == target)
    return tuple(value for value in values if value is not None)


def _inventory_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): _sha256_regular(path)
        for path in _walk_regular_files(root)
    }


def _verify_file_inventory(root: Path, value: object, errors: list[str]) -> None:
    if not isinstance(value, dict) or any(
        type(name) is not str or not _valid_sha256(digest) for name, digest in value.items()
    ):
        raise ValueError("manifest file inventory malformed")
    actual = {
        path.relative_to(root).as_posix(): path
        for path in _walk_regular_files(root)
        if path.name != "manifest.json"
    }
    if set(actual) != set(value):
        errors.append("missing or unexpected inventory file")
    for name in sorted(set(actual) & set(value)):
        if _sha256_regular(actual[name]) != value[name]:
            errors.append(f"hash mismatch: {name}")


def _walk_regular_files(root: Path) -> tuple[Path, ...]:
    root_fd = _open_directory(root)
    os.close(root_fd)
    result: list[Path] = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        for name in [*dirs, *files]:
            mode = (parent / name).lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f"symlink forbidden: {(parent / name).relative_to(root)}")
        dirs.sort()
        for name in sorted(files):
            path = parent / name
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError(f"non-regular file forbidden: {path.relative_to(root)}")
            result.append(path)
    return tuple(result)


def _load_manifest(root: Path) -> AssetManifest:
    root = Path(root)
    manifest_path = root / "manifest.json"
    raw = _read_json(manifest_path)
    hashes = raw["files"]
    if not isinstance(hashes, dict) or any(
        type(key) is not str or type(value) is not str for key, value in hashes.items()
    ):
        raise ValueError("manifest file inventory malformed")
    workload = root / "workloads"
    return AssetManifest(
        root=root,
        manifest_path=manifest_path,
        manifest_sha256=_sha256_regular(manifest_path),
        campaign_path=workload / "campaign.json",
        prompt_bank_path=workload
        / ("prompt-bank-v2.jsonl" if "prompt_bank_v2_sha256" in raw else "prompt-bank.json"),
        measurement_closed_path=workload / "measurement-closed-inventory.jsonl",
        measurement_open_path=workload / "measurement-open-skeleton.jsonl",
        warmup_closed_path=workload / "warmup-closed-inventory.jsonl",
        warmup_open_path=workload / "warmup-open-skeleton.jsonl",
        tokenizer_validation=raw["tokenizer_validation"],
        repeated_prompts_within_split=raw["repeated_prompts_within_split"],
        file_hashes=tuple(sorted(hashes.items())),
    )


def _campaign_from_json(value: object) -> CampaignConfig:
    """Reparse canonical dataclass JSON through Task1's strict config validator."""
    if not isinstance(value, dict) or not isinstance(value.get("cells"), list):
        raise TypeError("campaign JSON must contain a cell list")
    normalized = dict(value)
    if normalized.get("contract_mode") is None:
        normalized.pop("contract_mode", None)
    # Schema 1.3.0 root fields: an empty reserve list and a missing sample-size table are absent
    # in TOML; the sample-size table drops its None members.
    if not normalized.get("reserve_seeds"):
        normalized.pop("reserve_seeds", None)
    if normalized.get("final_sample_size") is None:
        normalized.pop("final_sample_size", None)
    elif isinstance(normalized["final_sample_size"], dict):
        normalized["final_sample_size"] = {
            key: item for key, item in normalized["final_sample_size"].items() if item is not None
        }
    normalized_cells = []
    for cell in value["cells"]:
        if not isinstance(cell, dict):
            normalized_cells.append(cell)
            continue
        cleaned = {key: item for key, item in cell.items() if item is not None}
        seed_splits = cleaned.get("seed_splits")
        if isinstance(seed_splits, list):
            cleaned["seed_splits"] = {
                str(item["seed"]): item["split"]
                for item in seed_splits
                if isinstance(item, dict)
            }
        normalized_cells.append(cleaned)
    normalized["cells"] = normalized_cells
    return _parse_config(normalized)


def _publish_staging(
    staging: Path, destination: Path, parent_fd: int, identity: os.stat_result
) -> None:
    _verify_parent_identity(destination.parent, parent_fd)
    current = staging.lstat()
    if (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
        raise OSError("staging directory changed before publication")
    _rename_no_replace(staging, destination)
    _verify_parent_identity(destination.parent, parent_fd)
    published = os.stat(destination.name, dir_fd=parent_fd, follow_symlinks=False)
    if (published.st_dev, published.st_ino) != (identity.st_dev, identity.st_ino):
        raise OSError("published directory identity changed")


def _verify_parent_identity(path: Path, held_fd: int) -> None:
    check_fd = _open_directory(path)
    try:
        current, held = os.fstat(check_fd), os.fstat(held_fd)
        if (current.st_dev, current.st_ino) != (held.st_dev, held.st_ino):
            raise OSError("destination parent changed during publication")
    finally:
        os.close(check_fd)


def _open_regular(path: Path, mode: Literal["r", "rb"]):
    parent_fd = _open_directory(path.parent)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except BaseException:
        os.close(parent_fd)
        raise
    os.close(parent_fd)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError("input must be a regular file")
    return os.fdopen(fd, mode, encoding="utf-8" if mode == "r" else None)


def _read_regular_bytes(path: Path) -> bytes:
    with _open_regular(path, "rb") as handle:
        before = os.fstat(handle.fileno())
        contents = handle.read()
        after = os.fstat(handle.fileno())
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("input changed while reading")
    return contents


def _sha256_regular(path: Path) -> str:
    digest = hashlib.sha256()
    with _open_regular(path, "rb") as handle:
        before = os.fstat(handle.fileno())
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
        after = os.fstat(handle.fileno())
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("input changed while hashing")
    return digest.hexdigest()


def _read_json(path: Path) -> object:
    return json.loads(_read_regular_bytes(path))


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(canonical_json_bytes(value))


def _safe_relative(value: object, context: str) -> PurePosixPath:
    if type(value) is not str or not value:
        raise ValueError(f"{context} path must be a non-empty string")
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() == "." or ".." in path.parts:
        raise ValueError(f"{context} path must be relative and cannot escape")
    return path


def _seed(*parts: str) -> int:
    return int.from_bytes(hashlib.sha256("|".join(parts).encode("utf-8")).digest()[:8], "big")


def _valid_sha256(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(
        character in "0123456789abcdef" for character in value
    )


def _finite_nonnegative(value: object) -> bool:
    return type(value) in {int, float} and math.isfinite(value) and value >= 0


def _finite_positive(value: object) -> bool:
    return type(value) in {int, float} and math.isfinite(value) and value > 0


# ---------------------------------------------------------------------------------------------
# v4 assets (campaign schema 1.3.0): label-free slice (signed DR-3 R3.1-R3.4), E6 request reuse
# (signed note of 2026-11-15). The v3 path above is not used and not changed by these functions.
# ---------------------------------------------------------------------------------------------

_SLICE_SCHEMA_V2 = "p1a-slice-v2"
_COVERAGE_SCHEMA_V2 = "p1a-coverage-v2"
_SLICE_MODE_LABEL_FREE = "LABEL_FREE"
_SLICE_BINDING_KEYS_V4 = (
    "p1a_sha256",
    "pool_manifest_sha256",
    "clusters_sha256",
    # Engine lengths that decide L-bin membership and the manifest of their recount (R3.2).
    "engine_lengths_sha256",
    "recount_manifest_sha256",
)
_SLICE_MANIFEST_KEYS_V4 = _SLICE_MANIFEST_KEYS | frozenset(
    {"mode", "lengths_source", "repeat_subset", "repeat_rule"}
)
_POOL_TEXT_KEYS_V4 = frozenset({"unit_id", "text", "l_tokens"})
_SLICE_COPY_NAMES_V4 = (
    _P1A_NAME,
    _COVERAGE_REPORT_NAME,
    _FIXED_LENGTH_NAME,
    _POOL_TEXTS_NAME,
    _SLICE_MANIFEST_NAME,
)
# In-memory key of a label-free cell in ``_V3Context.cells``; never written to any file.
_LABEL_FREE_KEY = "*"
_MANIFEST_SCHEMA_V4 = "2.2.0"
_MANIFEST_FIELDS_V4 = (
    _MANIFEST_FIELDS_V2
    - frozenset(
        {"mix1_weights_sha256", "mix2_weights_sha256", "mix2_status", "mix2_blocked_run_ids", "empty_cells"}
    )
) | frozenset({"slice_mode", "empty_bins", "request_sequence_sources"})
_PROMPT_BANK_V4_KEYS = _PROMPT_BANK_V2_KEYS - frozenset({"family"})
_PROMPT_BANK_POLICY_V4 = {
    "version": "nvidia-prompt-bank-v4-label-free",
    "selection": "seeded_order_per_bin_split_cycling",
    "mix1": "MARK_UNIFORM_NO_FAMILY",
}
_KNOWN_LIMITATIONS_V4 = [
    (
        "Prompts repeat within a run when its attempts exceed an (L bin, split) slice cell; they "
        "cycle in the stored seeded order and never cross splits."
    ),
    "EMPTY L bins are never served; see empty_bins.",
    (
        "Prompts dropped by the tokenizer-gate R3 recount are absent from the bank and never "
        "served; see dropped_prompt_ids and dropped_prompts."
    ),
    (
        "Exact-fit FIXED_LENGTH prompts cycle over the first `needed` non-dropped entries of "
        "each (target, split) block."
    ),
    (
        "A run listed in request_sequence_sources sends the request sequence (and the warm-up "
        "arrivals) of its source run; only its measurement arrivals are its own."
    ),
    "Tokenizer-input validation is not model-weight, inference, GPU, or rental qualification.",
]
_V4_OUTPUT_MAX_BY_L = _V3_OUTPUT_MAX_BY_L
# Record 1 of 2026-12-07 §9.1-9.2: FINAL qualifies on itself with the DEV opening's capacity workload. A v4
# campaign whose runs are all FINAL carries, beside its own inventories, the MEASUREMENT rows of the named
# CAP-CAL source runs (OPEN-DEV rho 0.75, seeds 11 and 29, the C2/C3 rule) of each model's DEV opening
# campaign, labelled CAPACITY_MEASUREMENT. The rows are exactly the DEV tree's rows (same run ids, request
# ids, prompts and order); every prompt is TRAIN. They are never part of a FINAL run's bundle.
CAPACITY_MEASUREMENT_LABEL = "CAPACITY_MEASUREMENT"
CAPACITY_MEASUREMENT_INVENTORY_NAME = "capacity-measurement-inventory.jsonl"
CAPACITY_SOURCES_DIRNAME = "capacity-sources"
CAPACITY_MEASUREMENT_MANIFEST_KEY = "capacity_measurement"
# the DEV opening campaign of each model (= nvidia_capacity_qualification.S6_OPENING_CAMPAIGN)
CAPACITY_OPENING_CAMPAIGN = MappingProxyType(
    {"main7b": "nvidia-campaign-v4-dev", "external3b": "nvidia-campaign-v4-dev-3b"}
)


@dataclass(frozen=True, slots=True)
class SliceAssetsV4:
    """The files of a label-free slice (P1A.json is checked, not kept)."""

    manifest: dict
    coverage: dict
    fixed_length: dict
    texts: dict[str, dict]

    def cells(self) -> dict[tuple[int, str], tuple[str, ...]]:
        """Ordered prompt ids per (L, split), parsed from the manifest's ``cells``."""
        return {_parse_cell_key_v4(key): tuple(ids) for key, ids in self.manifest["cells"].items()}


def _parse_cell_key_v4(key: object) -> tuple[int, str]:
    parts = key.split("|") if type(key) is str else []
    if len(parts) != 2 or parts[1] not in _SPLITS:
        raise ValueError(f"slice-manifest cell key {key!r} is not 'L|split'")
    if not parts[0].isdigit() or int(parts[0]) not in _SLICE_L_BINS:
        raise ValueError(f"slice-manifest cell key {key!r} names an unknown L bin")
    return int(parts[0]), parts[1]


def _load_slice_manifest_v4(path: Path) -> dict:
    body = _require_dict(_read_json(path), _SLICE_MANIFEST_NAME)
    _require_schema(body, _SLICE_SCHEMA_V2, _SLICE_MANIFEST_NAME)
    missing = sorted(_SLICE_MANIFEST_KEYS_V4 - body.keys())
    if missing:
        raise ValueError(f"{_SLICE_MANIFEST_NAME}: missing keys {missing}")
    if body["mode"] != _SLICE_MODE_LABEL_FREE:
        raise ValueError(f"{_SLICE_MANIFEST_NAME}: mode must be {_SLICE_MODE_LABEL_FREE}")
    if body["lengths_source"] != "ENGINE":
        raise ValueError(
            f"{_SLICE_MANIFEST_NAME}: lengths_source must be ENGINE (L-bin membership follows "
            "the lengths counted in the image, DR-3 R3.2)"
        )
    _reject_vault(body, _SLICE_MANIFEST_NAME)
    bindings = _require_dict(body["bindings"], f"{_SLICE_MANIFEST_NAME} bindings")
    if set(bindings) != set(_SLICE_BINDING_KEYS_V4) or not all(
        _valid_sha256(bindings[key]) for key in _SLICE_BINDING_KEYS_V4
    ):
        raise ValueError(
            f"{_SLICE_MANIFEST_NAME}: bindings must be exactly {list(_SLICE_BINDING_KEYS_V4)} "
            "as lower-case SHA-256 hex (a label-free slice binds no labels file)"
        )
    if body["l_bins"] != {str(t): list(b) for t, b in _SLICE_L_BINS.items()}:
        raise ValueError(f"{_SLICE_MANIFEST_NAME}: l_bins differ from the p1a bins")
    split_of_unit = _require_dict(body["split_of_unit"], f"{_SLICE_MANIFEST_NAME} split_of_unit")
    for unit, split in split_of_unit.items():
        if split not in _SPLITS:
            raise ValueError(f"{_SLICE_MANIFEST_NAME}: partition unit {unit!r} has split {split!r}")
    cells = _require_dict(body["cells"], f"{_SLICE_MANIFEST_NAME} cells")
    seen: dict[str, str] = {}
    for key, ids in cells.items():
        _parse_cell_key_v4(key)
        if not isinstance(ids, list) or not all(type(i) is str and i for i in ids):
            raise ValueError(f"{_SLICE_MANIFEST_NAME}: cell {key!r} must list prompt id strings")
        for unit_id in ids:
            if unit_id in seen:
                raise ValueError(
                    f"{_SLICE_MANIFEST_NAME}: prompt {unit_id!r} listed in cells "
                    f"{seen[unit_id]!r} and {key!r}"
                )
            seen[unit_id] = key
    repeat = _require_dict(body["repeat_subset"], f"{_SLICE_MANIFEST_NAME} repeat_subset")
    if set(repeat) != set(cells):
        raise ValueError(f"{_SLICE_MANIFEST_NAME}: repeat_subset must cover exactly the cells")
    for key, ids in repeat.items():
        if not isinstance(ids, list) or ids != cells[key][: len(ids)]:
            raise ValueError(
                f"{_SLICE_MANIFEST_NAME}: repeat_subset of {key!r} is not a prefix of the cell"
            )
    return body


def _load_coverage_v4(path: Path, cells: Mapping[tuple[int, str], tuple[str, ...]]) -> dict:
    body = _require_dict(_read_json(path), _COVERAGE_REPORT_NAME)
    _require_schema(body, _COVERAGE_SCHEMA_V2, _COVERAGE_REPORT_NAME)
    _reject_vault(body, _COVERAGE_REPORT_NAME)
    empty_raw = body.get("empty_bins")
    if not isinstance(empty_raw, list) or not all(
        _strict_int(item) and item in _SLICE_L_BINS for item in empty_raw
    ):
        raise ValueError(f"{_COVERAGE_REPORT_NAME}: 'empty_bins' must be a list of L bins")
    present: dict[int, set[str]] = {}
    for target, split in cells:
        present.setdefault(target, set()).add(split)
    for target in _SLICE_L_BINS:
        splits = present.get(target, set())
        if target in empty_raw:
            if splits:
                raise ValueError(f"slice bin {target} is declared EMPTY but has prompts")
        elif splits != set(_SPLITS):
            raise ValueError(
                f"slice bin {target} is not EMPTY but lacks splits {sorted(set(_SPLITS) - splits)}"
            )
    return body


def _load_pool_texts_v4(path: Path, cell_of: Mapping[str, tuple[int, str]]) -> dict[str, dict]:
    raw = _read_regular_bytes(path).decode("utf-8")
    lines = raw.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    texts: dict[str, dict] = {}
    for number, line in enumerate(lines, start=1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{_POOL_TEXTS_NAME} line {number}: not JSON") from exc
        if not isinstance(row, dict) or set(row) != _POOL_TEXT_KEYS_V4:
            raise ValueError(
                f"{_POOL_TEXTS_NAME} line {number}: keys must be exactly {sorted(_POOL_TEXT_KEYS_V4)}"
            )
        _reject_vault(row, _POOL_TEXTS_NAME, text_key="text")
        unit_id = row["unit_id"]
        if type(unit_id) is not str or not unit_id:
            raise ValueError(f"{_POOL_TEXTS_NAME} line {number}: unit_id must be a string")
        if unit_id in texts:
            raise ValueError(f"{_POOL_TEXTS_NAME}: duplicate row for {unit_id!r}")
        if unit_id not in cell_of:
            raise ValueError(f"{_POOL_TEXTS_NAME}: {unit_id!r} is in no slice cell")
        target, _split = cell_of[unit_id]
        if type(row["text"]) is not str or not row["text"]:
            raise ValueError(f"{_POOL_TEXTS_NAME}: {unit_id!r} has an empty text")
        lo, hi = _SLICE_L_BINS[target]
        if not _strict_int(row["l_tokens"]) or not lo <= row["l_tokens"] <= hi:
            raise ValueError(
                f"{_POOL_TEXTS_NAME}: {unit_id!r} l_tokens {row['l_tokens']!r} outside the bin "
                f"[{lo}, {hi}] of L = {target}"
            )
        texts[unit_id] = row
    missing = sorted(set(cell_of) - texts.keys())
    if missing:
        raise ValueError(f"{_POOL_TEXTS_NAME}: no text row for cell prompts {missing[:5]}")
    return texts


def load_slice_assets_v4(slice_dir: Path) -> SliceAssetsV4:
    """Read and cross-check the five files of a label-free slice (no labels, no family weights).

    Same refusals as ``load_slice_assets`` where they apply: schemas, the P1A binding, cell
    prompts outside P1A, a prompt in two cells, missing or stray text rows, lengths outside the
    bin, EMPTY bins inconsistent with the cells, malformed exact-fit blocks. In addition a
    ``mix1-weights.json`` or a ``family`` column in the directory is refused: a label-free slice
    carries neither.
    """
    slice_dir = Path(slice_dir)
    if os.path.lexists(slice_dir / _MIX1_WEIGHTS_NAME):
        raise ValueError(f"a label-free slice holds no {_MIX1_WEIGHTS_NAME}")
    manifest = _load_slice_manifest_v4(slice_dir / _SLICE_MANIFEST_NAME)
    cells = {_parse_cell_key_v4(k): tuple(v) for k, v in manifest["cells"].items()}
    cell_of = {unit_id: key for key, ids in cells.items() for unit_id in ids}
    p1a_ids = _load_p1a_ids(slice_dir / _P1A_NAME, manifest)
    outside = sorted(set(cell_of) - p1a_ids)
    if outside:
        raise ValueError(f"{_SLICE_MANIFEST_NAME}: cell prompts not in P1A: {outside[:5]}")
    coverage = _load_coverage_v4(slice_dir / _COVERAGE_REPORT_NAME, cells)
    fixed_length = _load_fixed_length_v2(
        slice_dir / _FIXED_LENGTH_NAME,
        {unit_id: (_LABEL_FREE_KEY, target, split) for unit_id, (target, split) in cell_of.items()},
        p1a_ids,
    )
    texts = _load_pool_texts_v4(slice_dir / _POOL_TEXTS_NAME, cell_of)
    return SliceAssetsV4(manifest=manifest, coverage=coverage, fixed_length=fixed_length, texts=texts)


def build_prompt_bank_v4(assets: SliceAssetsV4, *, output_max_by_l: Mapping[int, int]) -> list[dict]:
    """Prompt bank rows of a label-free build: the v2 row without the ``family`` key."""
    rows: list[dict] = []
    for (target, split), ids in assets.cells().items():
        if target not in output_max_by_l:
            raise ValueError(f"output_max_by_l has no entry for L = {target}")
        for unit_id in ids:
            text_row = assets.texts[unit_id]
            text = text_row["text"]
            rows.append(
                {
                    "prompt_id": unit_id,
                    "prompt_text": text,
                    "input_tokens": text_row["l_tokens"],
                    "l_bin": target,
                    "split": split,
                    "prompt_source": PROMPT_SOURCE_SLICE,
                    "output_tokens_max": output_max_by_l[target],
                    "target_l": None,
                    "source_unit_ids": None,
                    "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                }
            )
    for l_key, by_split in assets.fixed_length["targets"].items():
        target = int(l_key)
        if target not in output_max_by_l:
            raise ValueError(f"output_max_by_l has no entry for L = {target}")
        for split, block in by_split.items():
            for index, entry in enumerate(block["entries"]):
                text = entry["prompt"]
                rows.append(
                    {
                        "prompt_id": _exact_fit_prompt_id(target, split, index),
                        "prompt_text": text,
                        "input_tokens": target,
                        "l_bin": target,
                        "split": split,
                        "prompt_source": PROMPT_SOURCE_EXACT_FIT,
                        "output_tokens_max": output_max_by_l[target],
                        "target_l": target,
                        "source_unit_ids": list(entry["source_unit_ids"]),
                        "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    }
                )
    rows.sort(key=lambda row: row["prompt_id"])
    for previous, current in itertools.pairwise(rows):
        if previous["prompt_id"] == current["prompt_id"]:
            raise ValueError(f"duplicate prompt_id {current['prompt_id']!r} in the prompt bank")
    return rows


def check_mix1_context(l_upper: int, cap: int, max_model_len: int) -> None:
    """Refuse a MIX1 mark whose longest prompt (the upper edge of its L bin) plus its output cap
    does not fit ``max_model_len`` (signed uniform-cap amendment A1, 2026-11-25)."""
    total = int(l_upper) + int(cap)
    if total > int(max_model_len):
        raise ValueError(
            f"MIX1_CONTEXT_EXCEEDS_MAX_MODEL_LEN: L bin upper edge {l_upper} + output cap {cap} "
            f"= {total} > max_model_len {max_model_len}"
        )


def _select_mix_label_free(
    run: RunPlan, ctx: _V3Context, *, phase: str, split: str
) -> Iterator[tuple[str, int]]:
    """DR-3 R3.4: mark uniform over the four MIX1 marks; within a mark the prompts of the
    (L bin, split) cell in their seeded order, cycling. No family is drawn or read."""
    mark_rng = random.Random(_seed(run.run_id, phase, "mix-marks"))
    pointers: dict[int, int] = {}
    while True:
        target, output = _mark_for(run, mark_rng, _MIX_MARKS)
        ids = _cell_ids_v2(ctx, _LABEL_FREE_KEY, target, split, run)
        position = pointers.get(target, 0)
        pointers[target] = position + 1
        yield ids[position % len(ids)], output


def _selector_v4(
    run: RunPlan, ctx: _V3Context, *, phase: str, split: str
) -> Iterator[tuple[str, int]]:
    if run.input_tokens is not None:
        if run.output_max_tokens is None or run.generation_mode is not GenerationMode.FIXED_LENGTH:
            raise ValueError(f"{run.run_id}: campaign v4 has no isolated NATURAL_EOS cell")
        return _select_fixed_length_v2(run, ctx, split=split)
    if run.workload_id == "MIX1" and run.generation_mode is GenerationMode.NATURAL_EOS:
        return _select_mix_label_free(run, ctx, phase=phase, split=split)
    raise ValueError(f"{run.run_id}: no v4 prompt rule for this cell")


def reuses_arrival_schedule(run: RunPlan, source: RunPlan) -> bool:
    """A reusing run takes the measurement arrival schedule of its source exactly when both
    have the same arrival mode, nominal load and inter-arrival shape."""
    return (
        run.arrival_mode is source.arrival_mode
        and run.rho_nominal == source.rho_nominal
        and run.interarrival_shape == source.interarrival_shape
    )


def request_sequence_sources(runs: Sequence[RunPlan]) -> dict[str, RunPlan]:
    """Map each run with ``request_sequence_from`` to its source run (same campaign, model,
    generation mode and seed). Refuses an unknown or ambiguous source, a chain, a source of
    another split, and a source with fewer measurement or warm-up attempts than the run."""
    by_key: dict[tuple[str, str, str, str, int], RunPlan] = {}
    for run in runs:
        by_key[(run.stage, run.cell_id, run.model_id, run.generation_mode.value, run.replicate_seed)] = run
    sources: dict[str, RunPlan] = {}
    for run in runs:
        if run.request_sequence_from is None:
            continue
        parts = run.request_sequence_from.split("/")
        if len(parts) != 2 or not all(parts):
            raise ValueError(f"{run.run_id}: request_sequence_from must be 'STAGE/CELL'")
        source = by_key.get(
            (parts[0], parts[1], run.model_id, run.generation_mode.value, run.replicate_seed)
        )
        if source is None:
            raise ValueError(
                f"{run.run_id}: no run {run.request_sequence_from} with the same model, "
                "generation mode and seed in this campaign"
            )
        if source.request_sequence_from is not None:
            raise ValueError(f"{run.run_id}: its source {source.run_id} reuses another run")
        if source.split is not run.split:
            raise ValueError(f"{run.run_id}: source {source.run_id} is of another split")
        if run.arrival_mode is source.arrival_mode and not reuses_arrival_schedule(run, source):
            # Same arrival process at another load would be neither "same schedule" nor a
            # different process; no signed rule covers it.
            raise ValueError(
                f"{run.run_id}: source {source.run_id} has the same arrival mode but another "
                "load or shape"
            )
        if (
            source.attempt_budget < run.attempt_budget
            or source.warmup_attempt_ceiling < run.warmup_attempt_ceiling
            or source.input_tokens is not None
            or source.workload_id != run.workload_id
        ):
            raise ValueError(
                f"{run.run_id}: source {source.run_id} is shorter than the run or serves another workload"
            )
        sources[run.run_id] = source
    return sources


def _drop_bin_prompts_v4(
    cells: Mapping[tuple[int, str], tuple[str, ...]],
    dropped: frozenset[str],
    served_splits: frozenset[str],
) -> tuple[dict[tuple[str, int, str], tuple[str, ...]], dict[str, int]]:
    """R3 drops for label-free cells; counts are keyed ``"L|split"``.

    The R4(c) floor is decided on the four MIX1 bins of a served split, as the signed coverage
    gate of the label-free slice is (DR-3 R3.3); campaign v4 serves no other bin from the cells.
    """
    mix_bins = {target for target, _output in _MIX_MARKS}
    kept: dict[tuple[str, int, str], tuple[str, ...]] = {}
    counts: dict[str, int] = {}
    for (target, split), ids in sorted(cells.items()):
        remaining = tuple(i for i in ids if i not in dropped)
        key = f"{target}|{split}"
        if len(remaining) != len(ids):
            counts[key] = len(ids) - len(remaining)
        if split in served_splits and target in mix_bins:
            floor = 1 if split == "WARMUP" else _MIN_PROMPTS
            if len(remaining) < floor:
                raise ValueError(
                    f"slice cell {key} keeps {len(remaining)} prompts after R3 drops, "
                    f"fewer than {floor}: the floor applies to every MIX1 bin of a served "
                    f"split, and split {split} is served"
                )
        kept[(_LABEL_FREE_KEY, target, split)] = remaining
    return kept, counts


def _context_v4(
    campaign: CampaignConfig,
    assets: SliceAssetsV4,
    runs: Sequence[RunPlan],
    dropped_prompt_ids: frozenset[str],
) -> tuple[_V3Context, list[dict], list[dict], dict[str, int], list[dict[str, str | None]]]:
    """(context, full bank rows, served bank rows, dropped per cell, exact-fit replacements)."""
    full_rows = build_prompt_bank_v4(assets, output_max_by_l=_V4_OUTPUT_MAX_BY_L)
    for row in full_rows:
        if row["input_tokens"] + row["output_tokens_max"] > campaign.serving.max_model_len:
            raise ValueError(f"prompt {row['prompt_id']} exceeds max_model_len with its output")
    dropped_exact, dropped_bin = _partition_dropped_v2(
        dropped_prompt_ids, {row["prompt_id"]: row for row in full_rows}
    )
    prompt_rows = [row for row in full_rows if row["prompt_id"] not in dropped_prompt_ids]
    served = _served_splits_v2(runs)
    fixed_active, replacements = _exact_fit_active_v2(assets.fixed_length, dropped_exact, served)
    cells, dropped_per_cell = _drop_bin_prompts_v4(assets.cells(), dropped_bin, served)
    ctx = _V3Context(
        bank={row["prompt_id"]: row for row in prompt_rows},
        cells=cells,
        non_empty={},
        fixed_active=fixed_active,
        mix_weights={},
        label_free=True,
        sequence_source=request_sequence_sources(runs),
    )
    return ctx, full_rows, prompt_rows, dropped_per_cell, replacements


def is_final_only_campaign(runs: Sequence[RunPlan]) -> bool:
    """A campaign whose runs are all FINAL (the v4 FINAL campaign)."""
    return bool(runs) and all(run.split is Split.FINAL for run in runs)


def capacity_sources_from_configs(campaign: CampaignConfig, configs_dir: Path) -> tuple[CampaignConfig, ...]:
    """The DEV opening configs a FINAL-only campaign v4 build needs (record 1 of 2026-12-07 §9.1), read
    from ``configs_dir/<campaign id>.toml``; () for any other campaign."""
    from paper1.nvidia_contract import load_campaign

    if campaign.schema_version != V4_SCHEMA_VERSION or not is_final_only_campaign(expand_runs(campaign)):
        return ()
    ids = sorted({CAPACITY_OPENING_CAMPAIGN[r.model_id] for r in expand_runs(campaign)})
    loaded: list[CampaignConfig] = []
    for campaign_id in ids:
        path = Path(configs_dir) / f"{campaign_id}.toml"
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(f"capacity source config {path} is missing (record 1 of 2026-12-07 §9.1)")
        loaded.append(load_campaign(path))
    return tuple(loaded)


def capacity_measurement_rows(
    campaign: CampaignConfig,
    capacity_sources: Sequence[CampaignConfig],
    assets: SliceAssetsV4,
    dropped_prompt_ids: frozenset[str],
) -> tuple[list[dict[str, object]], dict[str, dict[str, object]]] | None:
    """Record 1 of 2026-12-07 §9.1: (labelled rows, sources by model) of FINAL's capacity set, or None.

    None for a campaign with a non-FINAL run (its own TRAIN rows serve CAP-CAL). For a FINAL-only campaign
    every model needs its DEV opening campaign (``CAPACITY_OPENING_CAMPAIGN``) in ``capacity_sources``;
    the rows of the named CAP-CAL source runs are generated exactly as the DEV tree generates them (the
    DEV campaign's own run expansion and prompt context over the same slice and dropped ids), then each
    row gets ``label``, ``model_id`` and ``source_campaign_id``. Refuses a missing source, a source run
    that is not TRAIN, and any FINAL prompt.
    """
    from paper1.nvidia_calibration import cap_cal_source_run_id, cap_cal_source_seeds

    runs = expand_runs(campaign)
    if not is_final_only_campaign(runs):
        return None
    by_id: dict[str, CampaignConfig] = {}
    for source in capacity_sources:
        if source.campaign_id in by_id:
            raise ValueError(f"capacity source {source.campaign_id!r} given twice")
        by_id[source.campaign_id] = source
    models = sorted({run.model_id for run in runs})
    expected = {CAPACITY_OPENING_CAMPAIGN.get(m) for m in models}
    if None in expected:
        raise ValueError(f"no DEV opening campaign for a model of {campaign.campaign_id!r}: {models}")
    if set(by_id) != expected:
        raise ValueError(
            f"CAPACITY_SOURCES_MISMATCH: a FINAL-only campaign v4 needs exactly the DEV opening campaigns "
            f"{sorted(expected)} (record 1 of 2026-12-07 §9.1), got {sorted(by_id)}"
        )
    rows: list[dict[str, object]] = []
    sources: dict[str, dict[str, object]] = {}
    for model_id in models:
        dev = by_id[CAPACITY_OPENING_CAMPAIGN[model_id]]
        if dev.schema_version != campaign.schema_version:
            raise ValueError(f"capacity source {dev.campaign_id!r} is not a campaign v4 config")
        dev_runs = expand_runs(dev)
        dev_ctx = _context_v4(dev, assets, dev_runs, dropped_prompt_ids)[0]
        by_run = {run.run_id: run for run in dev_runs}
        run_ids: list[str] = []
        for seed in cap_cal_source_seeds(dev.campaign_id):
            run_id = cap_cal_source_run_id(dev.campaign_id, model_id, seed)
            run = by_run.get(run_id)
            if run is None:
                raise ValueError(f"capacity source run {run_id!r} is not a run of {dev.campaign_id!r}")
            if run.split is not Split.TRAIN or run.model_id != model_id:
                raise ValueError(f"capacity source run {run_id!r} is not a TRAIN run of {model_id}")
            open_loop = run.arrival_mode in _OPEN_MODES
            for row in _iter_attempt_rows_v2((run,), dev_ctx, phase="MEASUREMENT", open_loop=open_loop):
                if row["split"] != "TRAIN" or dev_ctx.bank[str(row["prompt_id"])]["split"] != "TRAIN":
                    raise ValueError(f"capacity source run {run_id!r} serves a non-TRAIN prompt")
                rows.append(
                    {**row, "label": CAPACITY_MEASUREMENT_LABEL, "model_id": model_id,
                     "source_campaign_id": dev.campaign_id}
                )
            run_ids.append(run_id)
        sources[model_id] = {
            "campaign_id": dev.campaign_id,
            "campaign_sha256": hashlib.sha256(dev.to_json_bytes()).hexdigest(),
            "source_path": f"workloads/{CAPACITY_SOURCES_DIRNAME}/{dev.campaign_id}.json",
            "run_ids": run_ids,
        }
    return rows, sources


def _build_assets_v4(
    config: AssetBuildConfig,
    snapshot_paths: Mapping[str, SnapshotPath],
    destination: Path,
    *,
    dropped_prompt_ids: frozenset[str],
) -> AssetManifest:
    """Schema 1.3.0: prompt bank and the four inventories from a label-free slice.

    Everything that can refuse is checked before the staging directory is created, as in the
    v3 build. Rows carry no ``family``; MIX1 runs draw a mark uniformly and take the prompts of
    the (L bin, split) cell in order; a run with ``request_sequence_from`` sends its source
    run's request sequence.
    """
    if type(config) is not AssetBuildConfig or config.slice_dir is None:
        raise ValueError("schema 1.3.0 campaigns require AssetBuildConfig.slice_dir")
    if type(dropped_prompt_ids) is not frozenset or not all(
        type(item) is str for item in dropped_prompt_ids
    ):
        raise ValueError("dropped_prompt_ids must be a frozenset of prompt ids")
    slice_dir = Path(config.slice_dir)
    runs = expand_runs(config.campaign)
    if any(run.weights_required for run in runs):
        raise ValueError("campaign v4 has no weighted workload (MIX2 is not part of it)")
    tokenizers, snapshot_inputs = _validate_inputs(config, snapshot_paths, destination)
    del tokenizers
    tokenizer_equivalent = _tokenizer_equivalent_v2(snapshot_inputs)
    assets = load_slice_assets_v4(slice_dir)
    l_bins = assets.manifest["l_bins"]
    for target, cap in _MIX_MARKS:
        check_mix1_context(
            l_upper=int(l_bins[str(target)][1]),
            cap=cap,
            max_model_len=config.campaign.serving.max_model_len,
        )
    ctx, full_rows, prompt_rows, dropped_per_cell, replacements = _context_v4(
        config.campaign, assets, runs, dropped_prompt_ids
    )
    full_split = {row["prompt_id"]: row["split"] for row in full_rows}
    capacity = capacity_measurement_rows(
        config.campaign, config.capacity_sources, assets, dropped_prompt_ids
    )
    if capacity is None and config.capacity_sources:
        raise ValueError("capacity_sources apply to a FINAL-only campaign v4 (record 1 of 2026-12-07 §9.1)")
    for phase in ("MEASUREMENT", "WARMUP"):
        for open_loop in (False, True):
            for _row in _iter_attempt_rows_v2(runs, ctx, phase=phase, open_loop=open_loop):
                pass
    slice_bytes = {name: _read_regular_bytes(slice_dir / name) for name in _SLICE_COPY_NAMES_V4}

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    parent_fd = _open_directory(destination.parent)
    staging: Path | None = None
    try:
        staging = Path(
            tempfile.mkdtemp(prefix=f".{destination.name}.staging-", dir=destination.parent)
        )
        staging_identity = staging.lstat()
        workloads = staging / "workloads"
        _write_json(workloads / "campaign.json", json.loads(config.campaign.to_json_bytes()))
        bank_path = workloads / _PROMPT_BANK_V2_NAME
        with bank_path.open("xb") as handle:
            for row in prompt_rows:
                handle.write(canonical_json_bytes(row))
        (workloads / "slice").mkdir()
        for name, contents in slice_bytes.items():
            with (workloads / "slice" / name).open("xb") as handle:
                handle.write(contents)
        for model_id, snapshot in sorted(snapshot_paths.items()):
            _retain_snapshot_files(snapshot, staging / "snapshots" / model_id)
            snapshot_inputs[model_id]["retained_root"] = (Path("snapshots") / model_id).as_posix()
        snapshot_inventory_digest = _snapshot_inventory_digest(snapshot_inputs)
        tokenizer_receipt_path = workloads / "tokenizer-input-receipt.json"
        _write_json(
            tokenizer_receipt_path,
            {
                "schema_version": "nvidia-tokenizer-input-receipt-v1",
                "label": config.tokenizer_label,
                "snapshot_inventory_sha256": snapshot_inventory_digest,
                "snapshot_inputs": snapshot_inputs,
            },
        )
        source_inventory = package_release_sources(
            config.source_root, config.source_allowlist, staging / "source"
        )
        counts: dict[str, int] = {}
        run_hashes: dict[str, dict[str, str]] = {"MEASUREMENT": {}, "WARMUP": {}}
        for name, filename, phase, open_loop in _INVENTORY_SPECS_V2:
            count, hashes = _write_attempts_v2(
                workloads / filename, runs, ctx, phase=phase, open_loop=open_loop
            )
            counts[name] = count
            run_hashes[phase].update(hashes)
        capacity_block: dict[str, object] | None = None
        if capacity is not None:
            capacity_rows, capacity_sources = capacity
            capacity_path = workloads / CAPACITY_MEASUREMENT_INVENTORY_NAME
            with capacity_path.open("xb") as handle:
                for row in capacity_rows:
                    handle.write(canonical_json_bytes(row))
            (workloads / CAPACITY_SOURCES_DIRNAME).mkdir()
            for source in config.capacity_sources:
                with (workloads / CAPACITY_SOURCES_DIRNAME / f"{source.campaign_id}.json").open("xb") as handle:
                    handle.write(source.to_json_bytes())
            capacity_block = {
                "label": CAPACITY_MEASUREMENT_LABEL,
                "rule": "record-1-2026-12-07-section-9.1",
                "inventory_path": capacity_path.relative_to(staging).as_posix(),
                "inventory_sha256": _sha256_regular(capacity_path),
                "row_count": len(capacity_rows),
                "sources": capacity_sources,
            }
        expected_measurement = sum(run.attempt_budget for run in runs)
        expected_warmup = sum(run.warmup_attempt_ceiling for run in runs)
        if counts["MEASUREMENT_CLOSED"] + counts["MEASUREMENT_OPEN"] != expected_measurement:
            raise ValueError(f"measurement inventory does not retain {expected_measurement} attempts")
        if counts["WARMUP_CLOSED"] + counts["WARMUP_OPEN"] != expected_warmup:
            raise ValueError(f"warmup inventory does not retain {expected_warmup} potential attempts")
        provenance_kinds = {item["provenance_kind"] for item in snapshot_inputs.values()}
        if len(provenance_kinds) != 1:
            raise ValueError("mixed synthetic and local tokenizer snapshots are unsupported")
        synthetic = provenance_kinds == {"SYNTHETIC_FIXTURE"}
        manifest = {
            "schema_version": _MANIFEST_SCHEMA_V4,
            "campaign_sha256": hashlib.sha256(config.campaign.to_json_bytes()).hexdigest(),
            "tokenizer_validation": (
                "SYNTHETIC_FIXTURE_ONLY" if synthetic else "LOCAL_TOKENIZER_INPUTS_CHECKED"
            ),
            "tokenizer_label": config.tokenizer_label,
            "full_weights_verified": False,
            "production_main_assets": False,
            "repeated_prompts_within_split": True,
            "tokenizer_input_receipt": {
                "path": tokenizer_receipt_path.relative_to(staging).as_posix(),
                "sha256": _sha256_regular(tokenizer_receipt_path),
                "label": config.tokenizer_label,
                "snapshot_inventory_sha256": snapshot_inventory_digest,
            },
            "prompt_bank_policy": _PROMPT_BANK_POLICY_V4,
            "prompt_bank_v2_sha256": prompt_bank_v2_sha256(prompt_rows),
            "slice_mode": _SLICE_MODE_LABEL_FREE,
            "slice_bindings": dict(assets.manifest["bindings"])
            | {"slice_manifest_sha256": _sha256_regular(slice_dir / _SLICE_MANIFEST_NAME)},
            "empty_bins": list(assets.coverage["empty_bins"]),
            "request_sequence_sources": {
                run_id: source.run_id for run_id, source in sorted(ctx.sequence_source.items())
            },
            "tokenizer_equivalent": tokenizer_equivalent,
            "dropped_prompt_ids": sorted(d for d in dropped_prompt_ids if full_split[d] != "FINAL"),
            "dropped_prompt_ids_final": sorted(
                d for d in dropped_prompt_ids if full_split[d] == "FINAL"
            ),
            "dropped_prompts": dropped_per_cell,
            "exact_fit_replacements": replacements,
            "attempt_counts": counts
            | {"MEASUREMENT": expected_measurement, "WARMUP_POTENTIAL": expected_warmup},
            "run_inventory_sha256": run_hashes,
            "snapshot_inputs": snapshot_inputs,
            "source_inventory": [asdict(item) for item in source_inventory.files],
            "source_inventory_digest": source_inventory.build_code_sha256,
            "lock_inventory": list(source_inventory.lock_files),
            "known_limitations": _KNOWN_LIMITATIONS_V4,
            "files": _inventory_hashes(staging),
        }
        if capacity_block is not None:
            manifest[CAPACITY_MEASUREMENT_MANIFEST_KEY] = capacity_block
        _write_json(staging / "manifest.json", manifest)
        _publish_staging(staging, destination, parent_fd, staging_identity)
        staging = None
    except Exception:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging)
        raise
    finally:
        os.close(parent_fd)
    return _load_manifest(destination)


def manifest_field_set_errors(raw: Mapping[str, object], *, final_only: bool | None = None) -> list[str]:
    """The one field-set check of a built workload manifest (reviewer ruling 2026-12-10 Q46; D5).

    Schema 2.1.0: exactly ``_MANIFEST_FIELDS_V2``. Schema 2.2.0: exactly ``_MANIFEST_FIELDS_V4``, plus the
    ``capacity_measurement`` block (record 1 of 2026-12-07 §9.1) when the campaign is FINAL-only (the builder's own
    predicate, ``is_final_only_campaign``) and never otherwise. ``final_only=None`` (the campaign could not be read;
    its own check reports why) leaves the block optional. Other schemas: no field-set rule here ([]).
    """
    schema = raw.get("schema_version")
    if schema == "2.1.0":
        expected, optional, label = _MANIFEST_FIELDS_V2, frozenset(), "v2"
    elif schema == "2.2.0":
        block = frozenset({CAPACITY_MEASUREMENT_MANIFEST_KEY})
        expected = _MANIFEST_FIELDS_V4 | (block if final_only else frozenset())
        optional, label = (block if final_only is None else frozenset()), "v4"
    else:
        return []
    missing = sorted(expected - set(raw))
    unexpected = sorted(set(raw) - expected - optional)
    if missing or unexpected:
        return [f"{label} manifest field set mismatch: missing {missing}, unexpected {unexpected}"]
    return []


def manifest_is_final_only(root: Path) -> bool | None:
    """Whether the tree's campaign (``workloads/campaign.json``) is FINAL-only; None when it cannot be read."""
    try:
        campaign = _campaign_from_json(_read_json(Path(root) / "workloads" / "campaign.json"))
        return is_final_only_campaign(expand_runs(campaign))
    except Exception:  # noqa: BLE001 - the campaign's own verification reports why
        return None


def manifest_field_set_errors_for_tree(root: Path, raw: Mapping[str, object]) -> list[str]:
    """``manifest_field_set_errors`` for the manifest of the tree at ``root`` (its campaign decides the block)."""
    final_only = manifest_is_final_only(root) if raw.get("schema_version") == "2.2.0" else None
    return manifest_field_set_errors(raw, final_only=final_only)


def _check_manifest_header_v4(
    raw: Mapping[str, object], errors: list[str], *, final_only: bool | None = None
) -> None:
    errors.extend(manifest_field_set_errors(raw, final_only=final_only))
    if raw.get("full_weights_verified") is not False:
        errors.append("Task2 must never claim full model weights verified")
    if raw.get("production_main_assets") is not False:
        errors.append("Task2 assets must remain non-production until later gates")
    if raw.get("repeated_prompts_within_split") is not True:
        errors.append("repeated prompt policy must remain true")
    if raw.get("prompt_bank_policy") != _PROMPT_BANK_POLICY_V4:
        errors.append("prompt bank policy is not the v4 label-free policy")
    if raw.get("known_limitations") != _KNOWN_LIMITATIONS_V4:
        errors.append("known limitations metadata mismatch")
    if raw.get("slice_mode") != _SLICE_MODE_LABEL_FREE:
        errors.append(f"slice_mode must be {_SLICE_MODE_LABEL_FREE}")
    for key in ("dropped_prompt_ids", "dropped_prompt_ids_final"):
        dropped = raw.get(key)
        if (
            not isinstance(dropped, list)
            or not all(type(item) is str for item in dropped)
            or dropped != sorted(set(dropped))
        ):
            errors.append(f"{key} must be a sorted list of unique prompt ids")


def _load_campaign_v4(root: Path, raw: Mapping[str, object], errors: list[str]) -> CampaignConfig:
    campaign_bytes = _read_regular_bytes(root / "workloads" / "campaign.json")
    campaign = _campaign_from_json(json.loads(campaign_bytes))
    if campaign_bytes != campaign.to_json_bytes():
        errors.append("campaign is not canonical")
    if hashlib.sha256(campaign_bytes).hexdigest() != raw.get("campaign_sha256"):
        errors.append("campaign checksum provenance mismatch")
    if campaign.schema_version != V4_SCHEMA_VERSION:
        errors.append(
            f"v4 assets require a schema {V4_SCHEMA_VERSION} campaign, found {campaign.schema_version}"
        )
    return campaign


def _read_bank_v4(root: Path, raw: Mapping[str, object], errors: list[str]) -> list[dict]:
    data = _read_regular_bytes(root / "workloads" / _PROMPT_BANK_V2_NAME)
    if hashlib.sha256(data).hexdigest() != raw.get("prompt_bank_v2_sha256"):
        errors.append(f"prompt_bank_v2_sha256 does not match workloads/{_PROMPT_BANK_V2_NAME}")
    rows: list[dict] = []
    # Lines end with "\n" only; str.splitlines() would also split inside a prompt text that
    # holds U+2028, U+0085 or similar characters (the bank is not ASCII-escaped).
    lines = [part + "\n" for part in data.decode("utf-8").split("\n")]
    if lines and lines[-1] == "\n":
        lines.pop()
    for number, line in enumerate(lines, start=1):
        row = json.loads(line)
        if not isinstance(row, dict) or set(row) != _PROMPT_BANK_V4_KEYS:
            raise ValueError(
                f"{_PROMPT_BANK_V2_NAME} line {number}: bank row schema mismatch (a label-free "
                "bank row has no family key)"
            )
        if line.encode("utf-8") != canonical_json_bytes(row):
            errors.append(f"{_PROMPT_BANK_V2_NAME} line {number}: not canonical JSON")
        rows.append(row)
    ids = [row["prompt_id"] for row in rows]
    if ids != sorted(set(ids)):
        errors.append(f"{_PROMPT_BANK_V2_NAME}: prompt ids are not sorted and unique")
    return rows


def _check_bank_rows_v4(
    rows: Sequence[Mapping[str, object]], campaign: CampaignConfig | None, errors: list[str]
) -> None:
    for row in rows:
        prompt_id = row["prompt_id"]
        tokens, l_bin = row["input_tokens"], row["l_bin"]
        if type(prompt_id) is not str or "VAULT" in prompt_id:
            errors.append(f"VAULT or malformed prompt id {prompt_id!r} in the prompt bank")
            continue
        if row["split"] not in _SPLITS:
            errors.append(f"prompt {prompt_id}: unknown split {row['split']!r}")
        if not _strict_int(tokens) or not _strict_int(l_bin) or l_bin not in _SLICE_L_BINS:
            errors.append(f"prompt {prompt_id}: input_tokens/l_bin are not a slice L bin count")
            continue
        text = row["prompt_text"]
        if type(text) is not str or row["prompt_sha256"] != hashlib.sha256(
            text.encode("utf-8")
        ).hexdigest():
            errors.append(f"prompt {prompt_id}: prompt_sha256 does not match prompt_text")
        if row["prompt_source"] == PROMPT_SOURCE_SLICE:
            lo, hi = _SLICE_L_BINS[l_bin]
            if not lo <= tokens <= hi:
                errors.append(
                    f"prompt {prompt_id}: input_tokens {tokens} outside the bin [{lo}, {hi}] "
                    f"of L = {l_bin}"
                )
            if row["target_l"] is not None:
                errors.append(f"prompt {prompt_id}: slice row target_l malformed")
        elif row["prompt_source"] == PROMPT_SOURCE_EXACT_FIT:
            if tokens != row["target_l"] or l_bin != row["target_l"]:
                errors.append(
                    f"prompt {prompt_id}: exact-fit input_tokens {tokens} (l_bin {l_bin}) "
                    f"!= target_l {row['target_l']}"
                )
        else:
            errors.append(f"prompt {prompt_id}: unknown prompt_source {row['prompt_source']!r}")
        if row["output_tokens_max"] != _V4_OUTPUT_MAX_BY_L[l_bin]:
            errors.append(f"prompt {prompt_id}: output_tokens_max is not the R12 value")
        if campaign is not None and (
            _strict_int(row["output_tokens_max"])
            and tokens + row["output_tokens_max"] > campaign.serving.max_model_len
        ):
            errors.append(f"prompt {prompt_id}: exceeds max_model_len with its output")


def _check_slice_bindings_v4(root: Path, raw: Mapping[str, object], errors: list[str]) -> None:
    slice_dir = root / "workloads" / "slice"
    present = {path.name for path in _walk_regular_files(slice_dir)}
    if present != set(_SLICE_COPY_NAMES_V4):
        errors.append(f"workloads/slice holds {sorted(present)}, expected {sorted(_SLICE_COPY_NAMES_V4)}")
    bindings = raw.get("slice_bindings")
    if not isinstance(bindings, dict) or set(bindings) != {
        *_SLICE_BINDING_KEYS_V4,
        "slice_manifest_sha256",
    }:
        errors.append("slice_bindings schema mismatch")
        bindings = {}
    manifest_path = slice_dir / _SLICE_MANIFEST_NAME
    if bindings.get("slice_manifest_sha256") != _sha256_regular(manifest_path):
        errors.append(
            f"slice_bindings.slice_manifest_sha256 does not match workloads/slice/{_SLICE_MANIFEST_NAME}"
        )
    if bindings.get("p1a_sha256") != _sha256_regular(slice_dir / _P1A_NAME):
        errors.append(f"slice_bindings.p1a_sha256 does not match workloads/slice/{_P1A_NAME}")
    copied = _read_json(manifest_path)
    copied_bindings = copied.get("bindings") if isinstance(copied, dict) else None
    if not isinstance(copied_bindings, dict) or any(
        bindings.get(key) != copied_bindings.get(key) for key in _SLICE_BINDING_KEYS_V4
    ):
        errors.append(
            f"slice_bindings differ from the bindings of workloads/slice/{_SLICE_MANIFEST_NAME}"
        )


def _rebuild_context_v4(
    root: Path,
    raw: Mapping[str, object],
    campaign: CampaignConfig,
    bank_rows: Sequence[Mapping[str, object]] | None,
    errors: list[str],
    runs: Sequence[RunPlan],
) -> _V3Context:
    assets = load_slice_assets_v4(root / "workloads" / "slice")
    if raw.get("empty_bins") != list(assets.coverage["empty_bins"]):
        errors.append("empty_bins differ from the copied coverage report")
    dropped_raw = raw.get("dropped_prompt_ids")
    dropped_final_raw = raw.get("dropped_prompt_ids_final")
    non_final = frozenset(dropped_raw) if isinstance(dropped_raw, list) else frozenset()
    final = frozenset(dropped_final_raw) if isinstance(dropped_final_raw, list) else frozenset()
    dropped = non_final | final
    ctx, full_rows, rebuilt, dropped_per_cell, replacements = _context_v4(
        campaign, assets, runs, dropped
    )
    full_bank = {row["prompt_id"]: row for row in full_rows}
    misfiled = sorted(
        [d for d in non_final if full_bank[d]["split"] == "FINAL"]
        + [d for d in final if full_bank[d]["split"] != "FINAL"]
    )
    if misfiled:
        errors.append(
            "dropped_prompt_ids_final must hold exactly the FINAL drops (ruling R25): "
            f"{len(misfiled)} misfiled ids"
        )
    if bank_rows is not None:
        on_disk = {row["prompt_id"] for row in bank_rows}
        leaked = sorted(dropped & on_disk)
        if leaked:
            errors.append(f"dropped prompt ids present in the prompt bank: {leaked[:5]}")
        differing = sorted(
            {row["prompt_id"] for row in rebuilt}.symmetric_difference(on_disk)
            | {row["prompt_id"] for row, disk in zip(rebuilt, bank_rows, strict=False) if row != disk}
        )
        if len(rebuilt) != len(bank_rows) or differing:
            errors.append(
                f"prompt bank differs from the bank rebuilt from the copied slice files: {differing[:5]}"
            )
    if raw.get("exact_fit_replacements") != replacements:
        errors.append("exact_fit_replacements are not re-derived from dropped_prompt_ids")
    if raw.get("dropped_prompts") != dropped_per_cell:
        errors.append("dropped_prompts are not re-derived from dropped_prompt_ids")
    expected_sources = {run_id: src.run_id for run_id, src in sorted(ctx.sequence_source.items())}
    if raw.get("request_sequence_sources") != expected_sources:
        errors.append("request_sequence_sources are not re-derived from the campaign")
    if bank_rows is None:
        return ctx
    return _V3Context(
        bank={row["prompt_id"]: row for row in bank_rows},
        cells=ctx.cells,
        non_empty={},
        fixed_active=ctx.fixed_active,
        mix_weights={},
        label_free=True,
        sequence_source=ctx.sequence_source,
    )


def _verify_capacity_measurement_v4(
    root: Path, raw: Mapping[str, object], runs: Sequence[RunPlan], errors: list[str]
) -> None:
    """Record 1 of 2026-12-07 §9.1-9.2: the labelled capacity set of a FINAL-only tree, re-derived.

    A tree of a campaign with a non-FINAL run has no block. A FINAL-only tree has one; its source
    campaign configs are read from ``workloads/capacity-sources/``, their digests checked, and the rows
    re-generated from the copied slice and the dropped ids; the inventory must equal them byte for byte.
    """
    block = raw.get(CAPACITY_MEASUREMENT_MANIFEST_KEY)
    if not is_final_only_campaign(runs):
        if block is not None:
            errors.append("capacity_measurement is only part of a FINAL-only campaign v4 tree")
        return
    if not isinstance(block, Mapping) or not isinstance(block.get("sources"), Mapping):
        errors.append("a FINAL-only campaign v4 tree must carry the capacity_measurement block (record 1 §9.1)")
        return
    if block.get("label") != CAPACITY_MEASUREMENT_LABEL:
        errors.append(f"capacity_measurement label must be {CAPACITY_MEASUREMENT_LABEL}")
    sources: list[CampaignConfig] = []
    for model_id, entry in sorted(block["sources"].items()):
        if not isinstance(entry, Mapping):
            errors.append(f"capacity_measurement source of {model_id} is not an object")
            return
        path = root / str(_safe_relative(entry.get("source_path"), "capacity source path"))
        body = _read_regular_bytes(path)
        if hashlib.sha256(body).hexdigest() != entry.get("campaign_sha256"):
            errors.append(f"capacity source {path.name} does not match its campaign_sha256")
        sources.append(_campaign_from_json(json.loads(body)))
    campaign = _campaign_from_json(_read_json(root / "workloads" / "campaign.json"))
    dropped = frozenset(raw.get("dropped_prompt_ids") or ()) | frozenset(raw.get("dropped_prompt_ids_final") or ())
    rebuilt = capacity_measurement_rows(
        campaign, sources, load_slice_assets_v4(root / "workloads" / "slice"), dropped
    )
    if rebuilt is None:
        errors.append("capacity_measurement could not be re-derived")
        return
    rows, rebuilt_sources = rebuilt
    expected = b"".join(canonical_json_bytes(row) for row in rows)
    path = root / str(_safe_relative(block.get("inventory_path"), "capacity inventory path"))
    if _read_regular_bytes(path) != expected:
        errors.append("capacity measurement inventory differs from the rows re-derived from its sources")
    if block.get("inventory_sha256") != _sha256_regular(path) or block.get("row_count") != len(rows):
        errors.append("capacity_measurement inventory_sha256 or row_count does not match the inventory")
    if dict(block["sources"]) != rebuilt_sources:
        errors.append("capacity_measurement sources are not re-derived from the source configs")


def _verify_assets_v4(
    root: Path,
    raw: Mapping[str, object],
    synthetic_tokenizers: Mapping[str, ChatTokenizer] | None,
    errors: list[str],
) -> None:
    """Manifest schema 2.2.0 (v4, label-free): every check runs and every failure is collected."""
    _check_manifest_header_v4(raw, errors, final_only=manifest_is_final_only(root))
    _v2_step(errors, "file inventory", _verify_file_inventory, root, raw.get("files"), errors)
    campaign = _v2_step(errors, "campaign", _load_campaign_v4, root, raw, errors)
    bank_rows = _v2_step(errors, "prompt bank", _read_bank_v4, root, raw, errors)
    if bank_rows is not None:
        _check_bank_rows_v4(bank_rows, campaign, errors)
    _v2_step(errors, "slice bindings", _check_slice_bindings_v4, root, raw, errors)
    ctx = None
    runs: tuple[RunPlan, ...] | None = None
    if campaign is not None:
        runs = _v2_step(errors, "run expansion", expand_runs, campaign)
    if campaign is not None and runs is not None:
        ctx = _v2_step(
            errors, "slice rebuild", _rebuild_context_v4, root, raw, campaign, bank_rows, errors, runs
        )
        tokenizers = _v2_step(
            errors,
            "retained snapshots",
            _validate_retained_snapshots,
            root,
            raw,
            campaign,
            synthetic_tokenizers,
        )
        if tokenizers is not None and bank_rows is not None:
            _v2_step(errors, "token recount", _recount_bank_v2, bank_rows, tokenizers, errors)
    equivalent = _v2_step(
        errors, "tokenizer equivalence", _tokenizer_equivalent_v2, raw.get("snapshot_inputs")
    )
    if raw.get("tokenizer_equivalent") is not equivalent:
        errors.append("tokenizer_equivalent is not re-derived from the retained snapshot digests")
    _v2_step(errors, "tokenizer input receipt", _verify_tokenizer_receipt, root, raw)
    _v2_step(errors, "source inventory", _verify_source_inventory, root, raw, errors)
    if campaign is not None and runs is not None:
        bank = (
            {row["prompt_id"]: row for row in bank_rows}
            if bank_rows is not None
            else (dict(ctx.bank) if ctx is not None else {})
        )
        if bank:
            _v2_step(errors, "inventory scan", _scan_inventories_v2, root, runs, bank, errors)
        if ctx is not None:
            _replay_inventories_v2(root, raw, runs, ctx, errors)
        _v2_step(errors, "capacity measurement set", _verify_capacity_measurement_v4, root, raw, runs, errors)
