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

import json
import os
import sys

import muse_engine
import run_new as legacy_core

COUNTRY = os.getenv("SHIFTER_COUNTRY", "auto")


def _arg_val(flag: str, default: str = "") -> str:
    if flag in sys.argv:
        idx = sys.argv.index(flag)
        if idx + 1 < len(sys.argv):
            return sys.argv[idx + 1]
    return default


def main() -> int:
    args = sys.argv[1:]
    if "-h" in args or "--help" in args:
        print("""Usage: run_hk.py [options]
Options:
  --times <N>            Number of rounds (default: 1)
  --country <COUNTRY>    Country code/auto/direct (default: auto or SHIFTER_COUNTRY)
  --proxy <URL>          Custom proxy URL (default: PROXY_URL env)
  --par, --parallel      Run in parallel
  --concurrency <N>      Concurrency level (default: 4)
  --headless             Run headless
  --target-url <URL>     Target URL
  --invite-code <CODE>   Invite code
  --job-id <ID>          Job ID
  --json-progress        Output JSON progress
  --mode <MODE>          Mode (auto, bitbrowser)
  -h, --help             Show this help message
""")
        return 0

    times = int(_arg_val("--times", "1"))
    country = _arg_val("--country", os.getenv("SHIFTER_COUNTRY", "auto")).strip()
    proxy_url = _arg_val("--proxy", os.getenv("PROXY_URL", "")).strip()
    keep = "--keep" in sys.argv
    par = "--par" in sys.argv or "--parallel" in sys.argv
    headless = "--headless" in sys.argv
    mode = _arg_val("--mode", "auto").lower()
    concurrency = int(_arg_val("--concurrency", "4"))
    target_url = _arg_val("--target-url", "https://muse.ai/")
    invite_code = _arg_val("--invite-code", "").strip()
    json_progress = "--json-progress" in sys.argv
    job_id = _arg_val("--job-id", "").strip()

    if mode == "bitbrowser":
        legacy_core.cleanup_all(mode="bitbrowser")
        target_country = country if country and country != "auto" else "hk"
        return legacy_core.run_parallel(
            times, keep, [target_country], "muse_register.py",
            mode="bitbrowser", headless=headless, target_url=target_url, invite_code=invite_code,
        )

    counters = {"done": 0, "ok": 0, "redeemed": 0, "waitlist": 0, "failed": 0}
    def _on_round(idx: int, total: int, res: dict) -> None:
        counters["done"] += 1
        st = res.get("status")
        if st == "registered":
            counters["ok"] += 1
        elif st == "waitlist":
            counters["waitlist"] += 1
        else:
            counters["failed"] += 1
        if res.get("redeemed"):
            counters["redeemed"] += 1
        print("@@PROGRESS " + json.dumps({"idx": idx, "total": total, **counters}), flush=True)
    on_round_done = _on_round

    summary = muse_engine.run_batch_sync(
        times=times,
        country=country,
        parallel=par,
        concurrency=concurrency,
        headless=headless,
        target_url=target_url,
        invite_code=invite_code,
        job_id=job_id,
        proxy_url=proxy_url,
        on_round_done=on_round_done,
    )

    if json_progress:
        print("@@SUMMARY " + json.dumps(summary), flush=True)

    return 0 if summary["ok"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
