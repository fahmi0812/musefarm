#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "============================================"
echo "  Deploy musechiper-tempmail ke Cloudflare"
echo "============================================"

if ! npx wrangler whoami >/dev/null 2>&1; then
  echo "[1/2] Belum login Cloudflare CLI, membuka login..."
  npx wrangler login
fi

echo "[2/2] Deploy Worker musechiper-tempmail (D1 sudah diinisialisasi)..."
npx wrangler deploy

echo ""
echo "Selesai! Cek API health:"
curl -sS "https://mail.musechiper.my.id/api/health" || true
echo ""
