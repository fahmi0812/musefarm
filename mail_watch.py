#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mail_watch.py — Membaca email & OTP dari Cloudflare Web Temp-Mail API (utama)
atau fallback ke Gmail IMAP (jika WEB_MAIL_URL kosong).

Contoh:
    python3 mail_watch.py --test                          # cek koneksi & 5 email terbaru
    python3 mail_watch.py --list 10                       # 10 email terbaru
    python3 mail_watch.py --wait 120 --to abc@musechiper.my.id --code
    python3 mail_watch.py --imap --test                   # paksa mode Gmail IMAP
"""

from __future__ import annotations

import argparse
import email
import imaplib
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from email.header import decode_header, make_header

from common import load_env  # noqa: E402

HOST = "imap.gmail.com"
PORT = 993
PROXY = os.environ.get("IMAP_HTTP_PROXY", "")
_DOH_CACHE: dict[str, tuple[str, float]] = {}


def web_mail_url() -> str:
    return os.environ.get("WEB_MAIL_URL", "").strip().rstrip("/")


def _doh_resolve(hostname: str) -> str | None:
    """Resolve hostname via Cloudflare DoH (1.1.1.1) jika DNS lokal gagal / stale cache."""
    cached = _DOH_CACHE.get(hostname)
    if cached and time.time() - cached[1] < 300:
        return cached[0]
    try:
        req = urllib.request.Request(
            f"https://1.1.1.1/dns-query?name={urllib.parse.quote(hostname)}&type=A",
            headers={"Accept": "application/dns-json"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        for ans in data.get("Answer") or []:
            if ans.get("type") == 1 and ans.get("data"):
                ip = str(ans["data"])
                _DOH_CACHE[hostname] = (ip, time.time())
                return ip
    except Exception:
        pass
    return None


def _http_get_json_via_ip(url: str, ip: str, timeout: int = 15) -> dict:
    """HTTP/HTTPS GET ke IP hasil DoH sambil menjaga Host header & TLS SNI asli."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path += f"?{parsed.query}"

    raw_sock = socket.create_connection((ip, port), timeout=timeout)
    if parsed.scheme == "https":
        ctx = ssl.create_default_context()
        sock = ctx.wrap_socket(raw_sock, server_hostname=host)
    else:
        sock = raw_sock

    try:
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            f"Accept: application/json\r\n"
            f"User-Agent: muse-kit/1.0\r\n"
            f"Connection: close\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        chunks: list[bytes] = []
        while True:
            buf = sock.recv(8192)
            if not buf:
                break
            chunks.append(buf)
    finally:
        sock.close()

    raw = b"".join(chunks)
    header_raw, _, body = raw.partition(b"\r\n\r\n")
    status_line = header_raw.split(b"\r\n", 1)[0].decode("ascii", "ignore")
    if b"transfer-encoding: chunked" in header_raw.lower():
        out = bytearray()
        pos = 0
        while pos < len(body):
            end = body.find(b"\r\n", pos)
            if end == -1:
                break
            size_str = body[pos:end].split(b";", 1)[0].strip()
            if not size_str:
                break
            size = int(size_str, 16)
            if size == 0:
                break
            start = end + 2
            out.extend(body[start:start + size])
            pos = start + size + 2
        body = bytes(out)
    if " 200 " not in status_line and " 201 " not in status_line:
        raise OSError(f"HTTP error {status_line}: {body[:120]!r}")
    return json.loads(body.decode("utf-8", "ignore"))


def _http_get_json(url: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "muse-kit/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except urllib.error.URLError as e:
        if isinstance(e.reason, socket.gaierror):
            host = urllib.parse.urlparse(url).hostname or ""
            ip = _doh_resolve(host)
            if ip:
                return _http_get_json_via_ip(url, ip, timeout=timeout)
        raise


def web_health(base_url: str | None = None) -> dict:
    base = (base_url or web_mail_url()).rstrip("/")
    return _http_get_json(f"{base}/api/health")


def web_list(limit: int = 10, to: str = "", base_url: str | None = None) -> list[dict]:
    base = (base_url or web_mail_url()).rstrip("/")
    params: dict[str, str | int] = {"limit": limit}
    if to:
        params["to"] = to.strip().lower()
    qs = urllib.parse.urlencode(params)
    data = _http_get_json(f"{base}/api/messages?{qs}")
    return data.get("messages") or []


def web_fetch_otp(recipient: str, since_ms: int = 0, base_url: str | None = None) -> dict:
    base = (base_url or web_mail_url()).rstrip("/")
    params = {"to": recipient.strip().lower(), "since": int(since_ms)}
    qs = urllib.parse.urlencode(params)
    return _http_get_json(f"{base}/api/otp?{qs}")


class ProxiedIMAP(imaplib.IMAP4_SSL):
    """经本地 HTTP 代理（CONNECT 隧道）连 IMAP，绕开直连被阻断。"""

    def __init__(self, host: str = HOST, port: int = PORT, proxy: str = PROXY):
        self._proxy = proxy
        super().__init__(host, port)

    def _create_socket(self, timeout=None):
        import socket
        import ssl as _ssl

        ph, _, pp = self._proxy.partition(":")
        s = socket.create_connection((ph, int(pp)), timeout or 25)
        req = f"CONNECT {self.host}:{self.port} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n\r\n"
        s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(1024)
            if not chunk:
                break
            buf += chunk
        if b" 200 " not in buf.split(b"\r\n")[0]:
            raise OSError(f"proxy CONNECT failed: {buf[:80]!r}")
        ctx = _ssl.create_default_context()
        return ctx.wrap_socket(s, server_hostname=self.host)


def connect():
    user = os.environ["GMAIL_USER"]
    pwd = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "")
    proxy = os.environ.get("IMAP_HTTP_PROXY", PROXY).strip()
    if proxy:
        try:
            conn = ProxiedIMAP(HOST, PORT, proxy)
        except Exception as e:
            print(f"[mail] 代理连接失败({e})，改直连", flush=True)
            conn = imaplib.IMAP4_SSL(HOST, PORT, timeout=25)
    else:
        conn = imaplib.IMAP4_SSL(HOST, PORT, timeout=25)
    conn.login(user, pwd)
    return conn


def dec(v: str | None) -> str:
    if not v:
        return ""
    try:
        return str(make_header(decode_header(v)))
    except Exception:
        return v


def fetch(conn, uid: bytes) -> dict:
    typ, data = conn.uid("FETCH", uid, "(RFC822)")
    raw = data[0][1] if data and data[0] else b""
    msg = email.message_from_bytes(raw)

    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() in ("text/plain", "text/html"):
                try:
                    body += part.get_payload(decode=True).decode(
                        part.get_content_charset() or "utf-8", "ignore")
                except Exception:
                    pass
    else:
        try:
            body = msg.get_payload(decode=True).decode(
                msg.get_content_charset() or "utf-8", "ignore")
        except Exception:
            body = str(msg.get_payload())

    return {
        "uid": uid.decode(),
        "from": dec(msg.get("From")),
        "to": dec(msg.get("To")),
        "subject": dec(msg.get("Subject")),
        "date": msg.get("Date"),
        "body": body,
    }


def latest(conn, n: int) -> list[dict]:
    conn.select("INBOX", readonly=True)
    typ, data = conn.uid("SEARCH", None, "ALL")
    uids = (data[0] or b"").split()
    out = []
    for uid in uids[-n:][::-1]:
        out.append(fetch(conn, uid))
    return out


def extract_code(text: str) -> str | None:
    """Ekstrak kode OTP 4–8 digit dari teks/HTML."""
    t = re.sub(r"<[^>]+>", " ", text)
    for pat in (
        r"(?:code|otp|kode|verifikasi|verification|验证码)[^0-9]{0,24}(\d{4,8})",
        r"\b(\d{6})\b",
        r"\b(\d{4,8})\b",
    ):
        m = re.search(pat, t, re.I)
        if m:
            return m.group(1)
    return None


def _run_web_mode(args: argparse.Namespace) -> int:
    base = web_mail_url()
    health = web_health(base)
    print(f"[OK] Terhubung ke Web Temp-Mail: {base}", flush=True)
    print(f"[OK] Domain: {health.get('domain')} | Backup Gmail: {health.get('backup_gmail') or '-'} | Total email: {health.get('total_emails')}", flush=True)

    if args.test or (args.list and not args.wait):
        msgs = web_list(args.list, to=args.to, base_url=base)
        if not msgs:
            print("(Inbox masih kosong)", flush=True)
        for m in msgs:
            ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(m["received_at"]) / 1000))
            print(f"\n--- id={m['id']} {ts}")
            print(f"    From: {str(m.get('sender', ''))[:70]}")
            print(f"    To  : {str(m.get('recipient', ''))[:70]}")
            print(f"    Subj: {str(m.get('subject', ''))[:70]}")
            if m.get("otp_code"):
                print(f"    OTP : {m['otp_code']}")
        return 0

    if args.wait:
        target = args.to.strip().lower()
        print(f"[..] Polling {args.wait}s di {base} untuk {target or 'semua alamat'}", flush=True)
        t0_ms = int(time.time() * 1000) - 5000
        deadline = time.time() + args.wait
        seen_ids: set[int] = set()
        while time.time() < deadline:
            try:
                if target:
                    res = web_fetch_otp(target, since_ms=t0_ms, base_url=base)
                    if res.get("found") and res.get("otp"):
                        if args.code:
                            print(res["otp"], flush=True)
                        else:
                            print(f"\n[NEW] To: {res.get('recipient')} | Subj: {res.get('subject')}\n      OTP: {res['otp']}", flush=True)
                        return 0
                else:
                    for m in web_list(5, base_url=base):
                        if m["received_at"] < t0_ms or m["id"] in seen_ids:
                            continue
                        seen_ids.add(m["id"])
                        if args.code:
                            print(m.get("otp_code") or f"[?] Tanpa OTP, Subj={m.get('subject')}", flush=True)
                        else:
                            print(f"\n[NEW] To: {m.get('recipient')} | Subj: {m.get('subject')}\n      OTP: {m.get('otp_code')}", flush=True)
                        return 0
            except Exception as e:
                print(f"[warn] API error: {e}", flush=True)
            time.sleep(2.5)
        print("[..] Timeout, belum ada email baru", flush=True)
        return 1

    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--list", type=int, default=5)
    ap.add_argument("--wait", type=int, default=0, help="detik polling")
    ap.add_argument("--to", default="", help="filter alamat penerima")
    ap.add_argument("--code", action="store_true", help="hanya cetak kode OTP")
    ap.add_argument("--domain", default="")
    ap.add_argument("--imap", action="store_true", help="paksa mode Gmail IMAP")
    args = ap.parse_args()

    load_env()
    if not args.imap and web_mail_url():
        return _run_web_mode(args)

    domain = args.domain or os.environ.get("MAIL_DOMAIN", "")
    conn = connect()
    print(f"[OK] 已登录 {os.environ['GMAIL_USER']}", flush=True)
    print(f"[OK] 收件箱: {conn.select('INBOX', readonly=True)[1][0].decode()}", flush=True)

    if args.test or (args.list and not args.wait):
        for m in latest(conn, args.list):
            print(f"\n--- uid={m['uid']} {m['date']}")
            print(f"    From: {m['from'][:70]}")
            print(f"    To  : {m['to'][:70]}")
            print(f"    Subj: {m['subject'][:70]}")
            code = extract_code(m["body"])
            if code:
                print(f"    Code: {code}")
            if domain and domain in (m["to"] + m["from"]):
                print(f"    >>> 命中转发域名 {domain}")
        conn.logout()
        return 0

    if args.wait:
        target = args.to.strip().lower()
        print(f"[..] 轮询 {args.wait}s，等发给 {target or ('*@' + domain)} 的新邮件", flush=True)
        seen = {m["uid"] for m in latest(conn, 5)}
        deadline = time.time() + args.wait
        while time.time() < deadline:
            for m in latest(conn, 5):
                if m["uid"] in seen:
                    continue
                seen.add(m["uid"])
                if target:
                    hit = target in (m["to"] or "").lower()
                else:
                    hit = (not domain) or (domain in (m["to"] + m["from"]))
                if not hit:
                    continue
                if args.code:
                    c = extract_code(m["body"])
                    print(c or f"[?] 没抽到验证码，Subj={m['subject']}", flush=True)
                else:
                    print(f"\n[NEW] {m['date']} | {m['from'][:60]}")
                    print(f"      To: {m['to'][:60]} | Subj: {m['subject'][:60]}")
                    print(f"      Code: {extract_code(m['body'])}")
                conn.logout()
                return 0
            time.sleep(3)
        print("[..] 超时，没等到新邮件", flush=True)
        conn.logout()
        return 1

    conn.logout()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
