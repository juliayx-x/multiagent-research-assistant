"""ask a question over your ingested documents.

usage:
  uv run scripts/ask.py "what fault-tolerant control methods are used?"
  uv run scripts/ask.py --show-chunks "..."   # also print what retrieval found
"""

import argparse
import sys

from rag.answer import answer
from rag.cite import cited_sources
from rag.config import settings
from rag.db import connect
from rag.retrieve import search
from rag.store import get_or_create_user


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("-k", type=int, default=settings.top_k, help="chunks to retrieve")
    parser.add_argument("--show-chunks", action="store_true")
    args = parser.parse_args()

    with connect() as conn:
        user_id = get_or_create_user(conn, settings.dev_user_email)
        hits = search(conn, user_id, args.question, k=args.k)

    if not hits:
        print("no documents ingested yet. run scripts/ingest.py first.")
        return 1

    if args.show_chunks:
        for n, hit in enumerate(hits, start=1):
            print(f"--- [{n}] {hit.document_title}, {hit.pages} (score {hit.score:.3f})\n{hit.text[:400]}...\n")

    result = answer(args.question, hits, on_text=lambda t: print(t, end="", flush=True))
    print()

    if result.refused:
        print("\n(the model declined to answer this question)")
        return 1

    sources = cited_sources(result.text, hits)
    if sources:
        print("\nSources:")
        for n, hit in sources:
            print(f"  [{n}] {hit.document_title}, {hit.pages}")
    print(f"\n({result.model}, {result.input_tokens} in / {result.output_tokens} out tokens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
