#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "Starting backend on http://127.0.0.1:8000"
cd "$ROOT/backend"
"$ROOT/backend/.venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 3 &
BACKEND_PID=$!

echo "Starting frontend on http://127.0.0.1:5173"
cd "$ROOT/frontend"
npm run dev -- --host 127.0.0.1 &
FRONTEND_PID=$!

trap 'kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true' EXIT
wait
