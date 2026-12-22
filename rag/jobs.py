"""ingest job queue on a redis list. reliable: a job being worked on sits in a second list
until it is acked, so a crashed worker's jobs can be put back on startup."""

import json

QUEUE = "ingest:queue"
PROCESSING = "ingest:processing"


class JobQueue:
    def __init__(self, client):
        self._r = client  # a redis.Redis with decode_responses=True

    def push(self, payload: dict) -> None:
        self._r.lpush(QUEUE, json.dumps(payload))

    def pop(self, timeout: int = 2) -> str | None:
        """oldest job as its raw json, moved to the processing list; None if nothing arrived in time."""
        return self._r.blmove(QUEUE, PROCESSING, timeout, "RIGHT", "LEFT")

    def ack(self, raw: str) -> None:
        self._r.lrem(PROCESSING, 1, raw)

    def retry(self, raw: str, payload: dict) -> None:
        """swap a processing job for an updated copy back on the queue, atomically."""
        pipe = self._r.pipeline(transaction=True)
        pipe.lrem(PROCESSING, 1, raw)
        pipe.lpush(QUEUE, json.dumps(payload))
        pipe.execute()

    def requeue_stale(self) -> int:
        """puts every unfinished job back on the queue. only safe with a single worker."""
        n = 0
        while self._r.lmove(PROCESSING, QUEUE, "RIGHT", "RIGHT") is not None:
            n += 1
        return n

    def ping(self) -> bool:
        try:
            return bool(self._r.ping())
        except Exception:
            return False
