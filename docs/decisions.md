# decisions

Short log of choices and why. Revisit any of these if the evals say so.

| area | choice | why |
|---|---|---|
| llm (default) | local `qwen3:8b` through ollama (`LLM_BACKEND=ollama`) | free and offline for day-to-day development; fits in 16 GB next to bge-m3 |
| llm (best results) | Claude Opus 5.5 (`LLM_BACKEND=anthropic`), effort `medium` | much better answers, citations and tool use; use for final eval numbers. swap via `LLM_MODEL` and `LLM_EFFORT` |
| embeddings | `BAAI/bge-m3` (1024 dim), run locally | free, strong, and a PyTorch model you can fine-tune later |
| vector store | postgres + pgvector (hnsw, cosine) | one database for relational + vector + full-text; no second db |
| queue | redis list, reliable (`BLMOVE` to a processing list, `LREM` on finish), job carries its attempt count | simple, no extra service, survives a worker crash; retries (3, backoff) handled by the worker. single worker assumed |
| blob | azurite locally, azure blob in prod | same sdk both places |
| pdf parsing | pymupdf | best text + page numbers; agpl, fine for a personal project |
| auth (local) | `ant auth login`, no key in `.env` | sdk picks up the sign-in; leave `ANTHROPIC_API_KEY` empty |
| document set | 30 nasa ntrs pdfs on uav flight control | public, stable api, rebuildable from `eval/ntrs_manifest.json` (see scope.md) |
| eval questions | jsonl files in `eval/questions/`, not the `eval_questions` table | tracked in git and easy to review; the table stays unused for now |
| postgres version | 17 | supported on azure database for postgresql flexible server |
| streaming | server-sent events over a POST (`fetch` stream) | one-way server to client is all an answer needs; plain http works through proxies and the gateway; no websocket state to manage |
| identity until the gateway | superseded by the gateway rows below | the `X-User-Email` header stays the agent's contract, but only the gateway sets it |
| web to api until the gateway | superseded: vite dev proxy `/api` and `/auth` -> gateway :8080 | the browser never talks to the agent |
| upload dedupe | by file name per user (title = file name) | the schema has no content hash and phase 3 avoids a migration; same name returns the existing document |
| gateway language | Go | cheap concurrency for many long-lived SSE streams, one small static binary, low memory, and it keeps auth and rate limiting outside the python agent |
| gateway http | stdlib `net/http` (1.22 routing patterns) + `httputil.ReverseProxy` | the proxy, server, timeouts and graceful shutdown are all in the standard library; gin or chi would add a dependency for little here |
| session | HS256 JWT in an HttpOnly, SameSite=Lax cookie (bearer header also accepted) | scripts can't read the cookie, so an XSS bug can't steal the session (localStorage can be read); stateless, so any gateway instance can verify it. Logout can't revoke a copied token before it expires (24 h) |
| passwords | bcrypt (default cost), 8 to 72 byte passwords | slow on purpose, salted, in a well-reviewed package; the 72 byte cap is bcrypt's own limit |
| rate limits | redis fixed windows (Lua `INCR` + `PEXPIRE`), per user for query and upload, per ip for login and register | counts are shared by every gateway instance (in-memory counters would multiply the limit by the instance count); redis is already running |
| limiter failure mode | fail open with a logged warning | a redis hiccup should not lock everyone out; the cost is no limiting during the outage |
| sse through the proxy | `FlushInterval: -1`, `Accept-Encoding: identity`, no `WriteTimeout`, request context cancels upstream | tokens reach the browser as they are produced, long answers are not cut, and a closed tab stops the model call |
| phase 1 users | registering an email whose row has the placeholder hash claims it, only when GATEWAY_ENV=dev | keeps existing dev documents; outside dev it would be an account takeover, so it is refused |
| agent loop | custom bounded loop (`rag/agentloop.py`, ~300 lines), not LangGraph / CrewAI / Claude Managed Agents | the flow is fixed and tiny (4 roles, 1 revision); a plain generator is easy to read, test with a scripted fake model, stream as sse and bound by hand. Frameworks pay off for branching graphs, persistence, human-in-the-loop or many tools |
| role split | planner, researcher, writer, critic as separate prompts on the same backend | each prompt is short and does one job, which small local models follow far better than one big prompt; the writer is the phase 1 prompt unchanged, so simple mode stays the baseline |
| critic | one json verdict plus a local `[n]` range check, then at most one revision | catches bad citations and missed evidence cheaply; a second revision costs another full answer for little gain. Unparseable verdicts count as ok so the critic can never block an answer |
| tool calling | native tool calls (ollama tools, Claude tool use) with `search_documents(query, k)`; if the model makes no call the planner's queries run directly | the model chooses follow-up searches from what it saw, and the fallback means a weak model can't dead-end the loop |
| limits | 14 steps, 6 tool calls, 8 sources, 1 revision, 300 s, all env-tunable | every stage is bounded, so a bad model output costs a capped amount of time and tokens |
| hybrid fusion | reciprocal rank fusion (k=60) of vector top-50 and full-text top-50 | uses ranks only, so cosine similarity and `ts_rank_cd` (different scales) combine with no normalisation or weight to tune; a weighted score sum needs per-query normalisation and a tuned alpha, and one outlier score skews it. Costs: it ignores how far apart scores are |
| keyword search | postgres full text (`tsvector` + GIN, `websearch_to_tsquery`, `ts_rank_cd`), terms OR-ed | already in the database and the user filter, one transaction, nothing to sync. Elasticsearch/OpenSearch give real BM25 (idf and length normalisation), analyzers and scale, at the price of a second system and index-sync; `ts_rank_cd` is not BM25, but fusion plus the reranker absorb the difference at this size. A question has to be OR-ed because the default AND needs every word in one chunk |
| rerank model type | cross-encoder over (query, chunk) pairs | reads both texts together, so it is far more accurate than the bi-encoder it follows, but it must run per candidate, so it only sees the top 30. An llm reranker is stronger still and far slower and costlier per query, and local qwen3:8b already costs 13 to 27 s per answer |
| rerank base model | `cross-encoder/ms-marco-MiniLM-L-6-v2` (22M parameters) | scores 30 passages in about half a second on cpu, fine-tunes in 9 minutes on cpu, 90 MB. `BAAI/bge-reranker-base` (278M) is likely a bit better but 2 to 3 s per query and heavy to train on a 16 GB laptop that already runs bge-m3 and ollama. Revisit with a gpu |
| rerank device | cuda if present, else cpu (`RERANK_DEVICE` overrides) | the first mps call stalled for about 15 minutes next to bge-m3 and ollama; cpu is predictable for a model this small |
| reranker training data | synthetic queries from qwen3:8b over ntrs chunks, hard negatives from hybrid top-20 | no labelled data exists; hard negatives are what a reranker has to separate. Negatives that contain the answer quote are dropped, since a chunk that answers the query is not a negative. The queries are made by the same model that writes the eval questions, so their style is similar to the eval, a possible optimistic bias |
| training corpus and leakage | dev documents minus every eval-gold chunk, plus ~24 extra ntrs documents under `train@local`; test documents never | the dev documents alone had only 113 usable chunks. extra documents live under their own user so they cannot appear in eval retrieval. dev numbers stay slightly optimistic (the dev documents' other chunks are trained on), the test split is the clean number. Enforced in code and tests |
| training loop | plain PyTorch, binary cross-entropy on one logit | few thousand pairs; a short loop is easy to read and keep within memory. a listwise loss would use the negatives better and is the first thing to try with more data |
| default retrieval | `RETRIEVAL_MODE=hybrid`, `RERANKER=ft` (falls back to the base model if no weights) | pooled over 69 questions hit@1 0.90 against 0.73 for vector only; on the test split, where hit@5 is already 1.00, the choices are within noise. hybrid is kept even though the reranker hides most of its gain because it lifts hit@5 and recall into the reranker's candidate pool. `vector` and `none` stay available |
| hnsw with a tenant filter | none yet; the filtered vector query runs as an exact scan | at 529 chunks the planner correctly prefers a scan (6 ms); the hnsw index is used for an unfiltered query when forced. At scale this needs partitioning per user or pgvector iterative scans |

Changing the embedding model means changing `vector(1024)` in `db/init/004_chunks.sql` and re-embedding.
