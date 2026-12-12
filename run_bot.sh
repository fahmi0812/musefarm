#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

mkdir -p "$PWD/.tmp" "$PWD/.pw-browsers"
export TMPDIR="$PWD/.tmp"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.pw-browsers"

if [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
else
  PY="python3"
fi

pkill -f "telegram_bot\.py" 2>/dev/null || true
sleep 0.5

exec "$PY" -u telegram_bot.py
