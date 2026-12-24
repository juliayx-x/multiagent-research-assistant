# agent

Python FastAPI service: uploads, documents and streaming answers. **Internal only**: it trusts the `X-User-Email` request header to say who is calling (default: `DEV_USER_EMAIL`, `dev@local`). The Go gateway (`gateway/`, :8080) authenticates users, replaces any client-sent copy of that header with the verified email and proxies `/api/*` here with the prefix stripped. `make api` binds 127.0.0.1 only; keep it off any public network and let only the gateway reach it.

Run: `make api` (uvicorn on http://localhost:8000; docs at `/docs`). Needs postgres, redis and azurite (`make up`) and, for answers, ollama or the Claude API (`LLM_BACKEND`).

## endpoints

| endpoint | what |
|---|---|
| `GET /health` | `{status, db, redis, blob}`; `status` is `ok` or `degraded` |
| `POST /documents` | multipart field `file`. PDF only (checks `%PDF`), up to `MAX_UPLOAD_MB`. Stores it in blob storage at `<user_id>/<document_id>.pdf`, inserts a `pending` row and queues an ingest job. `202` with the document. Same file name already uploaded: `200` with the existing document (a `failed` one is replaced). `415` not a pdf, `413` too large |
| `GET /documents` | the user's documents, newest first |
| `GET /documents/{id}` | one document, `404` if not theirs |
| `DELETE /documents/{id}` | removes the row (chunks cascade) and the blob; `204` |
| `POST /query` | body `{"question": "...", "mode": "agent", "k": 5}`. `mode` is `agent` (default) or `simple` (one search, one answer); `k` (1-20) only applies to `simple`. Server-sent events, below |

A document is `{id, title, status, error, page_count, chunk_count, created_at, updated_at}`, `status` one of `pending`, `processing`, `ready`, `failed`. `title` is the uploaded file name (there is no content-hash column, so uploads are deduplicated per user by file name).

## query events

```
event: step      data: {"id": 2, "role": "search", "status": "start|done|error", "detail": "...", "ms": 840}   (agent mode, many)
event: sources   data: {"sources": [{"n": 1, "document_id", "title", "pages": "pp. 3-4", "snippet", "score"}, ...]}
event: token     data: {"text": "..."}          (many)
event: done      data: {"cited": [1, 3], "tokens_in": 2453, "tokens_out": 80, "latency_ms": 21455, "run_id": "<uuid>"}
event: error     data: {"message": "..."}       (instead of done, if anything fails)
```

`simple` mode sends `sources`, `token`..., `done`. `agent` mode adds `step` events (clients that ignore them still work) and `done` also carries `steps` (count), `revised` (bool) and `llm_calls`. A step is announced with `status: "start"` and later repeated with the same `id` and `status: "done"` (or `"error"`) plus `ms`. `sources` is sent once the research step ends and again, with the full numbered list, if the critic's extra searches found more (numbers never change, new sources are appended). `cited` lists the `[n]` markers the final answer actually used. If the user has no `ready` documents, `sources` is empty and a single `token` explains that. Each query is traced in `runs` / `run_steps` (tag `api`); `run_id` points at it.

## the agent loop (`rag/agentloop.py`, `rag/llm.py`)

```
question -> planner -> researcher (search_documents tool, several calls) -> writer -> critic -> [revise once]
```

| role | what it does | step `detail` |
|---|---|---|
| planner | model call (JSON) turns the question into 1-4 focused queries, or none for small talk. Unparseable reply: the question itself is the query | the queries, `\|`-separated |
| search | one `search_documents(query, k)` call (vector search scoped to the user). The researcher model decides what to call, seeded with the planner's queries; hits are deduped by chunk id and numbered 1..n in first-seen order. If the model makes no tool call, the planner's queries are run directly so the loop never dead-ends | `query -> N new sources` |
| writer | the phase 1 grounded-answer prompt over all collected sources, tokens streamed | `N sources` |
| critic | model call (JSON `{ok, problems, missing_queries}`) plus a local check that every `[n]` exists. Not ok: run `missing_queries`, then the writer revises once (the UI clears the draft on the `revise` step) | `ok` or the problems |

Tool calling is native: ollama `chat(tools=...)` with `think=False`; for Claude, the Messages API manual tool-use loop (tool choice stays `auto`, the fallback beta is kept, a `refusal` stop reason raises). Tool inputs are validated; bad ones are answered with an error text, not run.

Limits (env vars, defaults in code): `AGENT_MAX_STEPS` 14, `AGENT_MAX_TOOL_CALLS` 6, `AGENT_MAX_SOURCES` 8, `AGENT_MAX_QUERIES` 4, `AGENT_SEARCH_K` 4 (passages per search), `AGENT_MAX_REVISIONS` 1, `AGENT_TIMEOUT_S` 300. Stages that would exceed the step or time budget are skipped; the writer always runs if any source was found. Every step is traced in `run_steps` (`planner`, `search`, `writer`, `critic`, `revise`) with latency and tokens. The gateway needs no change: `step` events stream through it like tokens.

## settings

All optional; defaults work with `make up`.

| env var | default |
|---|---|
| `DATABASE_URL` | `postgresql://rag:rag_local_pw@localhost:5432/rag` |
| `REDIS_URL` | `redis://localhost:6379/0` |
| `AZURE_STORAGE_CONNECTION_STRING` | azurite's well-known dev account |
| `BLOB_CONTAINER` | `uploads` (created on first upload) |
| `MAX_UPLOAD_MB` | `25` |
| `DEV_USER_EMAIL` | `dev@local` |
| `LLM_BACKEND`, `OLLAMA_MODEL`, `TOP_K`, ... | see the root README |
| `RETRIEVAL_MODE` | `vector` or `hybrid` (vector + postgres full text, fused with RRF); applies to simple mode, the agent's `search_documents` tool and the eval |
| `RERANKER` | `none`, `base` or `ft`: rescore the candidates with a cross-encoder before keeping the top k |
| `RERANKER_MODEL`, `RERANKER_FT_PATH` | base cross-encoder (default `cross-encoder/ms-marco-MiniLM-L-6-v2`) and the fine-tuned weights (`ml/models/reranker-ft`) |
| `RRF_K`, `CANDIDATES_PER_RETRIEVER`, `RERANK_CANDIDATES` | `60`, `50`, `30`: RRF constant, top-N taken from each retriever, candidates the reranker rescores |
| `RERANK_MAX_LENGTH`, `RERANK_DEVICE` | `512`; empty = cuda if present, else cpu (set `mps` to try the gpu on a mac) |
| `AGENT_MAX_STEPS`, `AGENT_MAX_TOOL_CALLS`, ... | agent loop limits, see above |

CORS allows `http://localhost:5173`. Code: `app.py` (factory), `documents.py`, `query.py`, `deps.py` (injectable dependencies incl. the llm, overridden by fakes in `tests/test_api.py`), `repo.py` (sql).
