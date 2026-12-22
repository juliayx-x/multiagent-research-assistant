"""job handling for the ingestion worker. everything it touches is injected, so tests use fakes."""

import json
import logging
import threading
from collections.abc import Callable
from uuid import UUID

log = logging.getLogger("worker")


class Worker:
    def __init__(
        self,
        queue,  # rag.jobs.JobQueue or a fake with the same methods
        download: Callable[[UUID], bytes | None],  # file bytes of a document, None if the document is gone
        process: Callable[[UUID, bytes], str],  # parse + chunk + embed + store, marks ready/failed itself
        mark_failed: Callable[[UUID, str], None],
        stop: threading.Event | None = None,
        max_attempts: int = 3,
        backoff_seconds: float = 2.0,
    ):
        self.queue = queue
        self.download = download
        self.process = process
        self.mark_failed = mark_failed
        self.stop = stop or threading.Event()
        self.max_attempts = max_attempts
        self.backoff_seconds = backoff_seconds

    def run(self) -> None:
        restored = self.queue.requeue_stale()
        if restored:
            log.info("put %d unfinished job(s) back on the queue", restored)
        log.info("waiting for jobs")
        while not self.stop.is_set():
            raw = self.queue.pop(timeout=2)
            if raw is not None:
                self.handle(raw)
        log.info("stopped")

    def handle(self, raw: str) -> None:
        """runs one job; on failure retries with backoff, and after max_attempts leaves the document failed."""
        try:
            job = json.loads(raw)
            document_id = UUID(job["document_id"])
        except (ValueError, KeyError, TypeError):
            log.error("dropping malformed job: %s", raw[:200])
            self.queue.ack(raw)
            return

        attempts = int(job.get("attempts", 0))
        try:
            data = self.download(document_id)
            if data is None:
                log.info("document %s was deleted, dropping job", document_id)
                self.queue.ack(raw)
                return
            log.info("ingesting %s (attempt %d/%d)", document_id, attempts + 1, self.max_attempts)
            result = self.process(document_id, data)
            log.info("document %s: %s", document_id, result)
            self.queue.ack(raw)
        except Exception as exc:
            attempts += 1
            message = f"{type(exc).__name__}: {exc}"[:500]
            self._safe_mark_failed(document_id, message)
            if attempts >= self.max_attempts:
                log.error("document %s failed for good after %d attempts: %s", document_id, attempts, message)
                self.queue.ack(raw)
                return
            delay = self.backoff_seconds * 2 ** (attempts - 1)
            log.warning("document %s failed (%s); retrying in %.0fs", document_id, message, delay)
            if self.stop.wait(delay):
                return  # shutting down: the job stays in the processing list and is requeued on next start
            self.queue.retry(raw, {**job, "attempts": attempts})

    def _safe_mark_failed(self, document_id: UUID, message: str) -> None:
        try:
            self.mark_failed(document_id, message)
        except Exception:
            log.exception("could not record the failure for %s", document_id)
