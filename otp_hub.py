#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
otp_hub.py — Poller OTP bersama berbasis koneksi keep-alive + Cloudflare DoH cache.

Daripada 10–31 worker masing-masing membuka koneksi TLS baru tiap 2.5 detik,
OtpHub cukup melakukan 1 request GET /api/messages?limit=40 tiap ~0.8 detik
lewat 1 koneksi keep-alive dan langsung membangunkan worker yang menunggu via asyncio.Future.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import socket
import ssl
import threading
import time
import urllib.parse

import mail_watch


class OtpHub:
    def __init__(self, base_url: str | None = None, poll_interval: float = 0.8) -> None:
        self.base_url = (base_url or mail_watch.web_mail_url()).rstrip("/")
        self.poll_interval = poll_interval
        self._parsed = urllib.parse.urlparse(self.base_url) if self.base_url else None
        self._resolved_ip: str | None = None
        self._waiters: dict[str, tuple[int, asyncio.Future]] = {}
        self._seen: dict[str, tuple[str, dict]] = {}
        self._task: asyncio.Task | None = None
        self._conn: http.client.HTTPConnection | None = None
        self._lock = threading.Lock()

    def _ensure_ip(self) -> str | None:
        if not self._parsed:
            return None
        host = self._parsed.hostname or ""
        with self._lock:
            if self._resolved_ip:
                return self._resolved_ip
        try:
            socket.getaddrinfo(host, self._parsed.port or 443, type=socket.SOCK_STREAM)
            with self._lock:
                self._resolved_ip = host
            return host
        except socket.gaierror:
            ip = mail_watch._doh_resolve(host)
            if ip:
                with self._lock:
                    self._resolved_ip = ip
                return ip
        return host

    def _fetch_messages_sync(self, email: str, limit: int = 10) -> list[dict]:
        if not self._parsed:
            return []
        host = self._parsed.hostname or ""
        port = self._parsed.port or (443 if self._parsed.scheme == "https" else 80)
        target_host = self._ensure_ip() or host

        for attempt in range(2):
            try:
                with self._lock:
                    if self._conn is None:
                        if self._parsed.scheme == "https":
                            ctx = ssl.create_default_context()
                            self._conn = http.client.HTTPSConnection(target_host, port, timeout=10, context=ctx)
                            # Pastikan SNI memakai hostname asli meski konek via IP DoH
                            self._conn._tunnel_host = None
                            if target_host != host:
                                raw = socket.create_connection((target_host, port), timeout=10)
                                self._conn.sock = ctx.wrap_socket(raw, server_hostname=host)
                        else:
                            self._conn = http.client.HTTPConnection(target_host, port, timeout=10)
                    conn = self._conn

                headers = {
                    "Host": host,
                    "Accept": "application/json",
                    "User-Agent": "muse-kit/2.0",
                    "Connection": "keep-alive",
                }
                encoded_email = urllib.parse.quote(email)
                conn.request("GET", f"/api/messages?to={encoded_email}&limit={limit}", headers=headers)
                resp = conn.getresponse()
                raw_body = resp.read()
                if resp.status != 200:
                    raise OSError(f"HTTP {resp.status}")
                data = json.loads(raw_body.decode("utf-8", "ignore"))
                return data.get("messages") or []
            except Exception:
                with self._lock:
                    try:
                        if self._conn is not None:
                            self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                if attempt == 0:
                    continue
        return []

    async def _poll_loop(self) -> None:
        while self._waiters:
            active_waiters = list(self._waiters.items())
            for rcpt, (since_ms, fut) in active_waiters:
                if fut.done():
                    continue
                msgs = await asyncio.to_thread(self._fetch_messages_sync, rcpt, 10)
                for m in msgs:
                    m_rcpt = str(m.get("recipient") or "").strip().lower()
                    if m_rcpt != rcpt:
                        continue
                    otp = str(m.get("otp_code") or "").strip()
                    ts = int(m.get("received_at") or 0)
                    if not otp:
                        continue
                    self._seen[rcpt] = (otp, m)
                    if ts >= since_ms and not fut.done():
                        fut.set_result(otp)
                        self._waiters.pop(rcpt, None)
                    break # Berhenti setelah memproses OTP terbaru (pertama) yang valid untuk rcpt
            await asyncio.sleep(self.poll_interval)
        self._task = None

    async def wait_otp(self, email: str, since_ms: int, timeout: float = 150.0) -> str | None:
        rcpt = email.strip().lower()
        cached = self._seen.get(rcpt)
        if cached:
            otp, m = cached
            if int(m.get("received_at") or 0) >= since_ms:
                return otp

        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._waiters[rcpt] = (since_ms, fut)
        if self._task is None or self._task.done():
            self._task = loop.create_task(self._poll_loop())

        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self._waiters.pop(rcpt, None)

    def close(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
