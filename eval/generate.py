"""draft eval questions from chunks with the local model.

usage: uv run eval/generate.py [--per-doc 3] [--seed 7]   -> eval/questions/draft.jsonl
questions are model-generated; review them (see eval/README.md) before splitting.
"""

import argparse
import json
import random
import sys
from collections import defaultdict

from rag.answer import ollama_client
from rag.config import ROOT, settings
from rag.db import connect
from rag.evalset import check_generated, is_skippable_chunk, parse_generated

OUT = ROOT / "eval" / "questions" / "draft.jsonl"

PROMPT = """Below is a passage from a NASA technical document titled "{title}".

Write ONE specific factual question that this passage alone answers, then a short answer and a verbatim quote.

Rules:
- The question must be self-contained and name its subject (the vehicle, system, method or test), as if asked by someone who has not seen the passage.
- Never write "this paper", "the paper", "the authors", "the study", "the report", "the document" or "the text".
- Ask about a concrete fact (a value in words, a method, a cause, a result, a name), not about equations or symbols.
- "answer": at most 25 words.
- "quote": copied exactly from the passage, at most 30 words, containing the answer.

Reply with JSON only: {{"question": "...", "answer": "...", "quote": "..."}}

Passage:
{text}"""


def draft(title: str, text: str) -> dict | None:
    for _ in range(2):
        resp = ollama_client().chat(
            model=settings.ollama_model,
            messages=[{"role": "user", "content": PROMPT.format(title=title, text=text)}],
            format="json",
            think=False,
            options={"temperature": 0.3, "num_ctx": 4096},
        )
        gen = parse_generated(resp.message.content or "")
        if gen:
            return gen
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-doc", type=int, default=3)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default=str(OUT), help="where to write drafts")
    parser.add_argument("--skip-from", help="jsonl of earlier drafts; their chunks are not used again")
    args = parser.parse_args()
    used = set()
    if args.skip_from:
        used = {json.loads(line)["id"] for line in open(args.skip_from) if line.strip()}
    rng = random.Random(args.seed)

    with connect() as conn:
        rows = conn.execute(
            """
            SELECT d.blob_path, d.title, c.chunk_index, c.page_start, c.page_end, c.text, c.token_count
            FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE d.status = 'ready' ORDER BY d.blob_path, c.chunk_index
            """
        ).fetchall()

    by_doc = defaultdict(list)
    skipped = defaultdict(int)
    for blob, title, idx, p0, p1, text, tokens in rows:
        why = is_skippable_chunk(text, tokens)
        if why:
            skipped[why] += 1
        else:
            if f"g-{blob.rsplit('/', 1)[-1].removesuffix('.pdf')}-{idx}" not in used:
                by_doc[blob].append((title, idx, p0, p1, text))
    print(f"eligible chunks: {sum(map(len, by_doc.values()))}; skipped: {dict(skipped)}")

    kept = dropped = 0
    reasons: dict[str, int] = defaultdict(int)
    with open(args.out, "w") as out:
        for blob in sorted(by_doc):
            doc = blob.rsplit("/", 1)[-1].removesuffix(".pdf")
            for title, idx, p0, p1, text in sorted(rng.sample(by_doc[blob], min(args.per_doc, len(by_doc[blob])))):
                gen = draft(title, text)
                why = check_generated(gen, text) if gen else "unparseable"
                if why:
                    dropped += 1
                    reasons[why.split(":")[0]] += 1
                    continue
                out.write(json.dumps({
                    "id": f"g-{doc}-{idx}", "question": gen["question"], "answer": gen["answer"], "doc": doc,
                    "pages": list(range(p0, p1 + 1)), "quote": gen["quote"], "answerable": True, "source": "generated",
                }) + "\n")
                kept += 1
            print(f"{doc}: {kept} kept so far, {dropped} dropped", flush=True)
    print(f"wrote {args.out}: {kept} kept, {dropped} dropped {dict(reasons)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
