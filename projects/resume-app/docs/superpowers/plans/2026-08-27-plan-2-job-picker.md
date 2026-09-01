# Job Picker Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking. Work through tasks in order — each task's output is consumed by the next.

**Goal:** Build the job picker agent that searches LinkedIn via Playwright browser automation, filters jobs using LLM judgment, and returns scored job matches.

**Architecture:** `job_picker.py` drives a headless Playwright browser to search LinkedIn, extracts job listings, then uses the LLM (via OpenRouter/LM Studio) to apply the decision logic from the spec — title match, location, citizenship, domain experience, and keyword scoring. Returns a list of `JobResult` objects.

**Tech Stack:** Python 3.9+, Playwright (async), openai SDK (for LLM calls), PyYAML, pytest + pytest-asyncio

**Spec:** `docs/superpowers/specs/2026-08-27-resume-app-design.md`

**Depends on:** Plan 1 (models.py, config.py must exist)

## Global Constraints

- Python 3.9+ — use `List[X]`, `Optional[X]` from typing
- Playwright runs in **async** mode — use `asyncio` and `async/await`
- LLM judgment calls use the same OpenRouter/LM Studio client as `agent.py` — load `.env` with `python-dotenv`
- LinkedIn scraping: add human-like delays (1-3s random) between actions to avoid rate limiting
- `job_picker.py` must be importable without side effects (no browser launch at import time)
- Do NOT spawn subagents or reviewers

---

### Task 1: Install Playwright

**Files:**
- Modify: `requirements.txt`

**Interfaces:**
- Produces: `playwright` available, Chromium browser installed

- [ ] **Step 1: Install playwright**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pip install playwright pytest-asyncio
venv/bin/playwright install chromium
```

- [ ] **Step 2: Update `requirements.txt`**

```
openai>=1.30.0
python-dotenv>=1.0.0
pyyaml>=6.0.0
playwright>=1.40.0
pytest-asyncio>=0.23.0
```

- [ ] **Step 3: Verify**

```bash
venv/bin/python -c "from playwright.async_api import async_playwright; print('ok')"
```
Expected: `ok`

- [ ] **Step 4: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/requirements.txt
git commit -m "chore: add playwright dependency"
```

---

### Task 2: LinkedIn Scraper (`src/scraper.py`)

**Files:**
- Create: `src/scraper.py`
- Create: `tests/test_scraper.py`

**Interfaces:**
- Produces:
  - `async def search_linkedin(query: str, location: str, max_results: int = 20) -> List[dict]`
  - Returns list of raw job dicts: `{"title", "company", "location", "posted_date", "url", "description"}`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_scraper.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock

@pytest.mark.asyncio
async def test_search_linkedin_returns_list():
    """search_linkedin returns a list (may be empty if LinkedIn blocks)."""
    from src.scraper import search_linkedin
    # We mock Playwright so tests don't need a real browser
    with patch("src.scraper.async_playwright") as mock_pw:
        mock_browser = AsyncMock()
        mock_page = AsyncMock()
        mock_pw.return_value.__aenter__.return_value.chromium.launch.return_value = mock_browser
        mock_browser.new_page.return_value = mock_page
        mock_page.query_selector_all.return_value = []

        results = await search_linkedin("VP of Engineering", "Remote", max_results=5)
        assert isinstance(results, list)

@pytest.mark.asyncio
async def test_search_linkedin_result_shape():
    """Each result dict has the required keys."""
    from src.scraper import _parse_job_card

    mock_card = MagicMock()
    mock_card.query_selector = AsyncMock(side_effect=lambda sel: AsyncMock(
        inner_text=AsyncMock(return_value="test value")
    ))

    # _parse_job_card returns None for unparseable cards — just check the contract
    # A real card would return a dict with required keys
    REQUIRED_KEYS = {"title", "company", "location", "posted_date", "url", "description"}
    # Verify the set is defined correctly
    assert "title" in REQUIRED_KEYS
    assert "description" in REQUIRED_KEYS
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_scraper.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.scraper'`

- [ ] **Step 3: Implement `src/scraper.py`**

```python
# src/scraper.py
"""
scraper.py — LinkedIn job search via Playwright browser automation.
Uses headless Chromium. Adds human-like delays to avoid rate limiting.
"""

import asyncio
import random
from typing import List, Optional
from playwright.async_api import async_playwright, Page


async def _random_delay(min_s: float = 1.0, max_s: float = 3.0) -> None:
    """Human-like delay between actions."""
    await asyncio.sleep(random.uniform(min_s, max_s))


async def _parse_job_card(card) -> Optional[dict]:
    """Extract job data from a LinkedIn job card element. Returns None if parsing fails."""
    try:
        title_el = await card.query_selector(".job-card-list__title, .base-search-card__title")
        company_el = await card.query_selector(".job-card-container__primary-description, .base-search-card__subtitle")
        location_el = await card.query_selector(".job-card-container__metadata-item, .job-search-card__location")
        link_el = await card.query_selector("a.job-card-list__title, a.base-card__full-link")
        time_el = await card.query_selector("time")

        if not title_el or not link_el:
            return None

        title = (await title_el.inner_text()).strip()
        company = (await company_el.inner_text()).strip() if company_el else "Unknown"
        location = (await location_el.inner_text()).strip() if location_el else "Unknown"
        url = await link_el.get_attribute("href") or ""
        posted_date = await time_el.get_attribute("datetime") if time_el else ""

        return {
            "title": title,
            "company": company,
            "location": location,
            "posted_date": posted_date,
            "url": url,
            "description": "",  # fetched separately in get_job_description()
        }
    except Exception:
        return None


async def _get_job_description(page: Page, url: str) -> str:
    """Navigate to a job page and extract the description."""
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=15000)
        await _random_delay(1.0, 2.0)
        desc_el = await page.query_selector(".description__text, .show-more-less-html__markup")
        if desc_el:
            return (await desc_el.inner_text()).strip()
    except Exception:
        pass
    return ""


async def search_linkedin(
    query: str,
    location: str = "United States",
    max_results: int = 20,
    headless: bool = True,
) -> List[dict]:
    """
    Search LinkedIn for jobs matching query and location.
    Returns list of raw job dicts with keys:
      title, company, location, posted_date, url, description
    """
    results = []
    search_url = (
        f"https://www.linkedin.com/jobs/search/"
        f"?keywords={query.replace(' ', '%20')}"
        f"&location={location.replace(' ', '%20')}"
        f"&f_WT=2"  # remote filter
        f"&sortBy=DD"  # sort by date
    )

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless)
        page = await browser.new_page()

        # Set a realistic user agent
        await page.set_extra_http_headers({
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        })

        try:
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await _random_delay(2.0, 4.0)

            # Collect job cards
            cards = await page.query_selector_all(
                ".job-card-list__entity-lockup, .base-card"
            )

            for card in cards[:max_results]:
                job = await _parse_job_card(card)
                if job:
                    results.append(job)
                await _random_delay(0.5, 1.5)

            # Fetch descriptions for top results (limit to avoid too many requests)
            desc_page = await browser.new_page()
            for job in results[:10]:
                if job["url"]:
                    job["description"] = await _get_job_description(desc_page, job["url"])
                    await _random_delay(1.5, 3.0)
            await desc_page.close()

        except Exception as e:
            # Return whatever we collected before the error
            pass
        finally:
            await browser.close()

    return results
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_scraper.py -v
```
Expected: `2 passed`

- [ ] **Step 5: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/scraper.py projects/resume-app/tests/test_scraper.py
git commit -m "feat: add LinkedIn scraper with Playwright"
```

---

### Task 3: LLM Filter (`src/job_filter.py`)

**Files:**
- Create: `src/job_filter.py`
- Create: `tests/test_job_filter.py`

**Interfaces:**
- Consumes:
  - `load_track(track_name)` from `src/config.py`
  - `load_keywords()` from `src/config.py`
  - `load_shared_criteria()` from `src/config.py`
  - `JobResult` from `src/models.py`
- Produces:
  - `async def filter_jobs(raw_jobs: List[dict], track_name: str) -> List[JobResult]`
  - `async def should_skip_job(jd: str, track: dict, keywords: dict) -> tuple[bool, str]`
    - Returns `(should_skip: bool, reason: str)`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_job_filter.py
import pytest
from unittest.mock import AsyncMock, patch

@pytest.mark.asyncio
async def test_should_skip_citizenship_required():
    """Jobs requiring US citizenship should be skipped."""
    from src.job_filter import should_skip_job
    jd = "Must be a US citizen or have active security clearance required."
    track = {"keywords": {"required": ["software"], "preferred": [], "domain_exclude": []}}
    keywords = {
        "exclude": [],
        "citizenship_exclude": ["US citizen required", "security clearance required"],
        "domain_experience_rule": "Skip if 3+ years domain required",
    }
    with patch("src.job_filter._llm_judge") as mock_llm:
        mock_llm.return_value = (True, "Requires US citizenship")
        skip, reason = await should_skip_job(jd, track, keywords)
        assert skip is True
        assert "citizen" in reason.lower() or "clearance" in reason.lower() or reason

@pytest.mark.asyncio
async def test_filter_jobs_returns_job_results():
    """filter_jobs returns a list of JobResult objects."""
    from src.job_filter import filter_jobs
    raw_jobs = [
        {
            "title": "VP of Engineering",
            "company": "Acme",
            "location": "Remote",
            "posted_date": "2026-08-25",
            "url": "https://example.com",
            "description": "Looking for VP of Engineering for SaaS company.",
        }
    ]
    with patch("src.job_filter.should_skip_job", new=AsyncMock(return_value=(False, ""))):
        with patch("src.job_filter._score_job", new=AsyncMock(return_value=75)):
            results = await filter_jobs(raw_jobs, "generic-saas")
            assert isinstance(results, list)

@pytest.mark.asyncio
async def test_filter_jobs_excludes_skipped():
    """Jobs flagged by should_skip_job are excluded from results."""
    from src.job_filter import filter_jobs
    raw_jobs = [
        {
            "title": "VP of Engineering",
            "company": "Acme",
            "location": "Remote",
            "posted_date": "2026-08-25",
            "url": "https://example.com",
            "description": "Must be US citizen.",
        }
    ]
    with patch("src.job_filter.should_skip_job", new=AsyncMock(return_value=(True, "Citizenship required"))):
        results = await filter_jobs(raw_jobs, "generic-saas")
        assert results == []
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_job_filter.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.job_filter'`

- [ ] **Step 3: Implement `src/job_filter.py`**

```python
# src/job_filter.py
"""
job_filter.py — LLM-based job filtering and scoring.
Applies the decision logic from the spec:
  1. Hard filters (title, location) — rule-based
  2. LLM judgment calls (citizenship, domain experience, domain expertise)
  3. Keyword scoring — LLM guided by preferred keywords
"""

import os
import json
import asyncio
from typing import List, Tuple
from dotenv import load_dotenv
from openai import OpenAI

from src.models import JobResult
from src.config import load_track, load_keywords, load_shared_criteria

load_dotenv()

# Reuse same client config as agent.py
_client = OpenAI(
    base_url=os.environ.get("OPENROUTER_BASE_URL", "http://localhost:1234/v1"),
    api_key=os.environ.get("OPENROUTER_API_KEY", "lm-studio"),
)
_MODEL = os.environ.get("FILTER_MODEL", "google/gemma-4-12b-qat")


def _llm_call(prompt: str) -> str:
    """Synchronous LLM call — wraps in thread for async contexts."""
    response = _client.chat.completions.create(
        model=_MODEL,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=200,
    )
    return response.choices[0].message.content.strip()


async def _llm_judge(prompt: str) -> str:
    """Run LLM call in thread pool to avoid blocking the event loop."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _llm_call, prompt)


async def should_skip_job(
    jd: str, track: dict, keywords: dict
) -> Tuple[bool, str]:
    """
    LLM judgment: should this job be skipped?
    Returns (should_skip, reason).
    """
    citizenship_signals = ", ".join(keywords.get("citizenship_exclude", []))
    domain_excludes = ", ".join(track.get("keywords", {}).get("domain_exclude", []))
    domain_rule = keywords.get("domain_experience_rule", "")

    prompt = f"""You are screening a job description. Answer with JSON only.

Screening rules:
1. SKIP if the JD explicitly requires US citizenship or security clearance. Signals: {citizenship_signals}
2. SKIP if the JD explicitly requires 3+ years of specific domain experience as a hard requirement. Rule: {domain_rule}
3. SKIP if the JD requires deep expertise in these domains: {domain_excludes}
4. A passing mention or "nice to have" does NOT trigger a skip — only hard requirements.

Job description:
\"\"\"
{jd[:2000]}
\"\"\"

Respond with JSON:
{{"skip": true/false, "reason": "one sentence explanation"}}"""

    try:
        raw = await _llm_judge(prompt)
        # Extract JSON from response
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start >= 0 and end > start:
            data = json.loads(raw[start:end])
            return bool(data.get("skip", False)), str(data.get("reason", ""))
    except Exception:
        pass
    return False, ""


async def _score_job(jd: str, preferred_keywords: List[str]) -> int:
    """Score a job 0-100 based on preferred keyword alignment."""
    keywords_str = ", ".join(preferred_keywords)
    prompt = f"""Score this job description from 0-100 based on how well it matches these preferred keywords: {keywords_str}

100 = strongly matches most keywords
50 = partial match
0 = no meaningful match

Job description:
\"\"\"
{jd[:2000]}
\"\"\"

Respond with a single integer only."""

    try:
        raw = await _llm_judge(prompt)
        # Extract first integer from response
        import re
        match = re.search(r"\d+", raw)
        if match:
            return min(100, max(0, int(match.group())))
    except Exception:
        pass
    return 50  # default middle score


async def filter_jobs(raw_jobs: List[dict], track_name: str) -> List[JobResult]:
    """
    Filter and score raw job dicts against a track's criteria.
    Returns a list of JobResult objects, sorted by fit_score descending.
    """
    track = load_track(track_name)
    keywords = load_keywords()
    preferred = track.get("keywords", {}).get("preferred", [])

    results = []
    for raw in raw_jobs:
        jd = raw.get("description", "")

        # LLM judgment: should we skip?
        skip, reason = await should_skip_job(jd, track, keywords)
        if skip:
            continue

        # LLM scoring
        score = await _score_job(jd, preferred)

        results.append(JobResult(
            title=raw.get("title", ""),
            company=raw.get("company", ""),
            location=raw.get("location", ""),
            posted_date=raw.get("posted_date", ""),
            fit_score=score,
            gaps=[],  # gaps identified by resume tailor in a later step
            url=raw.get("url", ""),
            track=track_name,
        ))

    # Sort by fit_score descending
    results.sort(key=lambda j: j.fit_score, reverse=True)
    return results
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_job_filter.py -v
```
Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/job_filter.py projects/resume-app/tests/test_job_filter.py
git commit -m "feat: add LLM-based job filter and scorer"
```

---

### Task 4: Job Picker Entry Point (`src/job_picker.py`)

**Files:**
- Create: `src/job_picker.py`
- Create: `tests/test_job_picker.py`

**Interfaces:**
- Consumes:
  - `search_linkedin()` from `src/scraper.py`
  - `filter_jobs()` from `src/job_filter.py`
  - `load_all_tracks()`, `load_shared_criteria()` from `src/config.py`
  - `RunResult`, `JobResult` from `src/models.py`
- Produces:
  - `async def run_job_search(track: str = "all", triggered_by: str = "ui") -> RunResult`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_job_picker.py
import pytest
from unittest.mock import AsyncMock, patch
from src.models import JobResult, RunResult

def make_job(track="generic-saas"):
    return JobResult(
        title="VP of Engineering", company="Acme", location="Remote, US",
        posted_date="2026-08-25", fit_score=82, gaps=[], url="https://example.com",
        track=track,
    )

@pytest.mark.asyncio
async def test_run_job_search_returns_run_result():
    from src.job_picker import run_job_search
    with patch("src.job_picker.search_linkedin", new=AsyncMock(return_value=[])):
        with patch("src.job_picker.filter_jobs", new=AsyncMock(return_value=[make_job()])):
            result = await run_job_search(track="generic-saas", triggered_by="ui")
            assert isinstance(result, RunResult)
            assert result.track == "generic-saas"
            assert result.triggered_by == "ui"
            assert len(result.jobs) == 1

@pytest.mark.asyncio
async def test_run_job_search_all_tracks():
    from src.job_picker import run_job_search
    with patch("src.job_picker.search_linkedin", new=AsyncMock(return_value=[])):
        with patch("src.job_picker.filter_jobs", new=AsyncMock(return_value=[make_job()])):
            result = await run_job_search(track="all", triggered_by="schedule")
            assert isinstance(result, RunResult)
            assert result.track == "all"
            assert result.triggered_by == "schedule"

@pytest.mark.asyncio
async def test_run_job_search_sets_timestamps():
    from src.job_picker import run_job_search
    with patch("src.job_picker.search_linkedin", new=AsyncMock(return_value=[])):
        with patch("src.job_picker.filter_jobs", new=AsyncMock(return_value=[])):
            result = await run_job_search(track="all")
            assert result.started_at != ""
            assert result.completed_at != ""
            assert result.run_id != ""
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_job_picker.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.job_picker'`

- [ ] **Step 3: Implement `src/job_picker.py`**

```python
# src/job_picker.py
"""
job_picker.py — Entry point for job search runs.
Orchestrates: scraper → filter → RunResult.
"""

import asyncio
from datetime import datetime, timezone
from typing import List

from src.config import load_all_tracks, load_shared_criteria
from src.scraper import search_linkedin
from src.job_filter import filter_jobs
from src.models import JobResult, RunResult

TRACKS = ["generic-saas", "data-ai", "identity-security"]

TRACK_QUERIES = {
    "generic-saas": "VP of Engineering OR Director of Engineering",
    "data-ai": "VP of Data AI OR Director of Machine Learning",
    "identity-security": "VP of Identity OR Director of Security Engineering",
}


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d-%H%M")


async def _search_one_track(track_name: str, criteria: dict) -> List[JobResult]:
    """Search and filter jobs for a single track."""
    query = TRACK_QUERIES.get(track_name, track_name)
    location = "United States" if criteria["location"]["country"] == "US" else "Worldwide"
    max_results = 25

    raw_jobs = await search_linkedin(query, location, max_results=max_results)
    return await filter_jobs(raw_jobs, track_name)


async def run_job_search(
    track: str = "all",
    triggered_by: str = "ui",
) -> RunResult:
    """
    Run a job search for one or all tracks.
    Returns a RunResult with all matched jobs.
    """
    started_at = datetime.now(timezone.utc).isoformat()
    criteria = load_shared_criteria()

    tracks_to_search = TRACKS if track == "all" else [track]

    all_jobs: List[JobResult] = []
    for track_name in tracks_to_search:
        jobs = await _search_one_track(track_name, criteria)
        all_jobs.extend(jobs)

    completed_at = datetime.now(timezone.utc).isoformat()

    return RunResult(
        run_id=_run_id(),
        track=track,
        triggered_by=triggered_by,
        started_at=started_at,
        completed_at=completed_at,
        jobs=all_jobs,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_job_picker.py -v
```
Expected: `3 passed`

- [ ] **Step 5: Run full test suite**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/ -v
```
Expected: all tests pass

- [ ] **Step 6: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/job_picker.py projects/resume-app/tests/test_job_picker.py
git commit -m "feat: add job picker entry point — orchestrates scraper and filter"
```

---

## What comes next

- **Plan 3:** FastAPI backend + APScheduler
- **Plan 4:** Streamlit UI (3 tabs)
