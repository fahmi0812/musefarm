#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_hk.py — Entry point cepat rute Hong Kong (menggunakan muse_engine async warm-browser).

    python3 run_hk.py --times 1                      # 1 ronde HK (standalone async)
    python3 run_hk.py --times 10 --par               # 10 ronde paralel (4 context bersamaan)
    python3 run_hk.py --times 1 --invite-code 3WJSSA # daftar + redeem otomatis
    python3 run_hk.py --mode bitbrowser              # fallback ke BitBrowser API (:54345)
"""

from __future__ import annotations

import sys

import muse_engine
import run_new as legacy_core

COUNTRY = "hk"


def _arg_val(flag: str, default: str = "") -> str:
    if flag in sys.argv:
        idx = sys.argv.index(flag)
        if idx + 1 < len(sys.argv):
            return sys.argv[idx + 1]
    return default


def main() -> int:
    times = int(_arg_val("--times", "1"))
    keep = "--keep" in sys.argv
    par = "--par" in sys.argv or "--parallel" in sys.argv
    headless = "--headless" in sys.argv
    mode = _arg_val("--mode", "auto").lower()
    concurrency = int(_arg_val("--concurrency", "4"))
    target_url = _arg_val("--target-url", "https://muse.ai/")
    invite_code = _arg_val("--invite-code", "").strip()

    if mode == "bitbrowser":
        legacy_core.cleanup_all(mode="bitbrowser")
        return legacy_core.run_parallel(
            times, keep, [COUNTRY], "muse_register.py",
            mode="bitbrowser", headless=headless, target_url=target_url, invite_code=invite_code,
        )

    summary = muse_engine.run_batch_sync(
        times=times,
        country=COUNTRY,
        parallel=par,
        concurrency=concurrency,
        headless=headless,
        target_url=target_url,
        invite_code=invite_code,
    )
    return 0 if summary["ok"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
