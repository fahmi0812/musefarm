#!/usr/bin/env python3
"""
tg_client.py - High-performance, connection-pooled, keep-alive Telegram Bot API client
without external dependencies (stdlib only: http.client, ssl, queue, threading, json, time).
"""

import http.client
import json
import logging
import queue
import ssl
import threading
import time
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("tg_client")

# Exceptions that indicate server closed connection or socket reset
TRANSIENT_EXCEPTIONS = (
    http.client.RemoteDisconnected,
    http.client.BadStatusLine,
    ConnectionResetError,
    BrokenPipeError,
    TimeoutError,
    OSError,
)


class TelegramClient:
    def __init__(self, token: str, pool_size: int = 4, timeout: float = 15.0):
        self.token = token
        self.pool_size = pool_size
        self.timeout = timeout
        self.base_path = f"/bot{token}"
        
        self.ssl_ctx = ssl.create_default_context()
        
        # Connection pool for standard API calls (sendMessage, editMessageText, etc.)
        self._pool = queue.Queue(maxsize=pool_size)
        for _ in range(pool_size):
            self._pool.put(self._new_conn())
            
        # Dedicated persistent connection for long-polling getUpdates
        self._poll_conn: Optional[http.client.HTTPSConnection] = self._new_conn(timeout=35.0)
        self._poll_lock = threading.Lock()
        
        # Background worker pool for fire-and-forget tasks (e.g. answer_cb_async)
        self._bg_queue: queue.Queue = queue.Queue()
        self._bg_thread = threading.Thread(target=self._bg_worker_loop, daemon=True)
        self._bg_thread.start()

    def _new_conn(self, timeout: Optional[float] = None) -> http.client.HTTPSConnection:
        t = timeout if timeout is not None else self.timeout
        conn = http.client.HTTPSConnection(
            "api.telegram.org",
            443,
            timeout=t,
            context=self.ssl_ctx
        )
        return conn

    def _get_poll_conn(self) -> http.client.HTTPSConnection:
        with self._poll_lock:
            if self._poll_conn is None:
                self._poll_conn = self._new_conn(timeout=35.0)
            return self._poll_conn

    def _reset_poll_conn(self):
        with self._poll_lock:
            if self._poll_conn:
                try:
                    self._poll_conn.close()
                except Exception:
                    pass
                self._poll_conn = None

    def call(
        self,
        method: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
        use_poll_conn: bool = False
    ) -> Dict[str, Any]:
        """
        Calls a Telegram Bot API method using keep-alive connections with auto-retry on disconnect.
        """
        url = f"{self.base_path}/{method}"
        body = json.dumps(payload or {}).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Connection": "keep-alive"
        }
        t = timeout if timeout is not None else self.timeout

        if use_poll_conn:
            # Dedicated polling connection path
            for attempt in range(2):
                conn = self._get_poll_conn()
                try:
                    conn.timeout = t
                    conn.request("POST", url, body=body, headers=headers)
                    resp = conn.getresponse()
                    data = resp.read()
                    if resp.status != 200:
                        try:
                            err_json = json.loads(data.decode("utf-8", errors="ignore"))
                        except Exception:
                            err_json = {"description": data.decode("utf-8", errors="ignore")}
                        return {"ok": False, "error_code": resp.status, "description": err_json.get("description", "Unknown error")}
                    return json.loads(data.decode("utf-8"))
                except TRANSIENT_EXCEPTIONS as e:
                    logger.warning(f"Poll connection transient error on attempt {attempt+1}: {e}")
                    self._reset_poll_conn()
                    if attempt == 1:
                        raise
                except Exception as e:
                    logger.error(f"Poll connection error: {e}")
                    self._reset_poll_conn()
                    raise
            return {"ok": False, "description": "Polling failed after retry"}

        else:
            # Pooled connection path
            for attempt in range(2):
                conn = None
                try:
                    conn = self._pool.get(timeout=t + 2.0)
                    conn.timeout = t
                    if getattr(conn, "sock", None) is not None:
                        conn.sock.settimeout(t)
                    conn.request("POST", url, body=body, headers=headers)
                    resp = conn.getresponse()
                    data = resp.read()

                    if resp.status != 200:
                        try:
                            err_json = json.loads(data.decode("utf-8", errors="ignore"))
                        except Exception:
                            err_json = {"description": data.decode("utf-8", errors="ignore")}
                        return {"ok": False, "error_code": resp.status, "description": err_json.get("description", "Unknown error")}
                    return json.loads(data.decode("utf-8"))

                except TRANSIENT_EXCEPTIONS as e:
                    logger.warning(f"Pooled connection transient error on attempt {attempt+1} for {method}: {e}")
                    if conn:
                        try:
                            conn.close()
                        except Exception:
                            pass
                        conn = None
                    if attempt == 1:
                        raise
                except Exception as e:
                    logger.error(f"Pooled connection error for {method}: {e}")
                    if conn:
                        try:
                            conn.close()
                        except Exception:
                            pass
                        conn = None
                    if attempt == 1:
                        raise
                finally:
                    if conn is not None:
                        try:
                            self._pool.put_nowait(conn)
                        except queue.Full:
                            try:
                                conn.close()
                            except Exception:
                                pass
                    else:
                        try:
                            self._pool.put_nowait(self._new_conn())
                        except Exception:
                            pass
            return {"ok": False, "description": "Call failed after retry"}

    def send_msg(self, chat_id: int, text: str, reply_markup=None, parse_mode: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"chat_id": chat_id, "text": text}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        if parse_mode:
            payload["parse_mode"] = parse_mode
        return self.call("sendMessage", payload)

    def edit_msg(self, chat_id: int, message_id: int, text: str, reply_markup=None, parse_mode: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"chat_id": chat_id, "message_id": message_id, "text": text}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        if parse_mode:
            payload["parse_mode"] = parse_mode
        res = self.call("editMessageText", payload)
        # Ignore Telegram 400 "message is not modified"
        if not res.get("ok", True):
            desc = res.get("description", "")
            if "message is not modified" in desc.lower():
                return {"ok": True, "result": True, "not_modified": True}
        return res

    def answer_cb(self, callback_query_id: str, text: str = "", show_alert: bool = False) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
            payload["show_alert"] = show_alert
        return self.call("answerCallbackQuery", payload, timeout=5.0)

    def answer_cb_async(self, callback_query_id: str, text: str = "", show_alert: bool = False):
        """Fire-and-forget callback answer in background thread for instant UI response."""
        self._bg_queue.put(("answer_cb", callback_query_id, text, show_alert))

    def _bg_worker_loop(self):
        while True:
            try:
                task = self._bg_queue.get()
                if not task:
                    break
                kind, *args = task
                if kind == "answer_cb":
                    try:
                        self.answer_cb(*args)
                    except Exception as e:
                        logger.debug(f"Async answer_cb error: {e}")
                self._bg_queue.task_done()
            except Exception as e:
                logger.debug(f"Background worker error: {e}")
