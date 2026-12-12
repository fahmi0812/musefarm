import PostalMime from "postal-mime";

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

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

function renderHtml(mailDomain) {
  return `<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>MuseChiper Temp-Mail OTP</title>
  <style>
    :root {
      --bg: #0b0f19;
      --panel: #111827;
      --panel-2: #1f2937;
      --border: #2b3548;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
      --otp-bg: #0f2940;
      --otp-text: #7dd3fc;
      --danger: #ef4444;
      --ok: #22c55e;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      min-height: 100vh;
    }
    .wrap {
      max-width: 1120px;
      margin: 0 auto;
      padding: 20px 16px 40px;
    }
    header {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 18px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .dot {
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: var(--ok);
      box-shadow: 0 0 10px var(--ok);
    }
    h1 {
      font-size: 20px;
      margin: 0;
      letter-spacing: -0.02em;
    }
    .sub {
      font-size: 13px;
      color: var(--muted);
    }
    .toolbar {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px;
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      margin-bottom: 16px;
    }
    .input-group {
      display: flex;
      flex: 1 1 280px;
      gap: 8px;
    }
    input[type="text"] {
      flex: 1;
      min-width: 140px;
      background: var(--panel-2);
      border: 1px solid var(--border);
      color: var(--text);
      border-radius: 10px;
      padding: 10px 12px;
      font-size: 14px;
      outline: none;
    }
    input[type="text"]:focus {
      border-color: var(--accent);
    }
    button {
      border: 1px solid var(--border);
      background: var(--panel-2);
      color: var(--text);
      border-radius: 10px;
      padding: 10px 14px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      transition: 0.15s ease;
      white-space: nowrap;
    }
    button:hover { border-color: var(--accent); }
    button.primary {
      background: var(--accent);
      color: #08121f;
      border-color: var(--accent);
    }
    button.primary:hover { background: var(--accent-hover); }
    button.danger {
      color: #fecaca;
      border-color: #7f1d1d;
      background: #2b1114;
    }
    button.danger:hover { border-color: var(--danger); }
    .grid {
      display: grid;
      grid-template-columns: 360px 1fr;
      gap: 16px;
    }
    @media (max-width: 860px) {
      .grid { grid-template-columns: 1fr; }
    }
    .card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 14px;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      min-height: 460px;
    }
    .card-head {
      padding: 12px 14px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 13px;
      color: var(--muted);
    }
    .list {
      overflow-y: auto;
      max-height: 620px;
    }
    .item {
      padding: 12px 14px;
      border-bottom: 1px solid var(--border);
      cursor: pointer;
      transition: background 0.12s ease;
    }
    .item:hover { background: rgba(56, 189, 248, 0.06); }
    .item.active { background: rgba(56, 189, 248, 0.13); border-left: 3px solid var(--accent); padding-left: 11px; }
    .item-top {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      font-size: 12px;
      color: var(--muted);
      margin-bottom: 4px;
    }
    .item-to {
      font-size: 13px;
      font-weight: 600;
      color: var(--text);
      word-break: break-all;
    }
    .item-subj {
      font-size: 13px;
      color: #d1d5db;
      margin-top: 3px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .otp-badge {
      display: inline-block;
      margin-top: 6px;
      padding: 2px 8px;
      border-radius: 999px;
      background: var(--otp-bg);
      color: var(--otp-text);
      border: 1px solid rgba(125, 211, 252, 0.35);
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.06em;
    }
    .empty {
      padding: 36px 20px;
      text-align: center;
      color: var(--muted);
      font-size: 14px;
    }
    .detail-body {
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      flex: 1;
    }
    .otp-box {
      background: var(--otp-bg);
      border: 1px solid rgba(56, 189, 248, 0.45);
      border-radius: 12px;
      padding: 14px 16px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .otp-code {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 32px;
      font-weight: 800;
      letter-spacing: 0.14em;
      color: var(--otp-text);
    }
    .meta {
      font-size: 13px;
      line-height: 1.6;
      color: var(--muted);
      word-break: break-word;
    }
    .meta b { color: var(--text); }
    iframe.mail-frame {
      width: 100%;
      min-height: 360px;
      flex: 1;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: #ffffff;
    }
    pre.mail-text {
      margin: 0;
      padding: 14px;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: #0d1320;
      color: #e5e7eb;
      white-space: pre-wrap;
      word-break: break-word;
      font-size: 13px;
      line-height: 1.55;
      max-height: 460px;
      overflow: auto;
    }
    .toast {
      position: fixed;
      bottom: 20px;
      right: 20px;
      background: #0f172a;
      color: var(--text);
      border: 1px solid var(--accent);
      padding: 10px 14px;
      border-radius: 10px;
      font-size: 13px;
      opacity: 0;
      pointer-events: none;
      transform: translateY(8px);
      transition: 0.2s ease;
    }
    .toast.show {
      opacity: 1;
      transform: translateY(0);
    }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div class="brand">
        <span class="dot"></span>
        <div>
          <h1>MuseChiper Temp-Mail OTP</h1>
          <div class="sub">Catch-all inbox <b>*@${mailDomain}</b> · auto-refresh 3 detik</div>
        </div>
      </div>
      <div class="sub" id="statusText">Memuat...</div>
    </header>

    <div class="toolbar">
      <div class="input-group">
        <input type="text" id="emailFilter" placeholder="Kosongkan untuk semua inbox, atau ketik nama@${mailDomain}" />
        <button id="btnClearFilter" title="Tampilkan semua">Semua</button>
      </div>
      <button class="primary" id="btnRandom">Acak Email</button>
      <button id="btnCopyEmail">Copy Email</button>
      <button id="btnRefresh">Refresh</button>
      <button class="danger" id="btnClearInbox">Hapus Inbox</button>
    </div>

    <div class="grid">
      <div class="card">
        <div class="card-head">
          <span id="countText">0 email</span>
          <span>Terbaru di atas</span>
        </div>
        <div class="list" id="mailList">
          <div class="empty">Menunggu email masuk...</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <span>Isi Email</span>
          <div id="detailActions"></div>
        </div>
        <div class="detail-body" id="mailDetail">
          <div class="empty">Pilih email di sebelah kiri untuk melihat isi dan kode OTP.</div>
        </div>
      </div>
    </div>
  </div>

  <div class="toast" id="toast"></div>

  <script>
    const DOMAIN = ${JSON.stringify(mailDomain)};
    const state = {
      items: [],
      selectedId: null,
      loading: false,
    };

    const $ = (id) => document.getElementById(id);

    function toast(msg) {
      const el = $("toast");
      el.textContent = msg;
      el.classList.add("show");
      clearTimeout(toast._t);
      toast._t = setTimeout(() => el.classList.remove("show"), 1800);
    }

    function esc(s) {
      return String(s ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function fmtTime(ms) {
      const d = new Date(Number(ms));
      const pad = (n) => String(n).padStart(2, "0");
      return d.getHours() >= 0
        ? \`\${pad(d.getDate())}/\${pad(d.getMonth() + 1)} \${pad(d.getHours())}:\${pad(d.getMinutes())}:\${pad(d.getSeconds())}\`
        : "";
    }

    function randomEmail() {
      const letters = "abcdefghijklmnopqrstuvwxyz";
      const chars = "abcdefghijklmnopqrstuvwxyz0123456789";
      let out = letters[Math.floor(Math.random() * letters.length)];
      for (let i = 0; i < 9; i++) out += chars[Math.floor(Math.random() * chars.length)];
      return \`\${out}@\${DOMAIN}\`;
    }

    async function copyText(text, label) {
      try {
        await navigator.clipboard.writeText(text);
        toast(label || "Disalin!");
      } catch {
        toast("Gagal menyalin otomatis");
      }
    }

    async function loadMessages() {
      if (state.loading) return;
      state.loading = true;
      try {
        const filter = $("emailFilter").value.trim().toLowerCase();
        const url = new URL("/api/messages", location.origin);
        url.searchParams.set("limit", "40");
        if (filter) url.searchParams.set("to", filter);

        const res = await fetch(url.toString(), { cache: "no-store" });
        const data = await res.json();
        if (!data.ok) throw new Error(data.error || "API error");

        state.items = data.messages || [];
        $("countText").textContent = \`\${state.items.length} email\`;
        $("statusText").textContent = "Terhubung · " + fmtTime(Date.now());
        renderList();

        if (state.selectedId) {
          const exists = state.items.some((m) => m.id === state.selectedId);
          if (!exists) {
            state.selectedId = null;
            renderDetail(null);
          }
        } else if (state.items.length > 0 && !renderDetail._pickedEmpty) {
          selectMessage(state.items[0].id);
        }
      } catch (e) {
        $("statusText").textContent = "Gagal memuat: " + e.message;
      } finally {
        state.loading = false;
      }
    }

    function renderList() {
      const list = $("mailList");
      if (!state.items.length) {
        list.innerHTML = '<div class="empty">Belum ada email masuk.</div>';
        return;
      }
      list.innerHTML = state.items.map((m) => \`
        <div class="item \${m.id === state.selectedId ? "active" : ""}" data-id="\${m.id}">
          <div class="item-top">
            <span>\${esc(m.sender).slice(0, 32)}</span>
            <span>\${fmtTime(m.received_at)}</span>
          </div>
          <div class="item-to">\${esc(m.recipient)}</div>
          <div class="item-subj">\${esc(m.subject || "(Tanpa subjek)")}</div>
          \${m.otp_code ? \`<span class="otp-badge">OTP: \${esc(m.otp_code)}</span>\` : ""}
        </div>
      \`).join("");

      list.querySelectorAll(".item").forEach((el) => {
        el.addEventListener("click", () => selectMessage(Number(el.dataset.id)));
      });
    }

    async function selectMessage(id) {
      state.selectedId = id;
      renderList();
      try {
        const res = await fetch(\`/api/messages/\${id}\`, { cache: "no-store" });
        const data = await res.json();
        if (data.ok) renderDetail(data.message);
      } catch {
        toast("Gagal memuat detail email");
      }
    }

    function renderDetail(m) {
      const box = $("mailDetail");
      const actions = $("detailActions");
      if (!m) {
        actions.innerHTML = "";
        box.innerHTML = '<div class="empty">Pilih email di sebelah kiri untuk melihat isi dan kode OTP.</div>';
        return;
      }

      actions.innerHTML = \`<button class="danger" id="btnDelOne" style="padding:5px 10px;font-size:12px;">Hapus</button>\`;
      $("btnDelOne").addEventListener("click", async () => {
        await fetch(\`/api/messages/\${m.id}\`, { method: "DELETE" });
        state.selectedId = null;
        renderDetail._pickedEmpty = true;
        renderDetail(null);
        toast("Email dihapus");
        loadMessages();
      });

      const otpHtml = m.otp_code
        ? \`<div class="otp-box">
             <div>
               <div class="sub">Kode OTP Terdeteksi</div>
               <div class="otp-code">\${esc(m.otp_code)}</div>
             </div>
             <button class="primary" id="btnCopyOtp">Copy OTP</button>
           </div>\`
        : "";

      const metaHtml = \`
        <div class="meta">
          <div><b>Kepada:</b> \${esc(m.recipient)}</div>
          <div><b>Dari:</b> \${esc(m.sender)}</div>
          <div><b>Subjek:</b> \${esc(m.subject || "(Tanpa subjek)")}</div>
          <div><b>Waktu:</b> \${new Date(Number(m.received_at)).toLocaleString("id-ID")}</div>
        </div>
      \`;

      const hasHtml = m.body_html && m.body_html.trim().length > 0;
      const bodyHtml = hasHtml
        ? \`<iframe class="mail-frame" sandbox="" referrerpolicy="no-referrer" id="mailFrame"></iframe>\`
        : \`<pre class="mail-text">\${esc(m.body_text || "(Kosong)")}</pre>\`;

      box.innerHTML = otpHtml + metaHtml + bodyHtml;

      if (m.otp_code) {
        $("btnCopyOtp").addEventListener("click", () => copyText(m.otp_code, "OTP disalin: " + m.otp_code));
      }
      if (hasHtml) {
        $("mailFrame").srcdoc = m.body_html;
      }
    }

    $("btnRandom").addEventListener("click", () => {
      const addr = randomEmail();
      $("emailFilter").value = addr;
      copyText(addr, "Email baru disalin: " + addr);
      state.selectedId = null;
      renderDetail(null);
      loadMessages();
    });

    $("btnCopyEmail").addEventListener("click", () => {
      const val = $("emailFilter").value.trim();
      if (!val) {
        const addr = randomEmail();
        $("emailFilter").value = addr;
        copyText(addr, "Email baru disalin: " + addr);
        loadMessages();
      } else {
        copyText(val, "Email disalin: " + val);
      }
    });

    $("btnClearFilter").addEventListener("click", () => {
      $("emailFilter").value = "";
      renderDetail._pickedEmpty = false;
      loadMessages();
    });

    $("btnRefresh").addEventListener("click", loadMessages);

    $("btnClearInbox").addEventListener("click", async () => {
      const filter = $("emailFilter").value.trim().toLowerCase();
      const label = filter ? \`inbox \${filter}\` : "SEMUA email di inbox";
      if (!confirm(\`Hapus \${label}?\`)) return;
      const url = new URL("/api/inbox", location.origin);
      if (filter) url.searchParams.set("to", filter);
      await fetch(url.toString(), { method: "DELETE" });
      state.selectedId = null;
      renderDetail(null);
      toast("Inbox dibersihkan");
      loadMessages();
    });

    $("emailFilter").addEventListener("input", () => {
      clearTimeout($("emailFilter")._t);
      $("emailFilter")._t = setTimeout(loadMessages, 250);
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

    // Bersihkan email lama agar ukuran D1 tetap ringan
    const retentionDays = Math.max(1, Number(env.RETENTION_DAYS || 7));
    const cutoff = receivedAt - retentionDays * 86400 * 1000;
    ctx.waitUntil(
      env.DB.prepare(`DELETE FROM emails WHERE received_at < ?`).bind(cutoff).run()
    );

    // Backup forward ke Gmail (pasakfounder@gmail.com) bila dikonfigurasi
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
      if (path === "/" && request.method === "GET") {
        return new Response(renderHtml(mailDomain), {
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
