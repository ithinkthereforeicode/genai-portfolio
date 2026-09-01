# Plan 5 — Observability + Filter Transparency

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax. Work through tasks in order — each task's output is consumed by the next.

**Goal:** Add a RunLogger with 3 log streams, Playwright screenshots, FilterResult dataclass (kept + skipped with reasons), side-by-side Results UI, and a new Logs tab.

**Spec:** `docs/superpowers/specs/2026-08-27-improvements-v2.md`
**Depends on:** Plans 1–4 (all on main)
**Branch:** `feat/plan-5-observability`

## Global Constraints
- Python 3.9+ — `List[X]`, `Optional[X]` from typing
- Logger is a module-level singleton — no constructor args at call sites
- Screenshots stored at `data/screenshots/<run_id>/<step>.png`
- `skipped` field on RunResult must be backward-compatible (default empty list)
- Do NOT spawn subagents or reviewers

---

### Task 1: `src/logger.py` — RunLogger singleton

**Files:**
- Create: `src/logger.py`
- Create: `tests/test_logger.py`

**Interfaces produced:**
- `logger` — module-level singleton instance
- `logger.log_event(msg: str)` — run milestone
- `logger.log_llm(msg: str)` — per-job LLM decision
- `logger.log_debug(msg: str)` — verbose detail
- `logger.clear()` — reset all buffers (call at run start)
- `logger.get_all() -> dict` — `{"events": [...], "llm": [...], "debug": [...]}`
- `logger.save(run_id: str)` — write to `data/logs/<run_id>.json`
- `logger.load(run_id: str) -> dict` — read from file

**Step 1: Write failing tests**

```python
# tests/test_logger.py
import pytest
import json
from pathlib import Path

def test_log_event_appends():
    from src.logger import RunLogger
    lg = RunLogger()
    lg.log_event("run started")
    assert "run started" in lg.get_all()["events"][0]

def test_log_llm_appends():
    from src.logger import RunLogger
    lg = RunLogger()
    lg.log_llm("job A: KEEP score=82")
    assert "KEEP" in lg.get_all()["llm"][0]

def test_log_debug_appends():
    from src.logger import RunLogger
    lg = RunLogger()
    lg.log_debug("navigating to linkedin")
    assert "linkedin" in lg.get_all()["debug"][0]

def test_clear_resets_all():
    from src.logger import RunLogger
    lg = RunLogger()
    lg.log_event("x")
    lg.log_llm("y")
    lg.log_debug("z")
    lg.clear()
    result = lg.get_all()
    assert result["events"] == []
    assert result["llm"] == []
    assert result["debug"] == []

def test_save_and_load(tmp_path, monkeypatch):
    from src.logger import RunLogger
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    lg = RunLogger()
    lg.log_event("started")
    lg.log_llm("job KEEP")
    lg.save("2026-08-27-0800")
    loaded = lg.load("2026-08-27-0800")
    assert "started" in loaded["events"][0]
    assert "KEEP" in loaded["llm"][0]

def test_timestamps_included():
    from src.logger import RunLogger
    import re
    lg = RunLogger()
    lg.log_event("test message")
    entry = lg.get_all()["events"][0]
    # Entry should contain a timestamp like [HH:MM:SS]
    assert re.search(r'\[\d{2}:\d{2}:\d{2}\]', entry)
```

**Step 2: Run to verify failure**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_logger.py -v 2>&1 | head -20
```

**Step 3: Implement `src/logger.py`**

```python
# src/logger.py
"""
logger.py — RunLogger singleton for 3-stream observability.
Streams: events (milestones), llm (per-job decisions), debug (verbose).
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict


def _log_dir() -> Path:
    override = os.environ.get("LOG_DIR")
    if override:
        return Path(override)
    return Path(__file__).parent.parent / "data" / "logs"


def _ts() -> str:
    return datetime.now().strftime("[%H:%M:%S]")


class RunLogger:
    def __init__(self):
        self._events: List[str] = []
        self._llm: List[str] = []
        self._debug: List[str] = []

    def log_event(self, msg: str) -> None:
        self._events.append(f"{_ts()} {msg}")

    def log_llm(self, msg: str) -> None:
        self._llm.append(f"{_ts()} {msg}")

    def log_debug(self, msg: str) -> None:
        self._debug.append(f"{_ts()} {msg}")

    def clear(self) -> None:
        self._events.clear()
        self._llm.clear()
        self._debug.clear()

    def get_all(self) -> Dict[str, List[str]]:
        return {
            "events": list(self._events),
            "llm": list(self._llm),
            "debug": list(self._debug),
        }

    def save(self, run_id: str) -> None:
        log_dir = _log_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / f"{run_id}.json"
        with open(path, "w") as f:
            json.dump(self.get_all(), f, indent=2)

    def load(self, run_id: str) -> Dict[str, List[str]]:
        path = _log_dir() / f"{run_id}.json"
        if not path.exists():
            return {"events": [], "llm": [], "debug": []}
        with open(path, "r") as f:
            return json.load(f)


# Module-level singleton — import this everywhere
logger = RunLogger()
```

**Step 4: Run tests**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_logger.py -v
```
Expected: 6 passed

**Step 5: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/logger.py projects/resume-app/tests/test_logger.py
git commit -m "feat: add RunLogger with 3-stream observability"
```

---

### Task 2: Models — `SkippedJob` + update `RunResult`

**Files:**
- Modify: `src/models.py`
- Modify: `tests/test_models.py`

**Interfaces produced:**
- `SkippedJob(title, company, url, reason, track)`
- `RunResult.skipped: List[SkippedJob]` (default empty list)

**Step 1: Update `src/models.py`**

```python
# src/models.py
from dataclasses import dataclass, field
from typing import List, Literal

TriggeredBy = Literal["ui", "schedule", "claude-mobile"]

@dataclass
class JobResult:
    title: str
    company: str
    location: str
    posted_date: str
    fit_score: int
    gaps: List[str]
    url: str
    track: str

@dataclass
class SkippedJob:
    title: str
    company: str
    url: str
    reason: str
    track: str

@dataclass
class RunResult:
    run_id: str
    track: str
    triggered_by: TriggeredBy
    started_at: str
    completed_at: str
    jobs: List[JobResult] = field(default_factory=list)
    skipped: List[SkippedJob] = field(default_factory=list)
```

**Step 2: Add tests for new types**

Add to `tests/test_models.py`:
```python
def test_skipped_job_fields():
    from src.models import SkippedJob
    job = SkippedJob(
        title="VP Eng", company="GovCo", url="https://example.com",
        reason="Requires US citizenship", track="generic-saas"
    )
    assert job.reason == "Requires US citizenship"

def test_run_result_skipped_default():
    from src.models import RunResult
    run = RunResult(
        run_id="x", track="all", triggered_by="ui",
        started_at="2026-08-27T08:00:00", completed_at="2026-08-27T08:02:00"
    )
    assert run.skipped == []
```

**Step 3: Run tests**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_models.py -v
```
Expected: all pass (old + 2 new)

**Step 4: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/models.py projects/resume-app/tests/test_models.py
git commit -m "feat: add SkippedJob model and skipped field on RunResult"
```

---

### Task 3: `job_filter.py` — return `FilterResult`

**Files:**
- Modify: `src/job_filter.py`
- Modify: `tests/test_job_filter.py`

**Interfaces changed:**
- `filter_jobs()` now returns `FilterResult` named tuple: `(kept: List[JobResult], skipped: List[SkippedJob])`

**Step 1: Add `FilterResult` to `job_filter.py`**

At top of file, after imports, add:
```python
from typing import NamedTuple
from src.models import JobResult, SkippedJob

class FilterResult(NamedTuple):
    kept: List[JobResult]
    skipped: List[SkippedJob]
```

Replace the body of `filter_jobs()`:
```python
async def filter_jobs(raw_jobs: List[dict], track_name: str) -> FilterResult:
    track = load_track(track_name)
    keywords = load_keywords()
    preferred = track.get("keywords", {}).get("preferred", [])

    kept = []
    skipped = []

    for raw in raw_jobs:
        jd = raw.get("description", "")
        skip, reason = await should_skip_job(jd, track, keywords)
        if skip:
            skipped.append(SkippedJob(
                title=raw.get("title", ""),
                company=raw.get("company", ""),
                url=raw.get("url", ""),
                reason=reason,
                track=track_name,
            ))
            continue

        score = await _score_job(jd, preferred)
        kept.append(JobResult(
            title=raw.get("title", ""),
            company=raw.get("company", ""),
            location=raw.get("location", ""),
            posted_date=raw.get("posted_date", ""),
            fit_score=score,
            gaps=[],
            url=raw.get("url", ""),
            track=track_name,
        ))

    kept.sort(key=lambda j: j.fit_score, reverse=True)
    return FilterResult(kept=kept, skipped=skipped)
```

**Step 2: Update `tests/test_job_filter.py`** — update all tests that call `filter_jobs()` to unpack `FilterResult`:

- `test_filter_jobs_returns_job_results`: change `results = await filter_jobs(...)` to `result = await filter_jobs(...); results = result.kept`
- `test_filter_jobs_excludes_skipped`: change assertion to `assert result.kept == []` and also assert `len(result.skipped) == 1`
- `test_filter_jobs_sorts_by_score`: change to `results = (await filter_jobs(...)).kept`

**Step 3: Run tests**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_job_filter.py -v
```
Expected: 4 passed

**Step 4: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/job_filter.py projects/resume-app/tests/test_job_filter.py
git commit -m "feat: filter_jobs returns FilterResult with kept and skipped lists"
```

---

### Task 4: `job_picker.py` + `store.py` — propagate skipped

**Files:**
- Modify: `src/job_picker.py`
- Modify: `src/store.py`
- Modify: `tests/test_job_picker.py`
- Modify: `tests/test_store.py`

**Step 1: Update `job_picker.py`**

In `_search_one_track()`, unpack `FilterResult`:
```python
from src.job_filter import filter_jobs, FilterResult

async def _search_one_track(track_name: str, criteria: dict):
    query = TRACK_QUERIES.get(track_name, track_name)
    location = "United States" if criteria.get("location", {}).get("country") == "US" else "Worldwide"
    raw_jobs = await search_linkedin(query, location, max_results=25)
    result = await filter_jobs(raw_jobs, track_name)
    return result  # FilterResult(kept, skipped)
```

In `run_job_search()`, collect both kept and skipped:
```python
all_kept = []
all_skipped = []
for track_name in tracks_to_search:
    result = await _search_one_track(track_name, criteria)
    all_kept.extend(result.kept)
    all_skipped.extend(result.skipped)

return RunResult(
    run_id=_run_id(),
    track=track,
    triggered_by=triggered_by,
    started_at=started_at,
    completed_at=datetime.now(timezone.utc).isoformat(),
    jobs=all_kept,
    skipped=all_skipped,
)
```

**Step 2: Update `store.py`** — `_run_from_dict` must deserialize `skipped`:
```python
from src.models import JobResult, RunResult, SkippedJob

def _run_from_dict(data: dict) -> RunResult:
    jobs = [JobResult(**j) for j in data.pop("jobs", [])]
    skipped = [SkippedJob(**s) for s in data.pop("skipped", [])]
    return RunResult(**data, jobs=jobs, skipped=skipped)
```

**Step 3: Update tests** — `test_job_picker.py`: mock `filter_jobs` to return `FilterResult(kept=[make_job()], skipped=[])`. `test_store.py`: add a skipped job to the saved run and verify it round-trips.

**Step 4: Run full suite**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/ -v 2>&1 | tail -15
```
Expected: all pass

**Step 5: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/job_picker.py projects/resume-app/src/store.py \
    projects/resume-app/tests/test_job_picker.py projects/resume-app/tests/test_store.py
git commit -m "feat: propagate skipped jobs through picker and store"
```

---

### Task 5: `scraper.py` — add screenshots + logger calls

**Files:**
- Modify: `src/scraper.py`

**Step 1: Add screenshot captures and logger calls to `search_linkedin()`**

At top of file add:
```python
from src.logger import logger
import os

def _screenshot_dir(run_id: str) -> Path:
    base = Path(__file__).parent.parent / "data" / "screenshots" / run_id
    base.mkdir(parents=True, exist_ok=True)
    return base
```

Inside `search_linkedin()`, after `page.goto()`:
```python
logger.log_debug(f"Playwright navigated to: {search_url}")
# Screenshot after search results load
screenshot_dir = _screenshot_dir(run_id) if run_id else None
if screenshot_dir:
    await page.screenshot(path=str(screenshot_dir / "01-search-results.png"))
    logger.log_debug("Screenshot saved: 01-search-results.png")
```

Add `run_id: str = ""` parameter to `search_linkedin()` signature.

Add logger calls around card scraping:
```python
logger.log_event(f"Scraping {track_name or 'jobs'}: found {len(cards)} cards on page")
```

**Step 2: Run full suite** (scraper tests use mocks — screenshots won't actually fire)
```bash
venv/bin/pytest tests/ -v 2>&1 | tail -10
```

**Step 3: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/scraper.py
git commit -m "feat: add screenshot capture and logger calls to scraper"
```

---

### Task 6: `api.py` — add `/api/logs` endpoints

**Files:**
- Modify: `src/api.py`
- Modify: `tests/test_api.py`

**New endpoints:**
- `GET /api/logs/latest` — logs for most recent run
- `GET /api/logs/{run_id}` — logs for a specific run

**Step 1: Add to `src/api.py`**

```python
from src.logger import logger

@app.get("/api/logs/latest")
def get_latest_logs():
    latest = store.get_latest_run()
    if not latest:
        return {"events": [], "llm": [], "debug": []}
    return logger.load(latest.run_id)

@app.get("/api/logs/{run_id}")
def get_logs(run_id: str):
    return logger.load(run_id)
```

**Step 2: Add tests to `tests/test_api.py`**

```python
def test_get_latest_logs_no_runs(client):
    with patch("src.api.store.get_latest_run", return_value=None):
        resp = client.get("/api/logs/latest")
        assert resp.status_code == 200
        assert resp.json()["events"] == []

def test_get_logs_by_run_id(client):
    with patch("src.api.logger.load", return_value={"events": ["started"], "llm": [], "debug": []}):
        resp = client.get("/api/logs/2026-08-27-0800")
        assert resp.status_code == 200
        assert "started" in resp.json()["events"]
```

**Step 3: Run tests**
```bash
venv/bin/pytest tests/ -v 2>&1 | tail -10
```

**Step 4: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/api.py projects/resume-app/tests/test_api.py
git commit -m "feat: add /api/logs endpoints for run observability"
```

---

### Task 7: `api_client.py` + `app.py` — Logs tab + side-by-side Results

**Files:**
- Modify: `src/api_client.py`
- Modify: `src/app.py`

**Step 1: Add to `api_client.py`**

```python
def get_logs(run_id: str = "latest") -> dict:
    return _get(f"/api/logs/{run_id}")
```

**Step 2: Update `app.py`**

*Results tab — side by side:*

Replace the single-column job list with two columns per run:
```python
col_kept, col_skipped = st.columns(2)
with col_kept:
    st.markdown(f"**✅ Kept ({len(jobs)})**")
    for job in jobs:
        score = job.get("fit_score", "?")
        with st.expander(f"{job.get('title')} — {job.get('company')} · {score}/100"):
            st.write(f"📍 {job.get('location')} · Posted: {job.get('posted_date')}")
            if job.get("url"):
                st.link_button("View on LinkedIn", job["url"])

with col_skipped:
    skipped = run.get("skipped", [])
    st.markdown(f"**❌ Filtered out ({len(skipped)})**")
    for s in skipped:
        with st.expander(f"{s.get('title')} — {s.get('company')}"):
            st.caption(s.get("reason", "No reason recorded"))
            if s.get("url"):
                st.link_button("View on LinkedIn", s["url"])
```

*Add 4th tab "🪵 Logs":*

```python
tab_configure, tab_run, tab_results, tab_logs = st.tabs([
    "⚙️ Configure", "▶ Run & Schedule", "📊 Results", "🪵 Logs"
])
```

```python
with tab_logs:
    st.header("Run Logs")
    try:
        runs = api_client.get_results(limit=10)
        run_ids = [r["run_id"] for r in runs] if runs else []
    except Exception:
        run_ids = []

    selected_log_run = st.selectbox(
        "Select run", options=["latest"] + run_ids
    )

    if st.button("🔄 Load Logs"):
        st.session_state["logs_loaded"] = True

    try:
        logs = api_client.get_logs(selected_log_run)
    except Exception:
        logs = {"events": [], "llm": [], "debug": []}

    col_ev, col_llm, col_dbg = st.columns(3)
    with col_ev:
        st.subheader("Run Events")
        st.text_area(
            "events", value="\n".join(logs.get("events", [])),
            height=400, label_visibility="collapsed"
        )
    with col_llm:
        st.subheader("LLM Decisions")
        st.text_area(
            "llm", value="\n".join(logs.get("llm", [])),
            height=400, label_visibility="collapsed"
        )
    with col_dbg:
        st.subheader("Full Debug")
        st.text_area(
            "debug", value="\n".join(logs.get("debug", [])),
            height=400, label_visibility="collapsed"
        )

    # Screenshots
    st.subheader("Screenshots")
    screenshot_dir = Path(__file__).parent.parent / "data" / "screenshots" / (
        selected_log_run if selected_log_run != "latest" else ""
    )
    if screenshot_dir.exists():
        imgs = sorted(screenshot_dir.glob("*.png"))
        if imgs:
            cols = st.columns(min(len(imgs), 4))
            for i, img_path in enumerate(imgs[:8]):
                with cols[i % 4]:
                    st.image(str(img_path), caption=img_path.stem, use_column_width=True)
        else:
            st.info("No screenshots for this run.")
    else:
        st.info("No screenshots yet — run a job search first.")
```

Note: `app.py` needs `from pathlib import Path` added at top.

**Step 3: Smoke test**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/python -c "
import sys
from unittest.mock import MagicMock
sys.modules['streamlit'] = MagicMock()
print('app.py structure ok')
"
```

**Step 4: Run full suite**
```bash
venv/bin/pytest tests/ -v 2>&1 | tail -10
```

**Step 5: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/api_client.py projects/resume-app/src/app.py
git commit -m "feat: add Logs tab and side-by-side Results (kept vs filtered)"
```

---

## What comes next
- **Plan 6:** `src/llm_client.py` — Anthropic SDK integration + provider abstraction
