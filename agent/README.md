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
| `POST /query` | body `{"question": "...", "k": 5}` (`k` optional, 1-20). Server-sent events, below |

A document is `{id, title, status, error, page_count, chunk_count, created_at, updated_at}`, `status` one of `pending`, `processing`, `ready`, `failed`. `title` is the uploaded file name (there is no content-hash column, so uploads are deduplicated per user by file name).

## query events

```
event: sources   data: {"sources": [{"n": 1, "document_id", "title", "pages": "pp. 3-4", "snippet", "score"}, ...]}
event: token     data: {"text": "..."}          (many)
event: done      data: {"cited": [1, 3], "tokens_in": 2453, "tokens_out": 80, "latency_ms": 21455, "run_id": "<uuid>"}
event: error     data: {"message": "..."}       (instead of done, if anything fails)
```

`cited` lists the `[n]` markers the answer actually used. If the user has no `ready` documents, `sources` is empty and a single `token` explains that. If the sources don't contain the answer, the model says so in its text. Each query is traced in `runs` / `run_steps` (tag `api`); `run_id` points at it.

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

CORS allows `http://localhost:5173`. Code: `app.py` (factory), `documents.py`, `query.py`, `deps.py` (injectable dependencies, overridden by fakes in `tests/test_api.py`), `repo.py` (sql).

phase 5 will replace the single-shot answer with a planner -> retriever -> writer -> critic loop behind the same endpoint.
