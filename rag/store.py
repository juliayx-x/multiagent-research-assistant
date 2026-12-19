"""writes to postgres: users, documents, chunks."""

from uuid import UUID

import psycopg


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
