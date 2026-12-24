"""POST /query: retrieve, then stream the answer as server-sent events.

mode "simple": sources -> token (many) -> done, or error at any point.
mode "agent" (default): step events from the planner/researcher/writer/critic loop are interleaved:
step (many) -> sources -> step/token (many) -> [sources again] -> done."""

import time
from collections.abc import Iterator
from typing import Literal

import anthropic
import ollama
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent.deps import current_email, get_llm, get_repo, get_retriever, get_streamer, get_tracer
from agent.sse import sse
from rag.answer import Usage
from rag.agentloop import Finished, Sources, Step, Token, run_agent
from rag.cite import cited_numbers
from rag.config import settings

router = APIRouter(tags=["query"])

NO_DOCUMENTS = "There are no processed documents to search yet. Upload a PDF and wait until it is ready."


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    k: int | None = Field(default=None, ge=1, le=20)
    mode: Literal["agent", "simple"] = "agent"


def friendly_error(exc: Exception) -> str:
    if isinstance(exc, anthropic.AuthenticationError):
        return "not signed in to the claude api (run `ant auth login` or set ANTHROPIC_API_KEY)"
    if isinstance(exc, anthropic.RateLimitError):
        return "rate limited by the claude api; try again in a bit"
    if isinstance(exc, ollama.ResponseError):
        return f"ollama error: {exc.error}"
    if isinstance(exc, ConnectionError | anthropic.APIConnectionError):
        return "could not reach the language model (is ollama running?)"
    return str(exc) or type(exc).__name__


def source_payload(n: int, hit) -> dict:
    return {
        "n": n,
        "document_id": str(hit.document_id) if hit.document_id else None,
        "title": hit.document_title,
        "pages": hit.pages,
        "snippet": hit.text[:400],
        "score": round(hit.score, 4),
    }


def event_stream(question: str, k: int, user_id, retrieve, stream, make_trace) -> Iterator[str]:
    trace = make_trace(user_id, question)
    started = time.perf_counter()
    ms = lambda: round((time.perf_counter() - started) * 1000)  # noqa: E731
    try:
        hits = retrieve(user_id, question, k)
        trace.step("retriever", {"k": k}, {"chunk_ids": [str(h.chunk_id) for h in hits]}, ms())
        yield sse("sources", {"sources": [source_payload(n, h) for n, h in enumerate(hits, start=1)]})

        if not hits:
            yield sse("token", {"text": NO_DOCUMENTS})
            trace.finish("done", NO_DOCUMENTS, [], 0)
            yield sse("done", {"cited": [], "tokens_in": 0, "tokens_out": 0, "latency_ms": ms(),
                               "run_id": str(trace.run_id) if trace.run_id else None})
            return

        parts: list[str] = []
        usage: Usage | None = None
        write_started = time.perf_counter()
        for item in stream(question, hits):
            if isinstance(item, Usage):
                usage = item
            else:
                parts.append(item)
                yield sse("token", {"text": item})
        text = "".join(parts)
        usage = usage or Usage("unknown", None, 0, 0)
        cited = cited_numbers(text, len(hits))
        trace.step(
            "writer", {"model": usage.model}, {"text": text, "refused": usage.stop_reason == "refusal"},
            round((time.perf_counter() - write_started) * 1000), usage.input_tokens, usage.output_tokens,
        )
        trace.finish("done", text, [hits[n - 1].chunk_id for n in cited], usage.input_tokens + usage.output_tokens)
        yield sse("done", {
            "cited": cited, "tokens_in": usage.input_tokens, "tokens_out": usage.output_tokens,
            "latency_ms": ms(), "run_id": str(trace.run_id) if trace.run_id else None,
        })
    except Exception as exc:
        yield sse("error", {"message": friendly_error(exc)})
    finally:
        if not trace.finished:  # error, or the client went away mid-answer
            trace.finish("failed")


def agent_stream(question: str, user_id, retrieve, stream, llm, make_trace) -> Iterator[str]:
    trace = make_trace(user_id, question)
    started = time.perf_counter()
    ms = lambda: round((time.perf_counter() - started) * 1000)  # noqa: E731
    try:
        finished = None
        for ev in run_agent(question, llm=llm, search=lambda q, k: retrieve(user_id, q, k), stream=stream, trace=trace):
            if isinstance(ev, Step):
                yield sse("step", {"id": ev.id, "role": ev.role, "status": ev.status, "detail": ev.detail, "ms": ev.ms})
            elif isinstance(ev, Sources):
                yield sse("sources", {"sources": [source_payload(n, h) for n, h in enumerate(ev.hits, start=1)]})
            elif isinstance(ev, Token):
                yield sse("token", {"text": ev.text})
            elif isinstance(ev, Finished):
                finished = ev
        text, hits = finished.text, finished.hits
        if not hits and not text:
            text = NO_DOCUMENTS
            yield sse("token", {"text": text})
        cited = cited_numbers(text, len(hits))
        trace.finish("done", text, [hits[n - 1].chunk_id for n in cited], finished.usage_in + finished.usage_out)
        yield sse("done", {
            "cited": cited, "tokens_in": finished.usage_in, "tokens_out": finished.usage_out, "latency_ms": ms(),
            "run_id": str(trace.run_id) if trace.run_id else None, "steps": finished.steps,
            "revised": finished.revised, "llm_calls": finished.llm_calls,
        })
    except Exception as exc:
        yield sse("error", {"message": friendly_error(exc)})
    finally:
        if not trace.finished:
            trace.finish("failed")


@router.post("/query")
def query(
    body: QueryRequest,
    email: str = Depends(current_email),
    repo=Depends(get_repo),
    retrieve=Depends(get_retriever),
    stream=Depends(get_streamer),
    llm=Depends(get_llm),
    make_trace=Depends(get_tracer),
):
    user_id = repo.user_id(email)
    if body.mode == "agent":
        events = agent_stream(body.question, user_id, retrieve, stream, llm, make_trace)
    else:
        events = event_stream(body.question, body.k or settings.top_k, user_id, retrieve, stream, make_trace)
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
