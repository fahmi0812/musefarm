#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
telegram_bot.py — Bot Telegram simpel untuk MuseChiper (zero extra dependencies).

Fitur:
  - Input kode undangan pendek (6 digit/karakter) atau link lengkap https://muse.ai/...
  - Menjalankan registrasi di belakang layar (--headless) via run_hk.py
  - Cek status & log proses, hasil akun, dan OTP terbaru dari Web Temp-Mail
  - Menu tombol inline dengan ikon yang jelas

Konfigurasi di .env:
  TELEGRAM_BOT_TOKEN=<token dari @BotFather>
  TELEGRAM_ALLOWED_IDS=          # kosong = terbuka untuk siapa saja
  MUSE_INVITE_URL_TEMPLATE=https://muse.ai/?invite={code}
  WEB_MAIL_URL=https://mail.musechiper.my.id
  MAIL_DOMAIN=musechiper.my.id
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from common import BASE, SHOTS, load_env  # noqa: E402
import mail_watch  # noqa: E402
import muse_store  # noqa: E402
import tg_client  # noqa: E402
import concurrent.futures

load_env()

STATE_FILE = BASE / ".bot_state.json"
DEFAULT_TEMPLATE = "https://muse.ai/?invite={code}"
DEFAULT_TARGET = "https://muse.ai/"

JOB_LOCK = threading.Lock()
STATE_LOCK = threading.RLock()
JOB_INFO: dict = {
    "running": False,
    "proc": None,
    "started_at": 0.0,
    "target_url": "",
    "invite_code": "",
    "rounds": 0,
    "done": 0,
    "ok": 0,
    "redeemed": 0,
    "waitlist": 0,
    "failed": 0,
    "chat_id": None,
    "log_path": "",
    "cancelled": False,
}

_TG_CLIENT: tg_client.TelegramClient | None = None
_EXEC_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=4)


def _client() -> tg_client.TelegramClient:
    global _TG_CLIENT
    if _TG_CLIENT is None:
        token = _bot_token()
        if not token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN belum diisi di .env")
        _TG_CLIENT = tg_client.TelegramClient(token, pool_size=4)
    return _TG_CLIENT

AWAITING_INVITE: set[int] = set()
AWAITING_CUSTOM_QTY: dict[int, tuple[str, str]] = {}


def _bot_token() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def _allowed_ids() -> set[int]:
    raw = os.environ.get("TELEGRAM_ALLOWED_IDS", "").strip()
    if not raw:
        return set()
    out: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            out.add(int(part))
    return out


def is_authorized(user_id: int | None) -> bool:
    allowed = _allowed_ids()
    if not allowed:
        return True
    return user_id in allowed


def invite_template() -> str:
    return os.environ.get("MUSE_INVITE_URL_TEMPLATE", DEFAULT_TEMPLATE).strip() or DEFAULT_TEMPLATE


def parse_invite_input(text: str) -> tuple[str | None, str | None]:
    """Kembalikan (kode_singkat, target_url) dari input user.

    Mendukung:
      - Kode pendek 4–16 karakter/digit (misal: 123456, AB12CD)
      - URL penuh https://muse.ai/...
    """
    raw = (text or "").strip()
    if not raw:
        return None, None

    if raw.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower()
        if host == "muse.ai" or host.endswith(".muse.ai"):
            qs = urllib.parse.parse_qs(parsed.query)
            code = (
                (qs.get("invite") or qs.get("code") or qs.get("ref") or [""])[0]
                or parsed.path.strip("/").split("/")[-1]
                or "url"
            )
            return code[:24], raw
        return None, None

    if re.fullmatch(r"[A-Za-z0-9_-]{4,16}", raw):
        tmpl = invite_template()
        url = tmpl.replace("{code}", urllib.parse.quote(raw))
        return raw, url

    return None, None


def load_state() -> dict:
    with STATE_LOCK:
        default = {
            "rounds": 1,
            "parallel": True,
            "headless": True,
            "concurrency": 4,
            "country": "auto",
            "last_invite_code": "",
            "last_target_url": "",
        }
        if STATE_FILE.exists():
            try:
                saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    default.update(saved)
            except Exception:
                pass
        return default


def save_state(state: dict) -> None:
    with STATE_LOCK:
        try:
            STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass


def tg_call(method: str, payload: dict | None = None, timeout: int = 35, use_poll_conn: bool = False) -> dict:
    return _client().call(method, payload, timeout=timeout, use_poll_conn=use_poll_conn)


def send_msg(chat_id: int, text: str, reply_markup: dict | None = None, parse_mode: str | None = None) -> dict:
    return _client().send_msg(chat_id, text, reply_markup=reply_markup, parse_mode=parse_mode)


def edit_msg(chat_id: int, message_id: int, text: str, reply_markup: dict | None = None, parse_mode: str | None = None) -> None:
    try:
        _client().edit_msg(chat_id, message_id, text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception:
        pass


def answer_cb(cb_id: str, text: str = "") -> None:
    try:
        _client().answer_cb_async(cb_id, text=text[:180] if text else "")
    except Exception:
        pass


def main_menu_keyboard() -> dict:
    return {
        "inline_keyboard": [
            [{"text": "🎟 Masukkan Kode Undangan", "callback_data": "invite"}],
            [{"text": "🚀 Gas Daftar Muse", "callback_data": "run_default"}],
            [
                {"text": "📊 Cek Progres", "callback_data": "status"},
                {"text": "📋 Riwayat Akun", "callback_data": "orders"},
            ],
            [
                {"text": "📬 Cek Kode OTP", "callback_data": "otp"},
                {"text": "⚙️ Pengaturan", "callback_data": "settings"},
            ],
        ]
    }


def back_menu_keyboard() -> dict:
    return {
        "inline_keyboard": [
            [{"text": "🏠 Menu Utama", "callback_data": "menu"}],
        ]
    }


TIER_COUNTS = (1, 3, 5, 10, 15, 20, 30, 31)


def invite_confirm_keyboard() -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "1B", "callback_data": "run_invite_1"},
                {"text": "3B", "callback_data": "run_invite_3"},
                {"text": "5B", "callback_data": "run_invite_5"},
            ],
            [
                {"text": "10B", "callback_data": "run_invite_10"},
                {"text": "30B Max", "callback_data": "run_invite_30"},
            ],
            [
                {"text": "✏️ Jumlah Lain", "callback_data": "custom_qty"},
            ],
            [
                {"text": "🔄 Ganti Kode", "callback_data": "invite"},
                {"text": "❌ Batal", "callback_data": "menu"},
            ],
        ]
    }


COUNTRY_LABELS = {
    "auto": "🔄 Otomatis (5 Negara)",
    "direct": "🔌 Langsung / VPN",
    "us": "🇺🇸 Amerika",
    "sg": "🇸🇬 Singapura",
    "au": "🇦🇺 Australia",
    "kr": "🇰🇷 Korea Selatan",
    "hk": "🇭🇰 Hong Kong",
}


def country_keyboard(state: dict) -> dict:
    cur = state.get("country", "auto")
    def _lbl(c: str) -> str:
        name = COUNTRY_LABELS.get(c, c.upper())
        return f"✅ {name}" if c == cur else name

    return {
        "inline_keyboard": [
            [
                {"text": _lbl("auto"), "callback_data": "set_country:auto"},
                {"text": _lbl("direct"), "callback_data": "set_country:direct"},
            ],
            [
                {"text": _lbl("us"), "callback_data": "set_country:us"},
                {"text": _lbl("sg"), "callback_data": "set_country:sg"},
            ],
            [
                {"text": _lbl("au"), "callback_data": "set_country:au"},
                {"text": _lbl("kr"), "callback_data": "set_country:kr"},
            ],
            [{"text": _lbl("hk"), "callback_data": "set_country:hk"}],
            [{"text": "⬅️ Kembali ke Pengaturan", "callback_data": "settings"}],
        ]
    }


def settings_keyboard(state: dict) -> dict:
    par_label = "⚡ Mode Cepat: Aktif" if state.get("parallel") else "⚡ Mode Cepat: Nonaktif"
    hl_label = "🕶 Latar Belakang: Aktif" if state.get("headless", True) else "🕶 Latar Belakang: Nonaktif"
    country_val = state.get("country", "auto")
    country_name = COUNTRY_LABELS.get(country_val, country_val.upper())
    return {
        "inline_keyboard": [
            [
                {"text": f"🔁 Jumlah Standar: {state.get('rounds', 1)}", "callback_data": "set_rounds"},
                {"text": par_label, "callback_data": "set_parallel"},
            ],
            [
                {"text": hl_label, "callback_data": "set_headless"},
                {"text": f"🌍 Jalur: {country_name}", "callback_data": "country_menu"},
            ],
            [{"text": "🏠 Menu Utama", "callback_data": "menu"}],
        ]
    }


def main_menu_text(state: dict) -> str:
    domain = os.environ.get("MAIL_DOMAIN", "musechiper.my.id")
    running = "Sedang mengisi..." if JOB_INFO.get("running") else "Siap"
    mode_lbl = "Aktif" if state.get("parallel") else "Nonaktif"
    hl_lbl = "Aktif" if state.get("headless", True) else "Nonaktif"
    country_val = state.get("country", "auto")
    country_name = COUNTRY_LABELS.get(country_val, country_val.upper())
    proxy_env = os.environ.get("PROXY_URL", "").strip()
    proxy_info = "\n🌐 Proxy Custom: Aktif (hemat kuota)" if proxy_env else ""
    code_info = f"\n🎟 Kode: {state['last_invite_code']}" if state.get("last_invite_code") else ""
    return (
        "🤖 Asisten Registrasi Muse\n"
        "━━━━━━━━━━━━━━━━\n"
        f"Status: {running}\n"
        f"Domain: {domain}\n"
        f"Mode Cepat: {mode_lbl} | Latar Belakang: {hl_lbl}\n"
        f"🌍 Jalur: {country_name}"
        f"{proxy_info}"
        f"{code_info}\n\n"
        "Pilih menu di bawah atau ketik kode undangan Anda:"
    )


def _count_json(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def build_status_text() -> str:
    with JOB_LOCK:
        running = JOB_INFO["running"]
        started = JOB_INFO["started_at"]
        target = JOB_INFO["target_url"]
        code = JOB_INFO["invite_code"]
        rounds = JOB_INFO["rounds"]
        done = JOB_INFO.get("done", 0)
        ok = JOB_INFO.get("ok", 0)
        log_path = JOB_INFO["log_path"]

    lines = ["📊 Status Proses", "━━━━━━━━━━━━━━━━"]
    if running:
        elapsed = int(time.time() - started)
        lines.append(f"🟡 Berjalan ({elapsed} detik)")
        lines.append(f"🔁 Progres: {done}/{rounds} selesai (aktif: {ok})")
        if code:
            lines.append(f"🎟 Kode: {code}")
        lines.append(f"🎯 Target: {target or DEFAULT_TARGET}")
    else:
        lines.append("🟢 Tidak ada proses aktif.")

    if log_path and Path(log_path).exists():
        tail = Path(log_path).read_text(encoding="utf-8", errors="ignore").splitlines()[-10:]
        if tail:
            lines.append("\n🧾 Log terakhir:")
            lines.extend(line[:120] for line in tail)
    else:
        logs = sorted(SHOTS.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        if logs:
            tail = logs[0].read_text(encoding="utf-8", errors="ignore").splitlines()[-8:]
            if tail:
                lines.append(f"\n🧾 Log ({logs[0].name}):")
                lines.extend(line[:120] for line in tail)

    return "\n".join(lines)[:3800]


def status_keyboard() -> dict:
    with JOB_LOCK:
        running = JOB_INFO["running"]
    kb = []
    if running:
        kb.append([{"text": "⛔ Batalkan Proses", "callback_data": "cancel_job"}])
    kb.append([{"text": "🏠 Menu Utama", "callback_data": "menu"}])
    return {"inline_keyboard": kb}


def build_orders_text() -> str:
    ready = _count_json(BASE / "accounts_hk.json")
    wl = _count_json(BASE / "waitlist_hk.json")
    lines = [
        "📦 Hasil Akun Muse",
        "━━━━━━━━━━━━━━━━",
        f"✅ Aktif: {len(ready)} | ⏳ Dalam Antrean: {len(wl)}",
    ]
    if ready:
        lines.append("\n🆕 Terbaru (Aktif):")
        for acc in ready[-5:][::-1]:
            lines.append(f"• {acc.get('email')} | OTP: {acc.get('code', '-')} | {acc.get('ts', '')}")
    if wl:
        lines.append("\n⏳ Terbaru (Antrean):")
        for acc in wl[-3:][::-1]:
            lines.append(f"• {acc.get('email')} | {acc.get('ts', '')}")
    if not ready and not wl:
        lines.append("\nBelum ada akun yang tercatat.")
    return "\n".join(lines)[:3800]


def build_otp_text() -> str:
    base = mail_watch.web_mail_url()
    if not base:
        return "📬 WEB_MAIL_URL belum diisi di .env."
    try:
        msgs = mail_watch.web_list(5, base_url=base)
    except Exception as e:
        return f"📬 Gagal cek Web Temp-Mail ({base}):\n{e}"

    lines = [
        "📬 OTP Terbaru (Web Temp-Mail)",
        "━━━━━━━━━━━━━━━━",
        f"🌐 {base}",
    ]
    if not msgs:
        lines.append("\nInbox masih kosong.")
        return "\n".join(lines)

    for m in msgs:
        ts = time.strftime("%H:%M:%S", time.localtime(int(m["received_at"]) / 1000))
        otp = m.get("otp_code") or "-"
        lines.append(f"\n🔑 OTP: {otp} ({ts})")
        lines.append(f"   📩 Ke: {m.get('recipient', '-')}")
        lines.append(f"   📝 {str(m.get('subject') or '(Tanpa subjek)')[:60]}")
    return "\n".join(lines)[:3800]


def _render_progress_card(
    frame_idx: int,
    rounds: int,
    done: int,
    ok: int,
    redeemed: int,
    waitlist: int,
    failed: int,
    elapsed: int,
    invite_code: str,
    parallel: bool,
) -> str:
    spinners = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
    sp = spinners[frame_idx % len(spinners)]
    total = max(1, rounds)
    pct = min(100, int((done * 100) / total))
    filled = min(10, int((done * 10) / total))
    bar = "▓" * filled + "░" * (10 - filled)
    code_lbl = invite_code or "-"
    return (
        f"{sp} Sedang mengisi token Muse...\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"🎟 Kode: {code_lbl}\n"
        f"{bar} {done}/{rounds} ({pct}%)\n\n"
        f"✅ Berhasil masuk: {ok}B\n"
        f"❌ Gagal: {failed}\n"
        f"⏱ Waktu: {elapsed} detik"
    )


def progress_card_keyboard() -> dict:
    return {
        "inline_keyboard": [
            [{"text": "⛔ Batalkan Proses", "callback_data": "cancel_job"}],
            [{"text": "🏠 Menu Utama", "callback_data": "menu"}],
        ]
    }


def start_registration_job(chat_id: int, rounds: int, target_url: str, invite_code: str, state: dict) -> tuple[bool, str]:
    job_id = f"tg_{int(time.time())}"
    with JOB_LOCK:
        if JOB_INFO["running"]:
            return False, "⚠️ Masih ada proses yang sedang berjalan. Cek di menu 📊 Status Proses."
        JOB_INFO["running"] = True
        JOB_INFO["cancelled"] = False
        JOB_INFO["started_at"] = time.time()
        JOB_INFO["target_url"] = target_url or DEFAULT_TARGET
        JOB_INFO["invite_code"] = invite_code
        JOB_INFO["rounds"] = rounds
        JOB_INFO["done"] = 0
        JOB_INFO["ok"] = 0
        JOB_INFO["redeemed"] = 0
        JOB_INFO["waitlist"] = 0
        JOB_INFO["failed"] = 0
        JOB_INFO["chat_id"] = chat_id
        JOB_INFO["proc"] = None

    SHOTS.mkdir(parents=True, exist_ok=True)
    log_path = SHOTS / f"{job_id}_r1.log"
    JOB_INFO["log_path"] = str(log_path)

    is_parallel = bool(state.get("parallel", True))
    progress_msg_id: int | None = None
    try:
        sent = send_msg(
            chat_id,
            _render_progress_card(0, rounds, 0, 0, 0, 0, 0, 0, invite_code, is_parallel),
            reply_markup=progress_card_keyboard(),
        )
        progress_msg_id = sent.get("result", {}).get("message_id")
    except Exception:
        progress_msg_id = None

    stop_anim = threading.Event()
    last_push = [0.0]

    def _push_progress(frame_idx: int, force: bool = False) -> None:
        if not progress_msg_id:
            return
        now = time.time()
        if not force and (now - last_push[0]) < 2.2:
            return
        last_push[0] = now
        with JOB_LOCK:
            done = JOB_INFO.get("done", 0)
            ok = JOB_INFO.get("ok", 0)
            red = JOB_INFO.get("redeemed", 0)
            wl = JOB_INFO.get("waitlist", 0)
            fail = JOB_INFO.get("failed", 0)
            elapsed = int(now - JOB_INFO["started_at"])
        txt = _render_progress_card(frame_idx, rounds, done, ok, red, wl, fail, elapsed, invite_code, is_parallel)
        try:
            edit_msg(chat_id, progress_msg_id, txt, reply_markup=progress_card_keyboard())
        except Exception:
            pass

    def _anim_loop() -> None:
        frame = 1
        while not stop_anim.wait(2.8):
            _push_progress(frame, force=True)
            frame += 1

    def _worker() -> None:
        summary = {"ok": 0, "waitlist": 0, "failed": rounds, "redeemed": 0}
        err_msg = ""
        if progress_msg_id:
            threading.Thread(target=_anim_loop, daemon=True).start()

        try:
            conc = int(state.get("concurrency", 4))
            env_max_conc = os.environ.get("MAX_CONCURRENCY")
            if env_max_conc and env_max_conc.isascii() and env_max_conc.isdigit():
                conc = max(1, min(conc, int(env_max_conc)))
            else:
                conc = max(1, conc)

            country_val = state.get("country", "auto")
            cmd = [
                sys.executable, "-u", str(BASE / "run_hk.py"),
                "--times", str(rounds),
                "--country", country_val,
                "--concurrency", str(conc),
                "--job-id", job_id,
                "--json-progress",
                "--target-url", target_url or DEFAULT_TARGET,
            ]
            if is_parallel:
                cmd.append("--par")
            if bool(state.get("headless", True)):
                cmd.append("--headless")
            if invite_code:
                cmd.extend(["--invite-code", invite_code])

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                cwd=str(BASE)
            )
            with JOB_LOCK:
                JOB_INFO["proc"] = proc

            if proc.stdout:
                for line in proc.stdout:
                    line_s = line.strip()
                    if line_s.startswith("@@PROGRESS "):
                        try:
                            pdata = json.loads(line_s[11:])
                            with JOB_LOCK:
                                JOB_INFO["done"] = pdata.get("done", JOB_INFO["done"])
                                JOB_INFO["ok"] = pdata.get("ok", JOB_INFO["ok"])
                                JOB_INFO["redeemed"] = pdata.get("redeemed", JOB_INFO["redeemed"])
                                JOB_INFO["waitlist"] = pdata.get("waitlist", JOB_INFO["waitlist"])
                                JOB_INFO["failed"] = pdata.get("failed", JOB_INFO["failed"])
                            _push_progress(JOB_INFO["done"], force=True)
                        except Exception:
                            pass
                    elif line_s.startswith("@@SUMMARY "):
                        try:
                            summary = json.loads(line_s[10:])
                        except Exception:
                            pass
                    else:
                        # Append raw output to log file
                        try:
                            with open(log_path, "a", encoding="utf-8") as lf:
                                lf.write(line_s + "\n")
                        except Exception:
                            pass

            proc.wait()
            ok_cnt = summary.get("ok", 0)
            has_rate_limit = False
            # Periksa apakah ada hasil atau log yang menyebutkan rate_limit / you can't create a new account
            for r_item in summary.get("results", []):
                if r_item.get("status") == "rate_limited" or "rate-limit" in str(r_item.get("error", "")).lower():
                    has_rate_limit = True
                    break
            if os.path.exists(log_path):
                try:
                    with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
                        log_content = lf.read()
                        if "you can't create a new account right now" in log_content.lower() or "rate-limit" in log_content.lower():
                            has_rate_limit = True
                except Exception:
                    pass

            if has_rate_limit:
                err_msg = "Server Meta membatasi pembuatan akun dari IP proxy ini saat ini. Tunggu beberapa saat atau ganti proxy."
            elif proc.returncode != 0 and ok_cnt == 0:
                log_tail = ""
                if os.path.exists(log_path):
                    try:
                        with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
                            lines_l = lf.readlines()
                            for l in reversed(lines_l):
                                l_s = l.strip()
                                if "RuntimeError:" in l_s or "Error:" in l_s or "CDP" in l_s or "failed" in l_s.lower():
                                    log_tail = l_s
                                    break
                            if not log_tail and lines_l:
                                log_tail = lines_l[-1].strip()
                    except Exception:
                        pass
                err_msg = f"Proses keluar dengan kode {proc.returncode}"
                if log_tail:
                    err_msg += f": {log_tail[:120]}"
        except Exception as e:
            err_msg = str(e)
        finally:
            stop_anim.set()
            with JOB_LOCK:
                JOB_INFO["running"] = False
                JOB_INFO["proc"] = None

        with JOB_LOCK:
            was_cancelled = JOB_INFO.get("cancelled", False)

        new_ready_map = {}
        new_wl_map = {}
        for c_code in ("direct", "us", "sg", "au", "kr", "hk"):
            try:
                r_list, w_list = muse_store.by_job(job_id, country=c_code)
                for acc in r_list:
                    em = acc.get("email")
                    if em:
                        new_ready_map[em] = acc
                for acc in w_list:
                    em = acc.get("email")
                    if em:
                        new_wl_map[em] = acc
            except Exception:
                pass
        new_ready = list(new_ready_map.values())
        new_wl = list(new_wl_map.values())
        elapsed = int(time.time() - JOB_INFO["started_at"])
        if was_cancelled:
            lines = [
                "⛔ Proses dibatalkan.",
                "━━━━━━━━━━━━━━━━",
                f"⏱ Waktu: {elapsed} detik",
            ]
        else:
            lines = [
                "🎉 Selesai!",
                "━━━━━━━━━━━━━━━━",
                f"⏱ Waktu: {elapsed} detik",
            ]
        if invite_code:
            lines.append(f"🎟 Kode: {invite_code}")
        lines.append(f"✅ Berhasil masuk: {summary.get('ok', len(new_ready))} | ❌ Gagal: {summary.get('failed', 0)}")
        if err_msg:
            lines.append(f"⚠️ Catatan: {err_msg[:180]}")
        for acc in new_ready[:10]:
            lines.append(f"\n• {acc.get('email')} | OTP: {acc.get('code', '-')}")
        if len(new_ready) > 10:
            lines.append(f"\n...dan {len(new_ready) - 10} akun lainnya.")

        final_text = "\n".join(lines)[:3800]
        try:
            if progress_msg_id:
                edit_msg(chat_id, progress_msg_id, final_text, reply_markup=main_menu_keyboard())
            else:
                send_msg(chat_id, final_text, reply_markup=main_menu_keyboard())
        except Exception as e:
            print(f"[bot] gagal kirim notifikasi selesai: {e}", flush=True)

    threading.Thread(target=_worker, daemon=True).start()
    return True, (
        f"🚀 Mulai proses di belakang layar!\n"
        f"🔁 Mode Cepat: {'Aktif' if is_parallel else 'Nonaktif'}\n"
        f"🎟 Kode: {invite_code or '(default)'}\n"
        f"🕶 Latar Belakang: {'Aktif' if state.get('headless', True) else 'Nonaktif'}"
    )


def handle_message(msg: dict, state: dict) -> None:
    chat_id = msg.get("chat", {}).get("id")
    user_id = msg.get("from", {}).get("id")
    text = (msg.get("text") or "").strip()
    if chat_id is None or not text:
        return

    if not is_authorized(user_id):
        send_msg(chat_id, "⛔ Maaf, bot ini hanya untuk pemilik.")
        return

    if text.startswith("/start") or text.startswith("/menu"):
        AWAITING_INVITE.discard(chat_id)
        AWAITING_CUSTOM_QTY.pop(chat_id, None)
        send_msg(chat_id, main_menu_text(state), reply_markup=main_menu_keyboard())
        return

    if text.startswith("/status"):
        send_msg(chat_id, build_status_text(), reply_markup=back_menu_keyboard())
        return

    if text.startswith("/otp"):
        send_msg(chat_id, build_otp_text(), reply_markup=back_menu_keyboard())
        return

    # Alur Custom Quantity
    with STATE_LOCK:
        if chat_id in AWAITING_CUSTOM_QTY:
            if text.isascii() and text.isdigit():
                qty = int(text)
                if 1 <= qty <= 31:
                    code, target_url = AWAITING_CUSTOM_QTY.pop(chat_id)
                    state["last_invite_code"] = code
                    state["last_target_url"] = target_url
                    save_state(state)
                    ok, info = start_registration_job(chat_id, qty, target_url, code, state)
                    send_msg(chat_id, info, reply_markup=back_menu_keyboard())
                    return
            send_msg(chat_id, "Masukkan angka antara 1 sampai 31 ya.", reply_markup=back_menu_keyboard())
            return

    # User mengirim kode pendek 6 digit atau URL undangan muse.ai
    with STATE_LOCK:
        code, target_url = parse_invite_input(text)
        if code and target_url:
            AWAITING_INVITE.discard(chat_id)
            AWAITING_CUSTOM_QTY.pop(chat_id, None)
            state["last_invite_code"] = code
            state["last_target_url"] = target_url
            save_state(state)
            send_msg(
                chat_id,
                f"🎟 Kode undangan siap!\n"
                f"━━━━━━━━━━━━━━━━\n"
                f"🔑 Kode: {code}\n"
                f"🎯 Target: {target_url}\n\n"
                "Pilih jumlah token:",
                reply_markup=invite_confirm_keyboard(),
            )
            return

    with STATE_LOCK:
        if chat_id in AWAITING_INVITE:
            send_msg(
                chat_id,
                "Format kode belum sesuai. Ketik kode undangan atau link lengkapnya ya.",
                reply_markup=back_menu_keyboard(),
            )
            return

    send_msg(chat_id, main_menu_text(state), reply_markup=main_menu_keyboard())


def handle_callback(cb: dict, state: dict) -> None:
    cb_id = cb.get("id", "")
    data = cb.get("data", "")
    msg = cb.get("message") or {}
    chat_id = msg.get("chat", {}).get("id")
    message_id = msg.get("message_id")
    user_id = cb.get("from", {}).get("id")
    if chat_id is None or message_id is None:
        answer_cb(cb_id)
        return

    if not is_authorized(user_id):
        answer_cb(cb_id, "⛔ Akses ditolak")
        return

    if data == "menu":
        AWAITING_INVITE.discard(chat_id)
        AWAITING_CUSTOM_QTY.pop(chat_id, None)
        answer_cb(cb_id)
        edit_msg(chat_id, message_id, main_menu_text(state), reply_markup=main_menu_keyboard())
        return

    if data == "invite":
        AWAITING_INVITE.add(chat_id)
        AWAITING_CUSTOM_QTY.pop(chat_id, None)
        answer_cb(cb_id, "Silakan kirim kode undangan")
        edit_msg(
            chat_id,
            message_id,
            "🎟 Masukkan Kode Undangan\n"
            "━━━━━━━━━━━━━━━━\n"
            "Silakan ketik kode pendek atau link undangan lengkap Anda:",
            reply_markup=back_menu_keyboard(),
        )
        return

    if data == "custom_qty":
        code = state.get("last_invite_code", "")
        target = state.get("last_target_url", DEFAULT_TARGET)
        if not code:
            answer_cb(cb_id, "Masukkan kode undangan dulu ya")
            return
        AWAITING_CUSTOM_QTY[chat_id] = (code, target)
        answer_cb(cb_id, "Ketik jumlah...")
        edit_msg(
            chat_id,
            message_id,
            "✏️ Jumlah Lain\n"
            "━━━━━━━━━━━━━━━━\n"
            "Ketik jumlah yang diinginkan (angka 1 sampai 31), contoh: 7",
            reply_markup=back_menu_keyboard(),
        )
        return

    if data == "run_default":
        answer_cb(cb_id, "Memulai...")
        ok, info = start_registration_job(chat_id, int(state.get("rounds", 1)), DEFAULT_TARGET, "", state)
        edit_msg(chat_id, message_id, info, reply_markup=back_menu_keyboard())
        return

    if data.startswith("run_invite_"):
        try:
            rounds = int(data.split("_")[-1])
        except ValueError:
            rounds = 1
        rounds = max(1, min(31, rounds))
        code = state.get("last_invite_code", "")
        target = state.get("last_target_url") or DEFAULT_TARGET
        answer_cb(cb_id, f"Menjalankan {rounds}B ({rounds} ronde)...")
        ok, info = start_registration_job(chat_id, rounds, target, code, state)
        edit_msg(chat_id, message_id, info, reply_markup=back_menu_keyboard())
        return

    if data == "status":
        answer_cb(cb_id)
        edit_msg(chat_id, message_id, build_status_text(), reply_markup=status_keyboard())
        return

    if data == "cancel_job":
        with JOB_LOCK:
            running = JOB_INFO.get("running", False)
            proc = JOB_INFO.get("proc")
            JOB_INFO["cancelled"] = True
        if running and proc:
            try:
                proc.terminate()
            except Exception:
                pass
            with JOB_LOCK:
                JOB_INFO["running"] = False
                JOB_INFO["proc"] = None
            answer_cb(cb_id, "Proses dibatalkan.")
            edit_msg(chat_id, message_id, "⛔ Proses registrasi berhasil dibatalkan.", reply_markup=back_menu_keyboard())
        else:
            answer_cb(cb_id, "Tidak ada proses aktif.")
            edit_msg(chat_id, message_id, build_status_text(), reply_markup=status_keyboard())
        return

    if data == "orders":
        answer_cb(cb_id)
        edit_msg(chat_id, message_id, build_orders_text(), reply_markup=back_menu_keyboard())
        return

    if data == "otp":
        answer_cb(cb_id, "Cek OTP...")
        edit_msg(chat_id, message_id, build_otp_text(), reply_markup=back_menu_keyboard())
        return

    if data == "settings":
        answer_cb(cb_id)
        edit_msg(chat_id, message_id, "⚙️ Pengaturan MuseChiper Bot\n━━━━━━━━━━━━━━━━\nKetuk tombol untuk mengubah:", reply_markup=settings_keyboard(state))
        return

    if data == "country_menu":
        answer_cb(cb_id)
        edit_msg(chat_id, message_id, "🌍 Pilih Jalur Negara / Auto\n━━━━━━━━━━━━━━━━\nPilih wilayah atau rotasi otomatis:", reply_markup=country_keyboard(state))
        return

    if data.startswith("set_country:"):
        val = data.split(":")[-1].strip().lower()
        if val in ("auto", "direct", "us", "sg", "au", "kr", "hk"):
            with STATE_LOCK:
                state["country"] = val
                save_state(state)
            answer_cb(cb_id, f"Jalur diubah ke: {COUNTRY_LABELS.get(val, val.upper())}")
        else:
            answer_cb(cb_id, "Negara tidak valid")
        edit_msg(chat_id, message_id, "🌍 Pilih Jalur Negara / Auto\n━━━━━━━━━━━━━━━━\nPilih wilayah atau rotasi otomatis:", reply_markup=country_keyboard(state))
        return

    if data == "set_rounds":
        cur = int(state.get("rounds", 1))
        idx = TIER_COUNTS.index(cur) if cur in TIER_COUNTS else -1
        state["rounds"] = TIER_COUNTS[(idx + 1) % len(TIER_COUNTS)]
        save_state(state)
        answer_cb(cb_id, f"Ronde: {state['rounds']}B")
        edit_msg(chat_id, message_id, "⚙️ Pengaturan MuseChiper Bot\n━━━━━━━━━━━━━━━━\nKetuk tombol untuk mengubah:", reply_markup=settings_keyboard(state))
        return

    if data == "set_parallel":
        state["parallel"] = not bool(state.get("parallel", False))
        save_state(state)
        answer_cb(cb_id, "Mode Cepat: Aktif" if state["parallel"] else "Mode Cepat: Nonaktif")
        edit_msg(chat_id, message_id, "⚙️ Pengaturan MuseChiper Bot\n━━━━━━━━━━━━━━━━\nKetuk tombol untuk mengubah:", reply_markup=settings_keyboard(state))
        return

    if data == "set_headless":
        state["headless"] = not bool(state.get("headless", True))
        save_state(state)
        answer_cb(cb_id, "Belakang layar: ON" if state["headless"] else "Belakang layar: OFF")
        edit_msg(chat_id, message_id, "⚙️ Pengaturan MuseChiper Bot\n━━━━━━━━━━━━━━━━\nKetuk tombol untuk mengubah:", reply_markup=settings_keyboard(state))
        return

    answer_cb(cb_id)


def _safe_run(fn, *args) -> None:
    try:
        fn(*args)
    except Exception as e:
        print(f"[bot] worker error: {e}", flush=True)


def main() -> int:
    token = _bot_token()
    if not token:
        print("[ERROR] TELEGRAM_BOT_TOKEN belum diisi di .env", flush=True)
        return 1

    me = tg_call("getMe", timeout=15)
    bot_user = me.get("result", {}).get("username", "unknown")
    print(f"[bot] MuseChiper Telegram Bot aktif: @{bot_user}", flush=True)
    print(f"[bot] Akses: {'terbuka untuk siapa saja' if not _allowed_ids() else sorted(_allowed_ids())}", flush=True)
    print(f"[bot] Template undangan: {invite_template()}", flush=True)

    state = load_state()
    offset = 0
    while True:
        try:
            res = tg_call("getUpdates", {"offset": offset, "timeout": 25}, timeout=35, use_poll_conn=True)
            for upd in res.get("result") or []:
                offset = max(offset, int(upd["update_id"]) + 1)
                if "message" in upd:
                    _EXEC_POOL.submit(_safe_run, handle_message, upd["message"], state)
                elif "callback_query" in upd:
                    _EXEC_POOL.submit(_safe_run, handle_callback, upd["callback_query"], state)
        except KeyboardInterrupt:
            print("\n[bot] Dihentikan.", flush=True)
            return 0
        except Exception as e:
            print(f"[bot] warn: {e}", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    raise SystemExit(main())
