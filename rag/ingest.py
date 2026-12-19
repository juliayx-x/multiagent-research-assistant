"""one document: parse -> chunk -> embed -> store. the phase 3 worker reuses this."""

from pathlib import Path
from uuid import UUID

import psycopg

from rag import store
from rag.chunk import chunk_pages
from rag.config import ROOT, settings
from rag.embed import count_tokens, embed_texts
from rag.parse import parse_pdf


def ingest_file(conn: psycopg.Connection, user_id: UUID, path: Path) -> str:
    """returns what happened: 'skipped', 'ingested (N chunks)' or raises."""
    blob_path = str(path.resolve().relative_to(ROOT)) if path.resolve().is_relative_to(ROOT) else str(path)

    existing = store.find_document(conn, user_id, blob_path)
    if existing and existing[1] == "ready":
        return "skipped (already ingested)"
    if existing:  # a failed or interrupted earlier run
        store.delete_document(conn, existing[0])

    parsed = parse_pdf(path)
    document_id = store.insert_document(conn, user_id, parsed.title, blob_path, parsed.page_count)
    conn.commit()  # so the 'processing' row is visible while we work

    try:
        chunks = chunk_pages(parsed.pages, count_tokens, settings.chunk_tokens, settings.chunk_overlap)
        if not chunks:
            raise ValueError("no text found (scanned pdf?)")
        embeddings = embed_texts([c.text for c in chunks])
        store.insert_chunks(conn, document_id, user_id, chunks, embeddings)
        store.set_document_status(conn, document_id, "ready")
        conn.commit()
        return f"ingested ({len(chunks)} chunks, {parsed.page_count} pages)"
    except Exception as exc:
        conn.rollback()
        store.set_document_status(conn, document_id, "failed", str(exc)[:500])
        conn.commit()
        raise
