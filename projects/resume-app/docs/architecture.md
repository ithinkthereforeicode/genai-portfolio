# Architecture

## Overview

`resume-app` is a daily job search agent: it scrapes LinkedIn, filters and scores jobs with an LLM, and tracks your application pipeline. It runs locally — FastAPI backend, Streamlit frontend.

---

## Component map

```
┌──────────────────────────────────────────────┐
│  Streamlit UI  (src/app.py)                  │
│  Tabs: Configure · Run · Results · Tracking  │
│         Companies · Logs                     │
└──────────────────┬───────────────────────────┘
                   │ HTTP  (src/api_client.py)
┌──────────────────▼───────────────────────────┐
│  FastAPI  (src/api.py)                       │
│  Thin routes — delegates all logic down      │
└──────────────────┬───────────────────────────┘
                   │
┌──────────────────▼───────────────────────────┐
│  job_picker.py  (pipeline orchestrator)      │
│   1. scrape_job_cards()  — Playwright scroll │
│   2. Date gate           — card date check   │
│   3. Seen-URL dedup      — job ID set        │
│   4. Title filter        — rule-based, fast  │
│   5. fetch_descriptions()— retry + JSON-LD   │
│   6. should_skip_job()   — LLM (Call 1)      │
│   7. _score_job()        — LLM (Call 2)      │
│   8. _score_profile_match()— LLM (Call 3)    │
│   9. min_score gate      — drop if too low   │
└──────┬────────────────────┬──────────────────┘
       │                    │
┌──────▼──────┐   ┌─────────▼────────────────────┐
│ scraper.py  │   │ job_filter.py                │
│ Playwright  │   │ llm_client.py                │
│ Chromium    │   │ Anthropic / OpenRouter /     │
│ anonymous   │   │ LM Studio                    │
└─────────────┘   └──────────────────────────────┘
                   │
┌──────────────────▼───────────────────────────┐
│  store.py  (JSON file persistence)           │
│  data/runs/*.json         — RunResult        │
│  data/tracked_jobs.json   — pipeline state   │
│  data/seen_urls.json      — dedup set        │
│  data/shown_urls.json     — shown this run   │
│  data/logs/*.json         — run logs         │
│  data/screenshots/<run_id>/ — PNGs           │
└──────────────────────────────────────────────┘
```

---

## Scraper design (two-phase, anonymous)

**Why two-phase?** LinkedIn throttles page loads. By separating card scraping from description fetching we title-filter first and only visit job detail pages for jobs that pass — reducing page loads by ~60%.

```
Phase 1 — scrape_job_cards()
  Single search page load
  _scroll_to_load_cards(): scroll up to 12x, wait 2–3.5s each
  Target: 60 cards. Actual: 40–60 depending on throttling.
  Extract: title, company, location, posted_date, url
  URL built with quote_plus() for boolean operators

Phase 2 — fetch_descriptions()  (title-passing jobs only)
  Attempt 1: navigate, wait 2.5–4.5s, try CSS selectors
  If sign-in wall: wait 4–7s
  Attempt 2: navigate again, wait 4.5–6.5s, try CSS selectors
  Fallback (both attempts): parse <script type="application/ld+json">
    → LinkedIn embeds job data in JSON-LD even on throttled pages
  If still empty: return "" → job goes to Skipped bucket
```

**Anonymous scraping** — no session cookie. `li_at` alone causes `ERR_TOO_MANY_REDIRECTS` without companion cookies. Anonymous is stable and sufficient for daily runs.

---

## Pipeline: dedup and filtering

```
Phase 1: scrape_job_cards()
  → raw cards (title, company, url, posted_date)

Phase 2a: Date gate
  cutoff = today - max_days (default 14)
  card.posted_date < cutoff → SkippedJob("Reposted old listing")

Phase 2b: Seen-URL dedup
  Extract 10-digit job ID from URL
  If ID in data/seen_urls.json → SkippedJob("Already shown")
  Only KEPT jobs are marked seen — filtered jobs can resurface if criteria change

Phase 2c: Title filter (rule-based, no LLM)
  If any domain_exclude keyword in job title → SkippedJob

Phase 3: fetch_descriptions() (only for passing jobs)

Phase 4: LLM filtering (per job, async, max_concurrent=3)
  Call 1 — should_skip_job():
    citizenship / clearance hard-req check
    domain expertise hard-req check
    IC role check (if exclude_ic_roles: true in job_criteria.yaml)
    → {skip: bool, reason: str}

  Call 2 — _score_job():
    keyword fit vs. track preferred[] list
    → {score: 0-100, rationale: str}
    If score < min_score (default 25) → SkippedJob

  Call 3 — _score_profile_match():
    profile fit vs. config/profile.yaml scoring_summary
    → {score: 0-100, rationale: str}
    Skipped if no scoring_summary; profile_score: 0 means not scored

Phase 5: Sort and return
  Sort: location_priority → profile_score (or fit_score) → has_connection
  Save: data/runs/<run_id>.json
```

---

## LLM calls (three per kept job)

**Call 1 — `should_skip_job()`**
Hard-requirement check only. Returns `{skip: bool, reason: str}`.
Skips on: citizenship/clearance requirements, 3+ years specific domain hard-req,
excluded domain expertise, IC role (if flag enabled).

**Call 2 — `_score_job()`**
Keyword fit. Returns `{score: 0-100, rationale: str}`.
Score based on alignment with `preferred` keywords in the track YAML.
Jobs below `min_score` (default 25) are auto-dropped before Call 3.

**Call 3 — `_score_profile_match()`**
Profile fit. Returns `{score: 0-100, rationale: str}`.
Evaluates JD against the candidate's `scoring_summary` from `config/profile.yaml`.
Skipped if `profile.yaml` has no `scoring_summary`. Score 0 = not scored (not a zero-match).

**Provider config** (`config/llm.yaml`):
- `lmstudio` — Local model via LM Studio (primary; free, private)
- `anthropic` — Claude via Anthropic API (fallback)
- `openrouter` — Any model via OpenRouter (optional; benchmarking)

**Async rule:** Always use `AsyncOpenAI` / `AsyncAnthropic`. Never sync clients in `run_in_executor`.

---

## Scoring display

Results and Tracking both show two badges per job:

- 🔑 `fit_score` — keyword alignment (always present for kept jobs)
- 👤 `profile_score` — profile match (present if `profile.yaml` is configured)

Color coding: 🟢 ≥75 · 🟡 50–74 · 🔴 <50

Sort order: location bucket → profile_score desc (if > 0) → fit_score desc → connection flag.

---

## Filtered-out display

Skipped jobs are shown in the "Filtered" column with category badges derived from the skip reason:

| Badge | Trigger keywords in reason |
|-------|---------------------------|
| 👤 IC role | "ic role", "individual contributor" |
| 🛡️ Citizenship / clearance | "citizenship", "clearance", "authorized" |
| 🏭 Domain expertise | "domain", "experience" |
| 📉 Low fit score | "fit score", "score too low" |
| 🔒 No description | "no job description", "blocked" |
| 🏷️ Title filter | "title contains" |
| 🚫 Filtered | (fallback) |

---

## Application pipeline (Tracking tab)

```
to_apply → applied → phone_screen → interview → offer
                                               → rejected
                                               → passed
```

**Add to pipeline:** ✅ Apply button in Results tab → `POST /api/tracking` with `status: "to_apply"`.

**Remove from Results permanently:** 🗑 Discard button → `POST /api/discard` → `mark_seen([url])`. Job never reappears.

**Auto-discard:** On Tracking tab load, jobs from runs >7 days old that were never tracked are discarded automatically.

**Storage:** `data/tracked_jobs.json` — serialized `TrackedJob` list.

---

## User feedback signals (current state)

These are the behavioral inputs available for preference learning.

| Signal | Captured? | Location | Gap |
|--------|-----------|----------|-----|
| Track a job | ✅ Yes | tracked_jobs.json | No rationale captured |
| Discard a job | ✅ Yes | seen_urls.json | No reason captured |
| Status progression | ✅ Yes | tracked_jobs.json (status field) | Rich signal, unused for scoring |
| Skip reason (when discarding) | ❌ No | — | Needs UI prompt + storage |
| Track rationale | ❌ No | notes field exists but not prompted | Needs structured capture |
| Open-but-no-action | ❌ No | — | Weak implicit signal, no tracking |
| Signals → criteria feedback | ❌ No | — | No loop back to scoring/criteria |

---

## Configuration files

```yaml
# config/job_criteria.yaml — global shared filters
posting:
  max_days: 14
location:
  remote: true
  country: US
company:
  min_size: 50
filters:
  exclude_ic_roles: true   # added v3 — LLM-based IC detection

# config/tracks/<name>.yaml — per track
enabled: true
min_score: 25
search_query: >-
  ("VP Engineering" OR ...) AND ("SaaS" OR ...)
keywords:
  domain_exclude: [hardware, fintech]
  preferred: [SaaS, distributed systems]
  required: [software]

# config/profile.yaml — candidate background
name: Sachin Joshi
scoring_summary: |
  Rich free-text summary sent verbatim to LLM for profile-match scoring.
  Includes: recent role, team size, achievements, fit/non-fit areas.

# config/llm.yaml — LLM provider config
provider: lmstudio
model: google/gemma-4-12b-qat
max_tokens: 300
temperature: 0.1

# config/keywords.yaml — shared keyword lists
citizenship_exclude: [US citizen, security clearance, ...]
domain_experience_rule: "..."

# config/target_companies.yaml — watch list of interested companies
# Jobs from these companies are marked ⭐ in Results.
# Scraped independently of the main daily LinkedIn feed.
scrape_frequency_days: 7   # configurable from Companies tab
companies:
  - name: Okta
    category: security
    subcategory: IAM
    career_url: https://www.okta.com/company/careers/
    priority: high          # high | medium | low
    enabled: true
  # ... 45 more companies (Bay Area security companies pre-populated)
```

### Target Companies runtime state

Runtime state (last_scraped, enabled overrides) is stored separately in
`data/company_state.json` so the YAML can be edited freely without losing state.

| File | Purpose |
|------|---------|
| `config/target_companies.yaml` | Source of truth for company list (human-editable) |
| `data/company_state.json` | Runtime state: last_scraped timestamps, enabled overrides |
| `src/company_store.py` | Load/save + merge config + state. Public API: `get_companies()`, `is_target_company()`, `mark_scraped()`, `due_for_scrape()` |

---

## API endpoints (complete)

| Method | Endpoint | What it does |
|--------|---------|--------------|
| `GET` | `/api/config/shared` | Load shared filters |
| `POST` | `/api/config/shared` | Save shared filters |
| `GET` | `/api/config/profile` | Load candidate profile |
| `POST` | `/api/config/profile` | Save candidate profile |
| `GET` | `/api/config/llm` | Load LLM config |
| `POST` | `/api/config/llm` | Save LLM config |
| `GET` | `/api/config/{track}` | Load a track config |
| `POST` | `/api/config/{track}` | Save a track config |
| `POST` | `/api/run` | Trigger job search (`?track=all\|name&source=ui\|schedule`) |
| `GET` | `/api/run/status` | Last run summary |
| `GET` | `/api/schedule` | Get schedule config |
| `POST` | `/api/schedule` | Save schedule |
| `GET` | `/api/results` | List runs (`?track=&limit=20`) |
| `GET` | `/api/results/{run_id}` | Full run result |
| `GET` | `/api/tracking` | List tracked jobs |
| `POST` | `/api/tracking` | Add job to tracking |
| `PATCH` | `/api/tracking` | Update status/notes |
| `DELETE` | `/api/tracking?url=...` | Remove tracked job |
| `POST` | `/api/discard` | Discard job (mark seen) |
| `POST` | `/api/discard/auto` | Auto-discard jobs from old runs |
| `GET` | `/api/logs/latest` | Logs for most recent run |
| `GET` | `/api/logs/{run_id}` | Logs for specific run |

**Route ordering note:** `/api/config/profile` and `/api/config/llm` must be registered *before* `/api/config/{track}` or FastAPI's catch-all will shadow them.

---

## Data models (current)

```python
@dataclass
class JobResult:
    title: str; company: str; location: str; posted_date: str
    fit_score: int; gaps: List[str]; url: str; track: str
    description: str = ""
    score_rationale: str = ""    # keyword score explanation
    profile_score: int = 0       # 0 = not scored (not a zero-match)
    profile_rationale: str = ""  # profile match explanation
    previously_shown: bool = False
    company_size: str = ""
    industry_priority: int = 5   # 1=Cyber 2=Identity 3=Data 4=Software 5=Other
    industry_label: str = ""
    location_priority: int = 3   # 1=Bay Area 2=West Coast 3=US/Remote
    location_label: str = ""
    has_connection: bool = False
    connection_contacts: List[str] = field(default_factory=list)

@dataclass
class SkippedJob:
    title: str; company: str; url: str; reason: str; track: str

@dataclass
class TrackedJob:
    url: str; title: str; company: str; location: str
    fit_score: int; track: str; run_id: str; added_at: str
    status: TrackingStatus = "to_apply"
    notes: str = ""; description: str = ""
    score_rationale: str = ""; profile_score: int = 0
    profile_rationale: str = ""
    company_size: str = ""; industry_priority: int = 5
    industry_label: str = ""; location_priority: int = 3
    location_label: str = ""; has_connection: bool = False
    connection_contacts: List[str] = field(default_factory=list)

TrackingStatus = Literal[
    "to_apply", "applied", "phone_screen", "interview",
    "offer", "rejected", "passed", "new"  # "new" = legacy alias
]

@dataclass
class RunResult:
    run_id: str; track: str; triggered_by: TriggeredBy
    started_at: str; completed_at: str
    jobs: List[JobResult] = field(default_factory=list)
    skipped: List[SkippedJob] = field(default_factory=list)
```

---

## Preference Learning Agent (src/preference_agent.py)

Observes user actions (track / discard / status changes), derives preference rules via LLM,
injects those rules into scoring, and proposes criteria changes as suggestions.

### Data flow

```
User clicks Apply or Discard
  → api.py: POST /api/tracking or /api/discard  (with full job metadata)
  → preference_agent.on_action()
      → preference_store.add_signal()            (save signal to preferences.json)
      → should_ask() → bool
      → if N new signals since last derivation:
          derive_rules()  → LLM call → learned_rules[]
          generate_suggestions() → LLM call → Suggestion[]
      → return AgentResponse(ask, question, derived, new_suggestions)
  → API returns agent response to UI
  → UI: if ask=True, show rationale prompt
  → User types reason → POST /api/agent/signal → add_signal() (updates existing)

At scoring time (job_filter._score_profile_match):
  → preference_agent.augment_profile_context(profile_summary)
      → appends learned_rules[] to the profile text
      → scoring LLM now sees both candidate background AND learned preferences
```

### Files

| File | Role |
|------|------|
| `src/preference_store.py` | Data models (PreferenceSignal, Suggestion, PreferenceStore) + load/save |
| `src/preference_agent.py` | Agent logic: on_action, derive_rules, generate_suggestions, apply_suggestion |
| `data/preferences.json` | Signal history + learned rules + suggestions (gitignored) |
| `config/agent.yaml` | Thresholds: min_signals, derive_every_n, ask_below_confidence, autonomy_level |

### Autonomy levels (config/agent.yaml)

```yaml
autonomy_level: suggest       # proposes changes, user approves (default)
autonomy_level: auto_apply    # auto-applies low-risk keyword additions
```

### Agent API endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/agent/state` | Signal counts, confidence, rules, pending suggestions |
| POST | `/api/agent/signal` | Record signal with explicit rationale |
| POST | `/api/agent/derive` | Trigger rule derivation (manual) |
| GET | `/api/agent/suggestions` | List pending suggestions |
| POST | `/api/agent/suggestions/{id}/apply` | Apply suggestion to config |
| POST | `/api/agent/suggestions/{id}/dismiss` | Dismiss suggestion |

### Signal types

| Action | Source | Signal strength |
|--------|--------|----------------|
| `tracked` | Apply button | Strong positive |
| `discarded` | Discard button | Strong negative |
| `rejected` | Status change in Tracking tab | Strong negative (late-stage) |
| `offer` | Status change | Strong positive (ground truth) |
| `interview` | Status change | Moderate positive |

### Confidence model

```
confidence = min(1.0, signal_count / (derive_every_n_signals * 5))
ask_below_confidence: 0.4    → ask for all signals when < 40% confident
                             → always ask for discard (high-value signal)
```

### Rule injection in scoring

`_score_profile_match()` in job_filter.py calls `agent.augment_profile_context(profile_summary)`
before constructing the prompt. When rules exist, the LLM receives:

```
[candidate background]
...

Additionally, based on this candidate's past behaviour, they have shown these preferences:
- Prefers companies with 500–5000 employees
- Consistently tracks platform/infra roles over product
- Has discarded 3 fintech roles despite scores >70
Use these as additional context when scoring the match.
```

---

## Existing agent.py (resume-tailoring, standalone)

`src/agent.py` is a separate resume-coach agent — not integrated into the main pipeline.

```
Pattern: tool-call loop (correct pattern for agentic work)
Tools:   score_fit(score, reasoning)
         identify_gaps(gaps[])
Client:  sync OpenAI (⚠ bug — must use AsyncOpenAI per CLAUDE.md)
Status:  prototype only; unused in main flow
```

This is the skeleton for the agentic preference-learning harness. The loop pattern is right; tools and integration point need redesigning.

---

## LangGraph parallel branch (planned: job_graph.py)

`job_picker.py` stays unchanged. `job_graph.py` is an alternative orchestrator wired via a config flag.

```
USE_GRAPH=true → api.py calls run_job_graph() instead of run_job_search()
```

### Graph architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  job_graph.py  (LangGraph StateGraph)                           │
│                                                                 │
│   [delta_agent]                                                 │
│        │  companies_to_check: List[str]                         │
│        │                                                        │
│   ─────┼─── Send() fan-out per company ────────────────────     │
│        │                                                        │
│  [greenhouse_agent]  [linkedin_agent]  [workday_agent]          │
│  (parallel)          (parallel)        (parallel)               │
│        │                                                        │
│   ─────┼─── merge via Annotated[List, operator.add] ───────     │
│        │                                                        │
│   [filter_node]   (title filter, LLM skip check)               │
│        │                                                        │
│   ─────┼─── Send() fan-out per job ─────────────────────        │
│        │                                                        │
│  [score_agent × N]   (LLM score + profile match, parallel)      │
│        │                                                        │
│   [store_node]    (persist to store.py, mark_scraped)           │
└─────────────────────────────────────────────────────────────────┘
```

### State schema

```python
class NodeTelemetry(TypedDict):
    node:        str
    started_at:  str        # ISO UTC
    elapsed_ms:  int
    items_in:    int
    items_out:   int
    cost_usd:    float      # LLM cost estimate; 0.0 for non-LLM nodes
    error:       Optional[str]

class JobSearchState(TypedDict):
    # Pipeline data
    run_id:             str
    track:              str
    triggered_by:       str
    companies_to_check: List[str]
    company_results:    Annotated[List[CompanyResult], operator.add]
    raw_jobs:           Annotated[List[dict], operator.add]
    filtered_jobs:      List[dict]
    scored_jobs:        Annotated[List[dict], operator.add]
    skipped_jobs:       Annotated[List[dict], operator.add]
    # Telemetry — every node appends its own metrics
    telemetry:          Annotated[List[NodeTelemetry], operator.add]
    errors:             Annotated[List[str],           operator.add]
    total_cost_usd:     float
```

`Annotated[List, operator.add]` is the LangGraph reducer pattern for parallel merge — each branch
appends to the list independently; the graph merges all results after join.

### @traced decorator

Every node is wrapped with `@traced(node_name, count_key)` which:
- Times the node (elapsed_ms)
- Counts items in / items out via `count_key` state field
- Captures any exception and routes to `errors`
- Appends one `NodeTelemetry` entry to state (picked up by reducer)
- Emits a structured log line via `logger.log_event()`

### Telemetry visibility

**LangSmith (free tier):** Set `LANGCHAIN_TRACING_V2=true` and `LANGCHAIN_API_KEY` — automatic visual
trace of every node with timing, state in/out, and error highlights.

**State endpoint:** `GET /api/graph/telemetry` returns the last run's `NodeTelemetry[]` so the
Streamlit Companies tab can render a pipeline funnel:

```
12 companies checked → 3 had updates → 47 raw jobs → 8 leadership roles
→ 5 scored → 3 surfaced  |  $0.0006 LLM cost  |  4.1s total
```

**Checkpoint access:** LangGraph's `MemorySaver` enables `app.get_state_history(config)` —
any past run's full state can be replayed node-by-node for debugging.

### Files to create

| File | Role |
|------|------|
| `src/job_graph/state.py` | `JobSearchState`, `NodeTelemetry`, `CompanyResult` TypedDicts |
| `src/job_graph/telemetry.py` | `@traced` decorator |
| `src/job_graph/nodes.py` | `delta_agent`, `greenhouse_agent`, `filter_node`, `score_agent`, `store_node` |
| `src/job_graph/graph.py` | `StateGraph` wiring, `Send()` fan-outs, `MemorySaver` checkpoint |
| `src/job_graph/__init__.py` | `run_job_graph()` entry point |

### ATS API registry (confirmed)

| Company | ATS | Slug | Jobs |
|---------|-----|------|------|
| Zscaler | Greenhouse | `zscaler` | ~359 |
| Okta | Greenhouse | `okta` | ~310 |
| Netskope | Greenhouse | `netskope` | ~140 |
| Rubrik | Greenhouse | `rubrik` | ~138 |
| Abnormal Security | Greenhouse | `abnormalsecurity` | ~65 |
| Orca Security | Greenhouse | `orcasecurity` | ~11 |
| Lookout | Greenhouse | `lookout` | ~2 |
| CrowdStrike | Workday | `crowdstrike.wd5/crowdstrikecareers` | ~426 |
| Proofpoint | Workday | `proofpoint.wd5/proofpointcareers` | ~143 |
| Sysdig | Lever | `sysdig` | ~14 |

Delta detection: job ID sets stored in `data/company_job_ids.json`. Only new IDs pass to scoring.

### What improves vs job_picker.py

| Concern | job_picker.py | job_graph.py |
|---------|--------------|--------------|
| Scraping | Sequential companies | Parallel via Send() |
| Observability | Log lines only | Full state at each node, LangSmith trace |
| Failure isolation | Exception propagates | Node error → errors[], others continue |
| State replay | None | MemorySaver → any checkpoint inspectable |
| Cost tracking | Manual log lines | Per-node cost accumulator |

### What stays the same

- `job_picker.py` is untouched — LinkedIn scraping via Playwright remains sequential (browser is shared)
- `store.py`, `models.py`, `job_filter.py`, `llm_client.py` — all reused unchanged
- All API endpoints except the new `/api/run` routes `USE_GRAPH` check and `/api/graph/telemetry`

---

## Key design decisions

**No database** — JSON files are enough for a personal tool running once a day. `store.py` is the single I/O boundary; swapping to SQLite means changing only that file.

**Thin API routes** — all business logic in `job_picker.py`, `job_filter.py`, `scraper.py`. `api.py` only marshals requests/responses.

**Seen-URL scope** — only `kept` jobs are marked seen. A job rejected by LLM can be re-evaluated if track criteria change. A discarded or applied job is marked seen immediately.

**`profile_score: 0` means not scored** — not a zero match. Display and sort logic must treat 0 as absent, not as a bad score.

**Anonymous scraping is stable** — authenticated scraping with `li_at` alone causes `ERR_TOO_MANY_REDIRECTS`. Anonymous gives 40–60 cards/run, sufficient for daily personal use.

**Word-level company matching** — `connections.py` uses word-level subset matching (not substring) to avoid `"gen"` matching `"agentic"` or `"genesis"`. A single short word (<5 chars) does not match alone.

**Silent exceptions are bugs** — no bare `except Exception: pass`. Every caught exception must log the input and what default is being returned. See CLAUDE.md Exception Handling Policy.
