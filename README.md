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
