-- one row per agent step, used for tracing and the ui timeline
CREATE TABLE run_steps (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id      uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    step_index  int  NOT NULL,
    agent       text NOT NULL, -- planner | retriever | writer | critic
    input       jsonb,
    output      jsonb,
    latency_ms  int,
    input_tokens  int,
    output_tokens int,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, step_index)
);
