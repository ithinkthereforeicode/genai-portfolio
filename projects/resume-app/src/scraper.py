# src/scraper.py
"""
scraper.py — LinkedIn job search via Playwright browser automation.
Two-phase scraping:
  Phase 1: scrape_job_cards()  — get all cards (title, company, url) from search page
  Phase 2: fetch_descriptions() — visit only the jobs that pass the title filter
This minimises LinkedIn page loads and avoids rate limiting.
"""

import asyncio
import random
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote_plus
from playwright.async_api import async_playwright, Page

from src.logger import logger

SESSION_FILE = Path(__file__).parent.parent / "data" / "linkedin_session.json"


def _sanitize_cookies(cookies: list) -> list:
    """
    Normalize cookies to Playwright's expected format.
    - Drop cookies whose value contains non-printable/binary characters (bad decrypt)
    - sameSite must be "Strict", "Lax", or "None"; "None" requires secure=True
    - path defaults to "/"
    - drop cookies with empty name or value
    """
    VALID_SAMESITE = {"Strict", "Lax", "None"}
    clean = []
    for c in cookies:
        name = c.get("name", "")
        value = c.get("value", "")
        if not name or not value:
            continue
        # Reject if value has non-printable ASCII (garbled decryption)
        try:
            value.encode("ascii")
            if any(ord(ch) < 32 for ch in value):
                continue
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        is_secure = bool(c.get("secure", False))
        raw_ss = c.get("sameSite", "Lax")
        if raw_ss not in VALID_SAMESITE:
            raw_ss = "Lax"
        if raw_ss == "None" and not is_secure:
            raw_ss = "Lax"
        clean.append({**c, "path": c.get("path") or "/", "sameSite": raw_ss})
    return clean


def _load_session() -> Optional[dict]:
    """Load and sanitize saved LinkedIn session state if available."""
    if SESSION_FILE.exists():
        import json
        with open(SESSION_FILE) as f:
            data = json.load(f)
        if "cookies" in data:
            data["cookies"] = _sanitize_cookies(data["cookies"])
        return data
    return None


def _screenshot_dir(run_id: str) -> Optional[Path]:
    if not run_id:
        return None
    base = Path(__file__).parent.parent / "data" / "screenshots" / run_id
    base.mkdir(parents=True, exist_ok=True)
    return base


async def _random_delay(min_s: float = 1.0, max_s: float = 3.0) -> None:
    await asyncio.sleep(random.uniform(min_s, max_s))


async def _parse_job_card(card) -> Optional[dict]:
    """
    Extract job metadata from a LinkedIn search card.
    Handles both anonymous (base-card) and authenticated (job-card-list) layouts.
    """
    try:
        # Title — authenticated uses job-card-list__title--link or span inside it
        title_el = await card.query_selector(
            ".job-card-list__title, .job-card-list__title--link, "
            ".base-search-card__title, .jobs-unified-top-card__job-title"
        )
        # Company
        company_el = await card.query_selector(
            ".job-card-container__primary-description, "
            ".job-card-list__company-name, "
            ".base-search-card__subtitle, "
            ".job-card-container__company-name"
        )
        # Location
        location_el = await card.query_selector(
            ".job-card-container__metadata-item, "
            ".job-search-card__location, "
            ".job-card-container__metadata-wrapper li"
        )
        # Link — authenticated wraps in <a class="job-card-list__title--link">
        link_el = await card.query_selector(
            "a.job-card-list__title--link, "
            "a.job-card-list__title, "
            "a.base-card__full-link, "
            "a[href*='/jobs/view/']"
        )
        time_el = await card.query_selector("time")

        if not title_el or not link_el:
            return None

        url = await link_el.get_attribute("href") or ""
        # Strip tracking params — keep the stable /jobs/view/.../ part
        if "?" in url:
            url = url.split("?")[0]

        return {
            "title":       (await title_el.inner_text()).strip(),
            "company":     (await company_el.inner_text()).strip() if company_el else "Unknown",
            "location":    (await location_el.inner_text()).strip() if location_el else "Unknown",
            "posted_date": await time_el.get_attribute("datetime") if time_el else "",
            "url":         url,
            "description": "",
        }
    except Exception:
        return None


async def _extract_page_details(page: Page) -> dict:
    """
    Extract description and company_size from a LinkedIn job detail page.
    Returns {"description": str, "company_size": str}.
    Falls back to JSON-LD schema which LinkedIn embeds even on throttled pages.
    """
    import json as _json
    import re

    description = ""
    company_size = ""

    # ── Description ───────────────────────────────────────────────────────────
    for selector in [
        ".show-more-less-html__markup",
        ".jobs-description-content__text",
        ".description__text--rich",
        ".description__text",
        "#job-details",
    ]:
        el = await page.query_selector(selector)
        if el:
            text = (await el.inner_text()).strip()
            if len(text) > 50:
                description = text
                break

    # ── Company size (CSS) ────────────────────────────────────────────────────
    # LinkedIn shows "1,001–5,000 employees" in the job insights section
    if not company_size:
        try:
            company_size = await page.evaluate(r"""
                () => {
                    const pattern = /[\d,]+[\s–\-]+[\d,]+\s+employees|[\d,]+\+?\s+employees/i;
                    const walker = document.createTreeWalker(
                        document.body, NodeFilter.SHOW_TEXT, null, false
                    );
                    let node;
                    while ((node = walker.nextNode())) {
                        const t = node.textContent.trim();
                        if (pattern.test(t) && t.length < 60) return t;
                    }
                    return '';
                }
            """) or ""
        except Exception:
            pass

    # ── JSON-LD fallback (description + company size) ─────────────────────────
    try:
        scripts = await page.query_selector_all('script[type="application/ld+json"]')
        for script in scripts:
            raw = await script.inner_text()
            data = _json.loads(raw)

            # Description from JSON-LD
            if not description:
                desc = data.get("description", "")
                if len(desc) > 50:
                    clean = re.sub(r"<[^>]+>", " ", desc)
                    clean = re.sub(r"\s+", " ", clean).strip()
                    if len(clean) > 50:
                        description = clean

            # Company size from JSON-LD hiringOrganization
            if not company_size:
                org = data.get("hiringOrganization", {})
                emp = org.get("numberOfEmployees", {})
                if isinstance(emp, dict):
                    mn = emp.get("minValue")
                    mx = emp.get("maxValue")
                    if mn and mx:
                        company_size = f"{mn:,}–{mx:,} employees"
                    elif mn:
                        company_size = f"{mn:,}+ employees"
                elif isinstance(emp, (int, float)) and emp > 0:
                    company_size = f"{int(emp):,} employees"
    except Exception:
        pass

    return {"description": description, "company_size": company_size.strip()}


async def _fetch_job_details(page: Page, url: str) -> dict:
    """
    Navigate to a job page and return {"description": str, "company_size": str}.
    Retries once with a longer delay on login wall or empty result.
    """
    for attempt in range(2):
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=25000)
            await _random_delay(2.5 + attempt * 2.0, 4.5 + attempt * 2.0)

            # Detect login wall early
            body = await page.inner_text("body")
            if "Sign in" in body and len(body) < 3000:
                logger.log_debug(f"LinkedIn login wall (attempt {attempt+1}): {url}")
                if attempt == 0:
                    await _random_delay(4.0, 7.0)
                    continue
                break

            details = await _extract_page_details(page)
            if details["description"]:
                return details

            if attempt == 0:
                logger.log_debug(f"No description found (attempt 1), retrying: {url}")
                await _random_delay(3.0, 5.0)

        except Exception as e:
            logger.log_debug(f"Job detail fetch error (attempt {attempt+1}) {url}: {e}")
            if attempt == 0:
                await _random_delay(3.0, 5.0)

    logger.log_debug(f"Job details unavailable after retries: {url}")
    return {"description": "", "company_size": ""}


async def _scroll_to_load_cards(page, max_results: int, screenshot_dir) -> list:
    """
    Scroll down the LinkedIn search page until we have max_results cards
    or no new cards appear (end of results).
    Returns the list of card elements.
    Handles both authenticated (jobs-search-results__list-item) and
    anonymous (base-card) LinkedIn layouts.
    """
    # Authenticated LinkedIn uses different selectors than anonymous
    CARD_SEL = (
        ".job-card-list__entity-lockup, "
        ".base-card, "
        ".jobs-search-results__list-item, "
        ".scaffold-layout__list-item"
    )
    prev_count = 0
    stall_rounds = 0

    for scroll_round in range(12):  # max 12 scrolls = ~144 jobs
        cards = await page.query_selector_all(CARD_SEL)
        current_count = len(cards)
        logger.log_debug(f"Scroll {scroll_round + 1}: {current_count} cards visible")

        if current_count >= max_results:
            break

        if current_count == prev_count:
            stall_rounds += 1
            if stall_rounds >= 2:
                logger.log_debug("No new cards after 2 scrolls — reached end of results")
                break
        else:
            stall_rounds = 0

        prev_count = current_count

        # Scroll to bottom of the page to trigger LinkedIn's lazy load
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await _random_delay(2.0, 3.5)

        if screenshot_dir and scroll_round == 0:
            await page.screenshot(path=str(screenshot_dir / "01-search-scrolled.png"))

    return await page.query_selector_all(CARD_SEL)


async def scrape_job_cards(
    query: str,
    location: str = "United States",
    max_results: int = 60,
    max_days: int = 1,
    run_id: str = "",
) -> List[dict]:
    """
    Phase 1 — Scrape job cards from LinkedIn search results.
    Scrolls down to trigger lazy loading until max_results cards are collected.
    Returns list of dicts with title, company, location, posted_date, url.
    No descriptions yet (fast, minimal page loads).
    """
    results = []
    f_tpr = f"r{max_days * 86400}"
    # Proper encoding handles boolean operators: (, ), ", AND, OR, spaces
    search_url = (
        f"https://www.linkedin.com/jobs/search/"
        f"?keywords={quote_plus(query)}"
        f"&location={quote_plus(location)}"
        f"&f_WT=2"
        f"&f_TPR={f_tpr}"
        f"&sortBy=DD"
    )
    screenshot_dir = _screenshot_dir(run_id)
    logger.log_debug(f"LinkedIn URL: {search_url}")

    logger.log_debug("Running as anonymous (avoids LinkedIn redirect loops from partial session)")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        )
        page = await ctx.new_page()

        try:
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await _random_delay(2.0, 4.0)

            if screenshot_dir:
                await page.screenshot(path=str(screenshot_dir / "01-search-results.png"))

            # Scroll down to load all cards (LinkedIn infinite scroll)
            cards = await _scroll_to_load_cards(page, max_results, screenshot_dir)
            logger.log_debug(f"Found {len(cards)} total cards after scrolling")

            for card in cards[:max_results]:
                job = await _parse_job_card(card)
                if job:
                    results.append(job)
                await _random_delay(0.2, 0.5)

        except Exception as e:
            logger.log_debug(f"Search page scrape error: {e}")
        finally:
            await browser.close()

    logger.log_debug(f"Scraped {len(results)} job cards")
    return results


_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


async def fetch_descriptions(
    jobs: List[dict],
    run_id: str = "",
    max_concurrent: int = 3,
) -> List[dict]:
    """
    Phase 2 — Fetch full job descriptions for a filtered list of jobs.
    Mutates and returns the list.

    Optimisations:
      1. Cache hit  — skip Playwright entirely if description was fetched recently (7-day TTL).
      2. Parallel   — up to max_concurrent pages open simultaneously (default 3).
                      Each gets its own browser context to avoid session bleed.

    Only call this AFTER title filtering — minimises LinkedIn page loads.
    """
    from src.desc_cache import get_cached, save_to_cache

    screenshot_dir = _screenshot_dir(run_id)

    # ── Phase 2a: serve cache hits immediately ────────────────────────────────
    to_fetch: List[dict] = []
    cache_hits = 0
    for job in jobs:
        url = job.get("url", "")
        if not url:
            continue
        cached = get_cached(url)
        if cached:
            job["description"] = cached["description"]
            job["company_size"] = cached.get("company_size", "")
            cache_hits += 1
        else:
            to_fetch.append(job)

    if cache_hits:
        logger.log_debug(f"Cache hits: {cache_hits}/{len(jobs)} jobs served from cache — {len(to_fetch)} to fetch")

    if not to_fetch:
        logger.log_debug("All descriptions served from cache — no Playwright needed")
        return jobs

    # ── Phase 2b: parallel fetch for remaining jobs ───────────────────────────
    sem = asyncio.Semaphore(max_concurrent)
    first_screenshot_done = False

    async def _fetch_one(job: dict, idx: int, browser) -> None:
        nonlocal first_screenshot_done
        async with sem:
            url = job.get("url", "")
            logger.log_debug(f"Fetching ({idx}/{len(to_fetch)}): {job['title']} @ {job['company']}")
            ctx = await browser.new_context(user_agent=_UA)
            page = await ctx.new_page()
            try:
                details = await _fetch_job_details(page, url)
                job["description"] = details["description"]
                job["company_size"] = details["company_size"]

                if details["description"]:
                    await save_to_cache(url, details)

                if screenshot_dir and not first_screenshot_done:
                    first_screenshot_done = True
                    await page.screenshot(path=str(screenshot_dir / "02-first-job-detail.png"))
            except Exception as e:
                logger.log_debug(f"Fetch error for {url}: {e}")
            finally:
                await page.close()
                await ctx.close()

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            tasks = [_fetch_one(job, i + 1, browser) for i, job in enumerate(to_fetch)]
            await asyncio.gather(*tasks)
        except Exception as e:
            logger.log_debug(f"Description batch error: {e}")
        finally:
            await browser.close()

    fetched = sum(1 for j in jobs if j.get("description"))
    logger.log_debug(
        f"Descriptions done: {fetched}/{len(jobs)} "
        f"({cache_hits} from cache, {fetched - cache_hits} freshly fetched)"
    )
    return jobs


# ── Convenience wrapper (backwards-compatible) ────────────────────────────────

async def search_linkedin(
    query: str,
    location: str = "United States",
    max_results: int = 60,
    headless: bool = True,
    run_id: str = "",
    max_days: int = 1,
) -> List[dict]:
    """Legacy single-phase search (cards + descriptions). Use two-phase via job_picker."""
    jobs = await scrape_job_cards(query, location, max_results, max_days, run_id)
    jobs = await fetch_descriptions(jobs, run_id)
    return jobs
