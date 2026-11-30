#!/usr/bin/env bash
set -euo pipefail

POSTGRES_DATABASE_URL="postgresql+psycopg://dataops:dataops@localhost:5432/dataops_copilot"
if [ -x ".venv/bin/alembic" ]; then
  ALEMBIC_CMD=(.venv/bin/alembic)
else
  ALEMBIC_CMD=(alembic)
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed or not available in PATH."
  echo "Install and start Docker, then run this script again."
  exit 1
fi

if docker compose version >/dev/null 2>&1; then
  COMPOSE_CMD=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE_CMD=(docker-compose)
else
  echo "Docker Compose is not installed or not available in PATH."
  exit 1
fi

"${COMPOSE_CMD[@]}" up -d postgres

echo "Waiting for PostgreSQL to become healthy..."
until "${COMPOSE_CMD[@]}" exec -T postgres pg_isready -U dataops -d dataops_copilot >/dev/null 2>&1; do
  sleep 1
done

DATABASE_URL="$POSTGRES_DATABASE_URL" "${ALEMBIC_CMD[@]}" upgrade head

echo
echo "PostgreSQL is ready and migrations are applied."
echo "Start the API with:"
echo "DATABASE_URL=\"$POSTGRES_DATABASE_URL\" uvicorn app.main:app --reload"
