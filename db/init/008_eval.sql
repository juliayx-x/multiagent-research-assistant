CREATE TABLE eval_questions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    split           text NOT NULL CHECK (split IN ('dev', 'test')),
    question        text NOT NULL,
    gold_chunk_ids  uuid[] NOT NULL DEFAULT '{}',
    gold_answer     text,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE eval_results (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    config      text NOT NULL, -- e.g. baseline, hybrid, reranker-ft
    split       text NOT NULL,
    metrics     jsonb NOT NULL, -- {"hit@5":..,"mrr":..,"faithfulness":..}
    created_at  timestamptz NOT NULL DEFAULT now()
);
