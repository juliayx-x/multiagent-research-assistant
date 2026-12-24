# multiagent-research-assistant

Upload PDFs or docs, ask a question, and a team of agents plans the search, retrieves from your documents, writes a cited report and checks it. The answer streams to the screen as it is written.

## architecture

```
React + TS  ──SSE──▶  Go gateway  ──▶  FastAPI agent service ──▶ Postgres + pgvector
                         │                planner → retriever
                         ▼                → writer → critic
                    Azure Blob ─▶ Redis queue ─▶ Python ingest worker ──┘
```

- **Go** owns the user's connection: login, rate limits, uploads, streaming.
- **Python** owns the work: parsing, embedding, retrieval, LLM calls, ML.
- **Postgres + pgvector** holds relational data, vectors and full-text in one database.

| folder | what |
|---|---|
| `web/` | React + TypeScript frontend |
| `gateway/` | Go API gateway |
| `agent/` | FastAPI agent service |
| `worker/` | ingestion worker |
| `ml/` | PyTorch reranker fine-tuning |
| `eval/` | eval set and scripts |
| `db/init/` | schema, applied on first postgres start (or by `make migrate`) |
| `infra/` | Bicep templates for Azure |
| `docs/` | decisions, scope and the deploy runbook |

## local setup

Needs Docker Desktop, [uv](https://docs.astral.sh/uv/) and [Ollama](https://ollama.com).

```bash
cp .env.example .env    # defaults work locally
make llm                # pull the free local model (qwen3:8b, ~5 GB)
make up                 # postgres + pgvector, redis, azurite
make check              # confirms pgvector, schema, redis, blob
make install            # python deps (first run also downloads the ~2 GB embedding model)
```

### llm backend

Answers come from a local model by default, so nothing costs money. To use Claude instead (better answers; needs API credits), set `LLM_BACKEND=anthropic` in `.env` and sign in once with Anthropic's CLI: `ant auth login` (no api key needed).

## phase 1: ask questions in the terminal

```bash
make docs                        # 30 NASA NTRS pdfs on UAV flight control (or cp your own pdfs to data/docs/)
make ingest                      # parse -> chunk -> embed -> postgres
make ask q="what fault-tolerant control methods are used?"
uv run scripts/ask.py --show-chunks "..."   # also show what retrieval found
make test
```

How it works (`rag/`):

| step | file | what |
|---|---|---|
| parse | `parse.py` | pymupdf text blocks per page, hyphenation and line wraps undone |
| chunk | `chunk.py` | sentences packed into ~500-token chunks, 50-token overlap, page range kept |
| embed | `embed.py` | `BAAI/bge-m3`, normalized 1024-dim vectors, runs locally (mps/cuda/cpu) |
| store | `store.py`, `ingest.py` | documents + chunks in postgres; re-runs skip finished files |
| retrieve | `retrieve.py` | cosine top-k with pgvector, always filtered by user |
| answer | `prompt.py`, `answer.py`, `cite.py` | numbered sources in, `[n]` citations out, streamed from ollama or claude; the app maps `[n]` to title and pages |

Other commands: `make psql`, `make redis`, `make logs`, `make down`, `make reset` (wipes local data and re-applies the schema).

## phase 2: evaluation

```bash
make eval-retrieval   # hit@k, mrr on the dev and test questions (fast, no llm)
make eval             # full dev run: answers + citation checks + llm judge (about 15 min locally)
make eval-compare     # table of every run in eval/results/
```

82 questions over the 30 NTRS documents (dev: 44 answerable + 7 unanswerable, test: 25 + 6), split by document. Questions are model-generated and reviewed by a model, so spot-check them; details, the relevance rule and caveats are in [eval/README.md](eval/README.md). Baseline = plain cosine top-5 with local qwen3:8b (the judge is the same model):

| split | hit@1 | hit@3 | hit@5 | hit@10 | mrr@10 | doc hit@5 |
|---|---|---|---|---|---|---|
| dev | 0.64 | 0.82 | 0.84 | 0.95 | 0.74 | 0.91 |
| test | 0.88 | 1.00 | 1.00 | 1.00 | 0.93 | 1.00 |

Full dev run (44 answerable, 7 unanswerable): correct 0.86, citations valid 0.93, cites a gold chunk 0.77, false refusals 0.07, declines unanswerable 1.00 (7/7), latency p50 13.4 s / p95 16.2 s, 2580 tokens in / 34 out on average. Test split only for final numbers.

## phase 5: agent mode

`POST /query` takes `mode`: `agent` (default) runs a bounded planner -> researcher (tool calling) -> writer -> critic loop with at most one revision; `simple` is the single search + single answer from phase 1. The web app has a toggle and shows each step live; `make eval-agent` evaluates it (`uv run eval/run.py --mode agent`). Design and limits: [agent/README.md](agent/README.md). Results:

Dev subset (20 answerable questions, qwen3:8b, same machine; the full 51 would have taken over an hour in agent mode, and the 20-question sample has no unanswerable questions). Small sample: differences of one or two questions are noise.

| | simple (`baseline-n20`) | agent (`agent-n20`) |
|---|---|---|
| hit@5 / mrr@10 | 0.80 / 0.71 | 0.90 / 0.74 |
| correct (judge) | 0.75 | 0.80 |
| citations valid / cites gold | 0.85 / 0.75 | 0.90 / 0.80 |
| false refusals | 0.15 | 0.10 |
| latency p50 / p95 | 26.8 s / 38.8 s | 90.5 s / 119.7 s |
| mean LLM calls per question | 1.0 | 4.5 |

Agent mode is a little better on this sample and about 3.4x slower. (The slower p50 than the 13 s in phase 2 comes from the machine being busy during these runs.)

## phase 6: hybrid search and a fine-tuned reranker

Retrieval is two stages. Stage one takes the top 50 chunks by cosine (pgvector) and the top 50 by Postgres full text (`tsvector` + GIN, `ts_rank_cd`) and merges them with reciprocal rank fusion. Stage two rescores the best 30 with a cross-encoder and keeps the top k. Simple mode, the agent's `search_documents` tool and the eval all go through `rag.retrieve.search`.

| setting | default | meaning |
|---|---|---|
| `RETRIEVAL_MODE` | `hybrid` | `vector` or `hybrid` |
| `RERANKER` | `ft` | `none`, `base` (`RERANKER_MODEL`, default `cross-encoder/ms-marco-MiniLM-L-6-v2`) or `ft` (`RERANKER_FT_PATH`, default `ml/models/reranker-ft`; falls back to base when the weights are missing) |
| `RRF_K`, `CANDIDATES_PER_RETRIEVER`, `RERANK_CANDIDATES` | `60`, `50`, `30` | |

The fine-tuned weights are not in git: `make reranker-data && make reranker-train` rebuilds them (see [ml/README.md](ml/README.md) for the data, the no-leakage rule and training). `eval/run.py` takes `--retrieval-mode` and `--reranker`. Retrieval-only results (the test split is at the hit@5 ceiling, so look at hit@1 and mrr):

| config | dev hit@1 / hit@5 / mrr | test hit@1 / hit@5 / mrr | retrieval p50 |
|---|---|---|---|
| vector (baseline) | 0.64 / 0.84 / 0.74 | 0.88 / 1.00 / 0.93 | 29 ms |
| hybrid | 0.64 / 0.93 / 0.75 | 0.92 / 1.00 / 0.96 | 44 ms |
| hybrid + base reranker | 0.82 / 0.93 / 0.87 | 0.88 / 0.96 / 0.92 | 0.90 s |
| hybrid + fine-tuned reranker | 0.89 / 0.98 / 0.93 | 0.92 / 1.00 / 0.95 | 0.97 s |

Dev numbers for the fine-tuned model are somewhat optimistic (some dev documents' non-gold chunks were in training); test is the clean comparison, and there the gains are within noise. Answer level (same 20 dev questions as `baseline-n20`, simple mode, qwen3:8b; one question errored because ollama timed out loading the model under memory pressure, so the new column is 19 answerable questions; tiny sample, one question is 5 points):

| | vector (`baseline-n20`) | hybrid + ft (`hybrid-ft-n20`) |
|---|---|---|
| hit@1 / hit@5 / mrr@10 | 0.60 / 0.80 / 0.71 | 0.95 / 0.95 / 0.95 |
| correct (judge) | 0.75 | 0.95 |
| citations valid / cites gold | 0.85 / 0.75 | 1.00 / 0.90 |
| false refusals | 0.15 | 0.00 |
| latency p50 / p95 | 26.8 s / 38.8 s | 23.9 s / 34.5 s |

The answer-level run was not repeated on the test split (it would need a matching baseline run, about 15 minutes each on this machine). The dev advantage is partly the optimism noted above.

## deploy to azure

Prepared, not deployed: Dockerfiles for the four services, Bicep templates in `infra/` (Container Apps, Postgres with pgvector, Managed Redis, Blob, Key Vault, managed identity), CI in `.github/workflows/ci.yml` and a manual `deploy.yml`. The cloud answers come from Ollama on CPU, or from Claude with one parameter.

```bash
make up && make prod-up    # run the four images locally, prod-like, on http://localhost:8088
make prod-down
```

Setup, deploy commands, cost estimate and teardown: [docs/deploy.md](docs/deploy.md).

## phase 3 and 4: the app

A web UI over the same pipeline: upload PDFs, watch them get processed, ask questions and see the answer stream in with clickable citations. Since phase 4 a Go gateway sits in front: sign-in, per-user rate limits, and it is the only way to reach the agent. Needs pnpm, Node and Go for the web app and gateway.

```bash
make up        # postgres, redis, azurite (and have ollama running)
make api       # agent api on 127.0.0.1:8000 (internal, not for browsers)
make gateway   # go gateway on :8080 (own terminal)
make worker    # ingestion worker (own terminal)
make web       # vite dev server on :5173 (own terminal)
```

Open http://localhost:5173 and register an account. Uploads go to azurite, a redis job tells the worker to parse, chunk and embed the file, and the document turns `ready` in the sidebar. Questions stream back as server-sent events. The web dev server proxies `/api` and `/auth` to the gateway, which checks the session, strips `/api` and sets the `X-User-Email` header the agent trusts. Don't expose the agent port directly.

Details: [gateway/README.md](gateway/README.md) (routes, auth, rate limits), [agent/README.md](agent/README.md) (endpoints and events), [worker/README.md](worker/README.md), [web/README.md](web/README.md). Tests: `make test` (python), `make gateway-test` (go) and `make web-test`.
