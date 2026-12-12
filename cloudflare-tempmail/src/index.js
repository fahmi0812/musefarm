import PostalMime from "postal-mime";

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

const MUSE_FAVICON_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64"><rect width="64" height="64" rx="14" fill="#141619"/><path d="M16 44V23.5C16 20.4624 18.4624 18 21.5 18C23.0185 18 24.4443 18.6027 25.4988 19.6738L32 26.25L38.5012 19.6738C39.5557 18.6027 40.9815 18 42.5 18C45.5376 18 48 20.4624 48 23.5V44" fill="none" stroke="#3B82F6" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

const MUSE_LOGO_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="28" height="28"><rect width="64" height="64" rx="14" fill="#141619"/><path d="M16 44V23.5C16 20.4624 18.4624 18 21.5 18C23.0185 18 24.4443 18.6027 25.4988 19.6738L32 26.25L38.5012 19.6738C39.5557 18.6027 40.9815 18 42.5 18C45.5376 18 48 20.4624 48 23.5V44" fill="none" stroke="#3B82F6" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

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

function escapeSqlLike(value) {
  return value.replace(/[%_]/g, "\\$&");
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
  <title>MuseMail — Temporary Secure Mail & OTP</title>
  <link rel="icon" type="image/svg+xml" href="/favicon.svg">
  <style>
    :root {
      --bg: #141619;
      --surface: #1d2025;
      --surface-2: #262a31;
      --line: #2e333c;
      --text: #eef1f6;
      --muted: #8f98a6;
      --accent: #3b82f6;
      --accent-soft: rgba(59,130,246,0.16);
      --ok: #34d399;
      --danger: #f87171;
      --otp-bg: rgba(59,130,246,0.12);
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
    }

    /* Layout: Sidebar & Main */
    aside {
      width: 240px;
      background: var(--surface);
      border-right: 1px solid var(--line);
      display: flex;
      flex-direction: column;
      position: fixed;
      top: 0;
      bottom: 0;
      left: 0;
      z-index: 60;
      transition: transform 0.2s ease;
    }
    aside.collapsed {
      transform: translateX(-240px);
    }
    @media (max-width: 900px) {
      aside {
        transform: translateX(-240px);
      }
      aside.open {
        transform: translateX(0);
      }
    }
    .drawer-backdrop {
      display: none;
      position: fixed;
      top: 0; left: 0; right: 0; bottom: 0;
      background: rgba(0,0,0,0.5);
      z-index: 55;
    }
    .drawer-backdrop.open {
      display: block;
    }

    .aside-header {
      padding: 16px;
      display: flex;
      align-items: center;
      gap: 10px;
      border-bottom: 1px solid var(--line);
    }
    .aside-header h1 {
      font-size: 16px;
      margin: 0;
      font-weight: 700;
      letter-spacing: -0.01em;
    }
    .aside-menu {
      padding: 14px 12px;
      display: flex;
      flex-direction: column;
      gap: 6px;
      flex: 1;
    }
    .menu-btn {
      width: 100%;
      background: transparent;
      border: none;
      color: var(--muted);
      text-align: left;
      padding: 10px 12px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 500;
      cursor: pointer;
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .menu-btn:hover { background: var(--surface-2); color: var(--text); }
    .menu-btn.active { background: var(--accent-soft); color: var(--accent); font-weight: 600; }
    .new-email-btn {
      background: var(--accent);
      color: #ffffff;
      border: none;
      border-radius: 10px;
      padding: 11px 14px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      margin: 0 12px 14px;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      transition: opacity 0.15s;
    }
    .new-email-btn:hover { opacity: 0.9; }
    .aside-footer {
      padding: 14px 16px;
      border-top: 1px solid var(--line);
      font-size: 12px;
      color: var(--muted);
      line-height: 1.5;
    }
    .status-pill {
      display: flex;
      align-items: center;
      gap: 6px;
      color: var(--text);
      font-weight: 500;
      margin-bottom: 4px;
    }
    .dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--ok);
      box-shadow: 0 0 8px var(--ok);
    }

    main {
      flex: 1;
      margin-left: 240px;
      display: flex;
      flex-direction: column;
      min-height: 100vh;
      transition: margin-left 0.2s ease;
    }
    main.expanded {
      margin-left: 0;
    }
    @media (max-width: 900px) {
      main { margin-left: 0; }
    }

    /* Top Appbar */
    header.appbar {
      height: 60px;
      background: var(--surface);
      border-bottom: 1px solid var(--line);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 16px;
      position: sticky;
      top: 0;
      z-index: 50;
    }
    .appbar-left {
      display: flex;
      align-items: center;
      gap: 12px;
      flex: 1;
      max-width: 480px;
    }
    .icon-btn {
      background: transparent;
      border: 1px solid var(--line);
      color: var(--text);
      width: 38px;
      height: 38px;
      border-radius: 8px;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      font-size: 16px;
    }
    .icon-btn:hover { background: var(--surface-2); border-color: var(--muted); }
    .search-pill {
      flex: 1;
      background: var(--surface-2);
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 0 14px;
      display: flex;
      align-items: center;
      height: 38px;
      gap: 8px;
    }
    .search-pill input {
      background: transparent;
      border: none;
      color: var(--text);
      outline: none;
      font-size: 13px;
      width: 100%;
    }
    .search-pill input::placeholder { color: var(--muted); }
    .avatar-btn {
      width: 36px;
      height: 36px;
      border-radius: 50%;
      background: var(--accent);
      color: #fff;
      font-weight: 700;
      font-size: 14px;
      border: none;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
    }

    /* Quick Address Bar */
    .quick-addr-bar {
      background: var(--surface);
      border-bottom: 1px solid var(--line);
      padding: 10px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }
    .addr-pill {
      background: var(--surface-2);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 6px 12px;
      font-family: ui-monospace, monospace;
      font-size: 13px;
      color: var(--accent);
      cursor: pointer;
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .addr-pill:hover { border-color: var(--accent); }
    .addr-actions {
      display: flex;
      gap: 8px;
    }
    button.btn-sm {
      background: var(--surface-2);
      border: 1px solid var(--line);
      color: var(--text);
      padding: 6px 10px;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    button.btn-sm:hover { background: var(--line); }

    /* Single-Pane Centered Container */
    .container-body {
      max-width: 880px;
      width: 100%;
      margin: 0 auto;
      padding: 20px 16px;
      flex: 1;
      display: flex;
      flex-direction: column;
    }

    /* Pane List */
    .pane-list {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 12px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      flex: 1;
    }
    .pane-header {
      padding: 12px 16px;
      border-bottom: 1px solid var(--line);
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 13px;
      color: var(--muted);
      background: var(--surface-2);
    }
    .pane-header b { color: var(--text); }
    .mail-list {
      overflow-y: auto;
      flex: 1;
    }
    .mail-item {
      padding: 12px 16px;
      border-bottom: 1px solid var(--line);
      cursor: pointer;
      transition: background 0.1s;
    }
    .mail-item:hover { background: var(--surface-2); }
    .mail-item-top {
      display: flex;
      justify-content: space-between;
      font-size: 11px;
      color: var(--muted);
      margin-bottom: 3px;
    }
    .mail-sender {
      font-weight: 600;
      color: var(--text);
      font-size: 13px;
    }
    .mail-subject {
      font-size: 13px;
      color: #cbd5e1;
      margin-top: 2px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .chip-otp {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      margin-top: 6px;
      background: var(--otp-bg);
      border: 1px solid rgba(96, 165, 250, 0.4);
      color: var(--otp-text);
      padding: 2px 8px;
      border-radius: 6px;
      font-family: ui-monospace, monospace;
      font-size: 12px;
      font-weight: 700;
    }
    .chip-otp:hover { background: rgba(59,130,246,0.25); }

    /* Pane Reader */
    .pane-reader {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 12px;
      display: flex;
      flex-direction: column;
      overflow-y: auto;
      padding: 20px;
      flex: 1;
    }
    .reader-empty {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      height: 100%;
      color: var(--muted);
      text-align: center;
      padding: 40px;
      gap: 12px;
    }
    .reader-header {
      background: var(--surface-2);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 16px;
      margin-bottom: 16px;
    }
    .reader-toolbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
    }
    .subject-title {
      font-size: 18px;
      font-weight: 700;
      margin: 0 0 8px 0;
      color: var(--text);
    }
    .reader-meta {
      font-size: 13px;
      color: var(--muted);
      line-height: 1.5;
    }
    .reader-meta b { color: var(--text); }
    .big-otp-box {
      background: var(--bg);
      border: 1px solid var(--accent);
      border-radius: 10px;
      padding: 14px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-top: 12px;
    }
    .big-otp {
      font-family: ui-monospace, monospace;
      font-size: 28px;
      font-weight: 800;
      color: var(--accent);
      letter-spacing: 0.1em;
    }
    iframe.reader-frame {
      width: 100%;
      min-height: 400px;
      border: 1px solid var(--line);
      border-radius: 10px;
      background: #ffffff;
      flex: 1;
    }
    pre.reader-text {
      background: var(--bg);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 16px;
      color: var(--text);
      font-family: ui-monospace, monospace;
      font-size: 13px;
      white-space: pre-wrap;
      word-break: break-word;
      line-height: 1.5;
    }

    /* Modal */
    .modal-overlay {
      position: fixed;
      top: 0; left: 0; right: 0; bottom: 0;
      background: rgba(0,0,0,0.7);
      z-index: 200;
      display: flex;
      align-items: center;
      justify-content: center;
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.15s ease;
    }
    .modal-overlay.open {
      opacity: 1;
      pointer-events: auto;
    }
    .modal {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 16px;
      width: 100%;
      max-width: 420px;
      padding: 24px;
      box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.5);
    }
    .modal h3 { margin: 0 0 16px 0; font-size: 18px; }
    .custom-form {
      display: flex;
      gap: 8px;
      margin-top: 12px;
    }
    .custom-form input {
      flex: 1;
      background: var(--surface-2);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 10px 12px;
      color: var(--text);
      font-size: 14px;
      outline: none;
    }
    .custom-form input:focus { border-color: var(--accent); }
    .divider {
      text-align: center;
      margin: 16px 0;
      position: relative;
      font-size: 12px;
      color: var(--muted);
    }
    .divider::before, .divider::after {
      content: "";
      position: absolute;
      top: 50%;
      width: 42%;
      height: 1px;
      background: var(--line);
    }
    .divider::before { left: 0; }
    .divider::after { right: 0; }

    /* Toast */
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

  <!-- Drawer Backdrop for Mobile -->
  <div class="drawer-backdrop" id="drawerBackdrop"></div>

  <!-- Sidebar -->
  <aside id="sidebar">
    <div class="aside-header">
      ${MUSE_LOGO_SVG}
      <h1>MuseMail</h1>
    </div>
    <div style="padding: 14px 12px 0;">
      <button class="new-email-btn" id="openNewModal">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
        Email baru
      </button>
    </div>
    <div class="aside-menu">
      <button class="menu-btn active" id="tabInbox">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"></path><polyline points="22,6 12,13 2,6"></polyline></svg>
        Kotak Masuk
      </button>
      <button class="menu-btn" id="tabAll">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
        Semua Email
      </button>
    </div>
    <div class="aside-footer">
      <div class="status-pill">
        <span class="dot"></span>
        Status: Aktif
      </div>
      <div>Domain: <b>${escHtml(mailDomain)}</b></div>
      <div>Auto-refresh: 3 dtk</div>
    </div>
  </aside>

  <!-- Main App View -->
  <main id="mainContent">
    <!-- Appbar -->
    <header class="appbar">
      <div class="appbar-left">
        <button class="icon-btn" id="sidebarToggle" title="Toggle Sidebar">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="3" y1="12" x2="21" y2="12"></line><line x1="3" y1="6" x2="21" y2="6"></line><line x1="3" y1="18" x2="21" y2="18"></line></svg>
        </button>
        <div class="search-pill">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" color="var(--muted)"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
          <input type="text" id="searchInput" placeholder="Cari pengirim, subjek, atau OTP..." />
        </div>
      </div>
      <button class="avatar-btn" id="avatarBtn" title="Akun & Alamat">M</button>
    </header>

    <!-- Quick Address Bar -->
    <div class="quick-addr-bar">
      <div class="addr-pill" id="copyAddrPill" title="Klik untuk salin alamat">
        <span id="currentAddrDisplay">memuat...</span>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
      </div>
      <div class="addr-actions">
        <button class="btn-sm" id="btnCopyQuick">Salin</button>
        <button class="btn-sm" id="btnRandomQuick">Acak</button>
        <button class="btn-sm" id="btnCustomQuick">Kustom</button>
      </div>
    </div>

    <!-- Container Body (Single-Pane Toggle) -->
    <div class="container-body">
      <!-- Mail List Pane -->
      <div class="pane-list" id="listPane">
        <div class="pane-header">
          <div><b id="listTitle">Kotak Masuk</b> <span id="countBadge">(0)</span></div>
          <div style="display:flex; gap:6px;">
            <button class="btn-sm" id="btnRefresh" title="Refresh">Refresh</button>
            <button class="btn-sm" id="btnClearInbox" title="Hapus Inbox">Hapus</button>
          </div>
        </div>
        <div class="mail-list" id="mailList">
          <div class="reader-empty">Belum ada email masuk.</div>
        </div>
      </div>

      <!-- Mail Reader Pane -->
      <div class="pane-reader" id="readerPane" style="display:none;">
        <div class="reader-header">
          <div class="reader-toolbar">
            <button class="btn-sm" id="btnBackList">← Kembali</button>
            <div style="font-size:12px; color:var(--muted);" id="readerTime"></div>
            <button class="btn-sm danger" id="btnDeleteMail">Hapus</button>
          </div>
          <h2 class="subject-title" id="readerSubject">Subjek Email</h2>
          <div class="reader-meta">
            <div><b>Dari:</b> <span id="readerSender"></span></div>
            <div><b>Kepada:</b> <span id="readerRecipient"></span></div>
          </div>
          <div class="big-otp-box" id="readerOtpBox" style="display:none;">
            <div>
              <div style="font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:0.05em;">Kode OTP</div>
              <div class="big-otp" id="readerOtpValue"></div>
            </div>
            <button class="new-email-btn" id="btnCopyReaderOtp" style="margin:0; padding:8px 14px;">Salin OTP</button>
          </div>
        </div>
        <div id="readerBodyContainer" style="flex:1; display:flex; flex-direction:column;"></div>
      </div>
    </div>
  </main>

  <!-- Modal New Address -->
  <div class="modal-overlay" id="modalOverlay">
    <div class="modal">
      <h3>Buat Alamat Email Baru</h3>
      <button class="new-email-btn" id="modalRandomBtn" style="width:100%; margin:0 0 14px 0;">Buat Alamat Acak</button>
      <div class="divider">atau pakai nama sendiri</div>
      <div class="custom-form">
        <input type="text" id="customNameInput" placeholder="nama_anda" />
        <span style="display:flex; align-items:center; color:var(--muted); font-size:13px;">@${escHtml(mailDomain)}</span>
      </div>
      <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:16px;">
        <button class="btn-sm" id="modalCloseBtn">Batal</button>
        <button class="new-email-btn" id="modalSubmitBtn" style="margin:0; padding:8px 16px;">Pakai</button>
      </div>
    </div>
  </div>

  <div class="toast" id="toast"></div>

  <script>
    const DOMAIN = ${safeJson(mailDomain)};
    let currentAddress = ${safeJson(initialAddress)} || localStorage.getItem("muse_addr") || randomEmail();
    let currentTab = "inbox";
    let searchQuery = "";
    let selectedMailId = null;
    let messages = [];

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

    function updateAddress(addr, save = true) {
      let clean = addr.trim().toLowerCase();
      if (!clean.includes("@")) clean = clean + "@" + DOMAIN;
      currentAddress = clean;
      if (save) localStorage.setItem("muse_addr", currentAddress);
      $("currentAddrDisplay").textContent = currentAddress;
      $("avatarBtn").textContent = currentAddress.charAt(0).toUpperCase();
      history.replaceState(null, "", "/" + currentAddress);
      loadMessages();
    }

    updateAddress(currentAddress, false);

    // Sidebar & Mobile Drawer Toggle
    function toggleSidebar() {
      if (window.innerWidth <= 900) {
        $("sidebar").classList.toggle("open");
        $("drawerBackdrop").classList.toggle("open");
      } else {
        $("sidebar").classList.toggle("collapsed");
        $("mainContent").classList.toggle("expanded");
      }
    }

    $("sidebarToggle").addEventListener("click", toggleSidebar);
    $("drawerBackdrop").addEventListener("click", toggleSidebar);

    function closeDrawerMobile() {
      if (window.innerWidth <= 900) {
        $("sidebar").classList.remove("open");
        $("drawerBackdrop").classList.remove("open");
      }
    }

    // Tab switching
    $("tabInbox").addEventListener("click", () => {
      currentTab = "inbox";
      $("tabInbox").classList.add("active");
      $("tabAll").classList.remove("active");
      $("listTitle").textContent = "Kotak Masuk";
      closeDrawerMobile();
      loadMessages();
    });

    $("tabAll").addEventListener("click", () => {
      currentTab = "all";
      $("tabAll").classList.add("active");
      $("tabInbox").classList.remove("active");
      $("listTitle").textContent = "Semua Email";
      closeDrawerMobile();
      loadMessages();
    });

    $("openNewModal").addEventListener("click", () => {
      closeDrawerMobile();
      $("modalOverlay").classList.add("open");
      $("customNameInput").focus();
    });

    // Copy address actions
    async function copyCurrentAddr() {
      try {
        await navigator.clipboard.writeText(currentAddress);
        toast("Alamat disalin: " + currentAddress);
      } catch {
        toast("Gagal menyalin");
      }
    }
    $("copyAddrPill").addEventListener("click", copyCurrentAddr);
    $("btnCopyQuick").addEventListener("click", copyCurrentAddr);

    $("btnRandomQuick").addEventListener("click", () => {
      updateAddress(randomEmail());
      toast("Alamat baru dibuat");
    });

    $("btnCustomQuick").addEventListener("click", () => {
      $("modalOverlay").classList.add("open");
      $("customNameInput").focus();
    });

    $("modalCloseBtn").addEventListener("click", () => {
      $("modalOverlay").classList.remove("open");
    });

    $("modalRandomBtn").addEventListener("click", () => {
      updateAddress(randomEmail());
      $("modalOverlay").classList.remove("open");
      toast("Alamat baru dibuat");
    });

    $("modalSubmitBtn").addEventListener("click", () => {
      const name = $("customNameInput").value.trim();
      if (!name) return toast("Nama tidak boleh kosong");
      updateAddress(name + "@" + DOMAIN);
      $("modalOverlay").classList.remove("open");
      $("customNameInput").value = "";
      toast("Alamat diperbarui");
    });

    // Search input
    $("searchInput").addEventListener("input", (e) => {
      searchQuery = e.target.value.trim().toLowerCase();
      renderMailList();
    });

    // API Fetch
    async function loadMessages() {
      try {
        let url = new URL("/api/messages", location.origin);
        url.searchParams.set("limit", "50");
        if (currentTab === "inbox") {
          url.searchParams.set("to", currentAddress);
        }
        const res = await fetch(url, { cache: "no-store" });
        const data = await res.json();
        if (data.ok) {
          messages = data.messages || [];
          renderMailList();
        }
      } catch (err) {
        console.error("Gagal memuat pesan:", err);
      }
    }

    function renderMailList() {
      const listEl = $("mailList");
      let filtered = messages;
      if (searchQuery) {
        filtered = messages.filter(m =>
          (m.sender && m.sender.toLowerCase().includes(searchQuery)) ||
          (m.subject && m.subject.toLowerCase().includes(searchQuery)) ||
          (m.otp_code && m.otp_code.toLowerCase().includes(searchQuery)) ||
          (m.recipient && m.recipient.toLowerCase().includes(searchQuery))
        );
      }

      $("countBadge").textContent = "(" + filtered.length + ")";

      if (filtered.length === 0) {
        listEl.innerHTML = \`<div class="reader-empty"><div>Belum ada email masuk.</div><div style="font-size:12px; opacity:0.7">Kirim email ke \${esc(currentAddress)}</div></div>\`;
        return;
      }

      listEl.innerHTML = filtered.map(m => {
        const timeStr = new Date(Number(m.received_at)).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        return \`
          <div class="mail-item" data-id="\${m.id}">
            <div class="mail-item-top">
              <span class="mail-sender">\${esc(m.sender).split("@")[0]}</span>
              <span>\${timeStr}</span>
            </div>
            <div class="mail-subject">\${esc(m.subject || "(Tanpa subjek)")}</div>
            \${m.otp_code ? \`<div class="chip-otp" data-otp="\${esc(m.otp_code)}">OTP: \${esc(m.otp_code)}</div>\` : ""}
          </div>
        \`;
      }).join("");

      listEl.querySelectorAll(".mail-item").forEach(el => {
        const id = Number(el.dataset.id);
        el.addEventListener("click", (e) => {
          if (e.target.classList.contains("chip-otp")) {
            e.stopPropagation();
            navigator.clipboard.writeText(e.target.dataset.otp);
            toast("OTP " + e.target.dataset.otp + " disalin!");
            return;
          }
          selectMail(id);
        });
      });
    }

    async function selectMail(id) {
      selectedMailId = id;
      try {
        const res = await fetch(\`/api/messages/\${id}\`, { cache: "no-store" });
        const data = await res.json();
        if (data.ok) {
          renderReader(data.message);
          $("listPane").style.display = "none";
          $("readerPane").style.display = "flex";
        }
      } catch {
        toast("Gagal memuat detail email");
      }
    }

    function renderReader(m) {
      $("readerSubject").textContent = m.subject || "(Tanpa subjek)";
      $("readerSender").textContent = m.sender;
      $("readerRecipient").textContent = m.recipient;
      $("readerTime").textContent = new Date(Number(m.received_at)).toLocaleString("id-ID");

      const otpBox = $("readerOtpBox");
      if (m.otp_code) {
        otpBox.style.display = "flex";
        $("readerOtpValue").textContent = m.otp_code;
        $("btnCopyReaderOtp").onclick = () => {
          navigator.clipboard.writeText(m.otp_code);
          toast("OTP " + m.otp_code + " disalin!");
        };
      } else {
        otpBox.style.display = "none";
      }

      const bodyContainer = $("readerBodyContainer");
      if (m.body_html && m.body_html.trim().length > 0) {
        bodyContainer.innerHTML = \`<iframe class="reader-frame" sandbox="" referrerpolicy="no-referrer"></iframe>\`;
        bodyContainer.querySelector("iframe").srcdoc = m.body_html;
      } else {
        bodyContainer.innerHTML = \`<pre class="reader-text">\${esc(m.body_text || "(Kosong)")}</pre>\`;
      }
    }

    $("btnBackList").addEventListener("click", () => {
      $("readerPane").style.display = "none";
      $("listPane").style.display = "flex";
      selectedMailId = null;
    });

    $("btnDeleteMail").addEventListener("click", async () => {
      if (!selectedMailId) return;
      await fetch(\`/api/messages/\${selectedMailId}\`, { method: "DELETE" });
      selectedMailId = null;
      $("readerPane").style.display = "none";
      $("listPane").style.display = "flex";
      toast("Email dihapus");
      loadMessages();
    });

    $("btnRefresh").addEventListener("click", loadMessages);

    $("btnClearInbox").addEventListener("click", async () => {
      if (!confirm("Hapus semua email di inbox ini?")) return;
      let url = new URL("/api/inbox", location.origin);
      if (currentTab === "inbox") url.searchParams.set("to", currentAddress);
      await fetch(url, { method: "DELETE" });
      selectedMailId = null;
      toast("Inbox dibersihkan");
      loadMessages();
    });

    loadMessages();
    setInterval(loadMessages, 3000);
  </script>
</body>
</html>`;
}

export default {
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

    await env.DB.prepare(
      `INSERT INTO emails (recipient, sender, subject, body_text, body_html, otp_code, received_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)`
    )
      .bind(recipient, sender, subject, bodyText, bodyHtml, otpCode, receivedAt)
      .run();

    const retentionDays = Math.max(1, Number(env.RETENTION_DAYS || 7));
    const cutoff = receivedAt - retentionDays * 86400 * 1000;
    ctx.waitUntil(
      env.DB.prepare(`DELETE FROM emails WHERE received_at < ?`).bind(cutoff).run()
    );

    if (env.BACKUP_GMAIL) {
      try {
        await message.forward(env.BACKUP_GMAIL);
      } catch (err) {
        console.error("Backup forward gagal:", err?.message || err);
      }
    }
  },

  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const url = new URL(request.url);
    const path = url.pathname;
    const mailDomain = env.MAIL_DOMAIN || "musechiper.my.id";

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
        const row = await env.DB.prepare("SELECT COUNT(*) AS count FROM emails").first();
        return json({
          ok: true,
          domain: mailDomain,
          backup_gmail: env.BACKUP_GMAIL || null,
          total_emails: row?.count ?? 0,
        });
      }

      if (path === "/api/messages" && request.method === "GET") {
        const to = (url.searchParams.get("to") || "").trim().toLowerCase();
        const limit = Math.min(100, Math.max(1, Number(url.searchParams.get("limit") || 30)));

        let rows;
        if (to) {
          const pattern = to.includes("@") ? to : `%${escapeSqlLike(to)}%`;
          const stmt = to.includes("@")
            ? env.DB.prepare(
                `SELECT id, recipient, sender, subject, otp_code, received_at
                 FROM emails WHERE recipient = ? ORDER BY received_at DESC LIMIT ?`
              ).bind(to, limit)
            : env.DB.prepare(
                `SELECT id, recipient, sender, subject, otp_code, received_at
                 FROM emails WHERE recipient LIKE ? ESCAPE '\\' ORDER BY received_at DESC LIMIT ?`
              ).bind(pattern, limit);
          rows = await stmt.all();
        } else {
          rows = await env.DB.prepare(
            `SELECT id, recipient, sender, subject, otp_code, received_at
             FROM emails ORDER BY received_at DESC LIMIT ?`
          )
            .bind(limit)
            .all();
        }

        return json({ ok: true, messages: rows.results || [] });
      }

      const detailMatch = path.match(/^\/api\/messages\/(\d+)$/);
      if (detailMatch && request.method === "GET") {
        const id = Number(detailMatch[1]);
        const row = await env.DB.prepare(
          `SELECT id, recipient, sender, subject, body_text, body_html, otp_code, received_at
           FROM emails WHERE id = ?`
        )
          .bind(id)
          .first();
        if (!row) return json({ ok: false, error: "Email tidak ditemukan" }, 404);
        return json({ ok: true, message: row });
      }

      if (detailMatch && request.method === "DELETE") {
        const id = Number(detailMatch[1]);
        await env.DB.prepare(`DELETE FROM emails WHERE id = ?`).bind(id).run();
        return json({ ok: true, deleted: id });
      }

      if (path === "/api/otp" && request.method === "GET") {
        const to = (url.searchParams.get("to") || "").trim().toLowerCase();
        const since = Number(url.searchParams.get("since") || 0);
        if (!to) return json({ ok: false, error: "Parameter 'to' wajib diisi" }, 400);

        const row = await env.DB.prepare(
          `SELECT id, recipient, sender, subject, otp_code, received_at
           FROM emails
           WHERE recipient = ? AND received_at >= ? AND otp_code IS NOT NULL AND otp_code != ''
           ORDER BY received_at DESC LIMIT 1`
        )
          .bind(to, since)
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
        if (to) {
          await env.DB.prepare(`DELETE FROM emails WHERE recipient = ?`).bind(to).run();
        } else {
          await env.DB.prepare(`DELETE FROM emails`).run();
        }
        return json({ ok: true });
      }

      return json({ ok: false, error: "Endpoint tidak ditemukan" }, 404);
    } catch (err) {
      return json({ ok: false, error: String(err?.message || err) }, 500);
    }
  },
};
