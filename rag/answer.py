"""asks an llm (local ollama or claude) to answer from the retrieved chunks, streaming text."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache

import anthropic
import ollama

from rag.config import settings
from rag.prompt import SYSTEM, build_user_message
from rag.retrieve import Hit


@dataclass
class Answer:
    text: str
    model: str  # the model that served it (differs if a fallback ran)
    stop_reason: str | None
    input_tokens: int
    output_tokens: int

    @property
    def refused(self) -> bool:
        return self.stop_reason == "refusal"


OnText = Callable[[str], None]


@dataclass
class Usage:
    """yielded last by stream_answer, after every text delta."""

    model: str
    stop_reason: str | None
    input_tokens: int
    output_tokens: int


@lru_cache(maxsize=1)
def ollama_client() -> ollama.Client:
    return ollama.Client(host=settings.ollama_host)


def _stream_ollama(question: str, hits: list[Hit]) -> Iterator[str | Usage]:
    """local model through ollama: free, offline, weaker than claude."""
    final = None
    for chunk in ollama_client().chat(
        model=settings.ollama_model,
        messages=[
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": build_user_message(question, hits)},
        ],
        stream=True,
        think=False,  # qwen3 and similar models would otherwise stream long reasoning first
        options={"num_ctx": 16384},  # ollama's default window is too small for 5 chunks + prompt
    ):
        text = chunk.message.content or ""
        if text:
            yield text
        if chunk.done:
            final = chunk

    yield Usage(
        model=f"ollama/{settings.ollama_model}",
        stop_reason=final.done_reason if final else None,
        input_tokens=(final.prompt_eval_count or 0) if final else 0,
        output_tokens=(final.eval_count or 0) if final else 0,
    )


@lru_cache(maxsize=1)
def anthropic_client() -> anthropic.Anthropic:
    # no key needed: uses ANTHROPIC_API_KEY if set, else the `ant auth login` profile
    return anthropic.Anthropic()


def _stream_anthropic(question: str, hits: list[Hit]) -> Iterator[str | Usage]:
    with anthropic_client().beta.messages.stream(
        model=settings.llm_model,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": build_user_message(question, hits)}],
        output_config={"effort": settings.llm_effort},
        # if a safety classifier declines, the api retries on a fallback model in the same call
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        yield from stream.text_stream
        message = stream.get_final_message()

    yield Usage(
        model=message.model,
        stop_reason=message.stop_reason,
        input_tokens=message.usage.input_tokens,
        output_tokens=message.usage.output_tokens,
    )


def stream_answer(question: str, hits: list[Hit]) -> Iterator[str | Usage]:
    """yields text deltas as they arrive, then one Usage. backend is picked by LLM_BACKEND."""
    if settings.llm_backend == "anthropic":
        return _stream_anthropic(question, hits)
    if settings.llm_backend == "ollama":
        return _stream_ollama(question, hits)
    raise ValueError(f"unknown LLM_BACKEND {settings.llm_backend!r}; use 'ollama' or 'anthropic'")


def answer(question: str, hits: list[Hit], on_text: OnText = lambda _: None) -> Answer:
    """streams an answer and returns it whole."""
    parts: list[str] = []
    usage: Usage | None = None
    for item in stream_answer(question, hits):
        if isinstance(item, Usage):
            usage = item
        else:
            parts.append(item)
            on_text(item)
    assert usage is not None
    return Answer("".join(parts), usage.model, usage.stop_reason, usage.input_tokens, usage.output_tokens)
