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

Changing the embedding model means changing `vector(1024)` in `db/init/004_chunks.sql` and re-embedding.
