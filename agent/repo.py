"""postgres access for the api. one short connection per call; tests swap in a fake with the same methods."""

from uuid import UUID

from rag import store
from rag.db import connect

_DOC_COLUMNS = """
    d.id, d.title, d.status, d.error, d.page_count, d.created_at, d.updated_at,
    (SELECT count(*) FROM chunks c WHERE c.document_id = d.id) AS chunk_count
"""


def _doc(row) -> dict:
    keys = ("id", "title", "status", "error", "page_count", "created_at", "updated_at", "chunk_count")
    doc = dict(zip(keys, row, strict=True))
    doc["id"] = str(doc["id"])
    return doc


class PgRepo:
    def ping(self) -> bool:
        try:
            with connect() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def user_id(self, email: str) -> UUID:
        with connect() as conn:
            user_id = store.get_or_create_user(conn, email)
            conn.commit()
        return user_id

    def find_by_title(self, user_id: UUID, title: str) -> dict | None:
        with connect() as conn:
            row = conn.execute(
                f"SELECT {_DOC_COLUMNS} FROM documents d WHERE d.user_id = %s AND d.title = %s", (user_id, title)
            ).fetchone()
        return _doc(row) if row else None

    def create_document(self, user_id: UUID, document_id: UUID, title: str, blob_path: str) -> dict:
        with connect() as conn:
            store.insert_pending_document(conn, document_id, user_id, title, blob_path)
            row = conn.execute(f"SELECT {_DOC_COLUMNS} FROM documents d WHERE d.id = %s", (document_id,)).fetchone()
        return _doc(row)

    def list_documents(self, user_id: UUID) -> list[dict]:
        with connect() as conn:
            rows = conn.execute(
                f"SELECT {_DOC_COLUMNS} FROM documents d WHERE d.user_id = %s ORDER BY d.created_at DESC", (user_id,)
            ).fetchall()
        return [_doc(r) for r in rows]

    def get_document(self, user_id: UUID, document_id: UUID) -> dict | None:
        with connect() as conn:
            row = conn.execute(
                f"SELECT {_DOC_COLUMNS} FROM documents d WHERE d.id = %s AND d.user_id = %s", (document_id, user_id)
            ).fetchone()
        return _doc(row) if row else None

    def delete_document(self, user_id: UUID, document_id: UUID) -> str | None:
        """deletes the row (chunks cascade) and returns its blob path, or None if it wasn't the user's."""
        with connect() as conn:
            row = conn.execute(
                "DELETE FROM documents WHERE id = %s AND user_id = %s RETURNING blob_path", (document_id, user_id)
            ).fetchone()
        return row[0] if row else None
