"""vector search over one user's chunks."""

from dataclasses import dataclass
from uuid import UUID

import psycopg

from rag.embed import embed_query


@dataclass
class Hit:
    chunk_id: UUID
    document_title: str
    page_start: int
    page_end: int
    text: str
    score: float  # cosine similarity, 1.0 = identical
    source: str = ""  # documents.blob_path, e.g. data/docs/<ntrs id>.pdf
    document_id: UUID | None = None  # documents.id, for linking a citation to its document

    @property
    def doc_id(self) -> str:
        """the file name without .pdf; for ntrs documents this is the ntrs id."""
        return self.source.rsplit("/", 1)[-1].removesuffix(".pdf")

    @property
    def pages(self) -> str:
        if self.page_start == self.page_end:
            return f"p. {self.page_start}"
        return f"pp. {self.page_start}-{self.page_end}"


def search(conn: psycopg.Connection, user_id: UUID, query: str, k: int = 5) -> list[Hit]:
    vector = embed_query(query)
    rows = conn.execute(
        """
        SELECT c.id, d.title, c.page_start, c.page_end, c.text,
               1 - (c.embedding <=> %(v)s) AS score, d.blob_path, d.id
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.user_id = %(u)s AND d.status = 'ready'   -- never search another user's documents
        ORDER BY c.embedding <=> %(v)s
        LIMIT %(k)s
        """,
        {"v": vector, "u": user_id, "k": k},
    ).fetchall()
    return [Hit(*row) for row in rows]
