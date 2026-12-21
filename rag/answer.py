"""asks claude to answer from the retrieved chunks, streaming text as it arrives."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

import anthropic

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


@lru_cache(maxsize=1)
def anthropic_client() -> anthropic.Anthropic:
    # no key needed: uses ANTHROPIC_API_KEY if set, else the `ant auth login` profile
    return anthropic.Anthropic()


def _answer_anthropic(question: str, hits: list[Hit], on_text: OnText) -> Answer:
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
        for text in stream.text_stream:
            on_text(text)
        message = stream.get_final_message()

    text = "".join(block.text for block in message.content if block.type == "text")
    return Answer(
        text=text,
        model=message.model,
        stop_reason=message.stop_reason,
        input_tokens=message.usage.input_tokens,
        output_tokens=message.usage.output_tokens,
    )


def answer(question: str, hits: list[Hit], on_text: OnText = lambda _: None) -> Answer:
    """streams an answer from the backend picked by LLM_BACKEND."""
    if settings.llm_backend == "anthropic":
        return _answer_anthropic(question, hits, on_text)
    raise ValueError(f"unknown LLM_BACKEND {settings.llm_backend!r}; use 'ollama' or 'anthropic'")
