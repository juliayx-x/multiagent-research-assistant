"""plain chat and tool-calling turns for the agent loop, on the configured backend.

the loop speaks one neutral transcript; each backend converts it to its own wire format:
  {"role": "user", "text": ...}
  {"role": "assistant", "text": ..., "calls": [{"id", "name", "args"}]}
  {"role": "tool", "id", "name", "content"}
"""

from dataclasses import dataclass, field
from typing import Protocol

from rag.answer import anthropic_client, ollama_client
from rag.config import settings


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class Turn:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


class LLM(Protocol):
    def complete(self, system: str, user: str, json_mode: bool = False) -> Turn: ...

    def tool_turn(self, system: str, transcript: list[dict], tools: list[dict]) -> Turn: ...


class OllamaLLM:
    OPTIONS = {"num_ctx": 16384}

    def complete(self, system, user, json_mode=False):
        resp = ollama_client().chat(
            model=settings.ollama_model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            format="json" if json_mode else None,
            think=False,
            options={**self.OPTIONS, "temperature": 0},
        )
        return Turn(resp.message.content or "", [], resp.prompt_eval_count or 0, resp.eval_count or 0)

    def tool_turn(self, system, transcript, tools):
        messages = [{"role": "system", "content": system}]
        for m in transcript:
            if m["role"] == "user":
                messages.append({"role": "user", "content": m["text"]})
            elif m["role"] == "assistant":
                msg = {"role": "assistant", "content": m["text"]}
                if m["calls"]:
                    msg["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["args"]}} for c in m["calls"]]
                messages.append(msg)
            else:
                messages.append({"role": "tool", "tool_name": m["name"], "content": m["content"]})
        resp = ollama_client().chat(
            model=settings.ollama_model, messages=messages,
            tools=[{"type": "function", "function": t} for t in tools],
            think=False, options={**self.OPTIONS, "temperature": 0},
        )
        calls = [
            ToolCall(f"call_{i}", c.function.name, dict(c.function.arguments or {}))
            for i, c in enumerate(resp.message.tool_calls or [])
        ]
        return Turn(resp.message.content or "", calls, resp.prompt_eval_count or 0, resp.eval_count or 0)


class AnthropicLLM:
    def _create(self, system, messages, tools=None):
        extra = {"tools": [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                           for t in tools]} if tools else {}
        # tool_choice stays on its default (auto): forcing a tool is rejected on this model
        resp = anthropic_client().beta.messages.create(
            model=settings.llm_model, max_tokens=4096, system=system, messages=messages,
            output_config={"effort": settings.llm_effort},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **extra,
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("the model declined to respond")
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [ToolCall(b.id, b.name, b.input if isinstance(b.input, dict) else {})
                 for b in resp.content if b.type == "tool_use"]
        return Turn(text, calls, resp.usage.input_tokens, resp.usage.output_tokens)

    def complete(self, system, user, json_mode=False):
        return self._create(system, [{"role": "user", "content": user}])

    def tool_turn(self, system, transcript, tools):
        messages: list[dict] = []
        for m in transcript:
            if m["role"] == "user":
                messages.append({"role": "user", "content": m["text"]})
            elif m["role"] == "assistant":
                blocks = [{"type": "text", "text": m["text"]}] if m["text"] else []
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]} for c in m["calls"]]
                messages.append({"role": "assistant", "content": blocks})
            else:  # all results for one assistant turn go in a single user message
                block = {"type": "tool_result", "tool_use_id": m["id"], "content": m["content"]}
                if messages and messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], list):
                    messages[-1]["content"].append(block)
                else:
                    messages.append({"role": "user", "content": [block]})
        return self._create(system, messages, tools)


def make_llm() -> LLM:
    if settings.llm_backend == "anthropic":
        return AnthropicLLM()
    if settings.llm_backend == "ollama":
        return OllamaLLM()
    raise ValueError(f"unknown LLM_BACKEND {settings.llm_backend!r}; use 'ollama' or 'anthropic'")
