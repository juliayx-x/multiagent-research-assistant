#!/usr/bin/env bash
# checks that postgres (with pgvector + schema), redis and azurite are up
set -euo pipefail
cd "$(dirname "$0")/.."

PGU=${POSTGRES_USER:-rag}
PGD=${POSTGRES_DB:-rag}

echo "postgres:"
docker compose exec -T postgres psql -U "$PGU" -d "$PGD" -tAc \
  "select '  pgvector ' || extversion from pg_extension where extname='vector'"
docker compose exec -T postgres psql -U "$PGU" -d "$PGD" -tAc \
  "select '  tables: ' || string_agg(tablename, ', ' order by tablename) from pg_tables where schemaname='public'"
docker compose exec -T postgres psql -U "$PGU" -d "$PGD" -tAc \
  "select '  vector query: ' || ('[1,0,0]'::vector <=> '[0,1,0]'::vector)::text"

echo "redis:"
echo "  $(docker compose exec -T redis redis-cli ping)"

echo "azurite:"
code=$(curl -s -o /dev/null -w '%{http_code}' 'http://localhost:10000/devstoreaccount1?comp=list' || true)
echo "  http $code (400/403 means it is up)"
