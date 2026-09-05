# Resume App — Improvements v3 Design Spec

**Date:** 2026-09-01  
**Status:** Implemented  
**Depends on:** `2026-08-27-improvements-v2.md`

---

## 1. Overview

Six improvements delivered after v2:

1. **LinkedIn scroll-to-load** — scrape up to 60 cards (was capped at first 25)
2. **Date gate** — re-enforce posting age on card data, not just LinkedIn's URL filter
3. **Seen-URL dedup** — permanent cross-run deduplication by LinkedIn job ID
4. **TBD column** — separate bucket for jobs where description fetch was blocked
5. **Apply/Discard + Tracking pipeline** — replace checkbox+Track with a full application CRM
6. **Dual scoring** — add a profile-match score alongside the keyword-fit score

---

## 2. LinkedIn Scroll-to-Load

### Problem
Anonymous LinkedIn search returns ~25 cards on the initial page load. Remaining cards load lazily as the user scrolls. The scraper was only reading the initial DOM snapshot.

### Solution
`_scroll_to_load_cards()` in `scraper.py` — runs before card extraction:

```
Repeat up to 12 rounds:
  Count current cards
  If count ≥ max_results → stop
  If count == prev_count for 2+ rounds → stop (page exhausted)
  scroll to document.body.scrollHeight
  wait 2–3.5s (random)
Return final card list
```

**Target:** 60 cards per search page. In practice: 40–60 depending on LinkedIn's throttling.

**Card selectors** (multiple for layout compatibility):
```
.job-card-list__entity-lockup, .base-card,
.jobs-search-results__list-item, .scaffold-layout__list-item
```

**URL encoding:** `quote_plus()` from `urllib.parse` — required for boolean operators (`OR`, `AND`, `"quoted phrases"`) in LinkedIn search URLs.

---

## 3. Date Gate

### Problem
LinkedIn's `f_TPR` URL parameter filters by *repost* date, not original posting date. A job posted 90 days ago that was reposted yesterday passes LinkedIn's filter, creating stale results.

### Solution
After scraping cards, check each card's `posted_date` field against `today - max_days`:

```python
cutoff = date.today() - timedelta(days=max_days)
for card in cards:
    job_date = date.fromisoformat(card["posted_date"][:10])
    if job_date < cutoff:
        skip(reason="Reposted old listing — original date predates the cutoff")
```

Cards where `posted_date` is missing or unparseable are passed through (benefit of doubt).

---

## 4. Seen-URL Dedup

### Problem
Re-running the scraper shows the same jobs every day. Without dedup, the user sees the same cards repeatedly.

### Solution
`data/seen_urls.json` — permanent set of LinkedIn job IDs (10-digit integer extracted from job URL).

```python
# Extract job ID from URL
def _extract_job_id(url: str) -> Optional[str]:
    m = re.search(r'/jobs/view/(\d{8,12})', url)
    return m.group(1) if m else None
```

**Lifecycle:**
- `get_seen_ids()` — load set at run start
- After title filter, before LLM: check each card's job ID against seen set
- `mark_seen(urls)` — called after run completes for all kept jobs
- `discard_job(url)` — also calls `mark_seen` to prevent future reappearance

**Scope:** Only `kept` jobs are marked seen. Filtered-out jobs are not marked — if a job was rejected by LLM today and the user changes their criteria tomorrow, it should be re-evaluated.

---

## 5. TBD Column

### Problem
When LinkedIn throttles description fetches (returns a sign-in wall or empty body), the job gets dropped into "filtered out" with a misleading reason. The user can't tell if a job was rejected by LLM or if LinkedIn just blocked the fetch.

### Solution
Three-column Results layout instead of two:

| Column | Contents |
|--------|---------|
| ✅ Kept | Passed all filters, scored, sorted |
| ⏳ TBD | Description fetch blocked — needs manual review |
| ❌ Filtered out | Rejected by LLM or hard rules, with reason |

Detection: `SkippedJob.reason` contains `"No job description available"` → goes to TBD bucket; all others → Filtered out.

**Description fetch retry logic** (`_fetch_one_description()`):
```
Attempt 1: navigate, wait 2.5–4.5s, try CSS + JSON-LD
If sign-in wall detected: wait 4–7s
Attempt 2: navigate again, wait 4.5–6.5s, try CSS + JSON-LD  
If still empty: return "" (→ TBD bucket)
```

**JSON-LD fallback:** LinkedIn embeds job data in `<script type="application/ld+json">` even on throttled pages. Parsed as a fallback when CSS selectors return empty:
```python
scripts = await page.query_selector_all('script[type="application/ld+json"]')
for script in scripts:
    data = json.loads(await script.inner_text())
    desc = data.get("description", "")
    if len(desc) > 50:
        clean = re.sub(r"<[^>]+>", " ", desc)
        return re.sub(r"\s+", " ", clean).strip()
```

---

## 6. Apply/Discard + Tracking Pipeline

### Problem
The original Results tab had a checkbox + "Track selected" button that moved jobs to a simple list. No application pipeline, no way to mark jobs as discarded, no dedup between runs and tracked jobs.

### Design

**Results tab — per-job buttons:**
- **✅ Apply** — adds job to tracking with `status: "to_apply"`, switches UI to Tracking tab
- **🗑 Discard** — calls `discard_job()`, marks seen so it never reappears, immediately hides from Results

**Tracking tab — application CRM:**

```
Pipeline stages:
  to_apply → applied → phone_screen → interview → offer | rejected | passed
```

Four grouped sections:

| Section | Statuses |
|---------|---------|
| 📋 To Apply | to_apply |
| ✉️ Applied | applied |
| 📞 In Progress | phone_screen, interview |
| ✅ Done | offer, rejected, passed |

Each job card shows: title, company, location, track, both scores, score rationale, description, LinkedIn link. Quick-action buttons in To Apply: "Mark Applied" + "Remove". Status dropdown + Notes for all stages.

**Summary bar:** 4-column metric row (count per section) at top of Tracking tab.

**Auto-discard:** On Tracking tab load, jobs from runs >7 days old that were never tracked are automatically added to `seen_urls.json`. Prevents stale Results from accumulating.

### Data model — `TrackedJob`

```python
@dataclass
class TrackedJob:
    url: str            # unique key (LinkedIn job URL, stripped of tracking params)
    title: str
    company: str
    location: str
    fit_score: int
    track: str
    run_id: str
    added_at: str       # ISO 8601, UTC
    status: TrackingStatus = "to_apply"
    notes: str = ""
    description: str = ""
    score_rationale: str = ""     # keyword score explanation
    profile_score: int = 0
    profile_rationale: str = ""   # profile match explanation

TrackingStatus = Literal[
    "to_apply", "applied", "phone_screen", "interview",
    "offer", "rejected", "passed",
    "new"   # legacy alias for to_apply — backwards-compatible
]
```

Storage: `data/tracked_jobs.json` — list of `TrackedJob` dicts.

### API endpoints added

| Method | Endpoint | What it does |
|--------|---------|--------------|
| `GET` | `/api/tracking` | List all tracked jobs |
| `POST` | `/api/tracking` | Add a job to tracking |
| `PATCH` | `/api/tracking` | Update status or notes |
| `DELETE` | `/api/tracking?url=...` | Remove a tracked job |
| `POST` | `/api/discard` | Mark a job discarded (add to seen) |
| `POST` | `/api/discard/auto` | Auto-discard old unactioned jobs |

### Store functions added

```python
def get_tracked_jobs() -> List[TrackedJob]
def add_tracked_job(job: TrackedJob) -> None
def update_tracked_job(url, status=None, notes=None) -> bool
def remove_tracked_job(url) -> bool
def discard_job(url) -> None          # alias for mark_seen([url])
def auto_discard_old_results(max_age_days=7) -> int
```

---

## 7. Dual Scoring

### Problem
`fit_score` measures keyword alignment — how well the JD matches preferred keywords in the track config. It does not account for the candidate's actual background. A job can score high on keywords but be a poor fit for this specific person.

### Solution
Two independent LLM calls per kept job:

| Score | Input | What it measures |
|-------|-------|-----------------|
| `fit_score` (🔑) | JD + track preferred keywords | Keyword alignment |
| `profile_score` (👤) | JD + candidate summary from `profile.yaml` | Match to actual background |

**`_score_profile_match(jd, profile_summary)`** prompt structure:
```
You are evaluating a job description against a specific candidate's background.
Score 0-100 how well this job matches THIS candidate.

Scoring guide:
90-100 = Near-perfect match — role needs exactly what this candidate has built
70-89  = Strong match — most requirements align
50-69  = Partial match — some alignment, notable gaps
30-49  = Weak match — role direction diverges from candidate's strengths
0-29   = Poor match — wrong industry, wrong scale, or wrong function

Respond with JSON: {"score": <int>, "rationale": "2-3 sentences"}
```

**Sort order:** Results sorted by `profile_score` (if available), else `fit_score`.

**`profile_score: 0`** means not scored (no profile configured), not a zero match.

### `config/profile.yaml` (new)

```yaml
name: Sachin Joshi
target_titles:
  - VP of Engineering
  - ...

scoring_summary: |
  Rich free-text summary of the candidate's background.
  Sent verbatim to the LLM for profile-match scoring.
  2-5 paragraphs. Includes: recent role, team size, P&L,
  key achievements, strong fit areas, and explicit non-fits.
```

**UI — Configure tab, Profile section:**
- Name field
- `scoring_summary` text area (300px height)
- "💾 Save Profile" button → `POST /api/config/profile`

**API endpoints:**

| Method | Endpoint |
|--------|---------|
| `GET` | `/api/config/profile` |
| `POST` | `/api/config/profile` |

**Note:** `/api/config/profile` must be registered in FastAPI *before* the catch-all `/api/config/{track}` route to avoid shadowing.

### Data model changes

```python
@dataclass
class JobResult:
    ...                            # existing fields unchanged
    profile_score: int = 0         # new — 0 means not scored
    profile_rationale: str = ""    # new — LLM explanation
```

`TrackedJob` gains the same two fields so scores are preserved after Apply.

---

## 8. Decision Log — LinkedIn Session Auth

**Attempted:** Use authenticated LinkedIn session (li_at cookie) to scrape more cards and bypass throttling.

**Approaches tried (all failed):**
1. `rookiepy` library — returned 0 cookies for LinkedIn
2. `browser_cookie3` — checked wrong Chrome profile (Default), found no LinkedIn cookies
3. Chrome PBKDF2 key decryption — produced binary garbage for all 44 LinkedIn cookies
4. Manual `li_at` paste via `scripts/save_linkedin_session.py` — li_at alone causes `ERR_TOO_MANY_REDIRECTS` (requires companion cookies: `bcookie`, `JSESSIONID`, `bscookie`)
5. Playwright `storage_state` with sanitized cookies — same redirect loop

**Decision:** Reverted to anonymous scraping. More stable, sufficient for daily personal use (~40–60 cards/run). Revisit only if a complete cookie jar (all LinkedIn session cookies) can be captured.

**Trade-off:** Authenticated would give 100+ cards and richer metadata. Anonymous gives 40–60 with occasional throttling on description fetches (→ TBD bucket).

---

## 9. Files changed

| File | Change |
|------|--------|
| `src/scraper.py` | `_scroll_to_load_cards()`, `_fetch_one_description()` retry, JSON-LD fallback, `quote_plus()`, anonymous-only |
| `src/job_picker.py` | Date gate, seen-URL dedup, `run_id` before loop |
| `src/job_filter.py` | `_score_profile_match()`, updated `filter_jobs()` to call it, sort by profile_score |
| `src/models.py` | `profile_score`, `profile_rationale` on `JobResult` and `TrackedJob`; `TrackedJob` dataclass; `TrackingStatus` literal |
| `src/store.py` | `get_tracked_jobs()`, `add_tracked_job()`, `update_tracked_job()`, `remove_tracked_job()`, `discard_job()`, `auto_discard_old_results()`, `get_seen_ids()`, `mark_seen()`, `_extract_job_id()` |
| `src/config.py` | `load_profile()`, `save_profile()` |
| `src/api.py` | `/api/tracking` (CRUD), `/api/discard`, `/api/discard/auto`, `/api/config/profile` (GET+POST) |
| `src/api_client.py` | `get_tracked_jobs()`, `add_tracked_job()`, `update_tracked_job()`, `remove_tracked_job()`, `discard_job()`, `auto_discard_old()`, `get_profile()`, `save_profile()` |
| `src/app.py` | Three-column Results; Apply/Discard buttons; Tracking tab CRM with 4 sections + pipeline; dual score display (🔑/👤); Profile section in Configure |
| `config/profile.yaml` | New — candidate background for profile scoring |
| `data/seen_urls.json` | New — permanent cross-run job dedup |
| `data/tracked_jobs.json` | New — application pipeline storage |

---

## 10. What is NOT in scope (v3)

- LinkedIn authenticated scraping (see Decision Log)
- Full cookie jar capture from browser
- Multi-user support
- Email digest of new jobs
- Automatic application submission
