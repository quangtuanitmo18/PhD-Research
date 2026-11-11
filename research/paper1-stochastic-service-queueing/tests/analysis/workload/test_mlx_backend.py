"""MLX labeller backend: frozen-config checks, template splitting, truncation, generation through
an injected fake engine, and the mlx-lm engine against a fake api. No mlx import, no model."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.workload.labelling.labeller import parse_label
from analysis.workload.labelling.mlx_backend import (
    CONFIG_SCHEMA,
    MlxLabeller,
    _trim_to,
    build_engine,
    build_messages,
    load_frozen_config,
    load_model,
    render_template_ids,
    snapshot_identity,
    synthetic_prompts,
    system_prompt_from_instruction,
    truncate_ids,
)

CONFIG_PATH = Path("analysis/workload/labelling/labeller-config-v1.json")
INSTRUCTION_PATH = Path("analysis/workload/labelling/instruction-v1.md")
INSTRUCTION = INSTRUCTION_PATH.read_text(encoding="utf-8")


def test_frozen_config_matches_committed_instruction() -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    assert cfg["schema_version"] == CONFIG_SCHEMA
    assert cfg["status"] == "FROZEN"
    assert cfg["instruction"]["sha256"] == hashlib.sha256(INSTRUCTION_PATH.read_bytes()).hexdigest()
    assert cfg["generation"]["temperature"] == 0.0
    assert cfg["generation"]["max_tokens"] == 4
    assert cfg["model"]["revision"] == "0e9e39f249a16976918f6564b8830bc894c89659"
    assert cfg["runtime"]["mlx_version_pin"] == cfg["runtime"]["engine_version_pin"] == "0.32.2"


def test_load_frozen_config_rejects_draft_and_sha_mismatch(tmp_path: Path) -> None:
    cfg = json.loads(CONFIG_PATH.read_text())
    draft = dict(cfg, status="DRAFT-awaiting-sign-off")
    p = tmp_path / "c.json"
    p.write_text(json.dumps(draft))
    with pytest.raises(ValueError, match="FROZEN"):
        load_frozen_config(p, INSTRUCTION_PATH)
    other = tmp_path / "i.md"
    other.write_text("---\nsomething else\n")
    with pytest.raises(ValueError, match="sha256"):
        load_frozen_config(CONFIG_PATH, other)


def test_system_prompt_is_text_after_first_rule() -> None:
    text = "# Title\n\nStatus notes.\n\n---\n\nYou classify a request.\nReply with F1.\n"
    assert system_prompt_from_instruction(text) == "You classify a request.\nReply with F1."
    assert system_prompt_from_instruction(INSTRUCTION).startswith("You classify")
    with pytest.raises(ValueError, match="---"):
        system_prompt_from_instruction("no rule here")


def test_build_messages_wraps_prompt_only() -> None:
    msgs = build_messages("SYS", "What is 2+2?")
    assert msgs == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "<prompt>\nWhat is 2+2?\n</prompt>"},
    ]


@pytest.mark.parametrize(
    ("n", "expect_len", "truncated"),
    [
        (10, 10, False),
        (8192, 8192, False),
        (8193, 6144 + 1 + 2048, True),
        (20000, 6144 + 1 + 2048, True),
    ],
)
def test_truncate_ids_keeps_head_and_tail(n: int, expect_len: int, truncated: bool) -> None:
    ids = list(range(n))
    out, was = truncate_ids(ids, limit=8192, head=6144, tail=2048, marker_ids=[-1])
    assert was is truncated
    assert len(out) == expect_len
    if truncated:
        assert out[:6144] == ids[:6144]
        assert out[6144] == -1
        assert out[6145:] == ids[-2048:]
    else:
        assert out == ids


class FakeTokenizer:
    """Whitespace tokenizer with a vocabulary; ``<|eot|>`` is a special token that ``encode``
    turns into id 0 unless ``split_special_tokens`` is set. The chat template is a deterministic
    string join that wraps the user content between control strings."""

    all_special_tokens = ("<|eot|>",)

    def __init__(self) -> None:
        self.template_calls: list[list[dict[str, str]]] = []
        self.vocab: list[str] = ["<|eot|>"]

    def apply_chat_template(self, messages, add_generation_prompt: bool, tokenize: bool):
        assert add_generation_prompt is True and tokenize is False
        self.template_calls.append(messages)
        return (
            "".join(f"<|hdr|>{m['role']}\n{m['content']}<|eot|>" for m in messages)
            + "<|hdr|>assistant\n"
        )

    def encode(
        self, text: str, add_special_tokens: bool = False, split_special_tokens: bool = False
    ) -> list[int]:
        ids = []
        for w in text.replace("<|eot|>", " <|eot|> ").split(" "):
            if not w:
                continue
            if w == "<|eot|>" and split_special_tokens:
                w = "LITERAL<|eot|>"  # kept as text: a distinct non-special id
            if w not in self.vocab:
                self.vocab.append(w)
            ids.append(self.vocab.index(w))
        return ids


class FakeEngine:
    def __init__(self, answers: dict[str, str], tokenizer: FakeTokenizer) -> None:
        self.answers = answers
        self.tokenizer = tokenizer
        self.calls: list[dict] = []

    def __call__(self, ids, *, max_tokens: int, temperature: float) -> str:
        text = " ".join(self.tokenizer.vocab[i] for i in ids)
        self.calls.append(
            {"ids": list(ids), "text": text, "max_tokens": max_tokens, "temperature": temperature}
        )
        for needle, answer in self.answers.items():
            if needle in text:
                return answer
        return "OTHER"


def _labeller(answers: dict[str, str], **kw) -> tuple[MlxLabeller, FakeTokenizer, FakeEngine]:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    tok = FakeTokenizer()
    engine = FakeEngine(answers, tok)
    return (
        MlxLabeller(cfg, tokenizer=tok, engine=engine, instruction_text=INSTRUCTION, **kw),
        tok,
        engine,
    )


def test_render_template_ids_splits_at_prompt() -> None:
    tok = FakeTokenizer()
    prefix, suffix = render_template_ids(tok, "SYS")
    assert tok.template_calls == [
        [
            {"role": "system", "content": "SYS"},
            {"role": "user", "content": "\x00P1A_PROMPT_SENTINEL\x00"},
        ]
    ]
    # the split is at the user-content boundary, not inside the <prompt> wrapper
    assert " ".join(tok.vocab[i] for i in prefix) == "<|hdr|>system\nSYS <|eot|> <|hdr|>user\n"
    assert " ".join(tok.vocab[i] for i in suffix) == "<|eot|> <|hdr|>assistant\n"


def test_labeller_binds_to_frozen_instruction() -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    tok = FakeTokenizer()
    with pytest.raises(ValueError, match="not the frozen"):
        MlxLabeller(
            cfg, tokenizer=tok, engine=FakeEngine({}, tok), instruction_text=INSTRUCTION + "x"
        )
    lab, _, _ = _labeller({})
    assert lab.instruction_sha256 == cfg["instruction"]["sha256"]
    assert lab.system_prompt == system_prompt_from_instruction(INSTRUCTION)
    with pytest.raises(ValueError, match="instruction argument"):
        lab("some other instruction", "hi")


def test_labeller_calls_engine_with_frozen_settings_and_records_raw() -> None:
    lab, tok, engine = _labeller({"quicksort": "F4", "Peru": " f1.\n"})
    assert parse_label(lab(INSTRUCTION, "Write a quicksort function")) == "F4"
    assert parse_label(lab(INSTRUCTION, "What is the capital of Peru?")) == "F1"
    call = engine.calls[0]
    assert call["max_tokens"] == 4 and call["temperature"] == 0.0
    # exactly prefix + text ids + suffix, nothing else (prompt-only input)
    text_ids = tok.encode(
        "<prompt>\nWrite a quicksort function\n</prompt>", split_special_tokens=True
    )
    assert call["ids"] == [*lab.prefix_ids, *text_ids, *lab.suffix_ids]
    assert call["text"].startswith("<|hdr|>system\n" + lab.system_prompt.split(" ")[0])
    assert lab.raw_outputs[-1] == (" f1.\n", "EXACT")
    assert lab.stats == {"calls": 2, "truncated": 0, "fallback": 0, "special_token_strings": 0}
    assert lab.identity()["prefix_tokens"] == len(lab.prefix_ids)
    assert lab.identity()["instruction_sha256"] == lab.instruction_sha256


def test_labeller_keeps_control_token_strings_as_text() -> None:
    lab, tok, engine = _labeller({})
    lab(INSTRUCTION, "what does <|eot|> mean in llama")
    ids = engine.calls[0]["ids"]
    text_part = ids[len(lab.prefix_ids) : len(ids) - len(lab.suffix_ids)]
    assert 0 not in text_part  # the special id never appears inside the text segment
    assert tok.vocab.index("LITERAL<|eot|>") in text_part
    assert lab.stats["special_token_strings"] == 1


def test_labeller_marks_fallback_and_truncation() -> None:
    lab, tok, engine = _labeller({"garbage": "I think it is F3 because"}, truncation_limit=12)
    out = lab(INSTRUCTION, "garbage " * 3)
    assert parse_label(out) == "OTHER"
    assert lab.raw_outputs[-1] == ("I think it is F3 because", "FALLBACK")
    long_text = " ".join(f"w{i}" for i in range(50))
    lab(INSTRUCTION, long_text)
    assert lab.stats["truncated"] == 1 and lab.stats["fallback"] == 1 and lab.stats["calls"] == 2
    ids = engine.calls[-1]["ids"]
    text_part = ids[len(lab.prefix_ids) : len(ids) - len(lab.suffix_ids)]
    marker = lab.marker_ids
    wrapped = tok.encode("<prompt>\n" + long_text + "\n</prompt>", split_special_tokens=True)
    assert text_part[: lab.head] == wrapped[: lab.head]
    assert text_part[lab.head : lab.head + len(marker)] == marker
    assert len(text_part) == lab.head + len(marker) + lab.tail == 12 + len(marker)


# ---- mlx-lm engine against a fake api ------------------------------------------------------


class FakeCacheLayer:
    def __init__(self) -> None:
        self.offset = 0


class FakeApi:
    """Mimics mlx-lm 0.32.2: generate leaves prompt + generated tokens in the cache."""

    def __init__(
        self,
        mlx_version: str = "0.32.2",
        mlx_lm_version: str = "0.32.2",
        eos_after: int | None = None,
    ) -> None:
        self.mlx_version, self.mlx_lm_version = mlx_version, mlx_lm_version
        self.eos_after = eos_after
        self.calls: list[dict] = []
        self.trims: list[int] = []

    def load(self, path: str):
        return SimpleNamespace(path=path), SimpleNamespace(name="tok")

    def make_prompt_cache(self, model):
        self.cache = [FakeCacheLayer(), FakeCacheLayer()]
        return self.cache

    def can_trim_prompt_cache(self, cache) -> bool:
        return True

    def trim_prompt_cache(self, cache, n: int) -> None:
        self.trims.append(n)
        for layer in cache:
            layer.offset -= n

    def make_sampler(self, temp: float):
        return ("sampler", temp)

    def generate(
        self, model, tokenizer, *, prompt, max_tokens, sampler, verbose, prompt_cache=None
    ):
        generated = max_tokens if self.eos_after is None else min(max_tokens, self.eos_after)
        self.calls.append(
            {"prompt": list(prompt), "max_tokens": max_tokens, "cached": prompt_cache is not None}
        )
        if prompt_cache is not None:
            for layer in prompt_cache:
                layer.offset += len(prompt) + generated
        return "F1"


def test_trim_to_handles_each_offset_case() -> None:
    api = FakeApi()
    cache = [FakeCacheLayer(), FakeCacheLayer()]
    cache[0].offset = cache[1].offset = 15
    _trim_to(cache, 10, api.trim_prompt_cache)
    assert api.trims == [5] and cache[0].offset == 10
    _trim_to(cache, 10, api.trim_prompt_cache)
    assert api.trims == [5]
    with pytest.raises(RuntimeError, match="fewer than the prefix"):
        _trim_to(cache, 11, api.trim_prompt_cache)


@pytest.mark.parametrize("eos_after", [None, 1])
def test_build_engine_prefills_prefix_once_and_trims_after_every_hit(eos_after: int | None) -> None:
    api = FakeApi(eos_after=eos_after)
    model, tokenizer = api.load("m")
    prefix = [1, 2, 3]
    engine, info = build_engine(model, tokenizer, prefix_ids=prefix, api=api)
    assert api.calls[0] == {"prompt": prefix, "max_tokens": 1, "cached": True}
    assert info == {"prefix_tokens": 3, "cache_hits": 0, "cache_misses": 0}
    assert engine([1, 2, 3, 9, 8], max_tokens=4, temperature=0.0) == "F1"
    assert api.calls[-1] == {"prompt": [9, 8], "max_tokens": 4, "cached": True}
    # the cache is back to exactly the prefix after the hit
    assert [layer.offset for layer in api.cache] == [3, 3]
    assert api.trims[-1] == 2 + (4 if eos_after is None else 1)
    assert engine([1, 2, 3, 7], max_tokens=4, temperature=0.0) == "F1"
    assert api.calls[-1]["prompt"] == [7]
    # miss: diverging ids, or exactly the prefix
    engine([1, 2, 4, 5], max_tokens=4, temperature=0.0)
    assert api.calls[-1] == {"prompt": [1, 2, 4, 5], "max_tokens": 4, "cached": False}
    engine([1, 2, 3], max_tokens=4, temperature=0.0)
    assert api.calls[-1]["cached"] is False
    assert info == {"prefix_tokens": 3, "cache_hits": 2, "cache_misses": 2}


def test_build_engine_without_prefix_never_caches() -> None:
    api = FakeApi()
    engine, info = build_engine(None, None, api=api)
    engine([5, 6], max_tokens=4, temperature=0.0)
    assert api.calls == [{"prompt": [5, 6], "max_tokens": 4, "cached": False}]
    assert info == {"prefix_tokens": 0, "cache_hits": 0, "cache_misses": 1}


def _snapshot(tmp_path: Path, name: str) -> Path:
    d = tmp_path / "snapshots" / name
    d.mkdir(parents=True)
    (d / "config.json").write_text('{"architectures": ["LlamaForCausalLM"]}')
    (d / "tokenizer.json").write_text("{}")
    blobs = tmp_path / "blobs"
    blobs.mkdir(exist_ok=True)
    (blobs / ("f" * 64)).write_bytes(b"weights")
    (d / "model-00001-of-00001.safetensors").symlink_to(blobs / ("f" * 64))
    return d


def test_load_model_enforces_runtime_pins_and_revision(tmp_path: Path) -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    good = _snapshot(tmp_path, cfg["model"]["revision"])
    model, _tokenizer, info = load_model(good, cfg, api=FakeApi())
    assert model.path == str(good)
    assert info["mlx_version"] == info["mlx_lm_version"] == "0.32.2"
    assert info["model"]["revision"] == cfg["model"]["revision"]
    assert set(info["model"]["files_sha256"]) == {"config.json", "tokenizer.json"}
    assert info["model"]["weights_blob_sha256"] == {"model-00001-of-00001.safetensors": "f" * 64}
    with pytest.raises(RuntimeError, match="not the frozen"):
        load_model(good, cfg, api=FakeApi(mlx_lm_version="0.31.0"))
    bad = _snapshot(tmp_path, "abcdef0123456789")
    with pytest.raises(ValueError, match="not the frozen revision"):
        snapshot_identity(bad, cfg)
    empty = tmp_path / "snapshots" / "x"
    empty.mkdir()
    (tmp_path / "snapshots" / cfg["model"]["revision"] / "config.json").unlink()
    with pytest.raises(ValueError, match="config.json"):
        snapshot_identity(good, cfg)


def test_special_token_strings_includes_added_tokens_decoder() -> None:
    from analysis.workload.labelling.mlx_backend import special_token_strings

    tok = SimpleNamespace(
        all_special_tokens=["<|eos|>"],
        added_tokens_decoder={
            1: SimpleNamespace(content="<|eot_id|>", special=True),
            2: SimpleNamespace(content="<|reserved|>", special=False),
        },
    )
    assert special_token_strings(tok) == ("<|eos|>", "<|eot_id|>")


def test_synthetic_prompts_are_deterministic_and_pool_free() -> None:
    a, b = synthetic_prompts(12), synthetic_prompts(12)
    assert a == b and len(set(a)) == 12
    assert all(p.startswith("Request ") for p in a)
