#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────
# One-command launcher for the VESPER AI Gateway.
# Does EVERYTHING: venv, deps, .env, DB migrate, API-key provisioning, server.
# The ONLY thing you may want to do first is paste provider keys into .env
# (configure GEMINI_API_KEY in .env before starting).
#
#   ./run.sh                # start on :8080
#   PORT=9000 ./run.sh      # custom port
# ──────────────────────────────────────────────────────────────────────────────
set -euo pipefail
cd "$(dirname "$0")"

PORT="${PORT:-8080}"

# Pick the venv python for this platform.
if [ -x ".venv/Scripts/python.exe" ]; then PY=".venv/Scripts/python.exe"
elif [ -x ".venv/bin/python" ];     then PY=".venv/bin/python"
else
  echo "[1/5] creating virtualenv (.venv)…"
  python -m venv .venv
  if [ -x ".venv/Scripts/python.exe" ]; then PY=".venv/Scripts/python.exe"; else PY=".venv/bin/python"; fi
fi

echo "[1/5] virtualenv ready"

if [ ! -f .env ]; then
  cp .env.example .env
  echo "[2/5] created .env from template (edit it to add provider keys)"
else
  echo "[2/5] .env present"
fi

echo "[3/5] installing dependencies…"
"$PY" -m pip install -q -r requirements.txt

echo "[4/5] applying database migrations…"
"$PY" -m alembic upgrade head

"$PY" -m scripts.ensure_key

echo "[5/5] starting gateway on http://localhost:${PORT}"
echo "      key is in API_KEY.txt — try:  curl localhost:${PORT}/health"
exec "$PY" -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
