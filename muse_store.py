#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
muse_store.py — Penyimpanan hasil akun yang aman terhadap race condition (10B/31B paralel).

Menggunakan fcntl.flock di Linux saat membaca/menulis accounts_<country>.json dan
waitlist_<country>.json, serta menandai setiap record dengan job_id agar
telegram_bot.py bisa mengambil hasil tepat per job.
"""

from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from common import BASE

try:
    import fcntl
except ImportError:  # Windows fallback
    fcntl = None

_THREAD_LOCK = threading.Lock()


@contextmanager
def _locked_file(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK:
        with open(lock_path, "a+", encoding="utf-8") as f:
            if fcntl is not None:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _read_list(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def record_account(rec: dict, country: str = "hk", ready: bool = True) -> Path:
    """Simpan 1 record akun secara atomik dan aman dari race condition."""
    target = BASE / (f"accounts_{country}.json" if ready else f"waitlist_{country}.json")
    lock_file = BASE / f".{target.name}.lock"
    rec = dict(rec)
    rec.setdefault("ts", time.strftime("%Y-%m-%d %H:%M:%S"))

    with _locked_file(lock_file):
        data = _read_list(target)
        data.append(rec)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(target)
    return target


def list_accounts(country: str = "hk", ready: bool = True) -> list[dict]:
    target = BASE / (f"accounts_{country}.json" if ready else f"waitlist_{country}.json")
    lock_file = BASE / f".{target.name}.lock"
    with _locked_file(lock_file):
        return _read_list(target)


def by_job(job_id: str, country: str = "hk") -> tuple[list[dict], list[dict]]:
    """Ambil semua akun (ready, waitlist) yang dibuat oleh job_id tertentu."""
    if not job_id:
        return [], []
    ready = [r for r in list_accounts(country, True) if r.get("job_id") == job_id]
    wl = [r for r in list_accounts(country, False) if r.get("job_id") == job_id]
    return ready, wl
