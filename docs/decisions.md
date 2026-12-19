# decisions

Short log of choices and why. Revisit any of these if the evals say so.

| area | choice | why |
|---|---|---|
| llm | Claude (`claude-sonnet-5-5`) via API, tool calling | strong tool use for the agent loop; swap via `LLM_MODEL` |
| embeddings | `BAAI/bge-m3` (1024 dim), run locally | free, strong, and a PyTorch model you can fine-tune later |
| reranker base | `BAAI/bge-reranker-base` | small cross-encoder, practical to fine-tune |
| vector store | postgres + pgvector (hnsw, cosine) | one database for relational + vector + full-text; no second db |
| queue | redis list | simple; retries handled by the worker |
| blob | azurite locally, azure blob in prod | same sdk both places |
| postgres version | 17 | supported on azure database for postgresql flexible server |

Changing the embedding model means changing `vector(1024)` in `db/init/004_chunks.sql` and re-embedding.
