"""MLX labeller backend: frozen-config checks, message building, truncation and generation
through an injected fake engine. No mlx import, no model."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.workload.labelling.labeller import parse_label
from analysis.workload.labelling.mlx_backend import (
    CONFIG_SCHEMA,
    MlxLabeller,
    build_messages,
    load_frozen_config,
    system_prompt_from_instruction,
    truncate_ids,
)

CONFIG_PATH = Path("analysis/workload/labelling/labeller-config-v1.json")
INSTRUCTION_PATH = Path("analysis/workload/labelling/instruction-v1.md")


def test_frozen_config_matches_committed_instruction() -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    assert cfg["schema_version"] == CONFIG_SCHEMA
    assert cfg["status"] == "FROZEN"
    assert cfg["instruction"]["sha256"] == hashlib.sha256(INSTRUCTION_PATH.read_bytes()).hexdigest()
    assert cfg["generation"]["temperature"] == 0.0
    assert cfg["generation"]["max_tokens"] == 4
    assert cfg["model"]["revision"] == "0e9e39f249a16976918f6564b8830bc894c89659"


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
    assert system_prompt_from_instruction(INSTRUCTION_PATH.read_text()).startswith("You classify")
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
    """Whitespace tokenizer; the chat template is a deterministic string join."""

    def __init__(self) -> None:
        self.template_calls: list[list[dict[str, str]]] = []
        self.vocab: list[str] = []

    def apply_chat_template(self, messages, add_generation_prompt: bool, tokenize: bool):
        assert add_generation_prompt is True and tokenize is False
        self.template_calls.append(messages)
        return "\n".join(f"<{m['role']}>{m['content']}" for m in messages) + "\n<assistant>"

    def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
        ids = []
        for w in text.split(" "):
            if w not in self.vocab:
                self.vocab.append(w)
            ids.append(self.vocab.index(w))
        return ids

    def decode(self, ids: list[int]) -> str:
        return " ".join(self.vocab[i] for i in ids)


class FakeEngine:
    def __init__(self, answers: dict[str, str]) -> None:
        self.answers = answers
        self.calls: list[dict] = []

    def __call__(self, prompt: str, *, max_tokens: int, temperature: float) -> str:
        self.calls.append({"prompt": prompt, "max_tokens": max_tokens, "temperature": temperature})
        for needle, answer in self.answers.items():
            if needle in prompt:
                return answer
        return "OTHER"


def test_mlx_labeller_calls_engine_with_frozen_settings_and_records_raw() -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    tok = FakeTokenizer()
    engine = FakeEngine({"Fibonacci": "F4", "capital": " f1.\n"})
    lab = MlxLabeller(cfg, tokenizer=tok, engine=engine, system_prompt="SYS")
    assert parse_label(lab("ignored-instruction", "Write a Fibonacci function")) == "F4"
    assert parse_label(lab("ignored-instruction", "What is the capital of Peru?")) == "F1"
    assert engine.calls[0]["max_tokens"] == 4 and engine.calls[0]["temperature"] == 0.0
    assert "<system>SYS" in engine.calls[0]["prompt"]
    assert "<user><prompt>\nWrite a Fibonacci function\n</prompt>" in engine.calls[0]["prompt"]
    assert tok.template_calls[0][0] == {"role": "system", "content": "SYS"}
    assert lab.raw_outputs[-1] == (" f1.\n", "EXACT")
    assert lab.stats == {"calls": 2, "truncated": 0, "fallback": 0}


def test_mlx_labeller_marks_fallback_and_truncation() -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    tok = FakeTokenizer()
    engine = FakeEngine({"garbage": "I think it is F3 because"})
    lab = MlxLabeller(cfg, tokenizer=tok, engine=engine, system_prompt="SYS", truncation_limit=10)
    out = lab("i", "garbage " * 3)
    assert parse_label(out) == "OTHER"
    assert lab.raw_outputs[-1] == ("I think it is F3 because", "FALLBACK")
    long_text = " ".join(["w"] * 50)
    lab("i", long_text)
    assert lab.stats == {"calls": 2, "truncated": 1, "fallback": 1}
    assert "[...]" in engine.calls[-1]["prompt"]


def test_mlx_labeller_instruction_argument_must_match_system_prompt_sha() -> None:
    cfg = load_frozen_config(CONFIG_PATH, INSTRUCTION_PATH)
    lab = MlxLabeller(cfg, tokenizer=FakeTokenizer(), engine=FakeEngine({}), system_prompt="SYS")
    assert lab.instruction_sha256 == cfg["instruction"]["sha256"]
