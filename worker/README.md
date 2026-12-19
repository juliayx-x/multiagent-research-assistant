# worker

Python ingestion worker. Pops jobs from redis.

parse (keep page numbers) -> chunk (~500 tokens, 50 overlap) -> embed -> write chunks to postgres -> set document status
