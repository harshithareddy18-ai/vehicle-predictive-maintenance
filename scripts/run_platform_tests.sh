#!/usr/bin/env bash
# Run the role-based platform tests against DISPOSABLE databases.
#
# Starts two throwaway containers (removed automatically when stopped) on
# non-default ports, builds the base schema + master data + ML metadata in
# them, runs tests/test_platform_*.py, then stops the containers.
# It never touches the project's real containers, volumes or .env.
#
#   scripts/run_platform_tests.sh          # start, test, stop
#   KEEP_CONTAINERS=1 scripts/run_platform_tests.sh   # leave them running
set -euo pipefail
cd "$(dirname "$0")/.."

PG=vpm_test_postgres
MONGO=vpm_test_mongo
PY=${PYTHON:-.venv/bin/python}
export VPM_TEST_POSTGRES_URL="postgresql+psycopg://vpm_test:vpm_test_only@127.0.0.1:55432/vpm_platform_test"
export VPM_TEST_MONGO_URL="mongodb://127.0.0.1:57017/"

started=0
if ! docker ps --format '{{.Names}}' | grep -qx "$PG"; then
  docker run -d --rm --name "$PG" -e POSTGRES_USER=vpm_test -e POSTGRES_PASSWORD=vpm_test_only \
    -e POSTGRES_DB=vpm_platform_test -p 127.0.0.1:55432:5432 postgres:16 >/dev/null
  started=1
fi
if ! docker ps --format '{{.Names}}' | grep -qx "$MONGO"; then
  docker run -d --rm --name "$MONGO" -p 127.0.0.1:57017:27017 mongo:7 >/dev/null
  started=1
fi
cleanup() {
  if [[ "$started" == 1 && "${KEEP_CONTAINERS:-0}" != 1 ]]; then
    docker stop "$PG" "$MONGO" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

for _ in $(seq 1 60); do
  docker exec "$PG" pg_isready -U vpm_test -d vpm_platform_test >/dev/null 2>&1 && break
  sleep 1
done

# Base schema and master data, only when the disposable database is empty.
export VPM_ENV_FILE=/nonexistent POSTGRES_URL="$VPM_TEST_POSTGRES_URL" MONGO_URL="$VPM_TEST_MONGO_URL"
export MONGO_DATABASE=vehicle_telemetry_platform_test
if [[ "$(docker exec "$PG" psql -U vpm_test -d vpm_platform_test -tAc "SELECT to_regclass('public.vehicle') IS NULL")" == "t" ]]; then
  "$PY" -m backend.database.initialize_db
  "$PY" -m backend.database.import_master_data
  docker exec -i "$PG" psql -q -U vpm_test -d vpm_platform_test < backend/database/register_ml_metadata.sql
fi

VPM_PLATFORM_TEST=1 "$PY" -m pytest tests/test_platform_api.py tests/test_platform_dashboard.py "$@"
