#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
muse_engine.py — Async warm-browser engine untuk registrasi & redeem muse.ai.

Keunggulan dibanding pipeline lama (run_new.py + muse_register.py subprocess):
  - 1–2 proses Chromium persisten + N isolated BrowserContext (hemat RAM ~10x, tanpa stagger 2s)
  - Fast fill (React native setter / .fill <0.3s), blokir font/media, polling DOM 400ms
  - 1 shared keep-alive OtpHub (1 koneksi untuk semua worker)
  - Penyimpanan aman race condition via muse_store (job_id tracking)
"""

from __future__ import annotations

import asyncio
import os
import random
import string
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Callable

from playwright.async_api import async_playwright

from common import SHOTS, chrome_path, load_env
import mail_watch
import muse_store
import run_new as _proc_launcher
from otp_hub import OtpHub

load_env()

GEO = {
    "hk": ("Asia/Hong_Kong", "zh-HK"),
    "jp": ("Asia/Tokyo", "ja-JP"),
    "tw": ("Asia/Taipei", "zh-TW"),
    "sg": ("Asia/Singapore", "en-SG"),
    "kr": ("Asia/Seoul", "ko-KR"),
    "us": ("America/New_York", "en-US"),
    "uk": ("Europe/London", "en-GB"),
    "mo": ("Asia/Macau", "zh-MO"),
    "au": ("Australia/Sydney", "en-AU"),
}

SUPPORTED_COUNTRIES = ("us", "sg", "au", "kr", "hk")

MONTHS = {
    "January": "01", "February": "02", "March": "03", "April": "04",
    "May": "05", "June": "06", "July": "07", "August": "08",
    "September": "09", "October": "10", "November": "11", "December": "12",
}

EMAIL_JS = """() => {
    const i = document.querySelector('input[placeholder*="Mobile number or email"]');
    const b = [...document.querySelectorAll('button')]
        .some(e => (e.innerText||'').trim() === 'Continue' && e.getBoundingClientRect().width > 0);
    return !!(i && b);
}"""

CODE_JS = """() => {
    const t = document.body ? document.body.innerText : '';
    const i = [...document.querySelectorAll('input')].find(e => e.getBoundingClientRect().width > 0 &&
        (/code/i.test(e.getAttribute('aria-label') || '') || /code/i.test(e.placeholder || '') || e.inputMode === 'numeric'));
    return (/Enter your code|6-digit/i.test(t) && !!i);
}"""

PROFILE_JS = """() => {
    const t = document.body ? document.body.innerText : '';
    const i = document.querySelector('input[aria-label="First name"], input[placeholder="First name"]');
    return /Finish creating your account/i.test(t) && !!i;
}"""

CAPTCHA_JS = """() => {
    for (const s of ['iframe[src*="challenges.cloudflare.com"]', 'iframe[src*="turnstile"]', '[class*="cf-turnstile"]']) {
        const el = document.querySelector(s);
        if (el) {
            const r = el.getBoundingClientRect();
            if (r.width > 40 && r.height > 20) return {x: r.x, y: r.y, w: r.width, h: r.height};
        }
    }
    return null;
}"""

SHIFTER_BASE = "https://shifter.io/cn/web-proxy"


def build_shifter_url(target: str, country: str) -> str:
    return f"{SHIFTER_BASE}/browse?url={urllib.parse.quote(target, safe='')}&country={country}"


def rand_email() -> str:
    domain = "@" + os.environ.get("MAIL_DOMAIN", "musechiper.my.id").strip()
    head = random.choice(string.ascii_lowercase) + "".join(
        random.choice(string.ascii_lowercase + string.digits) for _ in range(9)
    )
    return head + domain


def rand_identity() -> tuple[str, str, str, str, str]:
    first = random.choice([
        "Daniel", "Emily", "Michael", "Sarah", "James", "Olivia",
        "Ethan", "Chloe", "Ryan", "Grace", "Kevin", "Alice", "Noah", "Sophie",
    ])
    last = random.choice([
        "Hayes", "Carter", "Miller", "Bennett", "Collins", "Foster",
        "Reed", "Walker", "Brooks", "Turner", "Parker", "Bailey",
    ])
    month = random.choice([
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November",
    ])
    return first, last, month, str(random.randint(3, 27)), str(random.randint(1988, 2003))


def _parse_proxy_config(proxy_url: str, country: str = "") -> dict | None:
    raw = (proxy_url or "").strip()
    if not raw:
        return None
    try:
        session_id = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
        c_sub = (country or "us").strip().lower()
        if c_sub in ("auto", "direct", ""):
            c_sub = "us"
        formatted = raw.replace("{session}", session_id).replace("{country}", c_sub)
        if "://" not in formatted:
            formatted = "http://" + formatted
        parsed = urllib.parse.urlparse(formatted)
        if not parsed.hostname:
            return None
        server_url = f"{parsed.scheme}://{parsed.hostname}"
        if parsed.port:
            server_url += f":{parsed.port}"
        res = {"server": server_url}
        if parsed.username:
            res["username"] = urllib.parse.unquote(parsed.username)
        if parsed.password:
            res["password"] = urllib.parse.unquote(parsed.password)
        return res
    except Exception:
        return None


def _muse_frame(page):
    if any(k in page.url for k in ("muse.ai/", "localhost:", "127.0.0.1:")) and not any(k in page.url for k in ("shifter.io", "browse")):
        return page.main_frame
    return next((f for f in page.frames if "/service/" in f.url and "muse.ai" in f.url), None) or page.main_frame


async def _body_text(page) -> str:
    try:
        return await page.evaluate("() => (document.body ? document.body.innerText : '')")
    except Exception:
        return ""


async def _human_click(page, x: float, y: float) -> None:
    await page.mouse.move(x, y, steps=random.randint(8, 16))
    await page.wait_for_timeout(random.randint(60, 140))
    await page.mouse.down()
    await page.wait_for_timeout(random.randint(35, 90))
    await page.mouse.up()


async def _handle_gate(page, log_fn, timeout: float = 120.0) -> bool:
    t0 = time.time()
    clicked = 0
    reloaded = 0
    modal_seen_at = 0.0
    while time.time() - t0 < timeout:
        f = _muse_frame(page)
        if f:
            try:
                if await f.evaluate("() => !!(document.querySelector('input[placeholder*=\"Mobile number or email\"], input[placeholder*=\"電郵\"]'))"):
                    log_fn(f"Form login siap ({int(time.time() - t0)}s)")
                    return True
            except Exception:
                pass

        # 1. Cek frame Turnstile Cloudflare langsung
        cf_clicked = False
        for cf in page.frames:
            if "challenges.cloudflare.com" not in cf.url:
                continue
            for sel in ('input[type="checkbox"]', "label", "#challenge-stage", "body"):
                try:
                    el = cf.locator(sel).first
                    if await el.count() > 0:
                        b = await el.bounding_box()
                        if b and b["width"] > 0 and clicked < 5:
                            if not modal_seen_at:
                                modal_seen_at = time.time()
                                await page.wait_for_timeout(2000)
                            await _human_click(page, b["x"] + b["width"] * 0.5, b["y"] + b["height"] * 0.5)
                            clicked += 1
                            log_fn(f"Klik Turnstile iframe (#{clicked})")
                            cf_clicked = True
                            await page.wait_for_timeout(3000)
                            break
                except Exception:
                    pass
            if cf_clicked:
                break
        if cf_clicked:
            continue

        # 2. Fallback: popup verifikasi Shifter ("One quick check" / "完成验证")
        try:
            txt = await _body_text(page)
            if "One quick check" in txt or "完成验证" in txt or "安全验证" in txt or "Verify you" in txt:
                if not modal_seen_at:
                    modal_seen_at = time.time()
                    await page.wait_for_timeout(2500)
                # Cari posisi teks "Verify you" / "One quick check" agar koordinat klik selalu tepat
                tx, ty = 550.0, 350.0
                for anchor in ("Verify you", "One quick check", "完成验证"):
                    try:
                        aloc = page.get_by_text(anchor, exact=False).first
                        if await aloc.count() > 0:
                            ab = await aloc.bounding_box()
                            if ab:
                                tx = ab["x"] + 28 + random.uniform(-2, 2)
                                ty = ab["y"] + ab["height"] + 34 + random.uniform(-2, 2)
                                break
                    except Exception:
                        pass
                await _human_click(page, tx, ty)
                clicked += 1
                log_fn(f"Klik popup verifikasi ({int(tx)},{int(ty)}) (#{clicked})")
                await page.wait_for_timeout(7000)
                continue
        except Exception:
            pass

        box = None
        try:
            loc = page.get_by_text("请完成安全验证", exact=False).first
            if await loc.count() > 0 and await loc.is_visible():
                b = await loc.bounding_box()
                if b:
                    box = {"x": b["x"], "y": b["y"] + b["height"] + 16, "w": max(b["width"], 240), "h": 65}
        except Exception:
            pass
        if not box:
            try:
                box = await page.evaluate(CAPTCHA_JS)
            except Exception:
                pass

        if box and clicked < 5:
            if not modal_seen_at:
                modal_seen_at = time.time()
                await page.wait_for_timeout(2200)
            tx = box["x"] + 44 + random.uniform(-3, 3)
            ty = box["y"] + 34 + random.uniform(-3, 3)
            await _human_click(page, tx, ty)
            clicked += 1
            log_fn(f"Klik verifikasi Shifter (#{clicked})")
            await page.wait_for_timeout(3000)
            continue

        txt = await _body_text(page)
        if ("connection to the remote" in txt.lower() or "could not be established" in txt.lower()) and reloaded < 3:
            reloaded += 1
            log_fn(f"Proxy error, reload (#{reloaded})")
            try:
                await page.reload(wait_until="domcontentloaded", timeout=45000)
            except Exception:
                pass
            await page.wait_for_timeout(2500)
            continue

        await page.wait_for_timeout(500)
    log_fn("Timeout gate Shifter")
    return False


async def _wait_frame(page, js: str, label: str, log_fn, timeout: float = 90.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        f = _muse_frame(page)
        if f:
            try:
                if await f.evaluate(js):
                    log_fn(f"[{label}] siap ({int(time.time() - t0)}s)")
                    return f
            except Exception:
                pass
        await page.wait_for_timeout(400)
    raise TimeoutError(f"[{label}] timeout ({timeout}s)")


async def _fill_fast(loc, text: str) -> bool:
    """Isi input React secara instan (<0.2s) tanpa ketik per-karakter."""
    try:
        await loc.scroll_into_view_if_needed(timeout=3000)
        await loc.fill(text, timeout=5000)
        if await loc.input_value() == text:
            return True
    except Exception:
        pass
    try:
        await loc.evaluate(
            """(el, val) => {
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                setter.call(el, val);
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
            }""",
            text,
        )
        return await loc.input_value() == text
    except Exception:
        return False


async def _pick_option(page, frame, combo, value: str) -> bool:
    for _ in range(3):
        try:
            await combo.scroll_into_view_if_needed(timeout=3000)
            await combo.click(force=True)
            await page.wait_for_timeout(200)
            opt = frame.locator(f'[role="option"]:has-text("{value}")').first
            for _ in range(20):
                if await opt.count() > 0:
                    await opt.scroll_into_view_if_needed(timeout=2000)
                    await opt.click(force=True)
                    await page.wait_for_timeout(120)
                    return True
                await page.keyboard.press("PageDown")
                await page.wait_for_timeout(120)
            await page.keyboard.type(value, delay=30)
            await page.keyboard.press("Enter")
            return True
        except Exception:
            await page.keyboard.press("Escape")
    return False


async def _read_combos(frame) -> list[str | None]:
    return await frame.evaluate("""() => ['Month','Day','Year'].map(a => {
        const e = document.querySelector(`[aria-label="${a}"]`);
        return e ? (e.innerText || '').trim() : null;
    })""")


async def _classify_landing(page) -> tuple[str, str]:
    f = _muse_frame(page)
    t = ""
    url = ""
    if f:
        url = urllib.parse.unquote(f.url)
        try:
            t = await f.evaluate("() => (document.body ? document.body.innerText : '')")
        except Exception:
            pass
    if not t:
        t = await _body_text(page)
    low = t.lower()
    if "join the waitlist" in low or "isn’t available in your country" in low or "isn't available in your country" in low:
        return "waitlist", t[:200]
    if ("access/disclosure" in url or "get started with muse" in low or "your personal ai agent" in low or "hey " in low) and "join the waitlist" not in low:
        return "ready", t[:200]
    if "continue with email" in low or "mobile number or email" in low or "log in or create an account" in low:
        return "login", t[:200]
    return "unknown", t[:200]


async def _click_shifter_back(page) -> bool:
    btn = page.locator('button[aria-label="后退"]').first
    if await btn.count() == 0:
        return False
    try:
        if await btn.is_disabled():
            return False
    except Exception:
        pass
    await btn.click()
    return True


async def _ensure_landed(page, log_fn, timeout: float = 90.0, job_id: str = "default", round_idx: int = 1, is_direct: bool = False) -> str:
    t0 = time.time()
    back_clicked = 0
    while time.time() - t0 < timeout:
        state, page_text = await _classify_landing(page)
        if state in ("ready", "waitlist"):
            return state

        # Cek fail-fast rate-limit Meta di frame muse/utama ataupun callback
        combined_txt = page_text.lower()
        for fr in page.frames:
            try:
                combined_txt += " " + (await fr.evaluate("() => (document.body ? document.body.innerText : '')")).lower()
            except Exception:
                pass

        if "you can't create a new account right now" in combined_txt:
            log_fn("Ditolak server Meta: You can't create a new account right now (IP/proxy sedang dibatasi)")
            try:
                os.makedirs("shots", exist_ok=True)
                await page.screenshot(path=f"shots/debug_landing_{job_id}_{round_idx}.png")
            except Exception:
                pass
            return "rate_limited"

        if not is_direct:
            callback = next((fr for fr in page.frames if "auth.meta.com" in fr.url), None)
            if callback:
                txt = ""
                try:
                    txt = await callback.evaluate("() => (document.body ? document.body.innerText : '')")
                except Exception:
                    pass
                if ("something went wrong" in txt.lower() or "sorry" in txt.lower()) and back_clicked < 2:
                    if "you can't create a new account right now" not in txt.lower():
                        if await _click_shifter_back(page):
                            back_clicked += 1
                            log_fn("OIDC callback error -> klik kembali")
                            await page.wait_for_timeout(4500)
                            continue

            if time.time() - t0 > 30 and back_clicked < 2:
                if await _click_shifter_back(page):
                    back_clicked += 1
                    log_fn("Landing tertahan >30s -> klik kembali")
                    await page.wait_for_timeout(4500)
                    continue
        await page.wait_for_timeout(1200)

    # End / Timeout diagnostics (hanya simpan 1 screenshot debug jika benar-benar unknown di akhir timeout)
    urls = [fr.url for fr in page.frames]
    txt_sample = ""
    try:
        f_main = _muse_frame(page) or page
        txt_sample = await f_main.evaluate("() => (document.body ? document.body.innerText : '')")
    except Exception:
        pass
    log_fn(f"[DIAG END] URLs: {urls}")
    log_fn(f"[DIAG END] Text sample (300ch): {txt_sample[:300]!r}")
    try:
        os.makedirs("shots", exist_ok=True)
        await page.screenshot(path=f"shots/debug_landing_{job_id}_{round_idx}.png")
        log_fn(f"[DIAG END] Screenshot tersimpan: shots/debug_landing_{job_id}_{round_idx}.png")
    except Exception as e:
        log_fn(f"[DIAG END] Gagal ambil screenshot: {e}")

    return "unknown"


async def _redeem_invite_code(page, invite_code: str, log_fn, timeout: float = 75.0) -> bool:
    code = (invite_code or "").strip()
    if not code:
        return False
    log_fn(f"[redeem] Mulai redeem kode: {code}")
    t0 = time.time()

    # 1. Lewati halaman disclosure jika masih tampil
    while time.time() - t0 < 30:
        f = _muse_frame(page) or page
        try:
            txt = await f.evaluate("() => (document.body ? document.body.innerText : '')")
        except Exception:
            txt = ""
        if "Get started with Muse" in txt:
            try:
                await f.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            except Exception:
                pass
            clicked = False
            for label in ("Continue", "Get started", "I agree", "Agree", "Accept", "Next"):
                try:
                    btn = f.locator(f'button:has-text("{label}")').first
                    if await btn.count() > 0 and await btn.is_visible():
                        await btn.click(force=True)
                        log_fn(f"[redeem] Klik disclosure: {label}")
                        clicked = True
                        await page.wait_for_timeout(2500)
                        break
                except Exception:
                    pass
            if not clicked:
                await page.wait_for_timeout(1000)
            continue
        break

    # 2. Buka Settings (klik sekali) -> popup Settings -> Redeem invite code
    opened = False
    settings_clicked = False
    while time.time() - t0 < timeout:
        f = _muse_frame(page) or page
        try:
            rcell = f.locator('[data-slot="list-cell"]:has-text("Redeem invite code"), [role="button"]:has-text("Redeem invite code")').first
            if await rcell.count() > 0:
                await rcell.scroll_into_view_if_needed(timeout=2000)
                opened = True
                break
        except Exception:
            pass

        if not settings_clicked:
            for sel in ('button[aria-label="Settings"]', 'button[aria-label*="Setting" i]', '[role="button"][aria-label*="Setting" i]'):
                try:
                    loc = f.locator(sel).first
                    if await loc.count() > 0 and await loc.is_visible():
                        await loc.click(force=True)
                        settings_clicked = True
                        log_fn(f"[redeem] Klik Settings ({sel})")
                        await page.wait_for_timeout(1000)
                        break
                except Exception:
                    pass
        else:
            try:
                pop = f.locator('[role="menuitem"]:has-text("Settings"), [data-slot="list-cell"]:has-text("Settings")').first
                if await pop.count() > 0 and await pop.is_visible():
                    await pop.click(force=True)
                    log_fn("[redeem] Klik popup Settings")
                    await page.wait_for_timeout(1200)
                    continue
            except Exception:
                pass
            try:
                gen = f.locator('button:has-text("General"), [role="button"]:has-text("General")').first
                if await gen.count() > 0 and await gen.is_visible():
                    await gen.click(force=True)
                    await page.wait_for_timeout(800)
            except Exception:
                pass
        await page.wait_for_timeout(600)

    if not opened:
        log_fn("[redeem] ERROR: Menu 'Redeem invite code' tidak ditemukan")
        return False

    f = _muse_frame(page) or page
    try:
        rcell = f.locator('[data-slot="list-cell"]:has-text("Redeem invite code"), [role="button"]:has-text("Redeem invite code")').first
        await rcell.click(force=True)
        await page.wait_for_timeout(1000)
    except Exception as e:
        log_fn(f"[redeem] ERROR klik cell: {e}")
        return False

    inp = None
    for sel in (
        'input[placeholder*="code" i]',
        'input[aria-label*="code" i]',
        'input[placeholder*="invite" i]',
        '[role="dialog"] input',
        'input[type="text"]',
    ):
        try:
            cand = f.locator(sel).first
            if await cand.count() > 0 and await cand.is_visible():
                inp = cand
                break
        except Exception:
            pass
    if inp is None:
        log_fn("[redeem] ERROR: Input kode tidak ditemukan")
        return False

    await _fill_fast(inp, code)
    await page.wait_for_timeout(300)

    submitted = False
    for label in ("Confirm", "Redeem", "Apply", "Submit", "Continue"):
        try:
            btn = f.locator(f'button:has-text("{label}")').last
            if await btn.count() > 0 and await btn.is_visible() and await btn.is_enabled():
                await btn.click(force=True)
                log_fn(f"[redeem] Klik submit: {label}")
                submitted = True
                break
        except Exception:
            pass
    if not submitted:
        await inp.press("Enter")
        submitted = True

    await page.wait_for_timeout(2500)
    try:
        after_txt = await f.evaluate("() => (document.body ? document.body.innerText : '')")
        for line in after_txt.splitlines():
            if any(k in line.lower() for k in ("redeem", "success", "applied", "invalid", "expired", "already")):
                log_fn(f"[redeem] {line.strip()[:100]}")
    except Exception:
        pass
    return submitted


async def _run_one_round(
    idx: int,
    browser,
    otp_hub: OtpHub,
    country: str,
    target_url: str,
    invite_code: str,
    job_id: str,
    log_path: Path,
    proxy_url: str = "",
) -> dict:
    tz, locale = GEO.get(country.lower(), ("Asia/Hong_Kong", "zh-HK"))
    email = rand_email()
    first, last, month, day, year = rand_identity()
    lines: list[str] = []

    def log_fn(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] [R{idx}] {msg}"
        lines.append(line)
        print(line, flush=True)

    log_fn(f"Start {email} | {first} {last} | {month} {day}, {year}")
    pcfg = _parse_proxy_config(proxy_url, country)
    ctx_kwargs = {
        "timezone_id": tz,
        "locale": "en-US",
        "viewport": {"width": 1366, "height": 860},
        "ignore_https_errors": True,
    }
    if pcfg:
        ctx_kwargs["proxy"] = pcfg
        log_fn(f"Menggunakan Custom Proxy: {pcfg['server']}")

    context = await browser.new_context(**ctx_kwargs)

    is_direct = (country.lower() == "direct") or bool(pcfg)

    if bool(pcfg):
        async def _block_assets(route):
            try:
                if route.request.resource_type in ("image", "media", "font"):
                    await route.abort()
                else:
                    await route.continue_()
            except Exception:
                pass
        await context.route("**/*", _block_assets)
        log_fn("Route blocker aktif: Memblokir resource image, media, font untuk hemat kuota proxy.")

    page = await context.new_page()
    page.set_default_timeout(45000)

    status = "failed"
    code = ""
    redeemed = False
    page_text = ""

    try:
        if is_direct:
            url = target_url or "https://muse.ai/"
            log_fn(f"Membuka direct URL (tanpa Shifter): {url}")
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        else:
            url = build_shifter_url(target_url or "https://muse.ai/", country)
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)

            if not await _handle_gate(page, log_fn, timeout=120.0):
                try:
                    await page.screenshot(path=str(SHOTS / f"debug_gate_{idx}.png"))
                    log_fn(f"URL={page.url} | TXT={(await _body_text(page))[:200]!r}")
                except Exception:
                    pass
                status = "gate_failed"
                return {"email": email, "status": status, "rc": 8}

        frame = await _wait_frame(page, EMAIL_JS, "email-form", log_fn, timeout=90.0)
        inp = frame.locator('input[placeholder*="Mobile number or email"]').first

        # 1. Tunggu 600ms setelah email-form siap agar React selesai hidrasi
        await page.wait_for_timeout(600)

        since_ms = int(time.time() * 1000) - 5000

        # 2. Buat loop retry submit maksimal 3 kali
        success_submit = False
        for attempt in range(3):
            # Pastikan input tidak kosong / re-fill jika perlu
            try:
                val = await inp.input_value()
            except Exception:
                val = ""
            if val != email:
                await inp.click()
                try:
                    await inp.fill("")
                except Exception:
                    pass
                await inp.type(email, delay=12)
                await page.wait_for_timeout(400)

            # Tunggu tombol Continue aktif
            for _ in range(15):
                dis = await frame.evaluate("""() => {
                    const b = [...document.querySelectorAll('button')].find(e => (e.innerText||'').trim() === 'Continue');
                    return !b || b.disabled || b.getAttribute('aria-disabled') === 'true';
                }""")
                if not dis:
                    break
                await page.wait_for_timeout(300)

            # Klik Continue / 繼續
            try:
                cbtn = frame.locator('button:has-text("Continue"), button:has-text("繼續")').first
                if await cbtn.is_visible(timeout=2000):
                    await cbtn.click(force=True)
            except Exception:
                pass

            await page.wait_for_timeout(2000)

            cur_f = _muse_frame(page) or frame
            try:
                if bool(await cur_f.evaluate(CODE_JS)):
                    success_submit = True
                    break
            except Exception:
                pass

            # Coba tekan Enter juga jika belum sukses
            try:
                await inp.press("Enter")
            except Exception:
                pass
            await page.wait_for_timeout(1000)
            try:
                cur_f = _muse_frame(page) or frame
                if bool(await cur_f.evaluate(CODE_JS)):
                    success_submit = True
                    break
            except Exception:
                pass

        if not success_submit:
            # Biarkan lanjut ke _wait_frame(CODE_JS) di bawah agar error handler aslinya menangkap dan mengambil screenshot
            pass

        try:
            frame = await _wait_frame(page, CODE_JS, "code-form", log_fn, timeout=90.0)
        except Exception as _:
            try:
                sc_path = str(SHOTS / f"debug_codeform_{job_id}_{idx}.png")
                await page.screenshot(path=sc_path)
                body_txt = (await _body_text(page))[:300]
                log_fn(f"ERROR: [code-form] timeout. URL={page.url} | TXT={body_txt!r} | Shot={sc_path}")
            except Exception:
                pass
            raise
        if otp_hub.base_url:
            log_fn(f"Menunggu OTP via OtpHub -> {email}")
            code = await otp_hub.wait_otp(email, since_ms, timeout=150.0) or ""
        if not code:
            log_fn("ERROR: OTP timeout")
            status = "otp_timeout"
            return {"email": email, "status": status, "rc": 4}
        log_fn(f"OTP diterima: {code}")

        cinp = frame.locator('input[aria-label*="code" i], input[inputmode="numeric"]').first
        await _fill_fast(cinp, code)
        await page.wait_for_timeout(250)
        await frame.locator('button:has-text("Confirm")').first.click(force=True)

        frame = await _wait_frame(page, PROFILE_JS, "profile-form", log_fn, timeout=90.0)
        await page.wait_for_timeout(600)

        fn_inp = frame.locator('input[aria-label="First name"]').first
        ln_inp = frame.locator('input[aria-label="Last name"]').first

        for inp_el, val in ((fn_inp, first), (ln_inp, last)):
            try:
                curr_val = await inp_el.input_value()
                if curr_val != val:
                    await inp_el.click()
                    await inp_el.fill("")
                    await inp_el.type(val, delay=12)
            except Exception:
                try:
                    await _fill_fast(inp_el, val)
                except Exception:
                    pass

        want = {"Month": month, "Day": day, "Year": year}
        for _ in range(3):
            combos = frame.locator('[aria-label="Month"], [aria-label="Day"], [aria-label="Year"]')
            for k, cidx in (("Month", 0), ("Day", 1), ("Year", 2)):
                if cidx < await combos.count():
                    await _pick_option(page, frame, combos.nth(cidx), want[k])
            await page.wait_for_timeout(300)
            if await _read_combos(frame) == [month, day, year]:
                break

        conf = frame.locator('button:has-text("Confirm")').first

        # Polling conf.is_enabled() up to 5s (every 300ms)
        poll_start = time.time()
        while time.time() - poll_start < 5.0:
            if await conf.is_enabled():
                break
            # Refill if inputs cleared by hydration
            try:
                if (await fn_inp.input_value() != first) or (await ln_inp.input_value() != last):
                    await fn_inp.click()
                    await fn_inp.fill(first)
                    await ln_inp.click()
                    await ln_inp.fill(last)
            except Exception:
                pass
            await page.wait_for_timeout(300)

        if not await conf.is_enabled():
            combos_debug = await _read_combos(frame)
            log_fn(f"ERROR: profile_confirm_disabled combos={combos_debug}")
            status = "profile_confirm_disabled"
            return {"email": email, "status": status, "rc": 5}
        await conf.click()
        log_fn("Profil disubmit")

        await page.wait_for_timeout(2500)
        landed_res = await _ensure_landed(page, log_fn, timeout=90.0, job_id=job_id, round_idx=idx, is_direct=is_direct)
        if landed_res == "rate_limited":
            status = "rate_limited"
            err_msg = "Meta rate-limit: IP proxy ini sedang dibatasi untuk buat akun baru"
            log_fn(f"ERROR: {err_msg}")
            return {"email": email, "status": status, "error": err_msg, "rc": 7}

        state, page_text = await _classify_landing(page)
        log_fn(f"Landing: {state}")

        if state == "ready" and invite_code:
            redeemed = await _redeem_invite_code(page, invite_code, log_fn)

        if state in ("ready", "waitlist"):
            rec = {
                "email": email,
                "first": first,
                "last": last,
                "birthday": f"{year}-{MONTHS.get(month, '00')}-{int(day):02d}",
                "code": code,
                "country": country,
                "invite_code": invite_code or None,
                "invite_redeemed": redeemed if invite_code else None,
                "job_id": job_id,
                "status": "registered" if state == "ready" else state,
                "page": page_text[:80],
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            muse_store.record_account(rec, country=country, ready=(state == "ready"))
            status = rec["status"]
            return {"email": email, "status": status, "redeemed": redeemed, "rc": 0 if state == "ready" else 13}

        status = state
        err_msg = f"Landing status unknown: {state}"
        return {"email": email, "status": status, "error": err_msg, "rc": 6}
    except Exception as e:
        log_fn(f"ERROR: {e}")
        return {"email": email, "status": "error", "error": str(e), "rc": 1}
    finally:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except Exception:
            pass
        try:
            await context.close()
        except Exception:
            pass


async def run_batch(
    times: int = 1,
    country: str = "auto",
    parallel: bool = True,
    concurrency: int = 4,
    headless: bool = True,
    target_url: str = "https://muse.ai/",
    invite_code: str = "",
    job_id: str = "",
    proxy_url: str = "",
    on_round_done: Callable[[int, int, dict], None] | None = None,
) -> dict:
    """Jalankan batch registrasi memakai 1–2 warm Chromium + isolated contexts (mendukung auto rotasi 5 negara & rate-limit skip)."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    if not job_id:
        job_id = f"job_{int(time.time())}"
    if sys.platform.startswith("linux") and not headless and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        headless = True

    # Parse country pool
    raw_c = (country or "auto").strip().lower()
    if raw_c == "auto" or not raw_c:
        country_pool = list(SUPPORTED_COUNTRIES)
    elif raw_c == "direct":
        country_pool = ["direct"]
    elif "," in raw_c:
        country_pool = [c.strip() for c in raw_c.split(",") if c.strip() in GEO or c.strip() == "direct"]
        if not country_pool:
            country_pool = list(SUPPORTED_COUNTRIES)
    elif raw_c in GEO or raw_c == "direct":
        country_pool = [raw_c]
    else:
        country_pool = list(SUPPORTED_COUNTRIES)

    max_conc = 1 if not parallel else max(1, min(concurrency, times))
    num_browsers = 2 if (parallel and times >= 12 and max_conc >= 4) else 1

    low_mem = os.environ.get("LOW_MEM_MODE", "").strip().lower() in ("1", "true", "yes")
    env_max_conc = os.environ.get("MAX_CONCURRENCY")
    if env_max_conc and env_max_conc.isascii() and env_max_conc.isdigit():
        max_conc = max(1, min(max_conc, int(env_max_conc)))
    elif low_mem:
        max_conc = max(1, min(max_conc, 2))
    else:
        max_conc = max(1, max_conc)

    env_max_browsers = os.environ.get("MAX_BROWSERS")
    if env_max_browsers and env_max_browsers.isascii() and env_max_browsers.isdigit():
        num_browsers = max(1, min(num_browsers, int(env_max_browsers)))
    elif low_mem:
        num_browsers = 1
    else:
        num_browsers = max(1, num_browsers)

    otp_hub = OtpHub()
    sem = asyncio.Semaphore(max_conc)
    results: list[dict] = []
    rate_limited_countries: set[str] = set()
    country_lock = asyncio.Lock()

    print(
        f"[engine] job={job_id} times={times} pool={country_pool} conc={max_conc} browsers={num_browsers} "
        f"headless={headless} invite={invite_code or '-'}",
        flush=True,
    )

    async with async_playwright() as pw:
        browser_handles = {}
        launched_handles = []

        # Luncurkan max(1, min(times, num_browsers)) instance Chromium saja
        actual_browsers = max(1, min(times, num_browsers))
        launch_country = country_pool[0] if country_pool else "hk"
        for bi in range(actual_browsers):
            tag = f"{job_id}_b{bi+1}"
            prof, bproc, ws, _port = _proc_launcher.open_standalone(tag, launch_country, headless=headless)
            launched_handles.append((prof, bproc))
            b = await pw.chromium.connect_over_cdp(ws)
            browser_handles[bi] = b

        fallback_browser = list(browser_handles.values())[0] if browser_handles else None

        async def _guarded(idx: int) -> dict:
            await asyncio.sleep(((idx - 1) % max_conc) * 2.0)
            async with sem:
                async with country_lock:
                    available = [c for c in country_pool if c not in rate_limited_countries]
                    if not available:
                        rate_limited_countries.clear()
                        available = country_pool
                    chosen_country = available[(idx - 1) % len(available)]

                b = browser_handles.get((idx - 1) % len(browser_handles), fallback_browser) if browser_handles else None
                lp = SHOTS / f"{job_id}_r{idx}_{chosen_country}.log"

                print(f"[R{idx}] Mulai ({chosen_country.upper()})", flush=True)
                res = await _run_one_round(idx, b, otp_hub, chosen_country, target_url, invite_code, job_id, lp, proxy_url=proxy_url)
                res["country"] = chosen_country

                if res.get("status") == "rate_limited":
                    async with country_lock:
                        rate_limited_countries.add(chosen_country)
                        print(f"Negara {chosen_country.upper()} kena limit Meta -> ronde berikutnya pindah ke negara lain", flush=True)

                if on_round_done:
                    try:
                        on_round_done(idx, times, res)
                    except Exception:
                        pass
                return res

        try:
            tasks = [asyncio.create_task(_guarded(i + 1)) for i in range(times)]
            for fut in asyncio.as_completed(tasks):
                results.append(await fut)
        finally:
            otp_hub.close()
            for b in browser_handles.values():
                try:
                    await b.close()
                except Exception:
                    pass
            for prof, bproc in launched_handles:
                _proc_launcher.close_standalone(prof, bproc, keep=False)

    ok = sum(1 for r in results if r.get("rc") == 0)
    wl = sum(1 for r in results if r.get("rc") == 13)
    redeemed_cnt = sum(1 for r in results if r.get("redeemed"))
    summary = {
        "job_id": job_id,
        "total": times,
        "ok": ok,
        "waitlist": wl,
        "failed": times - ok - wl,
        "redeemed": redeemed_cnt,
        "results": results,
    }
    print(f"[engine] selesai job={job_id}: aktif={ok}/{times} waitlist={wl} redeemed={redeemed_cnt}", flush=True)
    return summary


def run_batch_sync(**kwargs) -> dict:
    return asyncio.run(run_batch(**kwargs))
