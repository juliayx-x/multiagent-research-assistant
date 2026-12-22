"""postgres connection with pgvector types registered."""

from contextlib import contextmanager

import psycopg
from pgvector.psycopg import register_vector

from rag.config import settings


@contextmanager
def connect():
    with psycopg.connect(settings.database_url) as conn:
        register_vector(conn)
        yield conn
