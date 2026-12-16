#!/usr/bin/env bash
set -euo pipefail

HOST="${WENDA_OS_HOST:-127.0.0.1}"
PORT="${WENDA_OS_PORT:-18080}"
BACKUP_DIR="${WENDA_OS_BACKUP_DIR:-data/backups}"

mkdir -p data
mkdir -p "${BACKUP_DIR}"

python3 -m uvicorn backend.app.main:app --host "${HOST}" --port "${PORT}"
