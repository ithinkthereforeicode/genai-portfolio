# Resume App — Design Spec
**Date:** 2026-08-27  
**Status:** In Review  

---

## 1. Overview

An agentic AI application that:
1. Searches LinkedIn for jobs matching configurable criteria
2. Scores each job against the user's resume
3. Surfaces results via a web UI, stored to file (DB later)
4. Can be triggered from UI, on a daily schedule, or from Claude.ai mobile

**Current user:** Single user (personal tool)  
**Future:** Multi-user public product — architecture must support this evolution without a rewrite.

---

## 2. Architecture

### Components

```
Streamlit UI (app.py)          Claude.ai mobile app
      ↕ HTTP                         ↕ RemoteTrigger
FastAPI backend (api.py) ←──────────────────────────
      ↕                    ↕
Scheduler (scheduler.py)  Store (store.py)
      ↕                    ↕
  Agent loop           results/ folder
  (agent.py)           (→ DB later)
```

| Component | Responsibility |
|---|---|
| `app.py` | Streamlit UI — configure, run, view results |
| `api.py` | FastAPI backend — config CRUD, trigger runs, serve results |
| `scheduler.py` | APScheduler — daily scheduled runs |
| `store.py` | Result storage abstraction — file now, DB later |
| `agent.py` | Existing resume tailor agent (unchanged) |
| `tools.py` | Existing tool definitions (unchanged) |

### File Structure

```
resume-app/
├── src/
│   ├── app.py
│   ├── api.py
│   ├── scheduler.py
│   ├── store.py
│   ├── job_picker.py     ← LinkedIn browser automation (Playwright)
│   ├── agent.py          ← existing, unchanged
│   └── tools.py          ← existing, unchanged
├── config/
│   ├── job_criteria.yaml          ← shared filters
│   ├── keywords.yaml              ← global exclusions
│   ├── schedule.yaml              ← schedule config
│   └── tracks/
│       ├── generic-saas.yaml
│       ├── data-ai.yaml
│       └── identity-security.yaml
├── results/               ← job results stored as JSON
└── tests/
```

---

## 3. Job Tracks

Three independent job tracks, each with own titles and keywords. Shared filters apply to all tracks.

### Shared Title Structure (all tracks)
- VP level: VP of [domain]
- Sr. Director level: Senior Director of [domain]  
- Director level: Director of [domain]

### Track 1 — Generic SaaS VP/Director

**Titles:** VP of Engineering, Sr. Director of Engineering, Director of Engineering

**Keywords:**
- Required: software, engineering team, engineering organization
- Preferred: B2B, cloud, platform, scale, distributed systems, agile, SaaS, product engineering, technical leadership
- Exclude: contract, freelance, intern, entry level
- Domain Exclude: fintech, banking, healthcare, HIPAA, legal tech, insurance, regulated industry

### Track 2 — Data + AI

**Titles:** VP of Data & AI, VP of Artificial Intelligence, VP of Machine Learning, Sr. Director of Data & AI, Director of Data & AI, Director of Machine Learning

**Keywords:**
- Required: data, AI, machine learning, LLM, analytics
- Preferred: MLOps, data platform, data engineering, GenAI, foundation models, RAG, fine-tuning, PyTorch, Spark, data infrastructure, AI strategy
- Exclude: contract, freelance, intern, entry level
- Domain Exclude: fintech, banking, healthcare, HIPAA, legal tech, insurance, regulated industry

### Track 3 — Identity + Security

**Titles:** VP of Identity, VP of Security Engineering, VP of Cybersecurity, Sr. Director of Identity, Director of Identity & Access Management, Director of Security Engineering

**Keywords:**
- Required: identity, security, IAM, authentication, authorization
- Preferred: zero trust, CIAM, SSO, OAuth, SAML, PAM, cybersecurity, cloud security, security platform, SIEM, access management
- Exclude: contract, freelance, intern, entry level
- Domain Exclude: government, defense, ITAR, classified, clearance required

---

## 4. Shared Filters (all tracks)

| Filter | Value |
|---|---|
| Location | Remote only |
| Country | US-based |
| Max posting age | 14 days |
| Min company size | 50 employees |

---

## 5. Job Selection Decision Logic

```
For each job found:
  1. Title matches a track?               → No  = skip
  2. Location remote + US?               → No  = skip
  3. JD requires US citizenship/clearance?→ Yes = skip
  4. JD requires 3+ yrs domain experience?→ Yes = skip
  5. JD requires deep domain knowledge?  → Yes = skip
  6. Score against preferred keywords    → rank by fit
  7. Pass top matches to resume tailor
```

**Rules 1-2:** Hard filters (rule-based)  
**Rules 3-5:** LLM judgment calls — agent reads JD and decides  
**Rule 6:** LLM scoring using preferred keywords as guiding principles, not mechanical matching

### Global Exclusion Rules (all tracks)
- **US Citizenship:** Skip if JD explicitly requires US citizenship, security clearance, or work authorization that excludes non-citizens
- **Domain Experience:** Skip if JD explicitly requires 3+ years of specific domain experience as a hard requirement
- **Keywords:** Used as guiding principles for LLM scoring — not exact string matching

---

## 6. UI Screens (Streamlit)

### Tab 1 — Configure
- Track selector (Generic SaaS / Data+AI / Identity+Security)
- Per-track: keyword lists (required, preferred, exclude, domain exclude) — add/remove items
- Per-track: job titles — add/remove
- Shared filters: location toggle, country, posting age, company size
- Save Config button

### Tab 2 — Run & Schedule
- Run Now button — triggers immediately via FastAPI
- Daily schedule picker — set time, enable/disable
- Last run status — timestamp, jobs found count
- Save Schedule button

### Tab 3 — Results
- Filter by track, date range
- Job cards: title, company, location, posting age, fit score
- View Details — full JD, gaps, suggested resume edits

---

## 7. Trigger Points

Three ways to trigger a job search run:

| Trigger | How |
|---|---|
| Run Now | Button in Streamlit UI → POST /api/run |
| Daily schedule | APScheduler in api.py → runs at configured time |
| Claude.ai mobile | RemoteTrigger → POST /api/run |

---

## 8. Result Storage

Results stored as JSON in `results/` folder.

```json
{
  "run_id": "2026-08-27-0800",
  "track": "generic-saas",
  "jobs": [
    {
      "title": "VP of Engineering",
      "company": "Acme Corp",
      "location": "Remote, US",
      "posted_date": "2026-08-25",
      "fit_score": 82,
      "gaps": ["MLOps", "team size >50"],
      "url": "https://linkedin.com/jobs/..."
    }
  ]
}
```

`store.py` wraps all file reads/writes — swapping to a DB later means changing only this file.

---

## 9. FastAPI Backend Design

### API Endpoints

| Method | Endpoint | What it does |
|---|---|---|
| `GET` | `/api/config/{track}` | Load config for a track |
| `POST` | `/api/config/{track}` | Save config for a track |
| `GET` | `/api/config/shared` | Load shared filters |
| `POST` | `/api/config/shared` | Save shared filters |
| `POST` | `/api/run` | Trigger a job search run (all tracks or one) |
| `GET` | `/api/run/status` | Get status of last/current run |
| `GET` | `/api/schedule` | Get current schedule config |
| `POST` | `/api/schedule` | Save schedule + enable/disable |
| `GET` | `/api/results` | List all results (filterable by track, date) |
| `GET` | `/api/results/{run_id}` | Get one run's full results |

### Internal Structure

Three layers — routes (thin HTTP), service (business logic), store (I/O only).

### Run Lifecycle

```
POST /api/run → load criteria → job_picker searches → agent scores
→ store.save() → results/YYYY-MM-DD-HH.json → GET /api/results
```

### Scheduler

APScheduler BackgroundScheduler, cron trigger. Schedule config persisted to `config/schedule.yaml` so it survives restarts.

### RemoteTrigger (Claude mobile)

Same `/api/run` endpoint. `source` param logged for observability: `"ui" | "schedule" | "claude-mobile"`.

---

## 10. Store.py Design

### Interface

```python
def save_run(run: RunResult) -> str      # Save completed run, return run_id
def get_run(run_id: str) -> RunResult    # Load single run by ID
def list_runs(track: str = None, limit: int = 20) -> list[RunResult]
def get_latest_run(track: str = None) -> RunResult
```

### Data Models

```python
@dataclass
class JobResult:
    title: str
    company: str
    location: str
    posted_date: str
    fit_score: int
    gaps: list[str]
    url: str
    track: str

@dataclass
class RunResult:
    run_id: str           # "2026-08-27-0800"
    track: str            # "generic-saas" | "data-ai" | "identity-security" | "all"
    triggered_by: str     # "ui" | "schedule" | "claude-mobile"
    started_at: str
    completed_at: str
    jobs: list[JobResult]
```

### v1 — File Storage

```
results/
├── 2026-08-27-0800-generic-saas.json
├── 2026-08-27-0800-data-ai.json
└── 2026-08-27-0800-identity-security.json
```

DB swap later = change only `store.py`. Nothing else in the codebase changes.

---

## 11. Config File Structure

### `config/job_criteria.yaml` — shared filters (rarely changes)
```yaml
location:
  remote: true
  country: "US"
posting:
  max_days: 14
company:
  min_size: 50
keywords_file: "config/keywords.yaml"
```

### `config/keywords.yaml` — global exclusions (occasional changes)
```yaml
exclude:
  - contract, freelance, intern, entry level
citizenship_exclude:
  - "US citizen required"
  - "security clearance required"
domain_experience_rule: >
  Skip if JD explicitly requires 3+ years of specific
  domain experience as a hard requirement.
```

### `config/tracks/*.yaml` — per-track (keywords change often)
One file per track: titles, title_aliases, keywords (required/preferred/domain_exclude).

### `config/schedule.yaml` — schedule (persisted across restarts)
```yaml
enabled: true
hour: 8
minute: 0
timezone: "America/New_York"
tracks: "all"
```

### Ownership

| File | Changes | Edited by |
|---|---|---|
| `job_criteria.yaml` | Rarely | UI shared filters tab |
| `keywords.yaml` | Occasionally | UI global exclusions |
| `tracks/*.yaml` | Often | UI per-track config tab |
| `schedule.yaml` | Occasionally | UI schedule tab |

---

## 12. Open Questions / Future

- LinkedIn scraping: **browser automation via Playwright** — decided
- Multi-user: auth, per-user config, separate result stores — deferred
- Email digest — deferred
- Mobile push notifications — deferred
- DB swap (PostgreSQL / SQLite) — deferred, `store.py` abstraction makes this easy

---

## 13. What is NOT in scope (v1)

- Multi-user support
- Email notifications
- Mobile push notifications
- Database (file storage only)
- Public deployment
