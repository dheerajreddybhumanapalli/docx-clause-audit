from __future__ import annotations

from types import SimpleNamespace

import pytest

from core import chat


def settings(**overrides):
    values = {
        "azure_openai_endpoint": "https://example.openai.azure.com",
        "azure_openai_api_key": "key",
        "azure_openai_api_version": "2024-10-21",
        "azure_openai_deployment": "chat",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class FakeCompletions:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])


def fake_client(replies):
    completions = FakeCompletions(replies)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions)), completions


def test_chunk_text_splits_on_size():
    assert chat.chunk_text("abcdef", 2) == ["ab", "cd", "ef"]
    assert chat.chunk_text("", 10) == [""]
    with pytest.raises(ValueError):
        chat.chunk_text("abc", 0)


def test_summary_is_one_line_and_asks_for_japanese():
    client, completions = fake_client(["  Service agreement between A and B. \n 2024-2026. "])
    headline = chat.summary_headline("text", settings(), "ja", client=client)
    assert headline == "Service agreement between A and B. 2024-2026."
    assert "Japanese" in completions.calls[0]["messages"][0]["content"]


def test_query_llm_skips_irrelevant_chunks_and_merges():
    client, completions = fake_client(["Not relevant", "Clause 3: payment in 30 days."])
    answer = chat.query_llm("payment?", "x" * 10, settings(), "en", client=client, chunk_size=5)
    assert answer == "Clause 3: payment in 30 days."
    assert len(completions.calls) == 2


def test_query_llm_merges_multiple_chunks_and_translates_for_japanese():
    client, completions = fake_client(
        ["Clause 1: one.", "Clause 2: two.", "Merged answer.", "統合された回答。"]
    )
    answer = chat.query_llm("q", "abcdefghij", settings(), "ja", client=client, chunk_size=5)
    assert answer == "統合された回答。"
    assert len(completions.calls) == 4
    assert "Japanese" in completions.calls[-1]["messages"][0]["content"]


def test_query_llm_skips_failed_chunks_and_returns_empty_when_nothing_relevant():
    client, _ = fake_client([RuntimeError("boom"), "Not relevant"])
    assert chat.query_llm("q", "abcdefghij", settings(), "en", client=client, chunk_size=5) == ""


def test_query_llm_needs_a_document():
    assert chat.query_llm("q", "   ", settings(), "en", client=object()) == ""
