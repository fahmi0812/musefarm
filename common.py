#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公共启动逻辑：切到脚本自身目录、加载 .env、跨平台定位 Chrome / 后台启动参数。"""

from __future__ import annotations

import os
import pathlib
import shutil
import sys

BASE = pathlib.Path(__file__).resolve().parent
os.chdir(BASE)   # 无论从哪个目录启动，相对路径都以脚本所在目录为准

# 库文件与运行产物都在这里
SHOTS = BASE / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)


def load_env(path: pathlib.Path | None = None) -> None:
    """加载 .env 到环境变量（不覆盖已存在的环境变量）。"""
    envf = path or (BASE / ".env")
    if not envf.exists():
        return
    for line in envf.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _playwright_chromium_candidates() -> list[str]:
    """查找 Playwright 缓存里的 Chromium（Linux/macOS）。"""
    pw_env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    roots = []
    if pw_env:
        p_env_path = pathlib.Path(pw_env)
        if p_env_path.exists() and any(p_env_path.glob("chromium-*")):
            roots.append(p_env_path)
    roots.append(BASE / ".pw-browsers")
    roots.extend([
        pathlib.Path.home() / ".cache" / "ms-playwright",
        pathlib.Path.home() / "Library" / "Caches" / "ms-playwright",
    ])
    found: list[str] = []
    for root in roots:
        if not root.exists():
            continue
        for pat in (
            "chromium-*/chrome-linux64/chrome",
            "chromium-*/chrome-linux/chrome",
            "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        ):
            for p in sorted(root.glob(pat), reverse=True):
                if p.is_file() and str(p) not in found:
                    found.append(str(p))
    return found


def chrome_path() -> str:
    """找本机 Chrome/Chromium（优先 CHROME_PATH -> 系统 Chrome -> Playwright Chromium）。"""
    candidates: list[str | None] = [
        os.environ.get("CHROME_PATH"),
        shutil.which("google-chrome"),
        shutil.which("google-chrome-stable"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("chrome"),
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    candidates.extend(_playwright_chromium_candidates())
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return "chromium" if sys.platform != "win32" else "chrome"


def popen_detached_kwargs() -> dict:
    """返回跨平台的 subprocess.Popen 独立进程参数。"""
    if sys.platform == "win32":
        return {"creationflags": 0x00000008 | 0x00000200, "close_fds": True}
    return {"start_new_session": True, "close_fds": True}


load_env()
