# MuseFarm

Automated browser orchestration farm with Cloudflare Workers temp-mail inbox and real-time Telegram control.

> [!IMPORTANT]
> **Setup Otomatis via AI Agent**
> Copy-paste prompt singkat berikut ke AI coding agent Anda untuk instalasi otomatis:
> ```text
> Bantu saya install dan setup repo https://github.com/fahmi0812/musefarm.git.
> Baca dan ikuti panduan lengkap di AI_SETUP.md (https://raw.githubusercontent.com/fahmi0812/musefarm/main/AI_SETUP.md).
> Mulai dengan menanyakan semua data setup awal wajib dalam 1 kali tanya sebelum menjalankan perintah apa pun.
> ```

---

## Fitur Utama

- **Warm-Browser Parallel Engine**: Eksekusi browser Playwright paralel berkinerja tinggi dengan manajemen sesi cerdas.
- **Cloudflare Temp-Mail OTP**: Sistem penerimaan email OTP instan berbasis Cloudflare Workers & D1 database.
- **Telegram Bot Real-Time**: Kontrol penuh, pemantauan status, dan notifikasi otomatis langsung via Telegram.
- **Linux/VPS 24/7 Ready**: Skrip setup instan, sistemd service, dan pengaman watchdog siap produksi.

---

## Struktur File Inti

| Berkas | Fungsi Utama |
| :--- | :--- |
| `run_hk.py` / `run_new.py` | Orkestrator utama siklus eksekusi bot |
| `muse_engine.py` | Core engine Playwright & interaksi browser |
| `otp_hub.py` & `mail_watch.py` | Pemantau inbox & ekstraksi kode OTP otomatis |
| `telegram_bot.py` | Antarmuka bot Telegram real-time |
| `cloudflare-tempmail/` | Backend worker Cloudflare temp-mail |

---

## Quick Start Manual

1. **Setup Cloudflare Mail Worker**:
   ```bash
   cd cloudflare-tempmail && npm install && npx wrangler deploy
   ```
2. **Setup Lingkungan Linux & Browser**:
   ```bash
   ./setup_linux.sh
   cp .env.example .env  # edit sesuai kebutuhan
   ```
3. **Jalankan Bot**:
   ```bash
   ./run_bot.sh
   ```
