"""records a question as a row in `runs` with one `run_steps` row per stage. best-effort:
a tracing failure is printed to stderr and never breaks answering."""

import sys
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from rag.db import connect


class Trace:
    def __init__(self, user_id: UUID, question: str, tag: str | None = None):
        """tag marks who made the run, e.g. 'eval:baseline'; stored in each step's input."""
        self.tag = tag
        self.run_id: UUID | None = None
        self._steps = 0
        self.finished = False
        self._cm = None
        self._conn: psycopg.Connection | None = None
        try:
            self._cm = connect()
            self._conn = self._cm.__enter__()
            self._conn.execute("SET lock_timeout = '3s'")  # never hang answering because of tracing
            self.run_id = self._conn.execute(
                "INSERT INTO runs (user_id, question) VALUES (%s, %s) RETURNING id", (user_id, question)
            ).fetchone()[0]
            self._conn.commit()
        except Exception as exc:
            self._warn(exc)
            self.close()

    def _warn(self, exc: Exception) -> None:
        print(f"(tracing failed: {exc})", file=sys.stderr)

    @property
    def active(self) -> bool:
        return self._conn is not None and self.run_id is not None

    def step(
        self, agent: str, input: dict, output: dict, latency_ms: int, input_tokens: int = 0, output_tokens: int = 0
    ) -> None:
        """agent is the stage name: 'retriever' or 'writer'."""
        if not self.active:
            return
        try:
            self._conn.execute(
                """
                INSERT INTO run_steps (run_id, step_index, agent, input, output, latency_ms, input_tokens, output_tokens)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (self.run_id, self._steps, agent, Jsonb({**input, "tag": self.tag}), Jsonb(output),
                 latency_ms, input_tokens, output_tokens),
            )
            self._conn.commit()
            self._steps += 1
        except Exception as exc:
            self._warn(exc)
            self.close()

    def finish(self, status: str = "done", report: str | None = None, cited_chunk_ids: list[UUID] | None = None,
               total_tokens: int | None = None) -> None:
        self.finished = True
        if self.active:
            try:
                self._conn.execute(
                    """
                    UPDATE runs SET status = %s, report = %s, cited_chunk_ids = %s, total_tokens = %s, finished_at = now()
                    WHERE id = %s
                    """,
                    (status, report, cited_chunk_ids or [], total_tokens, self.run_id),
                )
                self._conn.commit()
            except Exception as exc:
                self._warn(exc)
        self.close()

    def close(self) -> None:
        if self._cm is not None:
            try:
                self._cm.__exit__(None, None, None)
            except Exception:
                pass
        self._cm = self._conn = None
