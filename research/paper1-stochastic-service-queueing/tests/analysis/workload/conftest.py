from __future__ import annotations

import pytest


class FakeChatTokenizer:
    """Records apply_chat_template calls; returns len(content.split()) + 7 token ids."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[dict[str, str]], dict[str, object]]] = []

    def apply_chat_template(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        return list(range(len(messages[0]["content"].split()) + 7))


@pytest.fixture
def fake_tokenizer() -> FakeChatTokenizer:
    return FakeChatTokenizer()
