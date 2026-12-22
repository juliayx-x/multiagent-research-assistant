"""POST /query: retrieve, then stream the answer as server-sent events.

events: sources -> token (many) -> done, or error at any point."""

import time
from collections.abc import Iterator

import anthropic
import ollama
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent.deps import current_email, get_repo, get_retriever, get_streamer, get_tracer
from agent.sse import sse
from rag.answer import Usage
from rag.cite import cited_numbers
from rag.config import settings

router = APIRouter(tags=["query"])

NO_DOCUMENTS = "There are no processed documents to search yet. Upload a PDF and wait until it is ready."


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    k: int | None = Field(default=None, ge=1, le=20)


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


@router.post("/query")
def query(
    body: QueryRequest,
    email: str = Depends(current_email),
    repo=Depends(get_repo),
    retrieve=Depends(get_retriever),
    stream=Depends(get_streamer),
    make_trace=Depends(get_tracer),
):
    user_id = repo.user_id(email)
    return StreamingResponse(
        event_stream(body.question, body.k or settings.top_k, user_id, retrieve, stream, make_trace),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
