-- vector search (cosine) and keyword search, for hybrid retrieval
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_tsv_gin        ON chunks USING gin (tsv);
CREATE INDEX chunks_user_idx       ON chunks (user_id);
CREATE INDEX chunks_document_idx   ON chunks (document_id);
