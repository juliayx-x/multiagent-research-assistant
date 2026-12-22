"""writes to postgres: users, documents, chunks."""

from uuid import UUID

import numpy as np
import psycopg

from rag.chunk import Chunk


def get_or_create_user(conn: psycopg.Connection, email: str) -> UUID:
    """phase 1 has no login, so everything belongs to one local dev user."""
    row = conn.execute(
        """
        INSERT INTO users (email, password_hash) VALUES (%s, 'no-login-in-phase-1')
        ON CONFLICT (email) DO UPDATE SET email = EXCLUDED.email
        RETURNING id
        """,
        (email,),
    ).fetchone()
    return row[0]


def find_document(conn: psycopg.Connection, user_id: UUID, blob_path: str) -> tuple[UUID, str] | None:
    """(id, status) of a document already ingested from this path, if any."""
    return conn.execute(
        "SELECT id, status FROM documents WHERE user_id = %s AND blob_path = %s",
        (user_id, blob_path),
    ).fetchone()


def insert_document(
    conn: psycopg.Connection, user_id: UUID, title: str, blob_path: str, page_count: int
) -> UUID:
    row = conn.execute(
        """
        INSERT INTO documents (user_id, title, blob_path, mime_type, page_count, status)
        VALUES (%s, %s, %s, 'application/pdf', %s, 'processing')
        RETURNING id
        """,
        (user_id, title, blob_path, page_count),
    ).fetchone()
    return row[0]


def insert_pending_document(
    conn: psycopg.Connection, document_id: UUID, user_id: UUID, title: str, blob_path: str
) -> None:
    """a fresh upload: the worker fills in pages and chunks later."""
    conn.execute(
        """
        INSERT INTO documents (id, user_id, title, blob_path, mime_type, status)
        VALUES (%s, %s, %s, %s, 'application/pdf', 'pending')
        """,
        (document_id, user_id, title, blob_path),
    )


def set_document_status(
    conn: psycopg.Connection, document_id: UUID, status: str, error: str | None = None
) -> None:
    conn.execute(
        "UPDATE documents SET status = %s, error = %s, updated_at = now() WHERE id = %s",
        (status, error, document_id),
    )


def delete_chunks(conn: psycopg.Connection, document_id: UUID) -> None:
    """so a retried ingest never doubles a document's chunks."""
    conn.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))


def set_page_count(conn: psycopg.Connection, document_id: UUID, page_count: int) -> None:
    conn.execute("UPDATE documents SET page_count = %s WHERE id = %s", (page_count, document_id))


def get_document_owner(conn: psycopg.Connection, document_id: UUID) -> UUID | None:
    row = conn.execute("SELECT user_id FROM documents WHERE id = %s", (document_id,)).fetchone()
    return row[0] if row else None


def delete_document(conn: psycopg.Connection, document_id: UUID) -> None:
    """used to re-ingest a document that failed; chunks go with it (on delete cascade)."""
    conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))


def insert_chunks(
    conn: psycopg.Connection,
    document_id: UUID,
    user_id: UUID,
    chunks: list[Chunk],
    embeddings: np.ndarray,
) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO chunks
                (document_id, user_id, chunk_index, page_start, page_end, text, token_count, embedding)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (document_id, user_id, c.index, c.page_start, c.page_end, c.text, c.token_count, emb)
                for c, emb in zip(chunks, embeddings, strict=True)
            ],
        )
