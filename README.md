# Muse Kit (Linux + Cloudflare Temp-Mail Web OTP)

Toolkit otomatisasi registrasi `muse.ai` (rute Hong Kong `hk`) yang sudah disesuaikan untuk **Linux** dan dilengkapi sistem **Temp-Mail / Web OTP tanpa VPS** berbasis **Cloudflare Email Routing + Email Worker + D1** di subdomain `https://mail.musechiper.my.id` (dengan backup forward otomatis ke `pasakfounder@gmail.com`).

> Dokumentasi asli bahasa Mandarin untuk Windows tetap ada di `填写说明.md` dan `run_hk.bat`.

---

## 1. Setup Cloudflare Temp-Mail (`mail.musechiper.my.id`)

### A. Hubungkan Domain IDWebhost ke Cloudflare
1. Login ke Cloudflare (akun `pasakfounder@gmail.com`), klik **Add a domain** → masukkan `musechiper.my.id` → pilih paket **Free**.
2. Salin 2 **Nameserver** dari Cloudflare, lalu tempel di panel domain **IDWebhost** pada pengaturan Nameserver `musechiper.my.id`.
3. Tunggu status domain di Cloudflare berubah menjadi **Active**.

### B. Deploy Email Worker + D1
```bash
cd cloudflare-tempmail
npm install
npx wrangler login
npm run db:create
```
1. Salin `database_id` yang muncul, lalu ganti `REPLACE_WITH_D1_DATABASE_ID` di [cloudflare-tempmail/wrangler.toml](cloudflare-tempmail/wrangler.toml).
2. Inisialisasi tabel D1 dan deploy Worker:
```bash
npm run db:init
npm run deploy
```

### C. Aktifkan Email Routing & Backup Forward ke Gmail
1. Di dashboard Cloudflare domain `musechiper.my.id`, buka **Email → Email Routing**.
2. Pada **Destination addresses**, tambahkan & verifikasi **`pasakfounder@gmail.com`** (wajib agar backup forward dari Worker berhasil).
3. Pada **Routing rules → Catch-all address**, ubah aksi menjadi **Send to a Worker** → pilih **`musechiper-tempmail`**, lalu aktifkan statusnya.
4. Selesai! Buka **`https://mail.musechiper.my.id`** untuk melihat inbox & kode OTP secara real-time (terbuka bebas tanpa login, auto-refresh 3 detik).

---

## 3. Deploy Production di VM Muse (`/home/hatch/musefarm`) & VPS Linux

Untuk menjalankan bot Telegram & otomasi di background secara stabil, ikuti 3 langkah mudah berikut:

### Langkah 1: Clone / Salin Repository & Masuk Direktori
```bash
git clone <repository_url> muse-kit
cd muse-kit
```

### Langkah 2: Jalankan Setup Otomatis
```bash
chmod +x setup_linux.sh run_bot.sh watchdog.sh
./setup_linux.sh
```
*(Script ini otomatis menyiapkan `.venv`, mengunduh Chromium ke `.pw-browsers`, membuat folder `.tmp` dan menyetel environment hemat RAM jika di-set).*

### Langkah 3: Konfigurasi & Jalankan Bot
1. Salin atau edit `.env`:
   ```bash
   cp .env.example .env
   nano .env
   ```
   Pastikan `TELEGRAM_BOT_TOKEN` dan `TELEGRAM_ALLOWED_IDS` (opsional) sudah diisi.
2. Pilih mode jalan:
   - **Manual / Background via Watchdog**:
     ```bash
     ./watchdog.sh
     ```
   - **Systemd Service (Otomatis start saat boot & restart jika crash)**:
     ```bash
     # Sesuaikan user dan path di muse-bot.service, lalu:
     sudo cp muse-bot.service /etc/systemd/system/muse-bot.service
     sudo systemctl daemon-reload
     sudo systemctl enable --now muse-bot.service
     ```

Pilihan menu:
1. Daftar 1 akun HK (mode auto: pakai BitBrowser bila port `54345` aktif, selain itu otomatis **Standalone Chromium**)
2. Daftar beberapa akun HK (paralel)
3. Daftar beberapa akun HK (serial)
4. Tes koneksi Web Temp-Mail OTP (`mail_watch.py --test`)
5. Lihat isi `accounts_hk.json` & `waitlist_hk.json`

### Atau Langsung Lewat Argumen
```bash
./run_hk.sh --times 1                      # 1 ronde
./run_hk.sh --times 3 --par                # 3 ronde paralel
./run_hk.sh --mode standalone --headless   # paksa Chromium tanpa GUI
./run_hk.sh --keep                         # simpan profil browser setelah selesai
```

### Tes Web OTP dari Terminal
```bash
.venv/bin/python mail_watch.py --test
.venv/bin/python mail_watch.py --wait 120 --to tes@musechiper.my.id --code
```

---

## 3. Output
- `accounts_hk.json` — Akun yang berhasil aktif (email, nama, tanggal lahir, OTP).
- `waitlist_hk.json` — Akun yang terdaftar tetapi masuk waitlist.
- `shots/hk_*.log` — Log tiap ronde.
