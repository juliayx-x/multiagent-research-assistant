"""things routes depend on. tests replace these with fakes through app.dependency_overrides."""

from collections.abc import Callable, Iterator
from functools import lru_cache
from uuid import UUID

import redis
from fastapi import Header

from agent.repo import PgRepo
from rag.answer import Usage, stream_answer
from rag.blob import BlobStore
from rag.config import settings
from rag.db import connect
from rag.jobs import JobQueue
from rag.llm import LLM, make_llm
from rag.retrieve import Hit, search
from rag.trace import Trace

Retriever = Callable[[UUID, str, int], list[Hit]]
Streamer = Callable[[str, list[Hit]], Iterator[str | Usage]]
Tracer = Callable[[UUID, str], Trace]


def current_email(x_user_email: str | None = Header(default=None)) -> str:
    """the agent is internal-only: the gateway authenticates users and sets this header."""
    return (x_user_email or "").strip() or settings.dev_user_email


@lru_cache(maxsize=1)
def get_repo() -> PgRepo:
    return PgRepo()


@lru_cache(maxsize=1)
def get_blob() -> BlobStore:
    return BlobStore()


@lru_cache(maxsize=1)
def get_queue() -> JobQueue:
    return JobQueue(redis.Redis.from_url(settings.redis_url, decode_responses=True))


def get_retriever() -> Retriever:
    def retrieve(user_id: UUID, question: str, k: int) -> list[Hit]:
        with connect() as conn:
            return search(conn, user_id, question, k)

    return retrieve


def get_streamer() -> Streamer:
    return stream_answer


def get_tracer() -> Tracer:
    return lambda user_id, question: Trace(user_id, question, tag="api")


def get_llm() -> LLM:
    return make_llm()
