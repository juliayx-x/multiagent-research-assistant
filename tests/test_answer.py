from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from rag import answer as answer_mod
from rag.retrieve import Hit

HITS = [Hit(uuid4(), "paper", 3, 3, "the controller cut error by 45%", 0.9)]


def chunk(text: str, done: bool = False, **extra):
    return SimpleNamespace(message=SimpleNamespace(content=text), done=done, **extra)


class FakeOllama:
    def __init__(self):
        self.kwargs = None

    def chat(self, **kwargs):
        self.kwargs = kwargs
        yield chunk("It cut error ")
        yield chunk("by 45% [1].")
        yield chunk("", done=True, done_reason="stop", prompt_eval_count=120, eval_count=9)


def use_backend(monkeypatch, backend: str):
    monkeypatch.setattr(answer_mod, "settings", replace(answer_mod.settings, llm_backend=backend))


def test_ollama_backend_streams_and_counts_tokens(monkeypatch):
    fake = FakeOllama()
    use_backend(monkeypatch, "ollama")
    monkeypatch.setattr(answer_mod, "ollama_client", lambda: fake)

    streamed: list[str] = []
    result = answer_mod.answer("how much?", HITS, on_text=streamed.append)

    assert "".join(streamed) == result.text == "It cut error by 45% [1]."
    assert (result.input_tokens, result.output_tokens) == (120, 9)
    assert result.model.startswith("ollama/")
    assert not result.refused
    assert fake.kwargs["think"] is False
    assert fake.kwargs["messages"][0]["role"] == "system"
    assert "Question: how much?" in fake.kwargs["messages"][1]["content"]


def test_unknown_backend_is_rejected(monkeypatch):
    use_backend(monkeypatch, "gpt")
    with pytest.raises(ValueError, match="LLM_BACKEND"):
        answer_mod.answer("q", HITS)


def test_stream_answer_yields_deltas_then_usage_matching_answer(monkeypatch):
    use_backend(monkeypatch, "ollama")
    monkeypatch.setattr(answer_mod, "ollama_client", lambda: FakeOllama())

    items = list(answer_mod.stream_answer("how much?", HITS))
    *deltas, usage = items
    assert deltas == ["It cut error ", "by 45% [1]."]
    assert isinstance(usage, answer_mod.Usage)

    result = answer_mod.answer("how much?", HITS)
    assert result.text == "".join(deltas)
    assert (result.model, result.stop_reason) == (usage.model, usage.stop_reason)
    assert (result.input_tokens, result.output_tokens) == (usage.input_tokens, usage.output_tokens)
