.PHONY: up down reset logs psql redis check install test ingest ask llm

up:
	docker compose up -d --wait

down:
	docker compose down

# wipes all local data volumes and re-runs db/init
reset:
	docker compose down --volumes
	docker compose up -d --wait

logs:
	docker compose logs -f

psql:
	docker compose exec postgres psql -U $${POSTGRES_USER:-rag} -d $${POSTGRES_DB:-rag}

redis:
	docker compose exec redis redis-cli

check:
	./scripts/check_services.sh

install:
	uv sync

test:
	uv run pytest -q

ingest:
	uv run scripts/ingest.py

# make ask q="what fault-tolerant methods are used?"
ask:
	uv run scripts/ask.py "$(q)"

# download the local model for LLM_BACKEND=ollama (about 5 GB, once)
llm:
	ollama pull $${OLLAMA_MODEL:-qwen3:8b}
