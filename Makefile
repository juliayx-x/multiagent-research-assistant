.PHONY: up down reset logs psql redis check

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
