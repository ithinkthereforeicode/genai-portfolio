# src/store.py
"""
store.py — File-based persistence for RunResult objects.
Each run is saved as a JSON file: <STORE_DIR>/<run_id>.json
DB-swap ready: to switch to a database, replace only this file.
STORE_DIR env var overrides the default path (used in tests).
"""

import dataclasses
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional, Type, TypeVar

from src.models import JobResult, RunResult, SkippedJob, TrackedJob

_DC = TypeVar("_DC")


def _safe_load(cls: Type[_DC], data: dict, defaults: dict = None) -> Optional[_DC]:
    """
    Schema-tolerant dataclass constructor.
    - Strips keys not in cls (forward-compatibility: old data with extra fields)
    - Fills missing required fields from `defaults` (backward-compatibility)
    - Returns None and logs a warning on any remaining TypeError
    """
    known = {f.name for f in dataclasses.fields(cls)}
    entry = {k: v for k, v in data.items() if k in known}
    for field, default in (defaults or {}).items():
        entry.setdefault(field, default)
    try:
        return cls(**entry)
    except TypeError as e:
        print(f"WARN _safe_load({cls.__name__}): {e} | keys={list(entry)}", file=sys.stderr)
        return None


def _store_dir() -> Path:
    """Return the storage directory. Overrideable via STORE_DIR env var."""
    override = os.environ.get("STORE_DIR")
    if override:
        return Path(override)
    return Path(__file__).parent.parent / "data" / "runs"


def _run_path(run_id: str) -> Path:
    return _store_dir() / f"{run_id}.json"


def _run_from_dict(data: dict) -> RunResult:
    """Deserialize a dict into a RunResult (with nested JobResult + SkippedJob lists)."""
    _JOB_DEFAULTS = {"gaps": [], "description": "", "score_rationale": "",
                     "profile_score": 0, "profile_rationale": "", "previously_shown": False,
                     "company_size": "", "industry_priority": 5, "industry_label": "",
                     "location_priority": 3, "location_label": "",
                     "has_connection": False, "connection_contacts": []}
    jobs    = [j for j in (_safe_load(JobResult,   j, _JOB_DEFAULTS) for j in data.pop("jobs",    [])) if j]
    skipped = [s for s in (_safe_load(SkippedJob,  s)                for s in data.pop("skipped", [])) if s]
    run = _safe_load(RunResult, data, {"jobs": jobs, "skipped": skipped})
    if run is None:
        raise ValueError(f"Cannot deserialize RunResult: {list(data)}")
    # _safe_load strips jobs/skipped from data dict before RunResult is built;
    # reattach them (they were already popped above, passed as defaults)
    run.jobs    = jobs
    run.skipped = skipped
    return run


def save_run(run: RunResult) -> str:
    """
    Persist a RunResult to disk as JSON.
    Returns the run_id.
    """
    store_dir = _store_dir()
    store_dir.mkdir(parents=True, exist_ok=True)
    path = _run_path(run.run_id)
    with open(path, "w") as f:
        json.dump(asdict(run), f, indent=2)
    return run.run_id


def get_run(run_id: str) -> RunResult:
    """
    Load a RunResult by run_id.
    Raises FileNotFoundError if not found.
    """
    path = _run_path(run_id)
    if not path.exists():
        raise FileNotFoundError(f"Run not found: {run_id}")
    with open(path, "r") as f:
        data = json.load(f)
    return _run_from_dict(data)


def list_runs(track: Optional[str] = None, limit: int = 20) -> List[RunResult]:
    """
    List saved runs, sorted newest-first by run_id (lexicographic = chronological).
    Optionally filter by track. Returns at most `limit` results.
    """
    store_dir = _store_dir()
    if not store_dir.exists():
        return []

    paths = sorted(store_dir.glob("*.json"), reverse=True)
    results = []
    seen_run_ids: set = set()
    for path in paths:
        if len(results) >= limit:
            break
        try:
            with open(path, "r") as f:
                data = json.load(f)
            run = _run_from_dict(data)
            if track and run.track != track:
                continue
            # Skip duplicate run_ids — the newest file (first seen) wins
            if run.run_id in seen_run_ids:
                continue
            seen_run_ids.add(run.run_id)
            results.append(run)
        except Exception:
            continue  # skip corrupt files
    return results


def get_latest_run() -> Optional[RunResult]:
    """Return the most recently saved run, or None if no runs exist."""
    runs = list_runs(limit=1)
    return runs[0] if runs else None


# ── Tracking ──────────────────────────────────────────────────────────────────

def _tracking_path() -> Path:
    p = _store_dir().parent / "tracked_jobs.json"
    return p


def _load_tracking_raw() -> List[dict]:
    path = _tracking_path()
    if not path.exists():
        return []
    with open(path, "r") as f:
        return json.load(f)


def _save_tracking_raw(jobs: List[dict]) -> None:
    path = _tracking_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(jobs, f, indent=2)


def get_tracked_jobs() -> List[TrackedJob]:
    """Return all tracked jobs, newest-added first.

    - Uses _safe_load so old data with extra/missing fields never crashes.
    - Deduplicates by URL: if the same URL appears more than once (legacy
      data written before add_tracked_job enforced uniqueness), keeps the
      newest entry. Prevents StreamlitDuplicateElementKey in the UI.
    """
    _TRACK_DEFAULTS = {
        "run_id":   "legacy",
        "added_at": "2000-01-01T00:00:00+00:00",
        "status":   "to_apply",
    }
    raw  = _load_tracking_raw()
    jobs = [j for j in (_safe_load(TrackedJob, r, _TRACK_DEFAULTS) for r in raw) if j]

    # Deduplicate: sort newest-first, then keep first occurrence of each URL
    jobs.sort(key=lambda j: j.added_at, reverse=True)
    seen_urls: set = set()
    unique: List[TrackedJob] = []
    for j in jobs:
        if j.url not in seen_urls:
            seen_urls.add(j.url)
            unique.append(j)
    return unique


def add_tracked_job(job: TrackedJob) -> None:
    """Add a job to tracking. Idempotent — updates if URL already exists."""
    raw = _load_tracking_raw()
    raw = [j for j in raw if j["url"] != job.url]  # remove old entry if exists
    raw.append(asdict(job))
    _save_tracking_raw(raw)


def update_tracked_job(url: str, status: str = None, notes: str = None) -> bool:
    """Update status and/or notes for a tracked job. Returns False if not found."""
    raw = _load_tracking_raw()
    for job in raw:
        if job["url"] == url:
            if status is not None:
                job["status"] = status
            if notes is not None:
                job["notes"] = notes
            _save_tracking_raw(raw)
            return True
    return False


def remove_tracked_job(url: str) -> bool:
    """Remove a job from tracking. Returns False if not found."""
    raw = _load_tracking_raw()
    new_raw = [j for j in raw if j["url"] != url]
    if len(new_raw) == len(raw):
        return False
    _save_tracking_raw(new_raw)
    return True


# ── Seen-URL deduplication (discarded jobs only) ──────────────────────────────

def _seen_path() -> Path:
    return _store_dir().parent / "seen_urls.json"


def _extract_job_id(url: str) -> str:
    """
    Extract the stable LinkedIn job ID from a URL.
    Strips tracking params so the same job matches across reposts.
    e.g. /jobs/view/director-...-4403542938/?refId=... → "4403542938"
    """
    import re
    m = re.search(r"-(\d{10,})", url)
    return m.group(1) if m else url


def get_seen_ids() -> set:
    """Return the set of job IDs explicitly discarded by the user."""
    p = _seen_path()
    if not p.exists():
        return set()
    with open(p) as f:
        return set(json.load(f))


def mark_seen(urls: List[str]) -> None:
    """Add job IDs extracted from urls to the seen set."""
    existing = get_seen_ids()
    new_ids = {_extract_job_id(u) for u in urls if u}
    combined = list(existing | new_ids)
    p = _seen_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w") as f:
        json.dump(combined, f)


def is_seen(url: str) -> bool:
    """Return True if this job was explicitly discarded."""
    return _extract_job_id(url) in get_seen_ids()


# ── Shown-URL tracking (previously displayed, not discarded) ──────────────────

def _shown_path() -> Path:
    return _store_dir().parent / "shown_urls.json"


def get_shown_ids() -> set:
    """Return the set of job IDs that appeared in a previous run's Kept list."""
    p = _shown_path()
    if not p.exists():
        return set()
    with open(p) as f:
        return set(json.load(f))


def mark_shown(urls: List[str]) -> None:
    """Record job IDs as 'previously shown' so future runs can label them."""
    existing = get_shown_ids()
    new_ids = {_extract_job_id(u) for u in urls if u}
    combined = list(existing | new_ids)
    p = _shown_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w") as f:
        json.dump(combined, f)


def discard_job(url: str) -> None:
    """
    Explicitly discard a job — mark it seen so it never reappears.
    Does not create a tracking entry.
    """
    mark_seen([url])


def auto_discard_old_results(max_age_days: int = 7) -> int:
    """
    Scan all runs. For any run older than max_age_days, take every kept job
    that was never added to tracking and mark it seen (auto-discard).
    Returns the number of jobs auto-discarded.
    """
    from datetime import datetime, timezone, timedelta

    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    tracked_urls = {j.url for j in get_tracked_jobs()}
    discarded = 0

    store_dir = _store_dir()
    if not store_dir.exists():
        return 0

    for path in store_dir.glob("*.json"):
        try:
            with open(path) as f:
                data = json.load(f)
            # run_id format: YYYY-MM-DD-HHMM — parse as UTC
            run_id = data.get("run_id", "")
            run_dt = datetime.strptime(run_id, "%Y-%m-%d-%H%M").replace(tzinfo=timezone.utc)
            if run_dt >= cutoff:
                continue  # still fresh, skip

            # Old run — discard kept jobs that were never tracked
            for job in data.get("jobs", []):
                url = job.get("url", "")
                if url and url not in tracked_urls and not is_seen(url):
                    discard_job(url)
                    discarded += 1
        except Exception:
            continue

    return discarded
