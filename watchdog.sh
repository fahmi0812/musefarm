#!/usr/bin/env bash
cd "$(dirname "$0")"

mkdir -p "$PWD/.tmp" "$PWD/.pw-browsers"
export TMPDIR="$PWD/.tmp"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.pw-browsers"

if pgrep -f "telegram_bot\.py" > /dev/null; then
    echo "[*] telegram_bot.py is already running (PID: $(pgrep -f "telegram_bot.py"))"
else
    echo "[*] Starting telegram_bot.py in background..."
    nohup ./run_bot.sh >> .tmp/bot.log 2>&1 &
    echo "[*] Watchdog triggered bot start. Check .tmp/bot.log"
fi
