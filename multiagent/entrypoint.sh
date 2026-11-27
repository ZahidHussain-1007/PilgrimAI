#!/usr/bin/env bash
# Role switch for the single backend image.
set -euo pipefail

ROLE="${PILGRIM_ROLE:-api}"
PORT="${PORT:-8000}"

# Both roles need these to point at the mounted disk. Defaults keep the image
# usable standalone (Docker Desktop, local smoke test).
: "${QDRANT_PATH:=/data/qdrant}"
: "${FASTEMBED_CACHE_DIR:=/data/fastembed}"
: "${PILGRIM_DATA_DIR:=/data/state}"
export QDRANT_PATH FASTEMBED_CACHE_DIR PILGRIM_DATA_DIR
mkdir -p "$QDRANT_PATH" "$FASTEMBED_CACHE_DIR" "$PILGRIM_DATA_DIR"

if [ "$ROLE" = "ingest" ]; then
  echo "[entrypoint] role=ingest -> building the temple vector index"
  exec python -m app.scripts.ingest_temples
fi

echo "[entrypoint] role=api -> uvicorn on 0.0.0.0:${PORT}"
exec uvicorn app.main:app \
  --host 0.0.0.0 --port "${PORT}" \
  --proxy-headers --forwarded-allow-ips='*'
