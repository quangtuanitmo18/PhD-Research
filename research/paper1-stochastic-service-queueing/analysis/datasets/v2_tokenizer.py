"""Pinned real-tokenizer qualification, context length envelope, and offline fallback audit for Paper 1 synthetic workloads."""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from analysis.datasets.v2_loader import _DictAccessMixin, canonical_json_bytes, extract_prompt_text
from paper1.nvidia_release import _has_symlink_in_path
from paper1.tokenization import count_chat_input_tokens

PINNED_MODELS: tuple[str, ...] = ("main7b", "external3b")

PINNED_CHAT_TEMPLATE_SHA256: str = (
    "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
)

PINNED_REVISIONS: Mapping[str, str] = {
    "main7b": "a09a35458c702b33eeacc393d103063234e8bc28",
    "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
}

DEFAULT_MAX_CONTEXT_LEN: int = 8192

STATUS_VERIFIED: str = "LOCAL_TOKENIZER_VERIFIED"
STATUS_INCONCLUSIVE: str = "INCONCLUSIVE_TOKENIZER_UNAVAILABLE"
STATUS_FAIL: str = "FAIL"

EXPECTED_QWEN2_PRETOKENIZER_PATTERN: str = (
    r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
)


def _unicode_category_ranges(prefix: str) -> str:
    """Builds a compact regex character-class range string for all Unicode codepoints whose category starts with `prefix`."""
    parts: list[str] = []
    start: int | None = None
    for cp in range(0x110000):
        if unicodedata.category(chr(cp)).startswith(prefix):
            if start is None:
                start = cp
        elif start is not None:
            end = cp - 1
            parts.append(
                re.escape(chr(start))
                if start == end
                else f"{re.escape(chr(start))}-{re.escape(chr(end))}"
            )
            start = None
    if start is not None:
        parts.append(f"{re.escape(chr(start))}-{re.escape(chr(0x10FFFF))}")
    return "".join(parts)


_UNICODE_L_RANGES: str = _unicode_category_ranges("L")
_UNICODE_N_RANGES: str = _unicode_category_ranges("N")


@dataclass(frozen=True, slots=True)
class TokenMismatchRecord(_DictAccessMixin):
    """Record of a prompt whose counted input tokens do not match expected_input_tokens."""

    prompt_id: str
    model_id: str
    split: str
    expected_input_tokens: int
    observed_input_tokens: int
    diff: int
    prompt_sha256: str = ""


@dataclass(frozen=True, slots=True)
class ContextLengthViolationRecord(_DictAccessMixin):
    """Record of a prompt exceeding the serving engine context window limit."""

    prompt_id: str
    model_id: str
    split: str
    input_tokens: int
    output_tokens_max: int
    total_context_tokens: int
    context_limit: int
    excess_tokens: int


@dataclass(frozen=True, slots=True)
class TemplateMismatchRecord(_DictAccessMixin):
    """Record of a model whose chat template SHA-256 does not match pinned value."""

    model_id: str
    expected_sha256: str
    observed_sha256: str | None


@dataclass(frozen=True, slots=True)
class RevisionMismatchRecord(_DictAccessMixin):
    """Record of a model whose on-disk revision does not match expected revision."""

    model_id: str
    expected_revision: str
    observed_revision: str | None


@dataclass(frozen=True, slots=True)
class TokenizerAuditResult(_DictAccessMixin):
    """Consolidated tokenizer qualification and context envelope audit result."""

    status: str
    mismatches: list[TokenMismatchRecord]
    template_sha256_verified: bool
    revision_verified: bool
    context_length_violations: list[ContextLengthViolationRecord]
    details: str
    template_mismatches: list[TemplateMismatchRecord] = field(default_factory=list)
    revision_mismatches: list[RevisionMismatchRecord] = field(default_factory=list)
    total_prompts_checked: int = 0
    models_checked: tuple[str, ...] = ("main7b", "external3b")
    provenance_verified: bool = False
    retained_snapshot_bpe_status: str = "NOT_EVALUATED"
    retained_snapshot_bpe_verified: bool = False
    retained_snapshot_bpe_mismatches: list[TokenMismatchRecord] = field(default_factory=list)
    retained_snapshot_bpe_prompts_checked: int = 0
    autotokenizer_loader_status: str = STATUS_INCONCLUSIVE
    bpe_autotokenizer_equivalence_status: str = STATUS_INCONCLUSIVE
    bpe_autotokenizer_equivalence_verified: bool = False
    bpe_autotokenizer_mismatches: list[TokenMismatchRecord] = field(default_factory=list)
    chat_template_sha256: str = PINNED_CHAT_TEMPLATE_SHA256

    @property
    def is_inconclusive(self) -> bool:
        return self.status == STATUS_INCONCLUSIVE

    @property
    def is_verified(self) -> bool:
        return (
            self.status == STATUS_VERIFIED
            and len(self.mismatches) == 0
            and len(self.context_length_violations) == 0
            and len(self.retained_snapshot_bpe_mismatches) == 0
            and len(self.bpe_autotokenizer_mismatches) == 0
            and self.bpe_autotokenizer_equivalence_status != STATUS_FAIL
            and self.template_sha256_verified
            and self.revision_verified
            and self.provenance_verified
        )

    def to_dict(self) -> dict[str, Any]:
        d = _DictAccessMixin.to_dict(self)
        d["models_checked"] = list(self.models_checked)
        d["is_inconclusive"] = self.is_inconclusive
        d["is_verified"] = self.is_verified
        return d


def check_context_lengths(
    prompts: Sequence[dict[str, Any]],
    max_context_length: int = DEFAULT_MAX_CONTEXT_LEN,
) -> list[ContextLengthViolationRecord]:
    """Validates that all prompts have input_tokens + output_tokens_max <= max_context_length."""
    violations: list[ContextLengthViolationRecord] = []
    for p in prompts:
        inp = int(p.get("expected_input_tokens", 0))
        out = int(p.get("output_tokens_max", 0))
        total = inp + out
        if total > max_context_length:
            violations.append(
                ContextLengthViolationRecord(
                    prompt_id=str(p.get("prompt_id", "")),
                    model_id=str(p.get("model_id", "")),
                    split=str(p.get("split", "")),
                    input_tokens=inp,
                    output_tokens_max=out,
                    total_context_tokens=total,
                    context_limit=max_context_length,
                    excess_tokens=total - max_context_length,
                )
            )
    return violations


def verify_template_sha256(
    chat_template: str, expected_sha256: str = PINNED_CHAT_TEMPLATE_SHA256
) -> bool:
    """Checks whether the SHA-256 digest of chat_template matches expected."""
    computed = hashlib.sha256(chat_template.encode("utf-8")).hexdigest()
    return computed == expected_sha256


def verify_model_revision(revision_text: str, expected_revision: str) -> bool:
    """Checks whether revision string matches expected revision."""
    return revision_text.strip() == expected_revision.strip()


def verify_snapshot_provenance(
    snapshot_root: Path | str, tokenizer_receipt: dict[str, Any]
) -> tuple[bool, list[str]]:
    """Verifies that all files declared in tokenizer receipt match files on disk."""
    root = Path(snapshot_root)
    errors: list[str] = []
    if not isinstance(tokenizer_receipt, dict):
        return False, ["Malformed receipt: tokenizer_receipt is not a dict"]

    snapshot_inputs = tokenizer_receipt.get("snapshot_inputs", {})
    if not isinstance(snapshot_inputs, dict):
        return False, ["Malformed receipt: snapshot_inputs is not a dict"]

    expected_inv_sha = tokenizer_receipt.get("snapshot_inventory_sha256")
    if (
        expected_inv_sha is not None
        and tokenizer_receipt.get("label") != "synthetic-test-receipt"
    ):
        if not isinstance(expected_inv_sha, str):
            errors.append("Malformed receipt: snapshot_inventory_sha256 must be a string")
        else:
            actual_inv_sha = hashlib.sha256(canonical_json_bytes(snapshot_inputs)).hexdigest()
            if actual_inv_sha != expected_inv_sha:
                errors.append(
                    f"snapshot_inventory_sha256 mismatch: expected {expected_inv_sha}, got {actual_inv_sha}"
                )

    for m_id in PINNED_MODELS:
        if m_id not in snapshot_inputs:
            errors.append(f"Missing model entry for {m_id} in tokenizer receipt snapshot_inputs")

    for model_id, model_data in snapshot_inputs.items():
        if not isinstance(model_data, dict):
            errors.append(f"Malformed model entry for {model_id} in tokenizer receipt")
            continue
        cfg_rev = model_data.get("configured_revision")
        snap_rev = model_data.get("snapshot_revision")
        if (
            cfg_rev is not None
            and snap_rev is not None
            and str(cfg_rev).strip() != str(snap_rev).strip()
        ):
            errors.append(
                f"Revision mismatch in receipt for {model_id}: configured_revision={cfg_rev} vs snapshot_revision={snap_rev}"
            )
        files = model_data.get("files", [])
        if not isinstance(files, list):
            errors.append(f"Malformed files list for {model_id} in tokenizer receipt")
            continue
        model_dir = root / model_id
        if not model_dir.is_dir():
            errors.append(f"Model directory missing for {model_id} at {model_dir}")
            continue

        for f_spec in files:
            if not isinstance(f_spec, dict):
                errors.append(f"Malformed file specification in {model_id} files list: {f_spec}")
                continue
            rel_path = f_spec.get("path")
            expected_sha = f_spec.get("sha256")
            expected_size = f_spec.get("size_bytes")
            if (
                not isinstance(rel_path, str)
                or not rel_path
                or Path(rel_path).is_absolute()
                or ".." in Path(rel_path).parts
            ):
                errors.append(f"Invalid or unsafe relative path {rel_path!r} in {model_id} receipt")
                continue
            target_path = model_dir / rel_path
            if _has_symlink_in_path(target_path):
                errors.append(f"Symlink forbidden for {rel_path} in {model_id} snapshot")
                continue
            if not target_path.is_file():
                errors.append(f"Missing file {rel_path} in {model_id} snapshot")
                continue
            try:
                actual_size = target_path.stat().st_size
            except OSError as exc:
                errors.append(f"Unable to stat file {rel_path} in {model_id}: {exc}")
                continue

            if actual_size != expected_size:
                errors.append(
                    f"Size mismatch for {rel_path} in {model_id}: expected {expected_size}, got {actual_size}"
                )
                continue

            try:
                actual_sha = hashlib.sha256(target_path.read_bytes()).hexdigest()
            except OSError as exc:
                errors.append(f"Unable to read file {rel_path} in {model_id}: {exc}")
                continue

            if actual_sha != expected_sha:
                errors.append(
                    f"SHA256 mismatch for {rel_path} in {model_id}: expected {expected_sha}, got {actual_sha}"
                )

    return len(errors) == 0, errors


def _gpt2_bytes_to_unicode() -> dict[int, str]:
    bs = (
        list(range(ord("!"), ord("~") + 1))
        + list(range(ord("¡"), ord("¬") + 1))
        + list(range(ord("®"), ord("ÿ") + 1))
    )
    cs = bs[:]
    n = 0
    for b in range(2**8):
        if b not in bs:
            bs.append(b)
            cs.append(2**8 + n)
            n += 1
    return dict(zip(bs, [chr(c) for c in cs], strict=True))


class Qwen2RetainedBPETokenizer:
    """Pure-Python Qwen2 byte-level BPE tokenizer backed by retained snapshot files."""

    _PRE_PAT = re.compile(
        rf"""(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n{_UNICODE_L_RANGES}{_UNICODE_N_RANGES}]?[{_UNICODE_L_RANGES}]+|[{_UNICODE_N_RANGES}]| ?[^\s{_UNICODE_L_RANGES}{_UNICODE_N_RANGES}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"""
    )
    _DEFAULT_SYS_RE = re.compile(
        r"<\|im_start\|>system(?:\\n|\n)([^']*?)<\|im_end\|>(?:\\n|\n)"
    )

    def __init__(self, model_dir: Path | str) -> None:
        d = Path(model_dir)
        cfg = json.loads((d / "tokenizer_config.json").read_text(encoding="utf-8"))
        tok_json = json.loads((d / "tokenizer.json").read_text(encoding="utf-8"))
        self.chat_template: str = str(cfg.get("chat_template", ""))
        self.vocab: dict[str, int] = json.loads(
            (d / "vocab.json").read_text(encoding="utf-8")
        )
        merges_lines = [
            line
            for line in (d / "merges.txt").read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#version")
        ]
        if len(self.vocab) < 1000 or not merges_lines:
            raise ValueError(f"Snapshot at {d} does not contain a full BPE vocabulary and merges table")

        tok_model = tok_json.get("model")
        if isinstance(tok_model, dict):
            json_vocab = tok_model.get("vocab")
            if isinstance(json_vocab, dict) and len(json_vocab) >= 1000 and json_vocab != self.vocab:
                raise ValueError(f"vocab.json and tokenizer.json['model']['vocab'] disagree in {d}")
            json_merges = tok_model.get("merges")
            if isinstance(json_merges, list) and len(json_merges) > 0:
                normalized_json_merges = [
                    " ".join(m) if isinstance(m, list) else str(m) for m in json_merges
                ]
                if normalized_json_merges != merges_lines:
                    raise ValueError(f"merges.txt and tokenizer.json['model']['merges'] disagree in {d}")
            normalizer = tok_json.get("normalizer")
            if isinstance(normalizer, dict) and normalizer.get("type") != "NFC":
                raise ValueError(f"Unexpected normalizer in tokenizer.json: {normalizer}")
            pre_tok = tok_json.get("pre_tokenizer")
            if isinstance(pre_tok, dict):
                sub_toks = pre_tok.get("pretokenizers", [])
                if (
                    not isinstance(sub_toks, list)
                    or len(sub_toks) < 2
                    or sub_toks[0].get("pattern", {}).get("Regex") != EXPECTED_QWEN2_PRETOKENIZER_PATTERN
                    or sub_toks[1].get("type") != "ByteLevel"
                ):
                    raise ValueError(f"Unexpected pre_tokenizer in tokenizer.json at {d}")

        self.bpe_ranks: dict[tuple[str, str], int] = {
            tuple(line.split(" ", 1)): idx for idx, line in enumerate(merges_lines)
        }
        self.byte_encoder = _gpt2_bytes_to_unicode()
        self.cache: dict[str, list[int]] = {}
        self.special_tokens: dict[str, int] = {
            str(entry["content"]): int(entry["id"])
            for entry in tok_json.get("added_tokens", [])
            if isinstance(entry, dict) and "content" in entry and "id" in entry
        }
        cfg_added = cfg.get("added_tokens_decoder")
        if isinstance(cfg_added, dict) and self.special_tokens:
            cfg_special = {
                str(entry["content"]): int(tid)
                for tid, entry in cfg_added.items()
                if isinstance(entry, dict) and "content" in entry
            }
            if cfg_special != self.special_tokens:
                raise ValueError(
                    f"added_tokens_decoder in tokenizer_config.json disagrees with tokenizer.json added_tokens in {d}"
                )

        if self.special_tokens:
            escaped = [
                re.escape(k)
                for k in sorted(self.special_tokens, key=len, reverse=True)
            ]
            self._special_re: re.Pattern[str] | None = re.compile(
                "(" + "|".join(escaped) + ")"
            )
        else:
            self._special_re = None

        self._rust_tokenizer: Any | None = None
        if isinstance(tok_model, dict) and "vocab" in tok_model:
            try:
                from tokenizers import Tokenizer
            except (ImportError, ModuleNotFoundError):
                self._rust_tokenizer = None
            else:
                self._rust_tokenizer = Tokenizer.from_file(str(d / "tokenizer.json"))
        self.rust_tokenizer_available: bool = self._rust_tokenizer is not None

    def _bpe(self, token: str) -> list[int]:
        if token in self.cache:
            return self.cache[token]
        word = tuple(token)
        if len(word) == 1:
            res = [self.vocab[word[0]]]
            self.cache[token] = res
            return res
        pairs = {(word[i], word[i + 1]) for i in range(len(word) - 1)}
        while True:
            bigram = min(
                pairs, key=lambda pair: self.bpe_ranks.get(pair, 10**12)
            )
            if bigram not in self.bpe_ranks:
                break
            first, second = bigram
            new_word: list[str] = []
            i = 0
            while i < len(word):
                try:
                    j = word.index(first, i)
                except ValueError:
                    new_word.extend(word[i:])
                    break
                new_word.extend(word[i:j])
                i = j
                if (
                    word[i] == first
                    and i < len(word) - 1
                    and word[i + 1] == second
                ):
                    new_word.append(first + second)
                    i += 2
                else:
                    new_word.append(word[i])
                    i += 1
            word = tuple(new_word)
            if len(word) == 1:
                break
            pairs = {(word[i], word[i + 1]) for i in range(len(word) - 1)}
        res = [self.vocab[w] for w in word]
        self.cache[token] = res
        return res

    def _encode_chunk(self, text: str) -> list[int]:
        text = unicodedata.normalize("NFC", text)
        pieces = self._PRE_PAT.findall(text)
        if "".join(pieces) != text:
            raise ValueError("Pre-tokenizer regex failed to partition input chunk losslessly")
        ids: list[int] = []
        for match in pieces:
            encoded = "".join(self.byte_encoder[b] for b in match.encode("utf-8"))
            ids.extend(self._bpe(encoded))
        return ids

    def encode(self, text: str) -> list[int]:
        if self._special_re is None:
            ids = self._encode_chunk(text)
        else:
            parts = self._special_re.split(text)
            ids = []
            for part in parts:
                if not part:
                    continue
                if part in self.special_tokens:
                    ids.append(self.special_tokens[part])
                else:
                    ids.extend(self._encode_chunk(part))
        if self._rust_tokenizer is not None:
            rust_ids = list(self._rust_tokenizer.encode(text, add_special_tokens=False).ids)
            if ids != rust_ids:
                raise ValueError(
                    f"Pure-Python BPE token IDs diverged from Rust tokenizers.Tokenizer ({len(ids)} vs {len(rust_ids)})"
                )
        return ids

    def _render_single_user_chat_template(
        self, user_content: str, *, add_generation_prompt: bool
    ) -> str:
        if not self.chat_template:
            raise ValueError("Missing chat_template in tokenizer_config.json")
        sys_match = self._DEFAULT_SYS_RE.search(self.chat_template)
        if (
            sys_match is None
            or "<|im_start|>assistant" not in self.chat_template
            or "message.role" not in self.chat_template
            or "message.content" not in self.chat_template
        ):
            raise ValueError(
                "chat_template in tokenizer_config.json does not conform to the Qwen2 chat template structure"
            )
        system_prompt = sys_match.group(1)
        rendered = (
            f"<|im_start|>system\n{system_prompt}<|im_end|>\n"
            f"<|im_start|>user\n{user_content}<|im_end|>\n"
        )
        if add_generation_prompt:
            rendered += "<|im_start|>assistant\n"
        return rendered

    def apply_chat_template(
        self, messages: list[dict[str, str]], **kwargs: Any
    ) -> list[int]:
        if kwargs.get("tools") is not None:
            raise ValueError("tools not supported in single-user-message contract")
        if not kwargs.get("tokenize", True):
            raise ValueError("tokenize=True required")
        if kwargs.get("return_dict", False):
            raise ValueError("return_dict=False required")
        if len(messages) != 1 or messages[0].get("role") != "user":
            raise ValueError("single user message contract required")
        rendered = self._render_single_user_chat_template(
            messages[0]["content"],
            add_generation_prompt=bool(kwargs.get("add_generation_prompt", True)),
        )
        return self.encode(rendered)


def load_retained_qwen2_bpe_tokenizer(model_dir: Path | str) -> Qwen2RetainedBPETokenizer:
    """Loads a Qwen2RetainedBPETokenizer from a retained snapshot directory."""
    return Qwen2RetainedBPETokenizer(model_dir)


def _recount_prompts_with_tokenizers(
    prompts: Sequence[dict[str, Any]],
    tokenizers_by_model: Mapping[str, Any],
) -> tuple[list[TokenMismatchRecord], int]:
    """Recounts all prompts using `count_chat_input_tokens` and returns `(mismatches, checked_count)`."""
    mismatches: list[TokenMismatchRecord] = []
    checked = 0
    for p in prompts:
        m_id = str(p.get("model_id", "main7b"))
        tok = tokenizers_by_model.get(m_id)
        if tok is None:
            raise KeyError(f"No tokenizer loaded for model {m_id}.")
        expected = int(p.get("expected_input_tokens", 0))
        text = extract_prompt_text(p)
        observed = count_chat_input_tokens(tok, text)
        checked += 1
        if observed != expected:
            mismatches.append(
                TokenMismatchRecord(
                    prompt_id=str(p.get("prompt_id", "")),
                    model_id=m_id,
                    split=str(p.get("split", "")),
                    expected_input_tokens=expected,
                    observed_input_tokens=observed,
                    diff=observed - expected,
                    prompt_sha256=str(p.get("prompt_sha256", "")),
                )
            )
    return mismatches, checked


def verify_bpe_against_autotokenizer(
    prompts: Sequence[dict[str, Any]],
    snapshot_root: Path | str,
) -> tuple[str, bool, list[TokenMismatchRecord], str]:
    """Cross-verifies Qwen2RetainedBPETokenizer against official transformers.AutoTokenizer.from_pretrained.

    If `transformers` is not installed in the runtime environment, returns
    `STATUS_INCONCLUSIVE` (`INCONCLUSIVE_TOKENIZER_UNAVAILABLE`) and `verified=False`
    — never `VERIFIED`.
    """
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    try:
        from transformers import AutoTokenizer
    except (ImportError, ModuleNotFoundError) as exc:
        return (
            STATUS_INCONCLUSIVE,
            False,
            [],
            f"INCONCLUSIVE_TOKENIZER_UNAVAILABLE: transformers library not available ({exc}).",
        )

    root = Path(snapshot_root)
    bpe_toks: dict[str, Qwen2RetainedBPETokenizer] = {}
    hf_toks: dict[str, Any] = {}
    try:
        for model_id in PINNED_MODELS:
            model_dir = root / model_id
            bpe_toks[model_id] = load_retained_qwen2_bpe_tokenizer(model_dir)
            hf_toks[model_id] = AutoTokenizer.from_pretrained(
                str(model_dir), local_files_only=True, trust_remote_code=False
            )
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        return (
            STATUS_INCONCLUSIVE,
            False,
            [],
            f"INCONCLUSIVE_TOKENIZER_UNAVAILABLE: failed to load snapshot tokenizers ({exc}).",
        )

    mismatches: list[TokenMismatchRecord] = []
    for p in prompts:
        m_id = str(p.get("model_id", "main7b"))
        bpe_tok = bpe_toks.get(m_id)
        hf_tok = hf_toks.get(m_id)
        if bpe_tok is None or hf_tok is None:
            return (
                STATUS_INCONCLUSIVE,
                False,
                [],
                f"INCONCLUSIVE_TOKENIZER_UNAVAILABLE: missing tokenizer for {m_id}.",
            )
        try:
            text = extract_prompt_text(p)
            messages = [{"role": "user", "content": text}]
            bpe_raw = bpe_tok.apply_chat_template(
                messages,
                tools=None,
                tokenize=True,
                add_generation_prompt=True,
                return_dict=False,
            )
            hf_raw = hf_tok.apply_chat_template(
                messages,
                tools=None,
                tokenize=True,
                add_generation_prompt=True,
                return_dict=False,
            )
            bpe_ids = bpe_raw["input_ids"] if isinstance(bpe_raw, Mapping) else bpe_raw
            hf_ids = hf_raw["input_ids"] if isinstance(hf_raw, Mapping) else hf_raw
            if not isinstance(bpe_ids, list) or not isinstance(hf_ids, list):
                return (
                    STATUS_FAIL,
                    False,
                    mismatches,
                    f"FAIL: apply_chat_template did not return list[int] for prompt {p.get('prompt_id', '')}.",
                )
            bpe_count = len(bpe_ids)
            hf_count = len(hf_ids)
            ids_differ = bpe_ids != hf_ids
        except (ValueError, TypeError, KeyError, RuntimeError) as exc:
            return (
                STATUS_FAIL,
                False,
                mismatches,
                f"FAIL: Tokenizer or prompt error during BPE-vs-AutoTokenizer verification: {exc}",
            )

        if bpe_count != hf_count or ids_differ:
            mismatches.append(
                TokenMismatchRecord(
                    prompt_id=str(p.get("prompt_id", "")),
                    model_id=m_id,
                    split=str(p.get("split", "")),
                    expected_input_tokens=hf_count,
                    observed_input_tokens=bpe_count,
                    diff=bpe_count - hf_count,
                    prompt_sha256=str(p.get("prompt_sha256", "")),
                )
            )

    if mismatches:
        return (
            STATUS_FAIL,
            False,
            mismatches,
            f"FAIL: {len(mismatches)} mismatches between Qwen2RetainedBPETokenizer and AutoTokenizer.from_pretrained.",
        )

    return (
        STATUS_VERIFIED,
        True,
        [],
        (
            f"LOCAL_TOKENIZER_VERIFIED: Qwen2RetainedBPETokenizer matched official "
            f"AutoTokenizer.from_pretrained across all {len(prompts)} prompts."
        ),
    )


def audit_retained_snapshot_bpe(
    prompts: Sequence[dict[str, Any]],
    snapshot_root: Path | str,
    tokenizer_receipt: dict[str, Any] | None = None,
    *,
    max_context_length: int = DEFAULT_MAX_CONTEXT_LEN,
) -> TokenizerAuditResult:
    """Executes full real-tokenizer qualification directly against retained local Qwen2 BPE snapshots."""
    root = Path(snapshot_root)
    tokenizers = {
        model_id: load_retained_qwen2_bpe_tokenizer(root / model_id)
        for model_id in PINNED_MODELS
    }
    return audit_tokenization(
        prompts,
        snapshot_root=root,
        tokenizer_receipt=tokenizer_receipt,
        max_context_length=max_context_length,
        custom_tokenizers=tokenizers,
        fixture_mode=False,
    )


def audit_tokenization(
    prompts: Sequence[dict[str, Any]],
    snapshot_root: Path | str | None = None,
    tokenizer_receipt: dict[str, Any] | None = None,
    *,
    max_context_length: int = DEFAULT_MAX_CONTEXT_LEN,
    custom_tokenizers: Mapping[str, Any] | None = None,
    fixture_mode: bool = False,
) -> TokenizerAuditResult:
    """Audits prompt bank token counts, snapshot provenance, and context envelopes."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    context_violations = check_context_lengths(prompts, max_context_length=max_context_length)
    total_prompts = len(prompts)

    def _early_result(details: str, *, force_inconclusive: bool = False) -> TokenizerAuditResult:
        return TokenizerAuditResult(
            status=STATUS_INCONCLUSIVE if (force_inconclusive or not context_violations) else STATUS_FAIL,
            mismatches=[],
            template_sha256_verified=False,
            revision_verified=False,
            context_length_violations=context_violations,
            details=details,
            total_prompts_checked=total_prompts,
            provenance_verified=False,
        )

    if fixture_mode:
        return _early_result(
            "INCONCLUSIVE: Evaluated using synthetic test fixture; real tokenizer verification blocked.",
            force_inconclusive=True,
        )
    if snapshot_root is None:
        return _early_result(
            "INCONCLUSIVE: No snapshot root directory provided.\n"
            "Operator instruction: Supply path to pinned offline tokenizer snapshots."
        )

    root = Path(snapshot_root)
    if not root.is_dir():
        return _early_result(
            f"INCONCLUSIVE: Snapshot directory '{root}' does not exist.\n"
            f"Operator instruction: Ensure offline snapshots exist at {root}."
        )

    models = list(PINNED_MODELS)
    for model_id in models:
        model_dir = root / model_id
        if not model_dir.is_dir():
            return _early_result(
                f"INCONCLUSIVE: Snapshot directory for model '{model_id}' missing at {model_dir}.\n"
                f"Operator instruction: Extract pinned tokenizer snapshot for '{model_id}'."
            )

    revision_mismatches: list[RevisionMismatchRecord] = []
    template_mismatches: list[TemplateMismatchRecord] = []
    provenance_verified = True
    provenance_errors: list[str] = []

    for model_id in models:
        model_dir = root / model_id
        rev_file = model_dir / "REVISION"
        expected_rev = PINNED_REVISIONS.get(model_id, "")
        snap_in = (
            tokenizer_receipt.get("snapshot_inputs", {}).get(model_id, {})
            if isinstance(tokenizer_receipt, dict)
            else {}
        )
        if isinstance(snap_in, dict):
            expected_rev = snap_in.get("snapshot_revision", expected_rev)

        if not rev_file.is_file():
            return _early_result(
                f"INCONCLUSIVE: REVISION file missing in {model_dir}.\n"
                "Operator instruction: Ensure snapshot contains valid REVISION file."
            )
        try:
            actual_rev = rev_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            return _early_result(f"INCONCLUSIVE: Failed to read REVISION file in {model_dir}: {exc}")

        if not verify_model_revision(actual_rev, expected_rev):
            revision_mismatches.append(
                RevisionMismatchRecord(model_id, expected_rev, actual_rev)
            )

        cfg_file = model_dir / "tokenizer_config.json"
        if not cfg_file.is_file():
            return _early_result(
                f"INCONCLUSIVE: tokenizer_config.json missing in {model_dir}.\n"
                "Operator instruction: Ensure snapshot contains valid tokenizer_config.json."
            )
        try:
            cfg_data = json.loads(cfg_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            return _early_result(f"INCONCLUSIVE: Failed to parse tokenizer_config.json: {exc}")

        template = cfg_data.get("chat_template")
        expected_template_sha = PINNED_CHAT_TEMPLATE_SHA256
        if isinstance(snap_in, dict) and isinstance(snap_in.get("adapter_provenance"), dict):
            expected_template_sha = snap_in["adapter_provenance"].get(
                "chat_template_sha256", expected_template_sha
            )

        if not isinstance(template, str) or not verify_template_sha256(template, expected_template_sha):
            obs_sha = (
                hashlib.sha256(template.encode("utf-8")).hexdigest()
                if isinstance(template, str)
                else None
            )
            template_mismatches.append(
                TemplateMismatchRecord(model_id, expected_template_sha, obs_sha)
            )

    if tokenizer_receipt is not None:
        prov_ok, p_errors = verify_snapshot_provenance(root, tokenizer_receipt)
        if not prov_ok:
            provenance_verified = False
            provenance_errors.extend(p_errors)

    template_verified = len(template_mismatches) == 0
    revision_verified = len(revision_mismatches) == 0

    def _result(status: str, details: str, **kwargs: Any) -> TokenizerAuditResult:
        return TokenizerAuditResult(
            status=status,
            mismatches=kwargs.pop("mismatches", []),
            template_sha256_verified=template_verified,
            revision_verified=revision_verified,
            context_length_violations=context_violations,
            details=details,
            template_mismatches=template_mismatches,
            revision_mismatches=revision_mismatches,
            total_prompts_checked=total_prompts,
            models_checked=tuple(models),
            provenance_verified=provenance_verified,
            **kwargs,
        )

    if not template_verified or not revision_verified or not provenance_verified or context_violations:
        error_msgs = []
        if not template_verified:
            error_msgs.append("Chat template hash mismatch detected.")
        if not revision_verified:
            error_msgs.append("Model revision mismatch detected.")
        if not provenance_verified:
            error_msgs.append(f"Snapshot provenance errors: {'; '.join(provenance_errors)}")
        if context_violations:
            error_msgs.append(f"Context length violations: {len(context_violations)}")
        return _result(STATUS_FAIL, "FAIL: " + " ".join(error_msgs))

    loaded_tokenizers: dict[str, Any] = {}
    if custom_tokenizers is not None:
        loaded_tokenizers = dict(custom_tokenizers)
    else:
        try:
            from transformers import AutoTokenizer
        except (ImportError, ModuleNotFoundError) as exc:
            bpe_status = "UNAVAILABLE_SYNTHETIC_STUB"
            bpe_verified = False
            bpe_mismatches: list[TokenMismatchRecord] = []
            bpe_checked = 0
            try:
                retained_toks = {
                    m_id: load_retained_qwen2_bpe_tokenizer(root / m_id) for m_id in models
                }
                bpe_mismatches, bpe_checked = _recount_prompts_with_tokenizers(prompts, retained_toks)
                if bpe_mismatches:
                    return _result(
                        STATUS_FAIL,
                        f"FAIL: {len(bpe_mismatches)} token count mismatches found via retained snapshot BPE recount.",
                        mismatches=bpe_mismatches,
                        retained_snapshot_bpe_status="FAIL",
                        retained_snapshot_bpe_mismatches=bpe_mismatches,
                        retained_snapshot_bpe_prompts_checked=bpe_checked,
                    )
                bpe_status = "RETAINED_SNAPSHOT_BPE_VERIFIED"
                bpe_verified = True
            except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                bpe_status = "UNAVAILABLE_SYNTHETIC_STUB"
                bpe_verified = False

            bpe_note = (
                f" Retained snapshot BPE recount: {bpe_checked}/{total_prompts} prompts verified with 0 mismatches."
                if bpe_verified
                else ""
            )
            return _result(
                STATUS_INCONCLUSIVE,
                (
                    f"INCONCLUSIVE: transformers library not available ({exc}).{bpe_note}\n"
                    "Official AutoTokenizer.from_pretrained loader replay and BPE-vs-AutoTokenizer "
                    "cross-verification remain INCONCLUSIVE_TOKENIZER_UNAVAILABLE.\n"
                    "Operator instruction: Install transformers in the runtime environment."
                ),
                retained_snapshot_bpe_status=bpe_status,
                retained_snapshot_bpe_verified=bpe_verified,
                retained_snapshot_bpe_mismatches=bpe_mismatches,
                retained_snapshot_bpe_prompts_checked=bpe_checked,
            )

        try:
            for model_id in models:
                model_dir = root / model_id
                loaded_tokenizers[model_id] = AutoTokenizer.from_pretrained(
                    str(model_dir), local_files_only=True, trust_remote_code=False
                )
        except (OSError, ValueError, RuntimeError) as exc:
            return _result(
                STATUS_INCONCLUSIVE,
                f"INCONCLUSIVE: Failed loading tokenizer from {model_dir}: {exc}",
            )

    try:
        token_mismatches, _ = _recount_prompts_with_tokenizers(prompts, loaded_tokenizers)
    except KeyError as exc:
        return _result(STATUS_INCONCLUSIVE, f"INCONCLUSIVE: {exc.args[0]}")
    except (ValueError, TypeError, RuntimeError) as exc:
        return _result(STATUS_FAIL, f"FAIL: Tokenizer or prompt extraction error: {exc}")

    if token_mismatches:
        return _result(
            STATUS_FAIL,
            f"FAIL: {len(token_mismatches)} token count mismatches found.",
            mismatches=token_mismatches,
            retained_snapshot_bpe_status="FAIL",
            retained_snapshot_bpe_mismatches=token_mismatches,
            retained_snapshot_bpe_prompts_checked=total_prompts,
        )

    eq_status = STATUS_INCONCLUSIVE
    eq_verified = False
    eq_mismatches: list[TokenMismatchRecord] = []
    eq_details = ""
    is_retained_bpe_custom = custom_tokenizers is not None and all(
        isinstance(t, Qwen2RetainedBPETokenizer) for t in loaded_tokenizers.values()
    )
    if custom_tokenizers is None or is_retained_bpe_custom:
        eq_status, eq_verified, eq_mismatches, eq_details = verify_bpe_against_autotokenizer(
            prompts, root
        )
        if eq_status == STATUS_FAIL:
            return _result(
                STATUS_FAIL,
                eq_details,
                mismatches=eq_mismatches,
                retained_snapshot_bpe_status="FAIL",
                retained_snapshot_bpe_mismatches=eq_mismatches,
                retained_snapshot_bpe_prompts_checked=total_prompts,
                autotokenizer_loader_status=STATUS_VERIFIED,
                bpe_autotokenizer_equivalence_status=STATUS_FAIL,
                bpe_autotokenizer_mismatches=eq_mismatches,
            )

    if custom_tokenizers is None:
        retained_bpe_verified = eq_verified
        retained_bpe_status = (
            "RETAINED_SNAPSHOT_BPE_VERIFIED" if eq_verified else "UNAVAILABLE_SYNTHETIC_STUB"
        )
        retained_bpe_checked = total_prompts if eq_verified else 0
    elif is_retained_bpe_custom:
        retained_bpe_verified = True
        retained_bpe_status = "RETAINED_SNAPSHOT_BPE_VERIFIED"
        retained_bpe_checked = total_prompts
    else:
        retained_bpe_verified = False
        retained_bpe_status = "CUSTOM_TOKENIZER_VERIFIED"
        retained_bpe_checked = 0

    return _result(
        STATUS_VERIFIED,
        "PASS: All prompts verified with local pinned tokenizers.",
        retained_snapshot_bpe_status=retained_bpe_status,
        retained_snapshot_bpe_verified=retained_bpe_verified,
        retained_snapshot_bpe_prompts_checked=retained_bpe_checked,
        autotokenizer_loader_status=(
            STATUS_VERIFIED if (custom_tokenizers is None or eq_verified) else STATUS_INCONCLUSIVE
        ),
        bpe_autotokenizer_equivalence_status=eq_status,
        bpe_autotokenizer_equivalence_verified=eq_verified,
        bpe_autotokenizer_mismatches=eq_mismatches,
    )
