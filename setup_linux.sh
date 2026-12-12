#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

mkdir -p "$PWD/.tmp" "$PWD/.pw-browsers"
export TMPDIR="$PWD/.tmp"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.pw-browsers"

echo "============================================"
echo "  Setup Muse Kit (Linux)"
echo "============================================"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 tidak ditemukan. Install dulu: sudo apt install python3 python3-venv"
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "[1/4] Membuat virtual environment .venv..."
  python3 -m venv .venv
else
  echo "[1/4] .venv sudah ada, dipakai ulang."
fi

echo "[2/4] Menginstall dependensi dari requirements / playwright..."
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install playwright

echo "[3/4] Memeriksa Chrome / Chromium di PLAYWRIGHT_BROWSERS_PATH=$PLAYWRIGHT_BROWSERS_PATH..."
if [ -d "$PLAYWRIGHT_BROWSERS_PATH" ] && [ "$(ls -A "$PLAYWRIGHT_BROWSERS_PATH")" ]; then
  echo "      Chromium / Playwright browser binaries terdeteksi di .pw-browsers."
else
  echo "      Mengunduh browser chromium Playwright..."
  .venv/bin/python -m playwright install chromium || .venv/bin/python -m playwright install chromium --with-deps || true
fi

echo "[4/4] Memeriksa file .env..."
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "      .env dibuat dari .env.example (silakan sesuaikan bila perlu)."
else
  echo "      .env sudah ada."
fi

mkdir -p shots .tmp .pw-browsers
chmod +x run_hk.sh setup_linux.sh watchdog.sh run_bot.sh 2>/dev/null || true

echo ""
echo "Setup selesai! Jalankan dengan: ./run_bot.sh atau ./watchdog.sh"
