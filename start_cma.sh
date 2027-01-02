#!/usr/bin/env bash
# Быстрый запуск CMA (Linux / macOS / Termux на Android)
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
. .venv/bin/activate
pip install -q -r requirements.txt
OFFLINE=""
if [ "${1:-}" = "--offline-demo" ]; then OFFLINE="--offline-demo"; fi
echo "CMA запускается: http://127.0.0.1:8000"
exec python -m cma serve --host 0.0.0.0 --port 8000 $OFFLINE
