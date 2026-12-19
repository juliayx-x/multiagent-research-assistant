CREATE TYPE run_status AS ENUM ('running', 'done', 'failed', 'cancelled');

CREATE TABLE runs (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    question    text NOT NULL,
    status      run_status NOT NULL DEFAULT 'running',
    report      text,
    cited_chunk_ids uuid[] NOT NULL DEFAULT '{}',
    total_tokens int,
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE INDEX runs_user_idx ON runs (user_id, created_at DESC);
