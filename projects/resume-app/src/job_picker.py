# src/job_picker.py
"""
job_picker.py — Entry point for job search runs.
Orchestrates: scraper -> filter -> RunResult (with kept + skipped).
"""

import asyncio
from datetime import datetime, date, timezone, timedelta
from typing import List

from src.config import load_shared_criteria, load_track, build_linkedin_query
from src.scraper import scrape_job_cards, fetch_descriptions
from src.job_filter import filter_jobs, _title_excluded
from src.models import JobResult, SkippedJob, RunResult
from src.store import get_seen_ids, get_shown_ids, mark_shown, _extract_job_id
from src.logger import logger

TRACKS = ["generic-saas", "data-ai", "identity-security"]

# Fallback queries if track YAML has no search_query field
TRACK_QUERIES = {
    "generic-saas": "VP of Engineering OR Director of Engineering",
    "data-ai": "VP of Data AI OR Director of Machine Learning",
    "identity-security": "VP of Identity OR Director of Security Engineering",
}


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d-%H%M")


async def _search_one_track(track_name: str, criteria: dict, run_id: str = ""):
    """
    Two-phase search for a single track:
      1. Scrape all cards from LinkedIn (fast, one page load)
      2. Apply title filter — drop obvious mismatches before any description fetch
      3. Fetch descriptions only for title-passing jobs
      4. LLM filter + score
    """
    from src.models import SkippedJob
    from src.job_filter import FilterResult

    track_cfg = load_track(track_name)
    query = (
        track_cfg.get("search_query")
        or build_linkedin_query(track_cfg)
        or TRACK_QUERIES.get(track_name, track_name)
    )
    location = "United States" if criteria.get("location", {}).get("country") == "US" else "Worldwide"
    max_days = criteria.get("posting", {}).get("max_days", 1)
    domain_excludes = [kw.lower() for kw in track_cfg.get("keywords", {}).get("domain_exclude", [])]

    logger.log_event(f"Scraping track: {track_name} — query: \"{query[:80]}\" (last {max_days} days)")
    logger.log_debug(f"LinkedIn query (full): {query}")

    # Phase 1 — scrape cards (scrolls to load up to 60)
    cards = await scrape_job_cards(query, location, max_results=60, max_days=max_days, run_id=run_id)
    logger.log_event(f"Track {track_name}: {len(cards)} cards scraped from LinkedIn")

    # Phase 2a — date gate: drop cards older than max_days
    # LinkedIn's f_TPR filter uses repost dates, not original post dates.
    # The posted_date on the card is the true original date — check it ourselves.
    cutoff = date.today() - timedelta(days=max_days)
    date_skipped: List[SkippedJob] = []
    date_passing: List[dict] = []
    for card in cards:
        pd = card.get("posted_date", "")
        try:
            job_date = date.fromisoformat(pd[:10])  # handles "2026-08-25" and "2026-08-25T..."
            if job_date < cutoff:
                date_skipped.append(SkippedJob(
                    title=card["title"], company=card.get("company", ""),
                    url=card.get("url", ""),
                    reason=f"Reposted old listing — original post date {pd[:10]} is older than {max_days}d cutoff",
                    track=track_name,
                ))
                logger.log_debug(f"Date filter: {card['title']} @ {card.get('company')} posted {pd[:10]} — skipped")
                continue
        except Exception:
            pass  # no date → allow through
        date_passing.append(card)

    if date_skipped:
        logger.log_event(
            f"Track {track_name}: {len(date_skipped)} reposted/old listings dropped by date filter"
        )

    # Phase 2b — filter explicitly discarded jobs; flag previously-shown ones
    # seen_ids  = explicitly discarded by user → skip entirely
    # shown_ids = appeared in a previous run but not discarded → keep, label it
    seen_ids = get_seen_ids()
    shown_ids = get_shown_ids()
    seen_skipped: List[SkippedJob] = []
    fresh: List[dict] = []
    for card in date_passing:
        job_id = _extract_job_id(card.get("url", ""))
        if job_id in seen_ids:
            # Explicitly discarded — drop completely
            seen_skipped.append(SkippedJob(
                title=card["title"], company=card.get("company", ""),
                url=card.get("url", ""),
                reason="Discarded by user",
                track=track_name,
            ))
            logger.log_debug(f"Discard filter: {card['title']} @ {card.get('company')} — was discarded")
        else:
            # Not discarded — pass through; flag if it was shown before
            if job_id in shown_ids:
                card["previously_shown"] = True
                logger.log_debug(f"Previously shown: {card['title']} @ {card.get('company')}")
            fresh.append(card)

    if seen_skipped:
        logger.log_event(
            f"Track {track_name}: {len(seen_skipped)} previously-discarded jobs filtered out"
        )

    # Phase 2c — title filter before any description fetch
    title_skipped: List[SkippedJob] = []
    passing: List[dict] = []
    for card in fresh:
        kw = _title_excluded(card.get("title", ""), domain_excludes)
        if kw:
            title_skipped.append(SkippedJob(
                title=card["title"], company=card.get("company", ""),
                url=card.get("url", ""),
                reason=f'Title contains excluded domain: "{kw}"',
                track=track_name,
            ))
        else:
            passing.append(card)

    prev_shown_count = sum(1 for c in fresh if c.get("previously_shown"))
    logger.log_event(
        f"Track {track_name}: {len(passing)} passed all pre-filters "
        f"(date:{len(date_skipped)} discarded:{len(seen_skipped)} title:{len(title_skipped)} dropped, "
        f"{prev_shown_count} previously shown) — fetching descriptions"
    )

    # Phase 3 — fetch descriptions only for passing jobs
    passing = await fetch_descriptions(passing, run_id=run_id)

    # Phase 4 — LLM filter + score
    result = await filter_jobs(passing, track_name)

    # Merge all skip sources: date + seen + title + LLM
    combined = FilterResult(
        kept=result.kept,
        skipped=date_skipped + seen_skipped + title_skipped + result.skipped,
    )
    logger.log_event(
        f"Track {track_name}: {len(combined.kept)} kept, "
        f"{len(combined.skipped)} total filtered"
    )
    return combined


async def run_job_search(
    track: str = "all",
    triggered_by: str = "ui",
) -> RunResult:
    """
    Run a job search for one or all tracks.
    Returns a RunResult with all matched jobs and skipped jobs.
    """
    run_id = _run_id()
    logger.clear()
    started_at = datetime.now(timezone.utc).isoformat()
    logger.log_event(f"Run started — track: {track}, triggered_by: {triggered_by}")

    criteria = load_shared_criteria()
    tracks_to_search = TRACKS if track == "all" else [track]

    all_kept: List[JobResult] = []
    all_skipped: List[SkippedJob] = []

    for track_name in tracks_to_search:
        result = await _search_one_track(track_name, criteria, run_id=run_id)
        all_kept.extend(result.kept)
        all_skipped.extend(result.skipped)

    # Mark all kept jobs as "shown" (not discarded) so future runs can label them.
    # seen_urls.json is ONLY written by discard_job() / auto_discard_old_results().
    mark_shown([j.url for j in all_kept])

    completed_at = datetime.now(timezone.utc).isoformat()
    logger.log_event(f"Run complete — {len(all_kept)} jobs kept, {len(all_skipped)} filtered. run_id: {run_id}")
    logger.save(run_id)

    return RunResult(
        run_id=run_id,
        track=track,
        triggered_by=triggered_by,
        started_at=started_at,
        completed_at=completed_at,
        jobs=all_kept,
        skipped=all_skipped,
    )
