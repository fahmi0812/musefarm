#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
else
  PY="python3"
fi

# Jika diberi argumen langsung, teruskan ke run_hk.py
if [ $# -gt 0 ]; then
  exec "$PY" -u run_hk.py "$@"
fi

echo "============================================"
echo "  Muse Kit Linux (musechiper.my.id)"
echo "============================================"
echo "  1) Daftar 1 akun HK (mode auto)"
echo "  2) Daftar beberapa akun HK (paralel)"
echo "  3) Daftar beberapa akun HK (serial)"
echo "  4) Tes koneksi Web Temp-Mail OTP"
echo "  5) Lihat hasil accounts_hk.json / waitlist_hk.json"
echo "  0) Keluar"
echo "============================================"
read -r -p "Pilih menu [1]: " choice
choice="${choice:-1}"

case "$choice" in
  1)
    exec "$PY" -u run_hk.py --times 1
    ;;
  2)
    read -r -p "Jumlah ronde paralel [3]: " n
    n="${n:-3}"
    exec "$PY" -u run_hk.py --times "$n" --par
    ;;
  3)
    read -r -p "Jumlah ronde serial [3]: " n
    n="${n:-3}"
    exec "$PY" -u run_hk.py --times "$n"
    ;;
  4)
    exec "$PY" -u mail_watch.py --test
    ;;
  5)
    for f in accounts_hk.json waitlist_hk.json; do
      echo "--- $f ---"
      if [ -f "$f" ]; then
        cat "$f"
      else
        echo "(belum ada)"
      fi
      echo ""
    done
    ;;
  0)
    exit 0
    ;;
  *)
    echo "Pilihan tidak valid: $choice"
    exit 1
    ;;
esac
