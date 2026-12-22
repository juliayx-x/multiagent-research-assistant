# eval

Eval harness (phase 2). Document set: 30 NASA NTRS pdfs on UAV flight control (`ntrs_manifest.json`).

```bash
make docs && make ingest     # documents
make eval-gen                # draft questions with the local model -> questions/draft.jsonl
# review draft.jsonl by hand, then:
make eval-split              # draft.jsonl + manual.jsonl -> dev.jsonl, test.jsonl (split by document)
make eval-retrieval          # retrieval metrics only, dev and test (fast, no llm)
make eval                    # full dev run: retrieval + answers + llm judge (slow)
make eval-compare            # table of everything in results/
```

`uv run eval/run.py --split test --config NAME [--retrieval-only] [--limit N] [-k 5]`. Only use the test split for final numbers.
Re-running `make eval-gen` overwrites `draft.jsonl` (including the review edits).

## questions

`questions/dev.jsonl` and `questions/test.jsonl` are the source of truth (the `eval_questions` table is unused). One json row each:

| field | meaning |
|---|---|
| `id` | `g-<ntrs id>-<chunk index>` for generated, `m-NN` for manual |
| `question`, `answer` | the question and a short gold answer (empty when unanswerable) |
| `doc` | ntrs id of the gold document (empty when unanswerable) |
| `pages` | gold page numbers (1-based) |
| `quote` | short verbatim text from the chunk that supports the answer |
| `answerable` | false for questions the documents do not cover (a good system declines) |
| `source` | `generated` or `manual` |

Split by document (60% of documents to dev, 40% to test, fixed seed), so a document's questions never sit on both sides. Unanswerable questions are dealt out evenly.

## relevance rule

A retrieved chunk is relevant if it is from the gold document AND (its text contains the normalized quote OR its page range overlaps the gold pages). Normalized means lowercased, unicode-unified, whitespace collapsed. Doc-hit only asks for the right document.

## metrics

- retrieval (no llm, answerable questions): hit@1/3/5/10, mrr@10, doc_hit@5
- answers (answerable): `citation_valid` (at least one `[n]`, all within the given sources), `cites_gold` (a cited source is relevant), `correct` (llm judge vs gold answer), `false_refusal`
- unanswerable: `refusal_on_unanswerable`. The ollama backend never reports an api-level refusal, so a reply counts as a decline if `Answer.refused` is set or it says in plain words that the sources do not contain the answer (regex in `rag/metrics.py`)
- latency (retrieval + generation, not the judge) p50/p95, mean tokens in/out

## caveats

- Questions are model-generated (qwen3:8b) and model-reviewed (Claude), not human-checked. Spot-check them by hand before trusting small differences; a few may be vague or have a wrong gold answer.
- Correctness is judged by the same 8B model that writes the answers, so it is lenient/noisy. Treat `correct` as a rough signal; retrieval metrics are the more reliable numbers.
- Each question comes from one chunk, so other chunks may also answer it; the page/quote rule counts only the gold location, which understates retrieval slightly.
- With 20-40 questions per split, differences of a few points are noise.
- Runs are also traced into `runs`/`run_steps` (step input `tag` = `eval:<config>`).
