# worker

Python ingestion worker. Takes jobs off a redis queue and runs parse (keep page numbers) -> chunk (~500 tokens, 50 overlap) -> embed -> write chunks to postgres -> set document status.

Run: `make worker` (needs `make up`). Stop with Ctrl-C or SIGTERM; it finishes the current job first. Logs go to stdout.

## how jobs flow

1. The api pushes `{"document_id": "<uuid>", "attempts": 0}` onto the redis list `ingest:queue`.
2. The worker moves it to `ingest:processing` (`BLMOVE`), so a job being worked on is never only in memory. When done it removes it (`LREM`).
3. It sets the document `processing`, downloads the blob, runs `rag.ingest.ingest_document`, and the document ends up `ready`.
4. On an error the document is marked `failed` with the message and the job is retried after a backoff (2 s, then 4 s), up to 3 attempts in total (tracked in the job payload). After that the document stays `failed`.
5. On startup everything left in `ingest:processing` (a crashed run) is put back on the queue. This assumes a single worker; with several you would need a lease or heartbeat instead.

A job whose document was deleted in the meantime is dropped. Retries are safe because ingesting a document first clears its old chunks.

Code: `main.py` (wiring to redis, blob storage and postgres), `core.py` (job handling with everything injected; tested with fakes in `tests/test_worker.py`). The queue itself is `rag/jobs.py`. Settings: `REDIS_URL`, `DATABASE_URL`, `AZURE_STORAGE_CONNECTION_STRING`, `BLOB_CONTAINER` (see the agent README for defaults). The first job also loads the embedding model (~2 GB), so it takes a few seconds longer.
