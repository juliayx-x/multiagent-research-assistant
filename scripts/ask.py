"""ask a question over your ingested documents.

usage:
  uv run scripts/ask.py "what fault-tolerant control methods are used?"
  uv run scripts/ask.py --show-chunks "..."   # also print what retrieval found
"""

import argparse
import sys
import time

import anthropic
import ollama

from rag.answer import answer
from rag.cite import cited_sources
from rag.config import settings
from rag.db import connect
from rag.retrieve import search
from rag.store import get_or_create_user
from rag.trace import Trace


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("-k", type=int, default=settings.top_k, help="chunks to retrieve")
    parser.add_argument("--show-chunks", action="store_true")
    args = parser.parse_args()

    with connect() as conn:
        user_id = get_or_create_user(conn, settings.dev_user_email)
        conn.commit()  # the trace's own connection needs to see the user row
        trace = Trace(user_id, args.question, tag="ask")
        t0 = time.perf_counter()
        hits = search(conn, user_id, args.question, k=args.k)
        trace.step("retriever", {"k": args.k}, {"chunk_ids": [str(h.chunk_id) for h in hits]}, round((time.perf_counter() - t0) * 1000))

    if not hits:
        trace.finish("failed")
        print("no documents ingested yet. run scripts/ingest.py first.")
        return 1

    if args.show_chunks:
        for n, hit in enumerate(hits, start=1):
            print(f"--- [{n}] {hit.document_title}, {hit.pages} (score {hit.score:.3f})\n{hit.text[:400]}...\n")

    t0 = time.perf_counter()
    try:
        return run(args, hits, trace, t0)
    finally:
        if not trace.finished:  # an error path above
            trace.finish("failed")


def run(args, hits, trace: Trace, t0: float) -> int:
    try:
        result = answer(args.question, hits, on_text=lambda t: print(t, end="", flush=True))
    except anthropic.AuthenticationError:
        print("not signed in to the claude api. run `ant auth login` (or set ANTHROPIC_API_KEY in .env).")
        return 1
    except anthropic.RateLimitError:
        print("rate limited by the claude api; wait a bit and try again.")
        return 1
    except anthropic.BadRequestError as exc:
        if "credit balance" in str(exc):
            print(
                "your claude console organization has no api credits. add some under billing in the console,\n"
                "or use the free local model: set LLM_BACKEND=ollama in .env."
            )
        else:
            print(f"claude api rejected the request: {exc}")
        return 1
    except anthropic.APIConnectionError:
        print("could not reach the claude api; check your connection.")
        return 1
    except ollama.ResponseError as exc:
        if exc.status_code == 404:
            print(f"ollama doesn't have {settings.ollama_model} yet. run: ollama pull {settings.ollama_model}")
        else:
            print(f"ollama error: {exc.error}")
        return 1
    except ConnectionError:
        print(f"ollama isn't running at {settings.ollama_host}. open the ollama app or run `ollama serve`.")
        return 1
    print()

    sources = cited_sources(result.text, hits)
    trace.step(
        "writer", {"model": result.model}, {"text": result.text, "refused": result.refused},
        round((time.perf_counter() - t0) * 1000), result.input_tokens, result.output_tokens,
    )
    trace.finish(
        "done", result.text, [h.chunk_id for _, h in sources], result.input_tokens + result.output_tokens
    )

    if result.refused:
        print("\n(the model declined to answer this question)")
        return 1

    if sources:
        print("\nSources:")
        for n, hit in sources:
            print(f"  [{n}] {hit.document_title}, {hit.pages}")
    print(f"\n({result.model}, {result.input_tokens} in / {result.output_tokens} out tokens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
