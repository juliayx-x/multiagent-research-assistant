"""ingestion worker: pops document ids off redis, parses and embeds them into postgres.

run with: make worker
"""

import logging
import signal
import sys
import threading
from uuid import UUID

import redis

from rag import store
from rag.blob import BlobStore
from rag.db import connect
from rag.ingest import ingest_document
from rag.jobs import JobQueue
from worker.core import Worker

log = logging.getLogger("worker")


def build_worker(stop: threading.Event) -> Worker:
    from rag.config import settings

    queue = JobQueue(redis.Redis.from_url(settings.redis_url, decode_responses=True))
    blob = BlobStore()

    def download(document_id: UUID) -> bytes | None:
        with connect() as conn:
            row = conn.execute("SELECT blob_path FROM documents WHERE id = %s", (document_id,)).fetchone()
        return blob.download(row[0]) if row else None

    def process(document_id: UUID, data: bytes) -> str:
        with connect() as conn:
            return ingest_document(conn, document_id, data)

    def mark_failed(document_id: UUID, message: str) -> None:
        with connect() as conn:
            store.set_document_status(conn, document_id, "failed", message)
            conn.commit()

    return Worker(queue, download, process, mark_failed, stop=stop)


def main() -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    build_worker(stop).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
