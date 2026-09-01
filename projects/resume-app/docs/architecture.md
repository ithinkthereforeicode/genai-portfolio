# Architecture

## Overview

`resume-app` is a daily job search agent: it scrapes LinkedIn, filters jobs with an LLM, and tracks your application pipeline. It runs locally — FastAPI backend, Streamlit frontend.

---

## Component map

```
┌─────────────────────────────────────┐
│  Streamlit UI  (src/app.py)         │
│  5 tabs:                            │
│   1. Configure  — edit tracks/LLM  │
│   2. Run        — trigger search   │
│   3. Results    — kept/TBD/filtered │
│   4. Tracking   — application CRM  │
│   5. Logs       — run debug output │
└──────────────┬──────────────────────┘
               │ HTTP (api_client.py)
┌──────────────▼──────────────────────┐
│  FastAPI  (src/api.py)              │
│  /api/run   /api/results            │
│  /api/config  /api/tracking         │
│  /api/logs  /api/schedule           │
└──────────────┬──────────────────────┘
               │
┌──────────────▼──────────────────────┐
│  job_picker.py  (pipeline)          │
│  For each track:                    │
│   1. scrape_job_cards()             │
│   2. Date gate + Seen dedup         │
│   3. Title filter                   │
│   4. fetch_descriptions()           │
│   5. should_skip_job()  (LLM)       │
│   6. _score_job()        (LLM)      │
│   7. min_score gate                 │
└──────┬───────────────────┬──────────┘
       │                   │
┌──────▼──────┐   ┌────────▼────────┐
│ scraper.py  │   │ job_filter.py   │
│ Playwright  │   │ llm_client.py   │
│ Chromium    │   │ Anthropic/OR/   │
│ (headless)  │   │ LMStudio        │
└─────────────┘   └─────────────────┘
       │
┌──────▼──────────────────────────────┐
│  store.py  (JSON file persistence)  │
│  data/runs/*.json                   │
│  data/tracked_jobs.json             │
│  data/seen_urls.json                │
└─────────────────────────────────────┘
```

---

## Scraper design (two-phase)

**Why two-phase?** LinkedIn throttles page loads. By separating card scraping from description fetching we can title-filter first and only visit job detail pages for jobs that pass — reducing page loads by ~60%.

```
Phase 1 — scrape_job_cards()
  Single search page load
  Scroll to trigger lazy-load (up to 60 cards)
  Extract: title, company, location, posted_date, url
  → No descriptions yet

Phase 2 — fetch_descriptions()
  Only for jobs that passed title filter
  Navigate to each job URL
  Try CSS selectors → fall back to JSON-LD schema
  JSON-LD is embedded by LinkedIn even on throttled pages
```

**Anonymous scraping** (no session cookie) — works for both phases. LinkedIn caps anonymous results at ~25 cards per page load but that's sufficient for daily runs. Authenticated scraping attempted but `li_at` alone (without companion cookies) causes redirect loops.

---

## LLM filtering (two calls per job)

**Call 1 — `should_skip_job()`**
- Hard-requirement check only
- Skips: citizenship/clearance requirements, 3+ years specific domain hard-req, domain expertise in excluded industries
- Returns `{skip: bool, reason: str}`

**Call 2 — `_score_job()`**
- Returns `{score: 0-100, rationale: str}`
- Score based on alignment with `preferred` keywords in track YAML
- Jobs below `min_score` (default 25) are auto-dropped

**Provider config** (`config/llm_config.yaml`):
- `anthropic` — Claude via Anthropic API (requires non-identity-linked key)
- `openrouter` — Any model via OpenRouter
- `lmstudio` — Local model via LMStudio

---

## De-duplication

Two layers prevent jobs from reappearing:

1. **Date gate** — `posted_date` on the card vs `today - max_days`. LinkedIn's `f_TPR` URL filter uses repost dates, not original dates, so we check the card date ourselves.

2. **Seen-URL dedup** — `data/seen_urls.json` stores LinkedIn job IDs (10-digit number extracted from URL) across all runs. Once a job appears in Results, it's marked seen permanently.

---

## Configuration files

```yaml
# config/job_criteria.yaml — global
posting:
  max_days: 1          # calendar day cutoff
location:
  country: US

# config/tracks/<name>.yaml — per track
enabled: true
min_score: 25
search_query: >-       # sent directly to LinkedIn keyword search
  ("VP Engineering" OR ...) AND ("SaaS" OR ...)
keywords:
  domain_exclude:      # fast title filter + LLM instruction
    - hardware
    - fintech
  preferred:           # used for scoring
    - SaaS
    - distributed systems
  required:            # used in LLM skip check
    - software
```

---

## Data files (all gitignored)

| File | Contents |
|---|---|
| `data/runs/<run_id>.json` | Full RunResult: kept + skipped jobs |
| `data/tracked_jobs.json` | Application pipeline (TrackedJob list) |
| `data/seen_urls.json` | Set of LinkedIn job IDs shown in any run |
| `data/linkedin_session.json` | li_at cookie (optional, auth scraping) |
| `data/screenshots/<run_id>/` | Playwright debug screenshots |

---

## Key design decisions

**No database** — JSON files are enough for a personal tool running once a day. `store.py` has a single-file swap boundary if this ever needs SQLite.

**Thin API routes** — all business logic in `job_picker.py`, `job_filter.py`, `scraper.py`. `api.py` only marshals requests/responses.

**Bare imports in app.py** — `streamlit run src/app.py` adds `src/` to sys.path, so `app.py` imports `from config import ...` not `from src.config import ...`.

**run_id before loop** — `run_id = _run_id()` must be called before iterating tracks so all tracks in one run share the same ID and screenshot directory.
