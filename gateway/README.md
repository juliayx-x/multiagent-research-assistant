# gateway

Go API gateway. Built in phase 4.

- login (jwt)
- per-user rate limiting (redis)
- uploads: write to blob, enqueue ingest job
- sse proxy to the agent service (no buffering, cancel on disconnect)
