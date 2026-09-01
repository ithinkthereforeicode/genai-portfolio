# Resume App — AI Job Search Agent

An agentic AI tool that scrapes LinkedIn daily, filters jobs against your profile using an LLM, scores each match, and tracks your application pipeline.

## What it does

1. **Scrapes LinkedIn** — runs configurable boolean search queries, scrolls to collect up to 60 job cards per track, filters by date (no reposted old listings)
2. **Filters with LLM** — pre-filters by title keywords, then uses Claude/OpenRouter/LMStudio to drop jobs requiring domains you don't work in (hardware, regulated industries, defense, etc.)
3. **Scores & ranks** — scores each job 0–100 against your preferred keywords and explains the rationale
4. **Deduplicates** — never shows the same job twice across runs (seen-URL tracking by LinkedIn job ID)
5. **Tracks applications** — pipeline view with statuses: New → Applied → Phone Screen → Interview → Offer / Rejected

## Stack

| Layer | Tech |
|---|---|
| UI | Streamlit (5 tabs) |
| API | FastAPI |
| Scraping | Playwright (headless Chromium) |
| LLM | Anthropic Claude (configurable: OpenRouter, LMStudio) |
| Storage | JSON files (`data/`) |

## Running locally

```bash
# Install deps
python -m venv venv && venv/bin/pip install -r requirements.txt
venv/bin/playwright install chromium

# Copy and fill in your Anthropic key
cp .env.example .env

# Start both services
venv/bin/uvicorn src.api:app --port 8000 --reload &
venv/bin/streamlit run src/app.py --server.port 8501
```

- API: http://localhost:8000
- UI:  http://localhost:8501

## Configuration

| File | Purpose |
|---|---|
| `config/job_criteria.yaml` | Global filters: location, max posting age |
| `config/tracks/*.yaml` | Per-track: search query, keywords, min score, domain excludes |
| `config/keywords.yaml` | Shared keywords: citizenship signals, domain rules |

## Project structure

```
src/
  app.py          — Streamlit UI (Configure / Run / Results / Tracking / Logs)
  api.py          — FastAPI routes
  api_client.py   — UI → API client
  job_picker.py   — Orchestrates the full pipeline per run
  scraper.py      — Playwright LinkedIn scraper (two-phase: cards → descriptions)
  job_filter.py   — LLM-based filter + scorer
  config.py       — Config loaders + build_linkedin_query()
  store.py        — JSON persistence (runs, tracking, seen URLs)
  llm_client.py   — Provider-agnostic LLM wrapper
  logger.py       — Structured run logging
  models.py       — Dataclasses: JobResult, SkippedJob, TrackedJob, RunResult

config/
  job_criteria.yaml
  keywords.yaml
  tracks/
    generic-saas.yaml
    data-ai.yaml
    identity-security.yaml

data/             — gitignored runtime data
  runs/           — per-run JSON results
  tracked_jobs.json
  seen_urls.json  — dedup across runs
  screenshots/    — Playwright debug screenshots

scripts/
  save_linkedin_session.py   — extract li_at from Chrome DevTools to auth scraper
```

## Pipeline (per run)

```
LinkedIn search URL
        ↓
  scrape_job_cards()     — scroll to load up to 60 cards (title, company, url, date)
        ↓
  Date gate              — drop cards older than max_days (catches reposted old listings)
        ↓
  Seen-URL dedup         — skip jobs shown in any prior run
        ↓
  Title filter           — drop domain_exclude keywords from title (no LLM cost)
        ↓
  fetch_descriptions()   — visit each passing job URL, extract description
                           (CSS selectors → JSON-LD schema fallback)
        ↓
  should_skip_job()      — LLM: drop citizenship/clearance/domain hard requirements
        ↓
  _score_job()           — LLM: score 0-100 + rationale against preferred keywords
        ↓
  min_score gate         — drop jobs below track's minimum score
        ↓
  RunResult              — kept (sorted by score) + skipped (with reasons)
```

## Results tab layout

| ✅ Kept | ⏳ TBD | ❌ Filtered out |
|---|---|---|
| Scored, passed all filters | Description blocked — check manually | Actively rejected with reason |
