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
| `db/init/` | schema, applied on first postgres start |
| `docs/` | decisions and scope |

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
cp ~/papers/*.pdf data/docs/     # or: uv run scripts/download_docs.py --page <url>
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

## roadmap

- [x] phase 0: repo, local services, schema
- [x] phase 1: minimal rag script
- [ ] phase 2: eval harness + baseline
- [ ] phase 3: fastapi + react streaming ui + ingestion worker
- [ ] phase 4: go gateway
- [ ] phase 5: agent loop
- [ ] phase 6: hybrid search + fine-tuned reranker
- [ ] phase 7: deploy to azure
