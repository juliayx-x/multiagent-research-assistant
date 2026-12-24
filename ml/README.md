# ml

PyTorch fine-tuning of the cross-encoder reranker (phase 6). Data, weights and checkpoints are git-ignored (`ml/.gitignore`); only the code and `reranker/train_report.json` are tracked.

```bash
# one-time: ~24 extra ntrs documents for training, kept out of the eval corpus
DOCS_DIR=ml/data/train-docs uv run scripts/download_ntrs.py --query "unmanned aircraft autopilot control" \
    --count 8 --manifest ml/data/train_manifest.json --exclude-manifest eval/ntrs_manifest.json   # repeat with a few queries
DEV_USER_EMAIL=train@local uv run scripts/ingest.py ml/data/train-docs/*.pdf

make reranker-data    # qwen writes queries, hybrid search mines hard negatives -> ml/data/{train,val}.jsonl (resumable)
make reranker-train   # fine-tune -> ml/models/reranker-ft, writes reranker/train_report.json
RERANKER=ft uv run eval/run.py --retrieval-only --split test --config hybrid-ft --retrieval-mode hybrid
```

Set `RERANKER_MODEL=cross-encoder/ms-marco-MiniLM-L-6-v2` (the code default) before training; a different value in `.env` would fine-tune that model instead.

## data and the leakage rule

The eval questions are split by document into dev and test. **No chunk of a test-split document is ever used for training**, as a query source, a positive or a hard negative, and chunks that are gold for any eval question (dev or test) are held out too, so the dev numbers stay as fair as possible. Enforced in code (`ml/reranker/data.py`, tested in `tests/test_ml_data.py`): only documents proven to be dev are trainable, `check_no_leakage` raises if any row touches a test document, and the builder refuses to run if `train@local` holds an eval document.

Two corpora feed the training set:

| source | documents | chunks used |
|---|---|---|
| dev documents in `dev@local` | 16 | 113 eligible (not gold, not front/back matter) |
| extra ntrs documents in `train@local` (not in the eval set at all) | 24 (2 more failed to ingest: nul bytes in the pdf text) | 597 eligible |

The dev documents alone gave too few chunks (most are gold for some question), hence the extra documents under their own user, so they never show up in eval retrieval. Because the dev documents' other chunks are in training, **dev numbers are somewhat optimistic for the fine-tuned reranker; the test split is the clean comparison.**

Building: 420 chunks were picked (all 113 dev-eligible, the rest spread over the extra documents), qwen3:8b wrote a question, an answer and a verbatim quote for each using the same prompt and filters as `eval/generate.py` (328 attempted before I stopped the run for time, 200 passed the filters). Hard negatives: hybrid top-20 for the question, minus the positive, minus any chunk containing the answer quote, minus gold chunks, up to 4 per query. Validation is 10% by document (23 queries, 3 documents held out), so validation queries never share a document with training.

## training

`ml/reranker/train.py`: a plain PyTorch loop (not the sentence-transformers trainer) on `cross-encoder/ms-marco-MiniLM-L-6-v2` with one output logit, binary cross-entropy (positive 1, hard negative 0), AdamW lr 3e-5, batch 16, 4 epochs, 10% warmup then linear decay, max length 384, seed 7, on cpu (see below). 177 queries become 876 pairs. The loop is short enough to read in one sitting and gives direct control of memory and the per-epoch validation; the saved directory loads in `CrossEncoder` for serving. Validation metric: MRR of the positive among its own hard negatives, each epoch (epoch 0 is the untrained model).

| epoch | train loss | val MRR |
|---|---|---|
| 0 (base) | - | 0.917 |
| 1 | 0.534 | 0.920 |
| 2 | 0.337 | 0.928 |
| 3 | 0.281 | 0.928 |
| 4 | 0.243 | 0.949 |

About 9 minutes on cpu. Validation has 23 queries and the base model already scores 0.92 on this pool, so that gain is within noise on its own; the retrieval comparison below is the real test.

## results

Retrieval-only, 44 answerable dev questions and 25 answerable test questions (`make eval-compare` prints the full table; median retrieval latency includes embedding the query, 50 candidates per retriever, fusion and reranking 30 candidates on cpu):

| config | dev hit@1 | dev hit@5 | dev mrr | test hit@1 | test hit@5 | test mrr | latency p50 |
|---|---|---|---|---|---|---|---|
| vector (phase 2 baseline) | 0.64 | 0.84 | 0.74 | 0.88 | 1.00 | 0.93 | 29 ms |
| hybrid (vector + full text, RRF) | 0.64 | 0.93 | 0.75 | 0.92 | 1.00 | 0.96 | 44 ms |
| vector + base reranker | 0.82 | 0.91 | 0.87 | 0.88 | 0.96 | 0.92 | 0.90 s |
| hybrid + base reranker | 0.82 | 0.93 | 0.87 | 0.88 | 0.96 | 0.92 | 0.90 s |
| vector + fine-tuned reranker | 0.86 | 0.95 | 0.90 | 0.92 | 1.00 | 0.95 | 0.99 s |
| **hybrid + fine-tuned reranker** | **0.89** | **0.98** | **0.93** | 0.92 | 1.00 | 0.95 | 0.97 s |

Honest reading: reranking is a large win on dev (hit@1 0.64 to 0.82 with the off-the-shelf model, 0.89 fine-tuned). On test, hit@5 is already 1.00 for the baseline, so there is nothing to gain at hit@5 and hit@1 moves by one or two questions of 25, which is noise: hybrid and the fine-tuned reranker are equal there, and the base reranker is slightly worse. The fine-tuned model beats the base one on both splits, but the dev part of that is helped by the dev documents in training. Pooled over all 69 questions hit@1 is 0.73 (vector), 0.74 (hybrid), 0.84 (hybrid + base), 0.90 (hybrid + fine-tuned). Reranking costs about one second per query next to 13 to 27 s of generation. The default is hybrid + fine-tuned (`RETRIEVAL_MODE=hybrid`, `RERANKER=ft`); with no weights on disk `ft` falls back to the base model.

Why cpu: the first reranker call on the mac's mps backend stalled for about 15 minutes while bge-m3 and ollama also held the gpu, and later calls took 0.2 s. The 22M-parameter model scores 30 passages in about half a second on cpu, so the default is cuda if present, else cpu (`RERANK_DEVICE=mps` to override).

Not done: a larger or more varied training set (200 queries is small), a bigger base model (`BAAI/bge-reranker-base` scores 30 passages in 2 to 3 s on mps and was not fine-tuned), and checking the reranker on documents outside NASA reports.
