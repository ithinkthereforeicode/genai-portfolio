# src/job_graph/ats_scrapers.py
"""
Direct ATS portal scrapers — plain HTTP, no Playwright needed.

Greenhouse and Lever expose public JSON APIs:
  Greenhouse: GET https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true
  Lever:      GET https://api.lever.co/v0/postings/{slug}?mode=json

Each scraper returns a list of job dicts with the shape:
  {title, company, location, url, description, posted_date, ats_source}

This is the same shape as scraper.py's card+description dicts so that
job_filter._process_one_job() works unchanged on ATS results.

Location filter:  keeps Remote, US-national, or Bay Area postings.
                  Filters everything else (London, Toronto, etc.) before
                  sending anything to the LLM — saves tokens.
"""

import re
from datetime import datetime, timezone
from typing import List

import httpx

from src.logger import logger

_HTTP_TIMEOUT   = 30.0
_MAX_PER_COMPANY = 150   # cap per company — avoid scoring hundreds of old listings

# ── Location filter ───────────────────────────────────────────────────────────
# Two-step: deny explicit non-US countries first, then allow Remote/US/Bay Area.
# Order matters: "Remote India" hits the deny list before "Remote" hits the allow list.

_LOC_DENY = re.compile(
    r"\b(india|canada|uk|ireland|germany|france|australia|singapore|"
    r"apac|emea|europe|latam|brazil|mexico|japan|korea)\b",
    re.IGNORECASE,
)

_LOC_ALLOW = re.compile(
    r"\bremote\b|san francisco|bay area|san jose|santa clara|sunnyvale|"
    r"palo alto|mountain view|oakland|berkeley|"
    r"united states|usa|\bu\.s\b",
    re.IGNORECASE,
)


def _location_ok(location: str) -> bool:
    loc = location.strip()
    if not loc:
        return True                        # no location info → allow through
    if _LOC_DENY.search(loc):
        return False                       # explicitly non-US → deny
    return bool(_LOC_ALLOW.search(loc))   # US / Remote → allow


# ── HTML → plain text ─────────────────────────────────────────────────────────

_HTML_TAG   = re.compile(r"<[^>]+>")
_WHITESPACE = re.compile(r"\s{2,}")


def _html_to_text(html: str, max_chars: int = 3000) -> str:
    text = _HTML_TAG.sub(" ", html or "")
    text = _WHITESPACE.sub(" ", text).strip()
    return text[:max_chars]


# ── Greenhouse ────────────────────────────────────────────────────────────────

async def fetch_greenhouse(slug: str, company_name: str) -> List[dict]:
    """
    Fetch all open jobs from a Greenhouse board.
    Returns location-filtered job dicts.
    """
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPStatusError as exc:
        logger.log_event(f"WARN Greenhouse {slug}: HTTP {exc.response.status_code}")
        return []
    except Exception as exc:
        logger.log_event(f"WARN Greenhouse {slug}: {type(exc).__name__}: {exc}")
        return []

    all_jobs = data.get("jobs", [])
    kept = []
    for raw in all_jobs[:_MAX_PER_COMPANY]:
        location = raw.get("location", {}).get("name", "") or ""
        if not _location_ok(location):
            continue
        kept.append({
            "title":        raw.get("title", ""),
            "company":      company_name,
            "location":     location,
            "url":          raw.get("absolute_url", ""),
            "description":  _html_to_text(raw.get("content", "")),
            "posted_date":  _gh_date(raw.get("updated_at", "")),
            "ats_source":   "greenhouse",
        })

    logger.log_event(
        f"Greenhouse {slug}: {len(kept)} kept "
        f"(of {len(all_jobs)} total, location-filtered)"
    )
    return kept


def _gh_date(updated_at: str) -> str:
    try:
        return datetime.fromisoformat(
            updated_at.replace("Z", "+00:00")
        ).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ── Lever ─────────────────────────────────────────────────────────────────────

async def fetch_lever(slug: str, company_name: str) -> List[dict]:
    """
    Fetch all open jobs from a Lever job board.
    Returns location-filtered job dicts.
    """
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            postings = resp.json()
    except httpx.HTTPStatusError as exc:
        logger.log_event(f"WARN Lever {slug}: HTTP {exc.response.status_code}")
        return []
    except Exception as exc:
        logger.log_event(f"WARN Lever {slug}: {type(exc).__name__}: {exc}")
        return []

    if not isinstance(postings, list):
        logger.log_event(f"WARN Lever {slug}: unexpected response shape")
        return []

    kept = []
    for raw in postings[:_MAX_PER_COMPANY]:
        location = (raw.get("categories") or {}).get("location", "") or ""
        if not _location_ok(location):
            continue

        # Lever description: try structured content blocks first, fall back to HTML
        description = _lever_description(raw)

        kept.append({
            "title":        raw.get("text", ""),
            "company":      company_name,
            "location":     location,
            "url":          raw.get("hostedUrl", ""),
            "description":  description,
            "posted_date":  _lever_date(raw.get("createdAt", 0)),
            "ats_source":   "lever",
        })

    logger.log_event(
        f"Lever {slug}: {len(kept)} kept "
        f"(of {len(postings)} total, location-filtered)"
    )
    return kept


def _lever_description(raw: dict) -> str:
    """Extract plain text from Lever's structured descriptionBody, or fall back to HTML."""
    body = raw.get("descriptionBody") or {}
    # Lever sometimes returns descriptionBody as a plain HTML string instead of a dict
    if isinstance(body, str):
        text = _html_to_text(body)
        return text if text else _html_to_text(raw.get("description", ""))
    parts = []
    for block in body.get("content", []):
        for item in (block.get("content") or []):
            if item.get("type") == "text":
                parts.append(item.get("text", ""))
    text = " ".join(parts).strip()
    if text:
        return text[:3000]
    # Fall back to raw HTML description
    return _html_to_text(raw.get("description", ""))


def _lever_date(ts_ms) -> str:
    """Convert Lever's createdAt millisecond epoch to YYYY-MM-DD."""
    try:
        return datetime.fromtimestamp(
            int(ts_ms) / 1000, tz=timezone.utc
        ).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ── Workday (stub) ────────────────────────────────────────────────────────────

async def fetch_workday(slug: str, company_name: str, config: dict) -> List[dict]:
    """
    Workday job APIs are not standardised — each company has a different
    POST endpoint and tenant configuration.  This stub logs a warning and
    returns an empty list until bespoke implementations are added.

    TODO: implement CrowdStrike, Proofpoint Workday scrapers.
    """
    logger.log_event(
        f"WARN Workday scraper not yet implemented for {company_name} "
        f"(slug={slug}) — skipping"
    )
    return []
