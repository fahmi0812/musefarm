# AI_SETUP.md — Panduan Setup & Eksekusi Otomatis untuk AI Coding Agent

Dokumen ini berisi panduan imperatif tersetruktur khusus untuk AI coding agent yang diminta menginstal, mengonfigurasi, dan menjalankan **MuseFarm**.

---

## LANGKAH 0 — Interview Setup Awal Wajib (1 Batch Sebelum Eksekusi)

Sebelum menjalankan perintah apa pun di bawah, **AI WAJIB menanyakan 5 data inti berikut kepada pengguna dalam satu pesan tanya gabungan**:

1. **Domain kosong untuk Temp-Mail OTP** (misal `domainmu.my.id`) & subdomain (default `mail.<domain>`)
2. **Email Gmail tujuan backup/forward OTP**
3. **Akun Cloudflare** (apakah sudah login untuk DNS, D1, Email Routing, dan Workers?)
4. **Token Bot Telegram dari `@BotFather`** + opsi akses (terbuka untuk umum atau khusus User ID tertentu)
5. **Target server**: VPS Linux 2–4 GB RAM (`LOW_MEM_MODE=0`, `MAX_CONCURRENCY=4`) atau RAM terbatas (`LOW_MEM_MODE=1`, `MAX_CONCURRENCY=2`)

> *Tunggu jawaban user atas kelima poin di atas sebelum melanjutkan ke Langkah 1.*

---

## LANGKAH 1 — Setup Cloudflare Temp-Mail OTP (`cloudflare-tempmail/`)

1. Masuk ke direktori dan instal dependensi Node.js:
   ```bash
   cd cloudflare-tempmail
   npm install
   ```
2. Buat `wrangler.toml` dari template:
   ```bash
   cp wrangler.toml.example wrangler.toml
   ```
   Isi `wrangler.toml` dengan `MAIL_DOMAIN`, `BACKUP_GMAIL`, dan custom domain `mail.<domain>`.
3. Buat database D1 Cloudflare:
   ```bash
   npx wrangler d1 create muse-mail-db
   ```
   Salin `database_id` yang dihasilkan dan masukkan ke `wrangler.toml`.
4. Inisialisasi schema database di remote:
   ```bash
   npx wrangler d1 execute muse-mail-db --remote --file=schema.sql
   ```
5. Deploy worker ke Cloudflare:
   ```bash
   npx wrangler deploy
   ```
6. Aktifkan Cloudflare Email Routing pada domain Anda, verifikasi alamat Gmail backup, dan buat Catch-All rule yang mengarah ke Worker `muse-tempmail`.
7. Verifikasi kesehatan worker:
   ```bash
   curl -s https://mail.<domain>/api/health
   ```
   Pastikan mengembalikan respons `{"ok":true,...}`.

---

## LANGKAH 2 — Setup Linux, Python, Chromium & `.env`

Kembali ke root direktori proyek:
```bash
cd ..
```

1. Jalankan skrip setup otomatis Linux (membuat `.venv`, direktori `.tmp`, `.pw-browsers`, dan menginstal Chromium):
   ```bash
   ./setup_linux.sh
   ```
2. Buat file `.env` berdasarkan jawaban interview di Langkah 0 (gunakan `.env.example` sebagai referensi). **JANGAN PERNAH commit `.env` ke Git!**
3. Verifikasi modul `mail_watch`:
   ```bash
   .venv/bin/python mail_watch.py --test
   ```

---

## LANGKAH 3 — Uji Coba & Jalankan Bot 24/7

1. Lakukan uji coba 1 putaran eksekusi bot secara headless:
   ```bash
   .venv/bin/python -u run_hk.py --times 1 --headless
   ```
2. Jalankan bot secara kontinu:
   ```bash
   ./run_bot.sh
   ```
   *(Opsional: Pasang `muse-bot.service` ke `systemd` atau cron dengan `watchdog.sh` untuk operasi 24/7).*
