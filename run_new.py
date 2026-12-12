#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_new.py — Mendukung dua mode browser:
  - bitbrowser : memakai BitBrowser Local API (127.0.0.1:54345)
  - standalone : memakai Chrome/Chromium lokal Linux/Windows via CDP (tanpa BitBrowser)
  - auto       : pakai BitBrowser jika port 54345 aktif, selain itu otomatis standalone

Contoh:
    python3 run_new.py --times 1
    python3 run_new.py --times 3 --parallel --mode standalone
    python3 run_new.py --times 1 --keep --headless
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import tempfile
import urllib.request
from pathlib import Path

from common import BASE, chrome_path as _chrome_path, load_env, popen_detached_kwargs  # noqa: E402

load_env()

API = os.environ.get("BITBROWSER_API", "http://127.0.0.1:54345")
PROFILES_DIR = Path(".profiles")
SHORT_PROFILES_DIR = Path(f"/tmp/muse_p_{os.getuid()}") if os.name == "posix" else Path(tempfile.gettempdir()) / "muse_profiles"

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


def post(path: str, payload: dict) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        API + path,
        data=data,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def bitbrowser_alive(timeout: float = 0.8) -> bool:
    try:
        req = urllib.request.Request(
            API + "/browser/list",
            data=json.dumps({"page": 0, "pageSize": 1}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except Exception:
        return False


def resolve_mode(mode: str = "auto") -> str:
    m = (mode or "auto").lower()
    if m in ("bitbrowser", "standalone"):
        return m
    return "bitbrowser" if bitbrowser_alive() else "standalone"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_cdp_ws(port: int, timeout: float = 45.0, proc: subprocess.Popen | None = None, err_path: Path | None = None) -> str:
    deadline = time.time() + timeout
    last_err = ""
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            code = proc.returncode
            err_detail = ""
            if err_path and err_path.exists():
                try:
                    err_detail = err_path.read_text(encoding="utf-8", errors="ignore").strip()
                except Exception:
                    pass
            raise RuntimeError(f"Chromium process exited immediately with code {code}. Stderr: {err_detail[:1000]}")
        try:
            raw = urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5).read()
            info = json.loads(raw.decode("utf-8", "ignore"))
            if info.get("webSocketDebuggerUrl"):
                return info["webSocketDebuggerUrl"]
        except Exception as e:
            last_err = str(e)
        time.sleep(0.4)
    err_detail = ""
    if err_path and err_path.exists():
        try:
            err_detail = err_path.read_text(encoding="utf-8", errors="ignore").strip()
        except Exception:
            pass
    raise RuntimeError(f"CDP port {port} tidak siap (timeout {timeout}s): {last_err}. Stderr: {err_detail[:1000]}")


def create_profile(tag: str, country: str = "hk") -> str:
    tz, locale = GEO.get(country.lower(), ("Asia/Hong_Kong", "zh-HK"))
    fp_os = "Linux" if sys.platform.startswith("linux") else ("MacIntel" if sys.platform == "darwin" else "Win32")
    fp = {
        "coreVersion": "124",
        "ostype": "PC",
        "os": fp_os,
        "isIpCreateTimeZone": False,
        "timeZone": tz,
        "isIpCreateLanguage": False,
        "languages": locale,
        "isIpCreateDisplayLanguage": False,
        "displayLanguages": locale,
        "isIpCreatePosition": False,
        "webRTC": "disabled",
        "randomFingerprint": True,
        "clearCookiesBeforeLaunch": True,
        "clearCacheFilesBeforeLaunch": True,
        "clearHistoriesBeforeLaunch": True,
    }
    res = post("/browser/update", {
        "name": f"muse_{country}_{tag}",
        "proxyMethod": 2,
        "proxyType": "noproxy",
        "browserFingerPrint": fp,
    })
    if not res.get("success"):
        raise RuntimeError(f"建 profile 失败: {res}")
    pid = res["data"]["id"]
    print(f"[profile] {res['data']['name']} {pid} tz={tz} locale={locale}", flush=True)
    return pid


def open_profile(pid: str) -> str:
    res = post("/browser/open", {"id": pid})
    if not res.get("success"):
        raise RuntimeError(f"打开失败: {res}")
    ws = res["data"]["ws"]
    print(f"[ws] {ws}", flush=True)
    return ws


def open_standalone(tag: str, country: str = "hk", headless: bool = False) -> tuple[Path, subprocess.Popen, str, int]:
    tz, locale = GEO.get(country.lower(), ("Asia/Hong_Kong", "zh-HK"))
    chrome = _chrome_path()

    tmp_dir = SHORT_PROFILES_DIR.resolve()
    tmp_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["TZ"] = tz
    env["TMPDIR"] = str(tmp_dir)

    base_profiles_dir = SHORT_PROFILES_DIR
    base_profiles_dir.mkdir(parents=True, exist_ok=True)

    # Retry loop with new port & fresh profile if transient failure occurs
    for attempt in range(2):
        port = _free_port()
        prof = (base_profiles_dir / f"muse_{country}_{tag}_{attempt}").resolve()
        shutil.rmtree(prof, ignore_errors=True)
        prof.mkdir(parents=True, exist_ok=True)

        err_path = prof / "chrome.err"
        browser_proc = None

        args = [
            chrome,
            f"--user-data-dir={prof}",
            f"--remote-debugging-port={port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled",
            "--disable-dev-shm-usage",
            f"--lang={locale}",
            "--window-size=1366,860",
        ]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.extend(["--no-sandbox", "--disable-setuid-sandbox"])

        low_mem = os.environ.get("LOW_MEM_MODE", "").strip().lower()
        if low_mem in ("1", "true", "yes"):
            args.extend([
                "--disable-gpu",
                "--disable-software-rasterizer",
                "--renderer-process-limit=2",
                "--js-flags=--max-old-space-size=256",
            ])

        if sys.platform.startswith("linux") and not headless and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            print("[warn] DISPLAY tidak terdeteksi, otomatis aktifkan --headless=new", flush=True)
            headless = True
        if headless:
            args.append("--headless=new")
        args.append("about:blank")

        print(f"[standalone] chrome={chrome} port={port} tz={tz} locale={locale} headless={headless} (attempt {attempt+1})", flush=True)
        try:
            with open(err_path, "w", encoding="utf-8") as err_file:
                browser_proc = subprocess.Popen(
                    args,
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=err_file,
                    **popen_detached_kwargs(),
                )
            ws = _wait_cdp_ws(port, timeout=45.0, proc=browser_proc, err_path=err_path)
            print(f"[ws] {ws}", flush=True)
            return prof, browser_proc, ws, port
        except Exception as e:
            if browser_proc is not None:
                try:
                    if browser_proc.poll() is None:
                        browser_proc.terminate()
                        try:
                            browser_proc.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            browser_proc.kill()
                            browser_proc.wait(timeout=2)
                except Exception:
                    pass
            shutil.rmtree(prof, ignore_errors=True)
            if attempt == 1:
                raise
            print(f"[warn] open_standalone attempt {attempt+1} gagal: {e}. Retry dengan port baru...", flush=True)
            time.sleep(1)
    raise RuntimeError("open_standalone gagal setelah retry")


def close_standalone(prof: Path, browser_proc: subprocess.Popen, keep: bool = False) -> None:
    try:
        if browser_proc.poll() is None:
            browser_proc.terminate()
            try:
                browser_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser_proc.kill()
    except Exception:
        pass
    if not keep:
        try:
            shutil.rmtree(prof, ignore_errors=True)
            print(f"[clean] hapus profil {prof.name}", flush=True)
        except Exception as e:
            print(f"[clean] gagal hapus {prof}: {e}", flush=True)


def cleanup_all(mode: str = "auto") -> None:
    """Bersihkan profil lama sebelum mulai."""
    actual = resolve_mode(mode)
    if actual == "bitbrowser":
        try:
            rows = post("/browser/list", {"page": 0, "pageSize": 100})["data"]["list"]
        except Exception as e:
            print(f"[clean] 读取列表失败: {e}", flush=True)
            return
        for r in rows:
            try:
                post("/browser/close", {"id": r["id"]})
            except Exception:
                pass
            try:
                post("/browser/delete", {"id": r["id"]})
            except Exception:
                pass
        if rows:
            print(f"[clean] 清掉 {len(rows)} 个旧 profile", flush=True)
    else:
        if PROFILES_DIR.exists():
            shutil.rmtree(PROFILES_DIR, ignore_errors=True)
            print("[clean] profil standalone lokal lama dibersihkan", flush=True)
        if SHORT_PROFILES_DIR.exists():
            shutil.rmtree(SHORT_PROFILES_DIR, ignore_errors=True)
            print("[clean] profil standalone short lama dibersihkan", flush=True)


def close_profile(pid: str) -> None:
    try:
        post("/browser/close", {"id": pid})
    except Exception:
        pass


def delete_profile(pid: str) -> None:
    """窗口和 profile 都清掉，释放免费额度。"""
    try:
        res = post("/browser/delete", {"id": pid})
        print(f"[clean] 删除 {pid}: {res.get('success')}", flush=True)
    except Exception as e:
        print(f"[clean] 删除 {pid} 失败: {e}", flush=True)


def run_parallel(
    times: int,
    keep: bool,
    countries: list[str],
    script: str = "muse_register.py",
    mode: str = "auto",
    headless: bool = False,
    target_url: str = "",
    invite_code: str = "",
) -> int:
    """Jalankan satu atau beberapa ronde secara paralel."""
    actual = resolve_mode(mode)
    print(f"[mode] {actual} (diminta: {mode})", flush=True)
    Path("shots").mkdir(parents=True, exist_ok=True)

    jobs = []
    for i in range(times):
        country = countries[i % len(countries)]
        tag = time.strftime("%m%d%H%M%S") + f"_{i+1}"
        log_path = f"shots/{country}_{time.strftime('%H%M%S')}_{i+1}.log"
        logf = open(log_path, "w", encoding="utf-8")

        if actual == "bitbrowser":
            pid = create_profile(tag, country)
            ws = open_profile(pid)
            handle = ("bitbrowser", pid, None)
        else:
            prof, bproc, ws, _port = open_standalone(tag, country, headless=headless)
            pid = prof.name
            handle = ("standalone", prof, bproc)

        cmd = [sys.executable, "-u", script, "--ws", ws, "--fresh"]
        if script == "muse_register.py":
            cmd += ["--country", country]
            if target_url:
                cmd += ["--target-url", target_url]
            if invite_code:
                cmd += ["--invite-code", invite_code]
        proc = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT)
        print(f"[run] 第{i+1}轮 国家={country} pid={pid} 进程={proc.pid} 日志={log_path}", flush=True)
        jobs.append((i + 1, handle, proc, logf, country, pid))
        time.sleep(2)

    results = []
    for idx, handle, proc, logf, country, pid in jobs:
        code = proc.wait()
        logf.close()
        print(f"[round {idx}] 国家={country} 结束 exit={code} profile={pid}", flush=True)
        results.append((idx, country, code))
        kind, obj, bproc = handle
        if kind == "bitbrowser":
            close_profile(obj)
            if not keep:
                delete_profile(obj)
        else:
            close_standalone(obj, bproc, keep=keep)

    ok = sum(1 for _, _, c in results if c == 0)
    wl = sum(1 for _, _, c in results if c == 13)
    print(f"[summary] 可用 {ok}/{len(results)}，waitlist {wl}，其余失败 {len(results)-ok-wl}", flush=True)
    return 0 if ok else 1


def main() -> int:
    times = 1
    keep = "--keep" in sys.argv
    parallel = "--parallel" in sys.argv or "--par" in sys.argv
    headless = "--headless" in sys.argv
    mode = "auto"
    if "--mode" in sys.argv:
        mode = sys.argv[sys.argv.index("--mode") + 1]
    target_url = ""
    if "--target-url" in sys.argv:
        target_url = sys.argv[sys.argv.index("--target-url") + 1]
    invite_code = ""
    if "--invite-code" in sys.argv:
        invite_code = sys.argv[sys.argv.index("--invite-code") + 1]
    countries = ["hk"]
    if "--countries" in sys.argv:
        countries = sys.argv[sys.argv.index("--countries") + 1].split(",")
    if "--times" in sys.argv:
        times = int(sys.argv[sys.argv.index("--times") + 1])

    if parallel:
        return run_parallel(times, keep, countries, mode=mode, headless=headless, target_url=target_url, invite_code=invite_code)

    for i in range(times):
        print(f"===== 第 {i+1}/{times} 轮 =====", flush=True)
        rc = run_parallel(1, keep, [countries[i % len(countries)]], mode=mode, headless=headless, target_url=target_url, invite_code=invite_code)
        print(f"[result] rc={rc}", flush=True)
        if rc == 0 and "--all" not in sys.argv:
            print("[done] 注册成功，停止后续轮次", flush=True)
            return 0
        time.sleep(3)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
