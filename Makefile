.PHONY: migrate prod-up prod-down reranker-data reranker-train up down reset logs psql redis check install test docs ingest ask llm eval-gen eval-split eval eval-agent eval-retrieval eval-compare api worker gateway gateway-test web web-test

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

# the four app images against the local postgres/redis/azurite and the host ollama (needs JWT_SECRET)
prod-up:
	JWT_SECRET=$${JWT_SECRET:-$$(openssl rand -hex 32)} docker compose -f docker-compose.prod.yml up --build -d --wait

prod-down:
	JWT_SECRET=unused docker compose -f docker-compose.prod.yml down

# apply db/init/*.sql that have not run yet (records them in schema_migrations)
migrate:
	uv run python -m rag.migrate

# download the nasa ntrs document set (30 pdfs) into data/docs/
docs:
	uv run scripts/download_ntrs.py

ingest:
	uv run scripts/ingest.py

# make ask q="what fault-tolerant methods are used?"
ask:
	uv run scripts/ask.py "$(q)"

# download the local model for LLM_BACKEND=ollama (about 5 GB, once)
llm:
	ollama pull $${OLLAMA_MODEL:-qwen3:8b}

# draft eval questions with the local model, then split them into dev/test
eval-gen:
	uv run eval/generate.py

eval-split:
	uv run eval/split.py

# full dev run: retrieval + answers + llm judge (about half an hour with the local model)
eval:
	uv run eval/run.py

# the agent loop (planner, searches, writer, critic) instead of one search; much slower
eval-agent:
	uv run eval/run.py --config agent --mode agent

eval-retrieval:
	uv run eval/run.py --retrieval-only --split dev
	uv run eval/run.py --retrieval-only --split test

eval-compare:
	uv run eval/compare.py

# phase 6: build the reranker training set (slow: the local model writes ~400 queries), then fine-tune
reranker-data:
	uv run python -m ml.reranker.build_dataset

reranker-train:
	uv run python -m ml.reranker.train

# phase 4 app: run each in its own terminal, then open http://localhost:5173
# the agent is internal: it listens on loopback only and the gateway is the way in
api:
	uv run uvicorn agent.app:app --host 127.0.0.1 --port 8000

worker:
	uv run python -m worker.main

gateway:
	cd gateway && go run ./cmd/gateway

gateway-test:
	cd gateway && go vet ./... && go test ./...

web:
	cd web && pnpm install --silent && pnpm dev

web-test:
	cd web && pnpm install --silent && pnpm test
