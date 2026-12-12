import PostalMime from "postal-mime";

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

const MUSE_FAVICON_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64"><rect width="64" height="64" rx="14" fill="#141619"/><path d="M16 44V23.5C16 20.4624 18.4624 18 21.5 18C23.0185 18 24.4443 18.6027 25.4988 19.6738L32 26.25L38.5012 19.6738C39.5557 18.6027 40.9815 18 42.5 18C45.5376 18 48 20.4624 48 23.5V44" fill="none" stroke="#3B82F6" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

const MUSE_LOGO_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="24" height="24"><rect width="64" height="64" rx="14" fill="#141619"/><path d="M16 44V23.5C16 20.4624 18.4624 18 21.5 18C23.0185 18 24.4443 18.6027 25.4988 19.6738L32 26.25L38.5012 19.6738C39.5557 18.6027 40.9815 18 42.5 18C45.5376 18 48 20.4624 48 23.5V44" fill="none" stroke="#3B82F6" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

const TTL_MS = 30 * 60 * 1000; // 30 minutes in milliseconds (received_at is Date.now())

function ttlCutoff() {
  return Date.now() - TTL_MS;
}

async function purgeExpired(env) {
  try {
    const cutoff = ttlCutoff();
    await env.DB.prepare(`DELETE FROM emails WHERE received_at < ?`).bind(cutoff).run();
  } catch (err) {
    console.error("Purge expired error:", err);
  }
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...CORS_HEADERS,
    },
  });
}

function stripHtml(html) {
  return String(html || "")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function extractOtp(text) {
  const clean = stripHtml(text);
  const patterns = [
    /(?:code|otp|kode|verifikasi|verification|验证码)[^0-9]{0,24}(\d{4,8})/i,
    /\b(\d{6})\b/,
    /\b(\d{4,8})\b/,
  ];
  for (const pat of patterns) {
    const m = clean.match(pat);
    if (m && m[1]) return m[1];
  }
  return null;
}

function normalizeEmail(value) {
  const s = String(value || "").trim().toLowerCase();
  const angle = s.match(/<([^>]+)>/);
  return (angle ? angle[1] : s).trim();
}

const EMAIL_REGEX = /^[a-z0-9._+-]{1,64}@[a-z0-9.-]+\.[a-z]{2,}$/i;

function isValidEmail(val) {
  return typeof val === "string" && EMAIL_REGEX.test(val.trim());
}

function escHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function safeJson(val) {
  return JSON.stringify(val)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026");
}

function renderHtml(mailDomain, initialAddress = "") {
  return `<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>MuseMail — Secure Temporary Mail & OTP</title>
  <link rel="icon" type="image/svg+xml" href="/favicon.svg">
  <style>
    :root {
      --bg: #141619;
      --surface: #1d2025;
      --surface-2: #262a31;
      --line: #2e333c;
      --text: #eef1f6;
      --muted: #8f98a6;
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
      --accent-soft: rgba(37,99,235,0.16);
      --ok: #34d399;
      --danger: #f87171;
      --otp-bg: rgba(37,99,235,0.12);
      --otp-text: #60a5fa;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
    }

    /* Container Ultra-Simpel 1 Kolom */
    .app-container {
      max-width: 580px;
      width: 100%;
      margin: 0 auto;
      padding: 20px 16px 40px;
      display: flex;
      flex-direction: column;
      gap: 16px;
      flex: 1;
    }

    /* Header Ringkas */
    header.app-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 4px 0 8px 0;
      border-bottom: 1px solid var(--line);
    }
    .brand-group {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .brand-title {
      font-size: 16px;
      font-weight: 700;
      letter-spacing: -0.01em;
      margin: 0;
      color: var(--text);
    }
    .status-badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: var(--surface);
      border: 1px solid var(--line);
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 500;
      color: var(--muted);
    }
    .dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--ok);
      box-shadow: 0 0 6px var(--ok);
    }

    /* Kartu Alamat Email */
    .card {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .card-label {
      font-size: 11px;
      font-weight: 700;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }
    .addr-box {
      background: var(--bg);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px 14px;
      font-family: ui-monospace, monospace;
      font-size: 15px;
      font-weight: 600;
      color: var(--text);
      word-break: break-all;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      transition: border-color 0.15s;
    }
    .addr-box:hover { border-color: var(--accent); }
    .addr-actions {
      display: grid;
      grid-template-columns: 1fr auto auto;
      gap: 8px;
    }
    @media(max-width: 480px) {
      .addr-actions { grid-template-columns: 1fr; }
    }
    .btn {
      background: var(--surface-2);
      border: 1px solid var(--line);
      color: var(--text);
      padding: 10px 14px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      transition: background 0.15s, border-color 0.15s, color 0.15s;
    }
    .btn:hover { background: var(--line); border-color: var(--muted); }
    .btn-primary {
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }
    .btn-primary:hover { background: var(--accent-hover); border-color: var(--accent-hover); }
    .btn-danger {
      color: var(--danger);
    }
    .btn-danger:hover { background: rgba(248,113,113,0.1); border-color: var(--danger); }

    /* Kartu Kode OTP Instan (#otpHeroCard) */
    .otp-hero-card {
      background: linear-gradient(135deg, rgba(37,99,235,0.18), var(--surface));
      border: 1px solid var(--accent);
      border-radius: 12px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .otp-hero-flex {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }
    .otp-big {
      font-family: ui-monospace, monospace;
      font-size: 28px;
      font-weight: 800;
      color: var(--otp-text);
      letter-spacing: 4px;
    }
    .otp-meta {
      font-size: 12px;
      color: var(--muted);
    }

    /* Kotak Masuk Privat */
    .pane-box {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 12px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      min-height: 280px;
    }
    .pane-header {
      padding: 12px 16px;
      background: var(--surface-2);
      border-bottom: 1px solid var(--line);
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 13px;
    }
    .mail-list {
      display: flex;
      flex-direction: column;
      max-height: 420px;
      overflow-y: auto;
    }
    .empty-state {
      padding: 40px 20px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      color: var(--muted);
      gap: 8px;
    }
    .mail-item {
      padding: 12px 16px;
      border-bottom: 1px solid var(--line);
      cursor: pointer;
      display: flex;
      flex-direction: column;
      gap: 4px;
      transition: background 0.1s;
    }
    .mail-item:hover { background: var(--surface-2); }
    .mail-item-top {
      display: flex;
      justify-content: space-between;
      font-size: 12px;
      color: var(--muted);
    }
    .mail-sender {
      font-weight: 600;
      color: var(--text);
    }
    .mail-subject {
      font-size: 13px;
      font-weight: 500;
      color: #cbd5e1;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .chip-otp {
      align-self: flex-start;
      margin-top: 4px;
      background: var(--otp-bg);
      border: 1px solid rgba(96,165,250,0.3);
      color: var(--otp-text);
      padding: 2px 8px;
      border-radius: 6px;
      font-family: ui-monospace, monospace;
      font-size: 12px;
      font-weight: 700;
    }
    .chip-otp:hover { background: rgba(37,99,235,0.25); }

    /* Reader Pane (#readerPane) */
    .pane-reader {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .reader-topbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 1px solid var(--line);
      padding-bottom: 12px;
    }
    .reader-title {
      font-size: 16px;
      font-weight: 700;
      margin: 0;
      color: var(--text);
    }
    iframe.reader-frame {
      width: 100%;
      min-height: 380px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
    }
    pre.reader-text {
      background: var(--bg);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      color: var(--text);
      font-family: ui-monospace, monospace;
      font-size: 13px;
      white-space: pre-wrap;
      word-break: break-word;
      margin: 0;
    }

    /* Modal Ganti Alamat */
    .modal-overlay {
      position: fixed;
      top: 0; left: 0; right: 0; bottom: 0;
      background: rgba(0,0,0,0.7);
      z-index: 100;
      display: flex;
      align-items: center;
      justify-content: center;
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.15s ease;
    }
    .modal-overlay.open { opacity: 1; pointer-events: auto; }
    .modal {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 14px;
      width: 100%;
      max-width: 400px;
      padding: 20px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      box-shadow: 0 20px 25px -5px rgba(0,0,0,0.5);
    }
    .modal h3 { margin: 0; font-size: 16px; }
    .custom-input-group {
      display: flex;
      gap: 8px;
    }
    .custom-input-group input {
      flex: 1;
      background: var(--bg);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 10px 12px;
      color: var(--text);
      font-size: 14px;
      outline: none;
    }
    .custom-input-group input:focus { border-color: var(--accent); }

    /* Toast Notification */
    .toast {
      position: fixed;
      bottom: 24px;
      left: 50%;
      transform: translateX(-50%) translateY(20px);
      background: #0f172a;
      color: #fff;
      border: 1px solid var(--accent);
      padding: 10px 18px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 500;
      box-shadow: 0 10px 15px -3px rgba(0,0,0,0.5);
      opacity: 0;
      pointer-events: none;
      transition: all 0.2s ease;
      z-index: 300;
    }
    .toast.show {
      opacity: 1;
      transform: translateX(-50%) translateY(0);
    }
  </style>
</head>
<body>

  <div class="app-container">
    <!-- Header Ringkas -->
    <header class="app-header">
      <div class="brand-group">
        ${MUSE_LOGO_SVG}
        <h1 class="brand-title">MuseMail</h1>
      </div>
      <div class="status-badge">
        <span class="dot"></span>
        Aktif · 30 mnt
      </div>
    </header>

    <!-- Kartu Alamat Email (Fokus #1) -->
    <div class="card">
      <div class="card-label">Alamat Email Sementara</div>
      <div class="addr-box" id="addrBox" title="Klik untuk menyalin">
        <span id="addrText">memuat...</span>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" color="var(--muted)"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
      </div>
      <div class="addr-actions">
        <button class="btn btn-primary" id="btnCopyEmail">📋 Salin Email</button>
        <button class="btn" id="btnRandomEmail">🎲 Acak</button>
        <button class="btn" id="btnChangeEmail">✏️ Ganti</button>
      </div>
    </div>

    <!-- Kartu Kode OTP Instan (Fokus #2 - Otomatis Tampil Saat Ada Pesan Ber-OTP) -->
    <div class="otp-hero-card" id="otpHeroCard" style="display:none;">
      <div class="card-label" style="color:var(--otp-text);">Kode OTP Terbaru Terdeteksi</div>
      <div class="otp-hero-flex">
        <div>
          <div class="otp-big" id="otpHeroValue">---</div>
          <div class="otp-meta" id="otpHeroMeta">Pengirim & waktu</div>
        </div>
        <button class="btn btn-primary" id="btnCopyOtpHero">🔑 Salin Kode</button>
      </div>
    </div>

    <!-- Kotak Masuk Privat -->
    <div class="pane-box" id="listPane">
      <div class="pane-header">
        <div><b>Kotak Masuk</b> <span id="countBadge" style="color:var(--muted);">(0)</span></div>
        <div style="display:flex; gap:6px;">
          <button class="btn" id="btnRefresh" style="padding:6px 10px; font-size:12px;">↻</button>
          <button class="btn btn-danger" id="btnClearInbox" style="padding:6px 10px; font-size:12px;" title="Hapus semua pesan alamat ini">🗑</button>
        </div>
      </div>
      <div class="mail-list" id="mailList">
        <div class="empty-state">
          <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" color="var(--accent)"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"></path><polyline points="22,6 12,13 2,6"></polyline></svg>
          <div>Menunggu email masuk...</div>
          <div style="font-size:12px;">Pesan otomatis hilang setelah 30 menit.</div>
        </div>
      </div>
    </div>

    <!-- Reader Single-Pane -->
    <div class="pane-reader" id="readerPane" style="display:none;">
      <div class="reader-topbar">
        <button class="btn" id="btnBackList">← Kembali</button>
        <div style="display:flex; gap:8px;">
          <button class="btn btn-primary" id="btnReaderOtp" style="display:none;">🔑 Salin Kode</button>
          <button class="btn btn-danger" id="btnDeleteMail">Hapus</button>
        </div>
      </div>
      <div>
        <h2 class="reader-title" id="readerSubject">Subjek</h2>
        <div style="font-size:12px; color:var(--muted); margin-top:4px;">
          Dari: <b id="readerSender" style="color:var(--text);"></b> · <span id="readerTime"></span>
        </div>
      </div>
      <div id="readerBodyContainer" style="flex:1; display:flex; flex-direction:column;"></div>
    </div>
  </div>

  <!-- Modal Ganti Alamat -->
  <div class="modal-overlay" id="modalModal">
    <div class="modal">
      <h3>Ganti Alamat Email</h3>
      <div style="font-size:13px; color:var(--muted);">Masukkan nama kotak masuk yang diinginkan:</div>
      <div class="custom-input-group">
        <input type="text" id="customInput" placeholder="nama_anda" />
        <span style="display:flex; align-items:center; color:var(--muted); font-size:13px; font-family:ui-monospace, monospace;">@${escHtml(mailDomain)}</span>
      </div>
      <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:4px;">
        <button class="btn" id="modalCancel">Batal</button>
        <button class="btn btn-primary" id="modalSubmit">Pakai Alamat</button>
      </div>
    </div>
  </div>

  <div class="toast" id="toast"></div>

  <script>
    const DOMAIN = ${safeJson(mailDomain)};
    let currentAddress = ${safeJson(initialAddress)} || localStorage.getItem("muse_addr") || randomEmail();
    let messages = [];
    let selectedMail = null;

    const $ = (id) => document.getElementById(id);

    function toast(msg) {
      const el = $("toast");
      el.textContent = msg;
      el.classList.add("show");
      clearTimeout(toast._t);
      toast._t = setTimeout(() => el.classList.remove("show"), 2000);
    }

    function esc(s) {
      return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }

    function randomEmail() {
      const chars = "abcdefghijklmnopqrstuvwxyz0123456789";
      let res = "user_";
      for (let i = 0; i < 6; i++) res += chars[Math.floor(Math.random() * chars.length)];
      return res + "@" + DOMAIN;
    }

    function calcRemainingMins(receivedAt) {
      const elapsedMs = Date.now() - Number(receivedAt);
      const remainingMs = (30 * 60 * 1000) - elapsedMs;
      const mins = Math.max(1, Math.ceil(remainingMs / 60000));
      return mins;
    }

    function updateAddress(addr, save = true) {
      let clean = addr.trim().toLowerCase();
      if (!clean.includes("@")) clean = clean + "@" + DOMAIN;
      currentAddress = clean;
      if (save) localStorage.setItem("muse_addr", currentAddress);
      $("addrText").textContent = currentAddress;
      history.replaceState(null, "", "/" + currentAddress);
      loadMessages();
    }

    updateAddress(currentAddress, false);

    async function copyText(text, successMsg) {
      try {
        await navigator.clipboard.writeText(text);
        toast(successMsg);
      } catch {
        toast("Gagal menyalin ke clipboard");
      }
    }

    // Event Listeners Alamat
    const copyAddrHandler = () => {
      copyText(currentAddress, "✓ Tersalin!");
      const btn = $("btnCopyEmail");
      const origText = btn.textContent;
      btn.textContent = "✓ Tersalin!";
      btn.style.background = "var(--ok)";
      btn.style.borderColor = "var(--ok)";
      btn.style.color = "#141619";
      setTimeout(() => {
        btn.textContent = origText;
        btn.style.background = "";
        btn.style.borderColor = "";
        btn.style.color = "";
      }, 1500);
    };

    $("addrBox").addEventListener("click", copyAddrHandler);
    $("btnCopyEmail").addEventListener("click", copyAddrHandler);

    $("btnRandomEmail").addEventListener("click", () => {
      updateAddress(randomEmail());
      toast("Alamat baru dibuat");
    });

    $("btnChangeEmail").addEventListener("click", () => {
      $("modalModal").classList.add("open");
      $("customInput").value = currentAddress.split("@")[0];
      $("customInput").focus();
    });

    $("modalCancel").addEventListener("click", () => {
      $("modalModal").classList.remove("open");
    });

    $("modalSubmit").addEventListener("click", () => {
      const val = $("customInput").value.trim();
      if (!val) return toast("Nama tidak boleh kosong");
      updateAddress(val + "@" + DOMAIN);
      $("modalModal").classList.remove("open");
      toast("Alamat diperbarui");
    });

    $("btnRefresh").addEventListener("click", loadMessages);

    $("btnClearInbox").addEventListener("click", async () => {
      if (!confirm("Hapus semua pesan di alamat ini?")) return;
      try {
        const res = await fetch(\`/api/inbox?to=\${encodeURIComponent(currentAddress)}\`, { method: "DELETE" });
        const data = await res.json();
        if (data.ok) {
          toast("Inbox dibersihkan");
          selectedMail = null;
          $("readerPane").style.display = "none";
          $("listPane").style.display = "flex";
          loadMessages();
        }
      } catch {
        toast("Gagal membersihkan inbox");
      }
    });

    $("btnBackList").addEventListener("click", () => {
      $("readerPane").style.display = "none";
      $("listPane").style.display = "flex";
      selectedMail = null;
    });

    $("btnDeleteMail").addEventListener("click", async () => {
      if (!selectedMail) return;
      try {
        const res = await fetch(\`/api/messages/\${selectedMail.id}?to=\${encodeURIComponent(currentAddress)}\`, { method: "DELETE" });
        const data = await res.json();
        if (data.ok) {
          toast("Email dihapus");
          selectedMail = null;
          $("readerPane").style.display = "none";
          $("listPane").style.display = "flex";
          loadMessages();
        }
      } catch {
        toast("Gagal menghapus email");
      }
    });

    async function loadMessages() {
      try {
        const res = await fetch(\`/api/messages?to=\${encodeURIComponent(currentAddress)}&limit=50\`, { cache: "no-store" });
        const data = await res.json();
        if (data.ok) {
          messages = data.messages || [];
          renderUI();
        }
      } catch (err) {
        console.error("Gagal memuat pesan:", err);
      }
    }

    function renderUI() {
      $("countBadge").textContent = "(" + messages.length + ")";

      // Cek OTP Hero Card (pesan terbaru yang memiliki otp_code)
      const latestOtpMsg = messages.find(m => m.otp_code && m.otp_code.trim().length > 0);
      const heroCard = $("otpHeroCard");
      if (latestOtpMsg) {
        heroCard.style.display = "flex";
        $("otpHeroValue").textContent = latestOtpMsg.otp_code;
        const minsLeft = calcRemainingMins(latestOtpMsg.received_at);
        $("otpHeroMeta").textContent = \`Dari \${(latestOtpMsg.sender || "").split("@")[0]} · Hilang dalam \${minsLeft} mnt\`;
        $("btnCopyOtpHero").onclick = () => {
          copyText(latestOtpMsg.otp_code, "✓ Kode Disalin!");
          const btn = $("btnCopyOtpHero");
          const orig = btn.textContent;
          btn.textContent = "✓ Kode Disalin!";
          btn.style.background = "var(--ok)";
          btn.style.color = "#141619";
          setTimeout(() => {
            btn.textContent = orig;
            btn.style.background = "";
            btn.style.color = "";
          }, 1500);
        };
      } else {
        heroCard.style.display = "none";
      }

      const listEl = $("mailList");
      if (messages.length === 0) {
        listEl.innerHTML = \`
          <div class="empty-state">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" color="var(--accent)"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"></path><polyline points="22,6 12,13 2,6"></polyline></svg>
            <div>Menunggu email masuk...</div>
            <div style="font-size:12px;">Pesan otomatis hilang setelah 30 menit.</div>
          </div>
        \`;
        return;
      }

      listEl.innerHTML = messages.map(m => {
        const timeStr = new Date(Number(m.received_at)).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        const minsLeft = calcRemainingMins(m.received_at);
        return \`
          <div class="mail-item" data-id="\${m.id}">
            <div class="mail-item-top">
              <span class="mail-sender">\${esc(m.sender.split("@")[0])}</span>
              <span>\${timeStr} (\${minsLeft} mnt)</span>
            </div>
            <div class="mail-subject">\${esc(m.subject || "(Tanpa subjek)")}</div>
            \${m.otp_code ? \`<div class="chip-otp" data-otp="\${esc(m.otp_code)}">Salin OTP: \${esc(m.otp_code)}</div>\` : ""}
          </div>
        \`;
      }).join("");

      listEl.querySelectorAll(".mail-item").forEach(el => {
        const id = Number(el.dataset.id);
        el.addEventListener("click", (e) => {
          if (e.target.classList.contains("chip-otp")) {
            e.stopPropagation();
            copyText(e.target.dataset.otp, "✓ OTP " + e.target.dataset.otp + " Disalin!");
            return;
          }
          selectMessage(id);
        });
      });
    }

    async function selectMessage(id) {
      try {
        const res = await fetch(\`/api/messages/\${id}?to=\${encodeURIComponent(currentAddress)}\`, { cache: "no-store" });
        const data = await res.json();
        if (data.ok) {
          selectedMail = data.message;
          renderReader(selectedMail);
          $("listPane").style.display = "none";
          $("readerPane").style.display = "flex";
        }
      } catch {
        toast("Gagal membuka pesan");
      }
    }

    function renderReader(m) {
      $("readerSubject").textContent = m.subject || "(Tanpa subjek)";
      $("readerSender").textContent = m.sender;
      const minsLeft = calcRemainingMins(m.received_at);
      $("readerTime").textContent = new Date(Number(m.received_at)).toLocaleString("id-ID") + \` (Hilang dalam \${minsLeft} mnt)\`;

      const otpBtn = $("btnReaderOtp");
      if (m.otp_code) {
        otpBtn.style.display = "inline-flex";
        otpBtn.onclick = () => {
          copyText(m.otp_code, "✓ Kode " + m.otp_code + " Disalin!");
        };
      } else {
        otpBtn.style.display = "none";
      }

      const bodyContainer = $("readerBodyContainer");
      if (m.body_html && m.body_html.trim().length > 0) {
        bodyContainer.innerHTML = \`<iframe class="reader-frame" sandbox="" referrerpolicy="no-referrer"></iframe>\`;
        bodyContainer.querySelector("iframe").srcdoc = m.body_html;
      } else {
        bodyContainer.innerHTML = \`<pre class="reader-text">\${esc(m.body_text || "(Kosong)")}</pre>\`;
      }
    }

    loadMessages();
    setInterval(loadMessages, 3000);
  </script>
</body>
</html>`;
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(purgeExpired(env));
  },

  async email(message, env, ctx) {
    const rawBuffer = await new Response(message.raw).arrayBuffer();
    const parser = new PostalMime();
    const parsed = await parser.parse(rawBuffer);

    const recipient = normalizeEmail(message.to || parsed.to?.[0]?.address || "");
    const sender = String(parsed.from?.address || message.from || "").trim();
    const subject = String(parsed.subject || "").trim();
    const bodyText = String(parsed.text || stripHtml(parsed.html || "") || "");
    const bodyHtml = String(parsed.html || "");
    const otpCode = extractOtp(`${subject}\n${bodyText}\n${bodyHtml}`);
    const receivedAt = Date.now();

    ctx.waitUntil(purgeExpired(env));

    await env.DB.prepare(
      `INSERT INTO emails (recipient, sender, subject, body_text, body_html, otp_code, received_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)`
    )
      .bind(recipient, sender, subject, bodyText, bodyHtml, otpCode, receivedAt)
      .run();

    if (env.BACKUP_GMAIL) {
      try {
        await message.forward(env.BACKUP_GMAIL);
      } catch (err) {
        console.error("Backup forward gagal:", err?.message || err);
      }
    }
  },

  async fetch(request, env, ctx) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const url = new URL(request.url);
    const path = url.pathname;
    const mailDomain = env.MAIL_DOMAIN || "musechiper.my.id";

    ctx.waitUntil(purgeExpired(env));

    try {
      if (path === "/favicon.svg") {
        return new Response(MUSE_FAVICON_SVG, {
          headers: {
            "Content-Type": "image/svg+xml; charset=utf-8",
            "Cache-Control": "public, max-age=86400",
          },
        });
      }

      if (path === "/favicon.ico") {
        return new Response(MUSE_FAVICON_SVG, {
          headers: {
            "Content-Type": "image/svg+xml; charset=utf-8",
            "Cache-Control": "public, max-age=86400",
          },
        });
      }

      if (request.method === "GET" && !path.startsWith("/api/") && !path.startsWith("/favicon")) {
        let decoded = "";
        try {
          decoded = decodeURIComponent(path.replace(/^\/+/, "")).trim();
        } catch {
          decoded = "";
        }
        let initialAddr = "";
        if (decoded) {
          const emailRegex = /^[a-z0-9._+-]{1,64}@[a-z0-9.-]+$/i;
          const localRegex = /^[a-z0-9._+-]{1,64}$/i;
          if (emailRegex.test(decoded)) {
            initialAddr = decoded.toLowerCase();
          } else if (localRegex.test(decoded)) {
            initialAddr = `${decoded.toLowerCase()}@${mailDomain}`;
          }
        }
        return new Response(renderHtml(mailDomain, initialAddr), {
          headers: {
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-store",
          },
        });
      }

      if (path === "/api/health" && request.method === "GET") {
        return json({
          ok: true,
          domain: mailDomain,
          ttl_minutes: 30,
        });
      }

      if (path === "/api/messages" && request.method === "GET") {
        const to = (url.searchParams.get("to") || "").trim().toLowerCase();
        if (!isValidEmail(to)) {
          return json({ ok: false, error: "to parameter required", messages: [] }, 400);
        }
        const rawLimit = Number(url.searchParams.get("limit"));
        const limit = Math.min(100, Math.max(1, Number.isFinite(rawLimit) ? rawLimit : 30));
        const cutoff = ttlCutoff();

        const rows = await env.DB.prepare(
          `SELECT id, recipient, sender, subject, otp_code, received_at
           FROM emails WHERE lower(recipient) = lower(?) AND received_at >= ?
           ORDER BY received_at DESC LIMIT ?`
        )
          .bind(to, cutoff, limit)
          .all();

        return json({ ok: true, messages: rows.results || [] });
      }

      const detailMatch = path.match(/^\/api\/messages\/(\d+)$/);
      if (detailMatch && request.method === "GET") {
        const id = Number(detailMatch[1]);
        const to = (url.searchParams.get("to") || "").trim().toLowerCase();
        if (!isValidEmail(to)) {
          return json({ ok: false, error: "to parameter required" }, 400);
        }
        const cutoff = ttlCutoff();

        const row = await env.DB.prepare(
          `SELECT id, recipient, sender, subject, body_text, body_html, otp_code, received_at
           FROM emails WHERE id = ? AND lower(recipient) = lower(?) AND received_at >= ?`
        )
          .bind(id, to, cutoff)
          .first();

        if (!row) return json({ ok: false, error: "Email tidak ditemukan atau kadaluarsa" }, 404);
        return json({ ok: true, message: row });
      }

      if (detailMatch && request.method === "DELETE") {
        const id = Number(detailMatch[1]);
        const to = (url.searchParams.get("to") || "").trim().toLowerCase();
        if (!isValidEmail(to)) {
          return json({ ok: false, error: "to parameter required" }, 400);
        }

        await env.DB.prepare(
          `DELETE FROM emails WHERE id = ? AND lower(recipient) = lower(?)`
        )
          .bind(id, to)
          .run();
        return json({ ok: true, deleted: id });
      }

      if (path === "/api/otp" && request.method === "GET") {
        const to = (url.searchParams.get("to") || "").trim().toLowerCase();
        const rawSince = Number(url.searchParams.get("since"));
        const since = Number.isFinite(rawSince) ? rawSince : 0;
        if (!isValidEmail(to)) {
          return json({ ok: false, error: "to parameter required" }, 400);
        }

        const cutoff = Math.max(ttlCutoff(), since);

        const row = await env.DB.prepare(
          `SELECT id, recipient, sender, subject, otp_code, received_at
           FROM emails
           WHERE lower(recipient) = lower(?) AND received_at >= ? AND otp_code IS NOT NULL AND otp_code != ''
           ORDER BY received_at DESC LIMIT 1`
        )
          .bind(to, cutoff)
          .first();

        if (!row) {
          return json({ ok: true, found: false, otp: null });
        }
        return json({
          ok: true,
          found: true,
          otp: row.otp_code,
          recipient: row.recipient,
          sender: row.sender,
          subject: row.subject,
          received_at: row.received_at,
        });
      }

      if (path === "/api/inbox" && request.method === "DELETE") {
        const to = (url.searchParams.get("to") || "").trim().toLowerCase();
        if (!isValidEmail(to)) {
          return json({ ok: false, error: "to parameter required" }, 400);
        }
        await env.DB.prepare(`DELETE FROM emails WHERE lower(recipient) = lower(?)`).bind(to).run();
        return json({ ok: true });
      }

      return json({ ok: false, error: "Endpoint tidak ditemukan" }, 404);
    } catch (err) {
      return json({ ok: false, error: String(err?.message || err) }, 500);
    }
  },
};
