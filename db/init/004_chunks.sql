-- embedding dim must match EMBEDDING_DIM (bge-m3 = 1024)
CREATE TABLE chunks (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id  uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE, -- denormalized for tenant filtering
    chunk_index  int  NOT NULL,
    page_start   int  NOT NULL,
    page_end     int  NOT NULL,
    char_start   int,
    char_end     int,
    text         text NOT NULL,
    token_count  int,
    tsv          tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
    embedding    vector(1024),
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);
