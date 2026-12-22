# decisions

Short log of choices and why. Revisit any of these if the evals say so.

| area | choice | why |
|---|---|---|
| llm (default) | local `qwen3:8b` through ollama (`LLM_BACKEND=ollama`) | free and offline for day-to-day development; fits in 16 GB next to bge-m3 |
| llm (best results) | Claude Opus 5.5 (`LLM_BACKEND=anthropic`), effort `medium` | much better answers, citations and tool use; use for final eval numbers. swap via `LLM_MODEL` and `LLM_EFFORT` |
| embeddings | `BAAI/bge-m3` (1024 dim), run locally | free, strong, and a PyTorch model you can fine-tune later |
| reranker base | `BAAI/bge-reranker-base` | small cross-encoder, practical to fine-tune |
| vector store | postgres + pgvector (hnsw, cosine) | one database for relational + vector + full-text; no second db |
| queue | redis list, reliable (`BLMOVE` to a processing list, `LREM` on finish), job carries its attempt count | simple, no extra service, survives a worker crash; retries (3, backoff) handled by the worker. single worker assumed |
| blob | azurite locally, azure blob in prod | same sdk both places |
| pdf parsing | pymupdf | best text + page numbers; agpl, fine for a personal project |
| auth (local) | `ant auth login`, no key in `.env` | sdk picks up the sign-in; leave `ANTHROPIC_API_KEY` empty |
| document set | 30 nasa ntrs pdfs on uav flight control | public, stable api, rebuildable from `eval/ntrs_manifest.json` (see scope.md) |
| eval questions | jsonl files in `eval/questions/`, not the `eval_questions` table | tracked in git and easy to review; the table stays unused for now |
| postgres version | 17 | supported on azure database for postgresql flexible server |
| streaming | server-sent events over a POST (`fetch` stream) | one-way server to client is all an answer needs; plain http works through proxies and the gateway; no websocket state to manage |
| identity until the gateway | `X-User-Email` header, default `DEV_USER_EMAIL` | lets phase 3 be per-user without building auth; the agent is internal only and the phase 4 gateway will set the header after login |
| web to api until the gateway | vite dev proxy `/api` -> agent :8000 | no cors needed in the browser and the same `/api` prefix can point at the gateway later |
| upload dedupe | by file name per user (title = file name) | the schema has no content hash and phase 3 avoids a migration; same name returns the existing document |

Changing the embedding model means changing `vector(1024)` in `db/init/004_chunks.sql` and re-embedding.
