"""build the reranker training set: (synthetic query, positive chunk, hard negatives).

usage: uv run python -m ml.reranker.build_dataset [--n 400] [--negatives 4]
steps (each resumable; progress is appended to ml/data/queries.jsonl):
  1. pick chunks from two corpora: the dev-split documents (minus every chunk that is gold for an eval
     question) and ~26 extra NTRS documents ingested under train@local (see ml/README.md)
  2. qwen writes one question per chunk (same prompt and quality filters as eval/generate.py)
  3. hard negatives: hybrid top-20 for the question, minus the positive, minus chunks that contain the
     answer quote, minus gold chunks; negatives come from the positive's own corpus only
  4. leakage guard, then a 90/10 train/validation split by document -> ml/data/{train,val}.jsonl
"""

import argparse
import json
import sys
import time

from eval.generate import draft
from ml.reranker.data import (
    LeakageError, check_no_leakage, clean, eligible_chunks, gold_chunk_ids, mine_negatives, sample_chunks, split_docs, split_train_val,
)
from rag.config import ROOT, settings
from rag.db import connect
from rag.evalset import check_generated, load_questions
from rag.retrieve import hybrid_search
from rag.store import get_or_create_user

DATA = ROOT / "ml" / "data"
QUERIES = DATA / "queries.jsonl"


def load_chunks(conn, user_id) -> list[dict]:
    rows = conn.execute(
        """
        SELECT c.id, d.blob_path, d.title, c.chunk_index, c.page_start, c.page_end, c.text, c.token_count
        FROM chunks c JOIN documents d ON d.id = c.document_id
        WHERE c.user_id = %s AND d.status = 'ready'
        """,
        (user_id,),
    ).fetchall()
    return [
        {"id": r[0], "doc": r[1].rsplit("/", 1)[-1].removesuffix(".pdf"), "title": r[2], "idx": r[3],
         "page_start": r[4], "page_end": r[5], "text": r[6], "token_count": r[7]}
        for r in rows
    ]


def generate_queries(chunks: list[dict], path) -> None:
    """appends one json line per attempted chunk ({'id', 'query', 'quote'} or {'id', 'dropped'}); skips done ones."""
    done = {json.loads(line)["id"] for line in open(path) if line.strip()} if path.exists() else set()
    todo = [c for c in chunks if str(c["id"]) not in done]
    print(f"{len(done)} chunks already attempted, {len(todo)} to go", flush=True)
    with open(path, "a") as out:
        for i, c in enumerate(todo, start=1):
            t0 = time.perf_counter()
            gen = draft(c["title"], c["text"])
            why = check_generated(gen, c["text"]) if gen else "unparseable"
            rec = {"id": str(c["id"]), "dropped": why} if why else {"id": str(c["id"]), "query": gen["question"], "quote": gen["quote"]}
            out.write(json.dumps(rec) + "\n")
            out.flush()
            print(f"[{i}/{len(todo)}] {'drop ' + why if why else 'ok'} ({time.perf_counter() - t0:.1f}s)", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=400, help="chunks to write queries for, over both corpora")
    parser.add_argument("--negatives", type=int, default=4, help="hard negatives per query")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--train-user", default="train@local", help="user holding the extra training documents")
    parser.add_argument("--skip-generation", action="store_true", help="only (re)build train/val from queries.jsonl")
    args = parser.parse_args()
    DATA.mkdir(exist_ok=True)

    qdir = ROOT / "eval" / "questions"
    dev_q, test_q = load_questions(qdir / "dev.jsonl"), load_questions(qdir / "test.jsonl")
    dev_docs, test_docs = split_docs(dev_q, test_q)
    with connect() as conn:
        # corpus 1: the dev documents (dev@local), minus every eval-gold chunk. corpus 2: extra documents
        # that are not in the eval set at all, ingested under their own user so they never mix into eval.
        eval_user = get_or_create_user(conn, settings.dev_user_email)
        train_user = get_or_create_user(conn, args.train_user)
        eval_chunks = load_chunks(conn, eval_user)
        extra_chunks = load_chunks(conn, train_user)
        extra_docs = {c["doc"] for c in extra_chunks}
        if extra_docs & (dev_docs | test_docs):
            raise LeakageError(f"{args.train_user} holds eval documents: {sorted(extra_docs & (dev_docs | test_docs))}")
        gold = gold_chunk_ids(dev_q + test_q, eval_chunks)  # dev AND test gold are never trained on
        corpora = [
            (eval_user, {c["id"]: c for c in eval_chunks}, dev_docs, eligible_chunks(eval_chunks, dev_docs, test_docs, gold)),
            (train_user, {c["id"]: c for c in extra_chunks}, extra_docs, eligible_chunks(extra_chunks, extra_docs, test_docs, set())),
        ]
        dev_pool, extra_pool = corpora[0][3], corpora[1][3]
        picked_extra = sample_chunks(extra_pool, max(0, args.n - len(dev_pool)), args.seed)
        picked = dev_pool + picked_extra
        print(f"eval corpus: {len(eval_chunks)} chunks, {len(gold)} eval-gold, {len(dev_pool)} eligible in {len(dev_docs)} dev docs")
        print(f"extra corpus: {len(extra_chunks)} chunks in {len(extra_docs)} docs, {len(extra_pool)} eligible; picked {len(picked)} total")
        if not args.skip_generation:
            generate_queries(picked, QUERIES)

        picked_ids = {str(c["id"]) for c in picked}
        gen = [json.loads(line) for line in open(QUERIES) if line.strip()]
        gen = [g for g in gen if "query" in g and g["id"] in picked_ids]
        rows = []
        for user_id, by_uuid, allowed, _ in corpora:
            by_id = {str(k): v for k, v in by_uuid.items()}
            for g in gen:
                if g["id"] not in by_id:
                    continue
                pos = by_id[g["id"]]
                hits = hybrid_search(conn, user_id, g["query"], 20)
                ranked = [by_id[str(h.chunk_id)] for h in hits]
                negs = mine_negatives(pos, g["quote"], ranked, args.negatives, excluded_ids=gold, allowed_docs=allowed)
                if len(negs) < 2:
                    continue
                rows.append({
                    "id": g["id"], "doc": pos["doc"], "query": g["query"], "quote": g["quote"],
                    "positive": clean(pos["text"]), "negatives": [clean(n["text"]) for n in negs],
                    "negative_docs": [n["doc"] for n in negs],
                })
    check_no_leakage(rows, test_docs)
    train, val = split_train_val(rows, 0.1, args.seed)
    for name, part in (("train", train), ("val", val)):
        (DATA / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in part))
    print(f"queries kept {len(gen)}/{len(picked)}; rows {len(rows)}: train {len(train)}, val {len(val)} (val docs held out)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
