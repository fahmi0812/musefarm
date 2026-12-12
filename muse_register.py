#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
muse_register.py — 全自动跑一遍 muse.ai 注册（验证流程是否稳定）。

    python muse_register.py                      # 新 profile + 端口 9223
    python muse_register.py --profile .pw-profile2 --port 9223

流程：开代理 -> 过人机验证 -> 等 muse -> 填随机邮箱 -> 收邮箱验证码 ->
      填码 -> 填资料(姓名/生日) -> Confirm -> 点代理返回 -> 落到欢迎页 -> 截图

结果追加到 accounts.json。
"""

from __future__ import annotations
from common import chrome_path as _chrome_path, load_env, popen_detached_kwargs  # noqa: E402

load_env()


import os

import base64
import json
import random
import re
import string
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import unquote

from playwright.sync_api import sync_playwright

import mail_watch
from shifter_proxy import (
    build_url,
    captcha_rect,
    click_captcha,
    human_click,
    is_blocked,
    log,
    target_loaded,
    wait_captcha_ready,
)

CHROME = _chrome_path()
DOMAIN = "@" + os.environ.get("MAIL_DOMAIN", "example.com")
ACCOUNTS = Path("accounts.json")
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


def rand_email() -> str:
    head = random.choice(string.ascii_lowercase) + "".join(
        random.choice(string.ascii_lowercase + string.digits) for _ in range(9))
    return head + DOMAIN


def rand_identity():
    first = random.choice(["Daniel", "Emily", "Michael", "Sarah", "James", "Olivia",
                           "Ethan", "Chloe", "Ryan", "Grace", "Kevin", "Alice", "Noah", "Sophie"])
    last = random.choice(["Hayes", "Carter", "Miller", "Bennett", "Collins", "Foster",
                          "Reed", "Walker", "Brooks", "Turner", "Parker", "Bailey"])
    month = random.choice(["January", "February", "March", "April", "May", "June",
                           "July", "August", "September", "October", "November"])
    return first, last, month, str(random.randint(3, 27)), str(random.randint(1988, 2003))


def launch(profile: Path, port: int) -> None:
    profile.mkdir(parents=True, exist_ok=True)
    log(f"启动 Chrome: {profile} port={port}")
    subprocess.Popen(
        [CHROME, f"--user-data-dir={profile.resolve()}", f"--remote-debugging-port={port}",
         "--no-first-run", "--no-default-browser-check", "--start-maximized",
         "--lang=zh-CN", "about:blank"],
        **popen_detached_kwargs())
    t0 = time.time()
    while time.time() - t0 < 30:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1).read()
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("CDP 未就绪")


def muse_frame(page):
    return next((f for f in page.frames if "/service/" in f.url and "muse.ai" in f.url), None)


def wait_frame(page, js: str, label: str, timeout: int = 180):
    t0 = time.time()
    hits = 0
    while time.time() - t0 < timeout:
        f = muse_frame(page)
        if f:
            try:
                ok = f.evaluate(js)
            except Exception:
                ok = False
            if ok:
                hits += 1
                if hits >= 2:
                    log(f"[{label}] 就绪（{time.time()-t0:.0f}s）")
                    return f
            else:
                hits = 0
        page.wait_for_timeout(1500)
    raise TimeoutError(f"[{label}] 超时未出现")


def safe_fill(page, loc, text: str, tries: int = 3) -> bool:
    """一次性写入并校验。逐字输入会被页面的格式化逻辑打乱字符顺序。"""
    for attempt in range(tries):
        try:
            loc.click()
            page.wait_for_timeout(200)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.wait_for_timeout(150)
            loc.fill(text)
            page.wait_for_timeout(350)
            got = loc.input_value()
            if got == text:
                return True
            log(f"WARN 第{attempt+1}次写入不一致: {got!r}")
            # 兜底：原生 setter + input 事件
            try:
                loc.evaluate(
                    """(el, v) => {
                        const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        s.call(el, v);
                        el.dispatchEvent(new Event('input', {bubbles: true}));
                        el.dispatchEvent(new Event('change', {bubbles: true}));
                    }""", text)
                page.wait_for_timeout(300)
                if loc.input_value() == text:
                    log("setter 兜底成功")
                    return True
            except Exception:
                pass
        except Exception as e:
            log(f"写入异常: {e}")
    return False


def type_slow(page, loc, text: str, tries: int = 3) -> bool:
    """用真实键盘事件输入，并逐轮校验 React 是否真的收下了值。"""
    for attempt in range(tries):
        try:
            loc.click()
            page.wait_for_timeout(250)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.wait_for_timeout(150)
            page.keyboard.type(text, delay=random.randint(70, 130))
            page.wait_for_timeout(400)
            got = loc.input_value()
            if got == text:
                return True
            log(f"WARN 第{attempt+1}次输入不一致: {got!r}")
            # 兜底：直接派发 input 事件让 React 同步
            try:
                loc.evaluate(
                    """(el, v) => {
                        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        setter.call(el, v);
                        el.dispatchEvent(new Event('input', {bubbles: true}));
                        el.dispatchEvent(new Event('change', {bubbles: true}));
                    }""", text)
                page.wait_for_timeout(300)
                if loc.input_value() == text:
                    log("用 input 事件兜底成功")
                    return True
            except Exception:
                pass
        except Exception as e:
            log(f"输入异常: {e}")
    return False


def pick_option(page, frame, combo, value: str, scroll: bool = False) -> bool:
    """开下拉 -> 找精确选项点掉。scroll=True 时会在虚拟列表里滚动查找（年份用）。"""
    try:
        combo.click()
    except Exception:
        return False
    page.wait_for_timeout(300)

    js = """(v) => {
        const opts = [...document.querySelectorAll('[role="option"],[role="menuitem"],li')];
        const el = opts.find(e => (e.innerText || '').trim() === v);
        if (el) { el.scrollIntoView({block: 'center'}); el.click(); return 'clicked'; }
        const lb = [...document.querySelectorAll('[role="listbox"],div,ul')]
            .find(e => e.scrollHeight > e.clientHeight + 30 && e.querySelector('[role="option"]'));
        if (lb) { lb.scrollTop += Math.max(120, lb.clientHeight * 0.8); return 'scrolled'; }
        return 'none';
    }"""

    rounds = 30 if scroll else 3
    for _ in range(rounds):
        try:
            r = frame.evaluate(js, value)
        except Exception:
            r = "none"
        if r == "clicked":
            page.wait_for_timeout(300)
            return True
        page.wait_for_timeout(200)

    # 兜底：键盘 typeahead + 回车（结果交给调用方回读校验）
    try:
        page.keyboard.type(value, delay=80)
        page.wait_for_timeout(400)
        page.keyboard.press("Enter")
        page.wait_for_timeout(300)
        page.keyboard.press("Escape")
        return True
    except Exception:
        page.keyboard.press("Escape")
        return False


def read_combos(frame):
    return frame.evaluate("""() => ['Month','Day','Year'].map(a => {
        const e = document.querySelector(`[aria-label="${a}"]`);
        return e ? (e.innerText || '').trim() : null;
    })""")


def wait_code(email: str, timeout: int = 180) -> str | None:
    """Ambil OTP otomatis dari Web Temp-Mail API (jika WEB_MAIL_URL aktif) atau Gmail IMAP."""
    web_url = mail_watch.web_mail_url()
    if web_url:
        log(f"Menunggu OTP via Web Temp-Mail ({web_url}) -> {email} (maks {timeout}s)")
        t0_ms = int(time.time() * 1000) - 10_000
        t0 = time.time()
        last_err = ""
        while time.time() - t0 < timeout:
            try:
                res = mail_watch.web_fetch_otp(email, since_ms=t0_ms, base_url=web_url)
                if res.get("found") and res.get("otp"):
                    code = str(res["otp"]).strip()
                    log(f"OTP diterima: {code} ({(res.get('subject') or '')[:40]})")
                    return code
            except Exception as e:
                msg = f"{type(e).__name__}: {e}"[:120]
                if msg != last_err:
                    log(f"Web OTP API error: {msg}")
                    last_err = msg
            time.sleep(2.5)
        log("Timeout menunggu OTP via Web Temp-Mail")
        return None

    log(f"等验证码邮件 -> {email}（最多 {timeout}s）")
    conn = mail_watch.connect()
    conn.select("INBOX", readonly=True)
    t0 = time.time()
    last_err = ""
    while time.time() - t0 < timeout:
        uids = []
        try:
            typ, data = conn.search(None, "TO", f'"{email}"')
            uids = (data[0] or b"").split()[-6:]
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"[:120]
            if msg != last_err:
                log(f"IMAP 搜索异常: {msg}")
                last_err = msg
            # 连接可能坏了，重连一次
            try:
                conn.logout()
            except Exception:
                pass
            try:
                conn = mail_watch.connect()
                conn.select("INBOX", readonly=True)
            except Exception as e2:
                log(f"重连失败: {e2}")

        if not uids and time.time() - t0 > 30:
            # 兜底：直接扫最近 10 封按 To 匹配
            try:
                typ, data = conn.search(None, "ALL")
                uids = (data[0] or b"").split()[-10:]
            except Exception:
                uids = []

        for uid in reversed(uids):
            try:
                m = mail_watch.fetch(conn, uid)
            except Exception:
                continue
            to = (m.get("to") or "").lower()
            if email.lower() not in to:
                continue
            code = mail_watch.extract_code(m["body"])
            if code:
                conn.logout()
                log(f"收到验证码 {code}（{(m['subject'] or '')[:40]}）")
                return code
        time.sleep(3)
    conn.logout()
    log("收码超时")
    return None


def cdp_shot(page, path: Path) -> None:
    try:
        c = page.context.new_cdp_session(page)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(c.send("Page.captureScreenshot", {"format": "png"})["data"]))
        c.detach()
        log(f"截图 {path}")
    except Exception as e:
        log(f"截图失败 {e}")


def frame_url(page, needle: str):
    return next((f for f in page.frames if needle in unquote(f.url)), None)


def body_text(page) -> str:
    try:
        return page.inner_text("body") or ""
    except Exception:
        return ""


def click_back(page) -> bool:
    """只有返回键可用时才点。"""
    btn = page.locator('button[aria-label="后退"]').first
    if not btn.count():
        return False
    try:
        if btn.is_disabled():
            log("返回键不可用，跳过")
            return False
    except Exception:
        pass
    btn.click()
    return True


def ensure_landed(page, timeout: int = 120) -> bool:
    """决定要不要点返回：按当前 frame 状态判断，而不是盲点。"""
    t0 = time.time()
    backs = 0
    while time.time() - t0 < timeout:
        f = muse_frame(page)
        if f and "access/disclosure" in unquote(f.url):
            log("已落地 disclosure 页")
            return True

        callback = frame_url(page, "auth.meta.com")
        if callback:
            txt = ""
            try:
                txt = callback.inner_text("body")
            except Exception:
                pass
            if "something went wrong" in txt.lower() or "Sorry" in txt:
                if backs < 2:
                    log("检测到 OIDC 回调死页面 -> 点返回")
                    if click_back(page):
                        backs += 1
                        page.wait_for_timeout(6000)
                        continue
            else:
                log("OIDC 回调页还在加载，等待")
            page.wait_for_timeout(3000)
            continue

        text = body_text(page)
        if "正在加载您的网站" in text or "正在通过Shifter" in text:
            log("代理正在切换页面，等待")
            page.wait_for_timeout(3000)
            continue

        if f and "muse.ai" in f.url:
            log(f"muse 页面: {f.url[:70]}")
            return True

        # 状态不明，等满 60 秒再点一次返回
        if time.time() - t0 > 60 and backs < 2:
            log("状态不明 -> 点一次返回")
            if click_back(page):
                backs += 1
                page.wait_for_timeout(6000)
                continue
        page.wait_for_timeout(3000)
    log("ensure_landed 超时")
    return False


def handle_gate(page, timeout: int = 150) -> bool:
    """守门：验证弹窗就点、报错页就重载、加载中就等，直到 muse 表单真的出来。"""
    t0 = time.time()
    clicks = 0
    reloads = 0
    while time.time() - t0 < timeout:
        f = muse_frame(page)
        if f:
            try:
                if f.evaluate(EMAIL_JS):
                    log(f"登录表单已就绪（{time.time()-t0:.0f}s）")
                    return True
            except Exception:
                pass

        # Shifter 报错页：The connection could not be established -> 点重新加载
        try:
            body = page.inner_text("body")
        except Exception:
            body = ""
        if "could not be established" in body or "Select Reload" in body:
            if reloads < 3:
                reloads += 1
                btn = page.locator('button[aria-label="重新加载"]').first
                log(f"代理报连接失败，点重新加载 第{reloads}次")
                if btn.count():
                    btn.click()
                page.wait_for_timeout(8000)
                continue

        if is_blocked(page):
            r = captcha_rect(page)
            if r and clicks < 3:
                log(f"弹窗可见，验证行 {r['x']:.0f},{r['y']:.0f} -> 点一次")
                click_captcha(page, r)
                clicks += 1
                page.wait_for_timeout(5000)
                continue
            if clicks >= 3:
                log("点了 3 次仍未过")
                return False
        page.wait_for_timeout(1500)
    log(f"守门超时（{timeout}s）")
    return False


def type_email_verified(page, inp, email: str, tries: int = 4) -> bool:
    """真实按键逐字输入（React 认这个），每次校验，不对就整体重来。"""
    for attempt in range(tries):
        try:
            inp.click()
            page.wait_for_timeout(300)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.wait_for_timeout(250)
            page.keyboard.type(email, delay=140)
            page.wait_for_timeout(500)
            got = inp.input_value()
            if got == email:
                log(f"输入成功（第{attempt+1}次）")
                return True
            log(f"WARN 第{attempt+1}次得到 {got!r}，重来")
            page.wait_for_timeout(600)
        except Exception as e:
            log(f"输入异常: {e}")
    return False


def type_exact(page, loc, target: str, rounds: int = 3) -> bool:
    """逐字输入并逐字校验。清空用 Esc + 退格，兼容日文页面的输入法合成状态。"""
    for r in range(rounds):
        try:
            loc.click()
            page.wait_for_timeout(250)
            page.keyboard.press("Escape")
            page.wait_for_timeout(120)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.wait_for_timeout(120)
            for _ in range(3):
                if loc.input_value() == "":
                    break
                page.keyboard.press("Backspace")
                page.wait_for_timeout(40)
            if loc.input_value() != "":
                try:
                    loc.fill("")
                except Exception:
                    pass
                page.wait_for_timeout(120)
        except Exception:
            pass

        bad = False
        for i, ch in enumerate(target):
            page.keyboard.type(ch, delay=0)
            page.wait_for_timeout(70)
            v = loc.input_value()
            if v != target[: i + 1]:
                log(f"WARN 第{r+1}轮第{i+1}字符后变成 {v!r}")
                bad = True
                break
        if bad:
            page.wait_for_timeout(400)
            continue
        if loc.input_value() == target:
            log(f"逐字校验通过（第{r+1}轮）")
            return True
    return False


def continue_disabled(frame) -> bool:
    try:
        btn = frame.get_by_role("button", name="Continue", exact=True).first
        if not btn.count():
            return True
        return not btn.is_enabled()
    except Exception:
        return True


def fill_email_until_ready(page, frame, email: str, rounds: int = 6) -> bool:
    """填邮箱后等 Continue 变蓝（页面初始化要时间）；掉了就重填，直到按钮可用。"""
    inp = frame.locator('input[placeholder*="Mobile number or email"]').first
    for r in range(rounds):
        if not type_exact(page, inp, email):
            log(f"第{r+1}轮：输入没成功")
            page.wait_for_timeout(1500)
            continue
        for i in range(15):
            if not continue_disabled(frame):
                log(f"Continue 已可用（第{r+1}轮，等待 {i*2}s）")
                return True
            page.wait_for_timeout(2000)
            if inp.input_value() != email:
                log(f"第{r+1}轮：等待期间输入被清空，重填")
                break
        else:
            log(f"第{r+1}轮：等了 30s 仍是禁用")
    return False


def wait_input_ready(page, frame, timeout: int = 60) -> bool:
    """页面刚出来时能打字但会被初始化清空。反复试打一个字符并确认它留得住。"""
    inp = frame.locator('input[placeholder*="Mobile number or email"]').first
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            inp.click()
            page.wait_for_timeout(200)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.keyboard.type("a", delay=0)
            page.wait_for_timeout(700)
            v1 = inp.input_value()
            page.wait_for_timeout(900)
            v2 = inp.input_value()
            if v1 == "a" and v2 == "a":
                page.keyboard.press("Control+A")
                page.keyboard.press("Delete")
                page.wait_for_timeout(200)
                log(f"输入框就绪（{time.time()-t0:.0f}s）")
                return True
        except Exception:
            pass
        page.wait_for_timeout(1500)
    log("输入框一直不自稳定")
    return False


def get_exit_ip(page):
    """在代理会话里查出口 IP（走同一会话，反映真实出口）。"""
    f = muse_frame(page)
    if f is None:
        for cand in page.frames:
            if "/service/" in cand.url:
                f = cand
                break
    if f is None:
        return None
    try:
        raw = f.evaluate(
            """async () => {
                const r = await fetch('https://ipinfo.io/json', {cache: 'no-store'});
                return await r.text();
            }""")
        return json.loads(raw)
    except Exception as e:
        log(f"查 IP 失败: {e}")
        return None


def rotate_to_unique_ip(page, url: str, country: str, tries: int = 4) -> dict | None:
    """确保当前会话的出口 IP 没用过：撞了就结束会话、重开、再过验证。"""
    used_file = Path("ips.json")
    used = json.loads(used_file.read_text(encoding="utf-8")) if used_file.exists() else []

    for i in range(tries):
        info = get_exit_ip(page)
        ip = (info or {}).get("ip")
        if not ip:
            log("拿不到出口 IP，跳过查重")
            return None
        if ip not in [u.get("ip") for u in used]:
            entry = {"ip": ip, "country": (info or {}).get("country"),
                     "city": (info or {}).get("city"), "org": (info or {}).get("org"),
                     "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
            used.append(entry)
            used_file.write_text(json.dumps(used, ensure_ascii=False, indent=1), encoding="utf-8")
            log(f"出口 IP 新: {ip} {entry['org']}")
            return entry

        log(f"出口 IP 重复（{ip}），换会话 第{i+1}次")
        btn = page.locator('button[aria-label="结束会话"]').first
        if btn.count():
            btn.click()
            page.wait_for_timeout(2500)
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(2500)
        handle_gate(page, timeout=60)
    return None


def classify_landing(page) -> tuple[str, str]:
    """看当前页面判断状态：ready / waitlist / login / unknown。"""
    f = muse_frame(page)
    if not f:
        return "unknown", ""
    try:
        txt = re.sub(r"\s+", " ", f.inner_text("body"))
    except Exception:
        txt = ""
    url = unquote(f.url)
    low = txt.lower()
    if "join the waitlist" in low or "isn't available in your country" in low:
        return "waitlist", txt
    if "access/disclosure" in url or "get started with muse" in low:
        return "ready", txt
    if "log in or create an account" in low or "mobile number or email" in low:
        return "login", txt
    return "unknown", txt


def recheck_access(page, country: str, timeout: int = 180) -> tuple[str, str]:
    """落地不明时，直接去 /access 复核一次登录态。"""
    log("落地未知，复核 /access …")
    try:
        page.goto(build_url("https://muse.ai/access", country),
                  wait_until="domcontentloaded", timeout=90000)
    except Exception as e:
        log(f"复核跳转失败: {e}")
    handle_gate(page, timeout=timeout)
    t0 = time.time()
    while time.time() - t0 < 90:
        state, txt = classify_landing(page)
        if state in ("ready", "waitlist", "login"):
            log(f"复核结果: {state}")
            return state, txt
        page.wait_for_timeout(3000)
    return "unknown", ""


def cdp_alive(port: int) -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1).read()
        return True
    except Exception:
        return False


def redeem_invite_code(page, invite_code: str, timeout: int = 90) -> bool:
    """Lewati disclosure page, buka Settings -> General -> Redeem invite code, lalu submit kode."""
    code = (invite_code or "").strip()
    if not code:
        return False
    log(f"[redeem] Mulai redeem kode undangan: {code}")
    t0 = time.time()

    # 1. Jika masih di halaman disclosure (/access/disclosure), scroll & klik tombol lanjut
    while time.time() - t0 < 45:
        f = muse_frame(page) or page
        txt = ""
        try:
            txt = f.evaluate("() => (document.body ? document.body.innerText : '')")
        except Exception:
            pass
        if "Get started with Muse" in txt:
            try:
                f.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            except Exception:
                pass
            clicked = False
            for label in ("Get started", "Continue", "I agree", "Agree", "Accept", "Next"):
                try:
                    btn = f.locator(f'button:has-text("{label}")').first
                    if btn.count() > 0 and btn.is_visible(timeout=800):
                        btn.click(force=True)
                        log(f"[redeem] Klik tombol disclosure: {label}")
                        clicked = True
                        page.wait_for_timeout(4000)
                        break
                except Exception:
                    pass
            if not clicked:
                page.wait_for_timeout(2000)
            continue
        break

    # 2. Tunggu chat page lalu buka Settings -> General -> Redeem invite code
    opened_settings = False
    settings_clicked = False
    while time.time() - t0 < timeout:
        f = muse_frame(page) or page
        # Cek apakah Redeem invite code sudah ada di DOM (visible maupun perlu scroll)
        try:
            rcell = f.locator('[data-slot="list-cell"]:has-text("Redeem invite code"), [role="button"]:has-text("Redeem invite code"), :text("Redeem invite code")').first
            if rcell.count() > 0:
                try:
                    rcell.scroll_into_view_if_needed(timeout=2000)
                except Exception:
                    pass
                opened_settings = True
                break
        except Exception:
            pass

        # Jika belum klik tombol Settings (hanya klik SEKALI agar tidak toggle tutup!)
        if not settings_clicked:
            for sel in (
                'button[aria-label="Settings"]',
                'button[aria-label*="Setting" i]',
                '[role="button"][aria-label*="Setting" i]',
            ):
                try:
                    loc = f.locator(sel).first
                    if loc.count() > 0 and loc.is_visible(timeout=800):
                        loc.click(force=True)
                        log(f"[redeem] Klik Settings via: {sel}")
                        settings_clicked = True
                        page.wait_for_timeout(2000)
                        cdp_shot(page, Path("shots/redeem_0_after_settings.png"))
                        break
                except Exception:
                    pass
        else:
            # Jika popover muncul dengan item "Settings", klik item itu
            try:
                pop = f.locator('[role="menuitem"]:has-text("Settings"), [data-slot="list-cell"]:has-text("Settings")').first
                if pop.count() > 0 and pop.is_visible(timeout=600):
                    pop.click(force=True)
                    log("[redeem] Klik menu popup 'Settings'")
                    page.wait_for_timeout(2000)
                    continue
            except Exception:
                pass
            # Pastikan tab General aktif
            try:
                gen = f.locator('button:has-text("General"), [role="button"]:has-text("General")').first
                if gen.count() > 0 and gen.is_visible(timeout=600):
                    gen.click(force=True)
                    page.wait_for_timeout(1200)
            except Exception:
                pass
            # Kalau setelah 6 detik belum ada modal/menu sama sekali, coba klik tombol "=" di kiri bawah
            if time.time() - t0 > 25:
                try:
                    # Reset hanya jika tidak ada dialog/menu terbuka
                    if f.locator('[role="dialog"], [role="menu"]').count() == 0:
                        settings_clicked = False
                except Exception:
                    pass

        page.wait_for_timeout(1500)

    f = muse_frame(page) or page
    cdp_shot(page, Path("shots/redeem_1_settings.png"))

    if not opened_settings:
        log("[redeem] ERROR: Menu 'Redeem invite code' tidak ditemukan")
        return False

    # 3. Klik "Redeem invite code"
    try:
        rcell = f.locator('[data-slot="list-cell"]:has-text("Redeem invite code"), [role="button"]:has-text("Redeem invite code")').first
        rcell.scroll_into_view_if_needed(timeout=5000)
        rcell.click(force=True)
        log("[redeem] Klik 'Redeem invite code'")
        page.wait_for_timeout(2000)
    except Exception as e:
        log(f"[redeem] ERROR klik Redeem invite code: {e}")
        return False

    cdp_shot(page, Path("shots/redeem_2_modal.png"))

    # 4. Isi kotak input kode undangan
    inp = None
    for sel in (
        'input[placeholder*="code" i]',
        'input[aria-label*="code" i]',
        'input[placeholder*="invite" i]',
        'input[aria-label*="invite" i]',
        '[role="dialog"] input',
        'input[type="text"]',
    ):
        try:
            cand = f.locator(sel).first
            if cand.count() > 0 and cand.is_visible(timeout=1000):
                inp = cand
                break
        except Exception:
            pass

    if inp is None:
        log("[redeem] ERROR: Kotak input kode undangan tidak ditemukan")
        return False

    type_slow(page, inp, code)
    log(f"[redeem] Kode diisi: {inp.input_value()!r}")
    page.wait_for_timeout(600)

    # 5. Klik tombol Redeem / Apply / Submit / Confirm
    submitted = False
    for label in ("Redeem", "Apply", "Submit", "Confirm", "Continue"):
        try:
            btn = f.locator(f'button:has-text("{label}")').last
            if btn.count() > 0 and btn.is_visible(timeout=800) and btn.is_enabled():
                btn.click(force=True)
                log(f"[redeem] Klik tombol submit: {label}")
                submitted = True
                break
        except Exception:
            pass

    if not submitted:
        try:
            inp.press("Enter")
            log("[redeem] Tekan Enter untuk submit kode")
            submitted = True
        except Exception:
            pass

    page.wait_for_timeout(4000)
    cdp_shot(page, Path("shots/redeem_3_after.png"))
    try:
        after_txt = f.evaluate("() => (document.body ? document.body.innerText : '')")
        for line in after_txt.splitlines():
            if any(k in line.lower() for k in ("redeem", "success", "applied", "invalid", "expired", "already", "token", "bonus", "error")):
                log(f"[redeem] status: {line.strip()[:120]}")
    except Exception:
        pass
    return submitted


def main() -> int:
    profile = Path(sys.argv[sys.argv.index("--profile") + 1]) if "--profile" in sys.argv else Path(".pw-profile2")
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 9223
    ws = sys.argv[sys.argv.index("--ws") + 1] if "--ws" in sys.argv else ""
    fresh = "--fresh" in sys.argv
    country = sys.argv[sys.argv.index("--country") + 1] if "--country" in sys.argv else "hk"
    invite_code = sys.argv[sys.argv.index("--invite-code") + 1].strip() if "--invite-code" in sys.argv else ""
    raw_target = sys.argv[sys.argv.index("--target-url") + 1] if "--target-url" in sys.argv else "https://muse.ai/"
    target = raw_target.strip() if ("muse.ai" in raw_target and raw_target.strip().startswith(("http://", "https://"))) else "https://muse.ai/"
    if raw_target.strip() and target != raw_target.strip():
        log(f"WARN: target-url diabaikan (harus domain muse.ai): {raw_target}")
    url = build_url(target, country)
    log(f"Target URL: {target}" + (f" | invite_code={invite_code}" if invite_code else ""))
    email = rand_email()
    first, last, month, day, year = rand_identity()
    log(f"本次账号: {email} / {first} {last} / {month} {day}, {year}")

    mail_watch.load_env()
    if not ws:
        if cdp_alive(port):
            log(f"复用已开着的浏览器 port={port}")
        else:
            launch(profile, port)

    with sync_playwright() as pw:
        ep = ws if ws else f"http://127.0.0.1:{port}"
        log(f"连接 {(ep[:60])}")
        browser = pw.chromium.connect_over_cdp(ep)
        ctx = browser.contexts[0]
        page = next((p for p in ctx.pages if "shifter.io" in p.url), None)
        if page is None:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(60000)

        # 1. 打开代理（--fresh 强制重载；已在代理页且没要求刷新就保留现场）
        if fresh or "shifter.io" not in page.url:
            log(f"打开 {url[:80]}…")
            page.goto(url, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(3000)
        else:
            log(f"沿用当前页面: {page.url[:80]}")

        # 2. 验证 + 等表单（守门循环，避免验证框晚弹导致空等）
        if not handle_gate(page, timeout=180):
            cdp_shot(page, Path("shots/reg_fail_gate.png"))
            log("ERROR: 没进到登录表单")
            return 8

        # 3. 记录出口 IP（默认只记录不换会话；加 --unique-ip 才查重换）
        info = get_exit_ip(page)
        if info and info.get("ip"):
            log(f"出口 IP: {info.get('ip')} / {info.get('city')} / {info.get('org')}")
            ips_file = Path("ips.json")
            hist = json.loads(ips_file.read_text(encoding="utf-8")) if ips_file.exists() else []
            hist.append({"ip": info.get("ip"), "city": info.get("city"), "org": info.get("org"),
                         "ts": time.strftime("%Y-%m-%d %H:%M:%S")})
            ips_file.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
            if "--unique-ip" in sys.argv:
                rotate_to_unique_ip(page, url, "hk")

        frame = wait_frame(page, EMAIL_JS, "email-form", 60)

        # 4. 填邮箱，并等到 Continue 真的可用（页面初始化需要时间）
        if not fill_email_until_ready(page, frame, email):
            log("ERROR: Continue 一直不可用")
            cdp_shot(page, Path("shots/reg_fail_disabled.png"))
            return 10
        inp = frame.locator('input[placeholder*="Mobile number or email"]').first
        log(f"已填邮箱: {inp.input_value()!r}")
        page.wait_for_timeout(500)
        # 提交：先回车（表单原生 submit），不行再按坐标点可见的 Continue
        submitted = False
        try:
            inp.press("Enter")
            log("已按回车提交")
            for _ in range(12):
                page.wait_for_timeout(1000)
                f = muse_frame(page)
                if f:
                    try:
                        if f.evaluate(CODE_JS):
                            submitted = True
                            break
                    except Exception:
                        pass
        except Exception as e:
            log(f"回车失败: {e}")

        if not submitted:
            btn = frame.get_by_role("button", name="Continue", exact=True).first
            try:
                box = btn.bounding_box()
                if box:
                    log(f"回车没进验证码页，改点按钮 ({box['x']+box['width']/2:.0f},{box['y']+box['height']/2:.0f})")
                    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                else:
                    btn.click(force=True)
                    log("没有坐标，直接 click(force)")
            except Exception as e:
                log(f"点 Continue 失败: {e}")
            for _ in range(12):
                page.wait_for_timeout(1000)
                f = muse_frame(page)
                if f:
                    try:
                        if f.evaluate(CODE_JS):
                            submitted = True
                            break
                    except Exception:
                        pass
        log(f"提交结果 submitted={submitted}")
        if not submitted:
            cdp_shot(page, Path("shots/reg_fail_submit.png"))
            return 9

        # 5. 等验证码页 + 收码
        frame = wait_frame(page, CODE_JS, "code-form", 30)
        code = wait_code(email, 180)
        if not code:
            log("ERROR: 没收到验证码")
            return 4
        cinp = frame.locator('input[aria-label*="code" i], input[inputmode="numeric"]').first
        type_slow(page, cinp, code)
        log(f"已填验证码 {code} -> {cinp.input_value()!r}")
        page.wait_for_timeout(800)
        frame.locator('button:has-text("Confirm")').first.click(force=True)
        log("已点 Confirm（验证码）")

        # 6. 资料页（姓名 + 生日，选完必须回读校验，年份常被默认值顶掉）
        frame = wait_frame(page, PROFILE_JS, "profile-form", 120)
        type_slow(page, frame.locator('input[aria-label="First name"]').first, first)
        type_slow(page, frame.locator('input[aria-label="Last name"]').first, last)

        want = {"Month": month, "Day": day, "Year": year}
        for attempt in range(3):
            for key, idx in (("Month", 0), ("Day", 1), ("Year", 2)):
                combos = frame.locator('[aria-label="Month"], [aria-label="Day"], [aria-label="Year"]')
                if idx < combos.count():
                    pick_option(page, frame, combos.nth(idx), want[key], scroll=True)
            page.wait_for_timeout(700)
            got = read_combos(frame)
            log(f"回读 {got} (第{attempt+1}次)")
            if got == [month, day, year]:
                break
        else:
            log("ERROR: 生日三项没选对，不点 Confirm")
            cdp_shot(page, Path("shots/reg_fail_birthday.png"))
            return 12

        conf = frame.locator('button:has-text("Confirm")').first
        log(f"Confirm enabled={conf.is_enabled()}")
        if not conf.is_enabled():
            log("ERROR: Confirm 未启用")
            cdp_shot(page, Path("shots/reg_fail_profile.png"))
            return 5
        conf.click()
        log("已点 Confirm（资料）")

        # 7. 按状态决定是否点返回，直到落地
        page.wait_for_timeout(5000)
        landed = ensure_landed(page, timeout=150)

        # 8. 落地页判定：必须区分「可用」和「waitlist 等候区」，waitlist 不算成功
        state = "unknown"
        page_text = ""
        t0 = time.time()
        while time.time() - t0 < 60:
            state, page_text = classify_landing(page)
            if state in ("ready", "waitlist"):
                break
            page.wait_for_timeout(3000)

        # 落地不明：直接去 /access 复核一次登录态，别把好号丢了
        if state not in ("ready", "waitlist"):
            state, page_text = recheck_access(page, country)
            if state == "login":
                log("复核后是登录页 ⇒ 账号未建成")
                state = "failed"

        log(f"落地判定: {state} | 文字: {page_text[:120]}")
        cdp_shot(page, Path(f"shots/landing_{state}.png"))

        redeemed = False
        if state == "ready" and invite_code:
            redeemed = redeem_invite_code(page, invite_code)
            log(f"[redeem] hasil={redeemed}")

        rec = {
            "email": email, "first": first, "last": last,
            "birthday": f"{year}-{MONTHS.get(month, '00')}-{int(day):02d}", "code": code,
            "country": country,
            "invite_code": invite_code or None,
            "invite_redeemed": redeemed if invite_code else None,
            "status": "registered" if state == "ready" else state,
            "page": page_text[:80],
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        # 按国家分开存，互不混
        target_file = (Path(f"accounts_{country}.json") if state == "ready"
                       else Path(f"waitlist_{country}.json"))
        data = json.loads(target_file.read_text(encoding="utf-8")) if target_file.exists() else []
        data.append(rec)
        target_file.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"已写入 {target_file}（{len(data)} 条）")

        if state == "ready":
            return 0
        if state == "waitlist":
            log("结果: 进了 waitlist 等候区，不算成功，留给人工处理")
            return 13
        log("结果: 落地页未知，看截图")
        return 6


if __name__ == "__main__":
    raise SystemExit(main())