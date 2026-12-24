"""run the eval.

usage:
  uv run eval/run.py                          # dev split, full run (retrieval + answers + judge)
  uv run eval/run.py --retrieval-only --split test
  uv run eval/run.py --config hybrid-ft --retrieval-mode hybrid --reranker ft --retrieval-only
  uv run eval/run.py --config agent --mode agent   # planner/researcher/writer/critic loop instead of one search
writes eval/results/<config>-<split>.json (retrieval-only runs: <config>-<split>-retrieval.json)
and a row in the eval_results table.
"""

import argparse
import json
import sys
import time

from psycopg.types.json import Jsonb

from rag.agentloop import Finished, run_agent
from rag.answer import answer, stream_answer
from rag.config import ROOT, settings
from rag.db import connect
from rag.evalset import Question, load_questions
from rag.judge import judge
from rag.llm import make_llm
from rag.metrics import (
    abstained, average_rows, citation_valid, cites_gold, mean, percentile, relevance_flags, retrieval_row,
)
from rag.retrieve import search
from rag.cite import cited_sources
from rag.store import get_or_create_user
from rag.trace import Trace

RESULTS = ROOT / "eval" / "results"
MAX_K = 10  # always retrieve 10 so hit@10 and mrr@10 can be computed; answers use the top k


def run_one_agent(conn, user_id, q: Question, config: str, retrieval_only: bool, opts: dict) -> dict:
    """agent mode: the loop picks its own searches; retrieval is scored on the final numbered sources."""
    trace = Trace(user_id, q.question, tag=f"eval:{config}")
    row: dict = {"id": q.id, "question": q.question, "answerable": q.answerable, "doc": q.doc}
    t0 = time.perf_counter()
    fin: Finished | None = None
    for ev in run_agent(q.question, llm=make_llm(), search=lambda query, kk: search(conn, user_id, query, k=kk, **opts),
                        stream=stream_answer, trace=trace):
        if isinstance(ev, Finished):
            fin = ev
    row["latency_ms"] = round((time.perf_counter() - t0) * 1000)
    used = fin.hits
    flags = relevance_flags(q, used)
    row["hits"] = [{"doc": h.doc_id, "pages": [h.page_start, h.page_end], "relevant": f} for h, f in zip(used, flags)]
    if q.answerable:
        row["retrieval"] = retrieval_row(q, used)
    text = fin.text
    ans_tokens = dict(input_tokens=fin.usage_in, output_tokens=fin.usage_out)
    row.update(answer=text, refused=False, abstained=abstained(text, False), llm_calls=fin.llm_calls,
               steps=fin.steps, revised=fin.revised, n_sources=len(used), **ans_tokens)
    if q.answerable:
        row["citation_valid"] = citation_valid(text, len(used))
        row["cites_gold"] = cites_gold(text, flags)
        row["judge"] = judge(q.question, q.answer, text)
    trace.finish("done", text, [h.chunk_id for _, h in cited_sources(text, used)], fin.usage_in + fin.usage_out)
    return row


def run_one(conn, user_id, q: Question, k: int, config: str, retrieval_only: bool, opts: dict) -> dict:
    trace = Trace(user_id, q.question, tag=f"eval:{config}")
    row: dict = {"id": q.id, "question": q.question, "answerable": q.answerable, "doc": q.doc}
    t0 = time.perf_counter()
    hits = search(conn, user_id, q.question, k=MAX_K, **opts)
    row["retrieve_ms"] = round((time.perf_counter() - t0) * 1000)
    trace.step("retriever", {"k": MAX_K}, {"chunk_ids": [str(h.chunk_id) for h in hits]}, row["retrieve_ms"])
    flags = relevance_flags(q, hits)
    row["hits"] = [{"doc": h.doc_id, "pages": [h.page_start, h.page_end], "relevant": f} for h, f in zip(hits, flags)]
    if q.answerable:
        row["retrieval"] = retrieval_row(q, hits)
    if retrieval_only:
        trace.finish("done")
        return row

    used = hits[:k]
    t1 = time.perf_counter()
    ans = answer(q.question, used)
    gen_ms = round((time.perf_counter() - t1) * 1000)
    row.update(
        llm_calls=1, answer=ans.text, refused=ans.refused, abstained=abstained(ans.text, ans.refused),
        latency_ms=row["retrieve_ms"] + gen_ms, input_tokens=ans.input_tokens, output_tokens=ans.output_tokens,
    )
    trace.step("writer", {"model": ans.model, "n_sources": len(used)}, {"text": ans.text}, gen_ms,
               ans.input_tokens, ans.output_tokens)
    if q.answerable:
        row["citation_valid"] = citation_valid(ans.text, len(used))
        row["cites_gold"] = cites_gold(ans.text, flags[:k])
        row["judge"] = judge(q.question, q.answer, ans.text)
    trace.finish("done", ans.text, [h.chunk_id for _, h in cited_sources(ans.text, used)],
                 ans.input_tokens + ans.output_tokens)
    return row


def summarize(rows: list[dict], retrieval_only: bool) -> dict:
    ans_rows = [r for r in rows if r["answerable"] and "error" not in r]
    unans = [r for r in rows if not r["answerable"] and "error" not in r]
    m: dict = {"n_questions": len(rows), "n_answerable": len(ans_rows), "n_unanswerable": len(unans),
               "n_errors": sum("error" in r for r in rows)}
    m.update({k: round(v, 3) for k, v in average_rows([r["retrieval"] for r in ans_rows]).items()})
    timed = [r["retrieve_ms"] for r in rows if "retrieve_ms" in r]
    m["retrieve_ms_p50"] = percentile(timed, 50)  # embed + search + rerank, per query (the first query also loads models)
    m["retrieve_ms_p95"] = percentile(timed, 95)
    if retrieval_only:
        return m
    full = [r for r in rows if "latency_ms" in r]
    m["citation_valid"] = mean([r["citation_valid"] for r in ans_rows if "citation_valid" in r])
    m["cites_gold"] = mean([r["cites_gold"] for r in ans_rows if "cites_gold" in r])
    m["correct"] = mean([r["judge"]["correct"] for r in ans_rows if "judge" in r])
    m["false_refusal"] = mean([r["abstained"] for r in ans_rows if "abstained" in r])
    m["refusal_on_unanswerable"] = mean([r["abstained"] for r in unans if "abstained" in r])
    m["latency_p50_s"] = (percentile([r["latency_ms"] for r in full], 50) or 0) / 1000
    m["latency_p95_s"] = (percentile([r["latency_ms"] for r in full], 95) or 0) / 1000
    m["mean_llm_calls"] = mean([r["llm_calls"] for r in full])
    m["mean_input_tokens"] = mean([r["input_tokens"] for r in full])
    m["mean_output_tokens"] = mean([r["output_tokens"] for r in full])
    return {k: round(v, 3) if isinstance(v, float) else v for k, v in m.items()}


def print_table(metrics: dict) -> None:
    for key, value in metrics.items():
        print(f"  {key:<26}{value}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--config", default="baseline")
    parser.add_argument("--mode", choices=["simple", "agent"], default="simple",
                        help="simple: one search + one answer (baseline); agent: the multi-step loop")
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--retrieval-mode", choices=["vector", "hybrid"], help="default: RETRIEVAL_MODE")
    parser.add_argument("--reranker", choices=["none", "base", "ft"], help="default: RERANKER")
    parser.add_argument("--limit", type=int)
    parser.add_argument("-k", type=int, default=settings.top_k, help="chunks given to the model")
    args = parser.parse_args()
    if args.mode == "agent" and args.retrieval_only:
        parser.error("--retrieval-only is for simple mode; agent retrieval depends on the answer loop")

    questions = load_questions(ROOT / "eval" / "questions" / f"{args.split}.jsonl")
    if args.limit:
        # keep the answerable/unanswerable mix when limiting
        questions = questions[:: max(1, len(questions) // args.limit)][: args.limit]

    opts = {"mode": args.retrieval_mode, "reranker": args.reranker}  # None falls back to the settings
    rows = []
    started = time.perf_counter()
    with connect() as conn:
        user_id = get_or_create_user(conn, settings.dev_user_email)
        conn.commit()
        for i, q in enumerate(questions, start=1):
            try:
                if args.mode == "agent":
                    row = run_one_agent(conn, user_id, q, args.config, args.retrieval_only, opts)
                else:
                    row = run_one(conn, user_id, q, args.k, args.config, args.retrieval_only, opts)
            except Exception as exc:  # keep going; the row records the error
                conn.rollback()
                row = {"id": q.id, "question": q.question, "answerable": q.answerable, "error": str(exc)[:200]}
            rows.append(row)
            print(f"[{i}/{len(questions)}] {q.id} {'ERROR ' + row['error'] if 'error' in row else 'ok'}", flush=True)

    metrics = summarize(rows, args.retrieval_only)
    metrics["mode"] = "retrieval-only" if args.retrieval_only else "full"
    metrics["pipeline"] = args.mode
    metrics["k"] = args.k
    metrics["retrieval_mode"] = args.retrieval_mode or settings.retrieval_mode
    metrics["reranker"] = args.reranker or settings.reranker
    metrics["model"] = settings.ollama_model if settings.llm_backend == "ollama" else settings.llm_model
    metrics["run_seconds"] = round(time.perf_counter() - started)
    print(f"\n{args.config} / {args.split} ({metrics['mode']})")
    print_table(metrics)

    suffix = "-retrieval" if args.retrieval_only else ""
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{args.config}-{args.split}{suffix}.json"
    path.write_text(json.dumps({"config": args.config, "split": args.split, "metrics": metrics, "rows": rows}, indent=1) + "\n")
    print(f"\nwrote {path.relative_to(ROOT)}")
    with connect() as conn:
        conn.execute(
            "INSERT INTO eval_results (config, split, metrics) VALUES (%s, %s, %s)",
            (args.config + suffix, args.split, Jsonb(metrics)),
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
