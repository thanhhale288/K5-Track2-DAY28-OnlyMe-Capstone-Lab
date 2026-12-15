#!/bin/bash
# Kiểm tra CP1 (Core). Chạy sau make up. Đọc secret từ .env, không in ra màn hình.
set -uo pipefail
cd "$(dirname "$0")/.."
ENV_FILE="${ENV_FILE:-.env}"
set -a; . "$ENV_FILE"; set +a
fail=0
ok()   { echo "PASS  $1"; }
bad()  { echo "FAIL  $1"; fail=1; }

docker compose --env-file "$ENV_FILE" --profile core exec -T postgres pg_isready -U postgres -d day28 >/dev/null && ok "postgres pg_isready" || bad "postgres pg_isready"
docker compose --env-file "$ENV_FILE" --profile core exec -T postgres psql -U postgres -d day28 -tAc "select extname from pg_extension where extname='vector'" | grep -qx vector && ok "pgvector extension" || bad "pgvector extension"
docker compose --env-file "$ENV_FILE" --profile core exec -T postgres psql -U postgres -tAc "show wal_level" | grep -qx logical && ok "wal_level=logical" || bad "wal_level=logical"

code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:28104/collections)
[ "$code" = "401" ] || [ "$code" = "403" ] && ok "qdrant rejects missing api-key (HTTP $code)" || bad "qdrant rejects missing api-key (HTTP $code)"
code=$(curl -s -o /dev/null -w '%{http_code}' -H "api-key: $QDRANT_API_KEY" http://127.0.0.1:28104/collections)
[ "$code" = "200" ] && ok "qdrant accepts api-key" || bad "qdrant accepts api-key (HTTP $code)"

code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:28102/minio/health/live)
[ "$code" = "200" ] && ok "minio live" || bad "minio live (HTTP $code)"
docker compose --env-file "$ENV_FILE" --profile core logs minio-init 2>/dev/null | grep -q buckets-ready && ok "minio buckets created" || bad "minio buckets created"

exit $fail
