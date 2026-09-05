# src/desc_cache.py
"""
desc_cache.py — Persistent cache for job description + company_size.

Keyed by job ID extracted from the LinkedIn URL.
TTL: 7 days — old entries are ignored and overwritten on next fetch.

Thread/async safe: writes use an asyncio.Lock() so concurrent fetchers
don't corrupt the JSON file.
"""

import asyncio
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

from src.store import _extract_job_id

_CACHE_PATH = Path(__file__).parent.parent / "data" / "desc_cache.json"
_TTL_DAYS = 7
_write_lock = asyncio.Lock()


def _load_raw() -> dict:
    """Load raw cache dict from disk. Returns {} if missing or corrupt."""
    if not _CACHE_PATH.exists():
        return {}
    try:
        return json.loads(_CACHE_PATH.read_text())
    except Exception:
        return {}


def get_cached(url: str) -> Optional[dict]:
    """
    Return cached {"description": str, "company_size": str} for url if fresh.
    Returns None if not cached or older than TTL.
    """
    job_id = _extract_job_id(url)
    if not job_id:
        return None
    entry = _load_raw().get(job_id)
    if not entry or not entry.get("description"):
        return None
    # TTL check
    try:
        cached_at = datetime.fromisoformat(entry["cached_at"])
        if datetime.now(timezone.utc) - cached_at > timedelta(days=_TTL_DAYS):
            return None
    except Exception:
        return None
    return {"description": entry["description"], "company_size": entry.get("company_size", "")}


async def save_to_cache(url: str, details: dict) -> None:
    """
    Persist description+company_size for a URL.
    Async-safe: uses a lock so concurrent fetchers don't corrupt the file.
    """
    if not details.get("description"):
        return  # don't cache empty results
    job_id = _extract_job_id(url)
    if not job_id:
        return
    async with _write_lock:
        cache = _load_raw()
        cache[job_id] = {
            "description": details["description"],
            "company_size": details.get("company_size", ""),
            "cached_at": datetime.now(timezone.utc).isoformat(),
        }
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_PATH.write_text(json.dumps(cache, indent=2))


def cache_stats() -> dict:
    """Return basic stats about the cache."""
    raw = _load_raw()
    now = datetime.now(timezone.utc)
    fresh = sum(
        1 for e in raw.values()
        if e.get("description") and _is_fresh(e, now)
    )
    return {"total_entries": len(raw), "fresh_entries": fresh}


def _is_fresh(entry: dict, now: datetime) -> bool:
    try:
        return now - datetime.fromisoformat(entry["cached_at"]) <= timedelta(days=_TTL_DAYS)
    except Exception:
        return False
