# FastAPI + Scheduler Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking. Work through tasks in order.

**Goal:** Build the FastAPI backend that exposes all app functionality as HTTP endpoints, and the APScheduler integration for daily automated job searches.

**Architecture:** `api.py` is a thin FastAPI app with three layers — routes (HTTP in/out), service functions (business logic), and store/config (I/O). `scheduler.py` wraps APScheduler and persists schedule config to `config/schedule.yaml` so it survives restarts.

**Tech Stack:** Python 3.9+, FastAPI, uvicorn, APScheduler, pytest + httpx (test client)

**Spec:** `docs/superpowers/specs/2026-08-27-resume-app-design.md`

**Depends on:** Plan 1 (models, config, store), Plan 2 (job_picker)

## Global Constraints

- Python 3.9+ — use `List[X]`, `Optional[X]` from typing
- Routes are thin — no business logic in route handlers
- `triggered_by` values are exactly: `"ui"`, `"schedule"`, `"claude-mobile"`
- All config I/O goes through `src/config.py` — never read YAML directly in api.py
- All result I/O goes through `src/store.py`
- Do NOT spawn subagents or reviewers

---

### Task 1: Install FastAPI Dependencies

**Files:**
- Modify: `requirements.txt`

**Interfaces:**
- Produces: `fastapi`, `uvicorn`, `apscheduler`, `httpx` available

- [ ] **Step 1: Install dependencies**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pip install fastapi uvicorn apscheduler httpx
```

- [ ] **Step 2: Update `requirements.txt`**

```
openai>=1.30.0
python-dotenv>=1.0.0
pyyaml>=6.0.0
playwright>=1.40.0
pytest-asyncio>=0.23.0
fastapi>=0.110.0
uvicorn>=0.27.0
apscheduler>=3.10.0
httpx>=0.27.0
```

- [ ] **Step 3: Verify**

```bash
venv/bin/python -c "import fastapi, apscheduler; print('ok')"
```
Expected: `ok`

- [ ] **Step 4: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/requirements.txt
git commit -m "chore: add fastapi, uvicorn, apscheduler, httpx dependencies"
```

---

### Task 2: Scheduler (`src/scheduler.py`)

**Files:**
- Create: `src/scheduler.py`
- Create: `tests/test_scheduler.py`

**Interfaces:**
- Produces:
  - `scheduler: BackgroundScheduler` — module-level instance
  - `def start_scheduler() -> None`
  - `def stop_scheduler() -> None`
  - `def set_schedule(hour: int, minute: int, enabled: bool, tracks: str = "all") -> None`
  - `def get_schedule_status() -> dict` — returns `{"enabled", "hour", "minute", "timezone", "tracks", "next_run"}`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_scheduler.py
from unittest.mock import patch, MagicMock
import pytest

def test_set_schedule_enabled():
    from src import scheduler as sched_module
    with patch.object(sched_module.scheduler, "remove_all_jobs") as mock_remove:
        with patch.object(sched_module.scheduler, "add_job") as mock_add:
            with patch("src.scheduler.save_schedule") as mock_save:
                sched_module.set_schedule(hour=8, minute=0, enabled=True, tracks="all")
                mock_remove.assert_called_once()
                mock_add.assert_called_once()
                mock_save.assert_called_once()

def test_set_schedule_disabled():
    from src import scheduler as sched_module
    with patch.object(sched_module.scheduler, "remove_all_jobs") as mock_remove:
        with patch("src.scheduler.save_schedule") as mock_save:
            sched_module.set_schedule(hour=8, minute=0, enabled=False)
            mock_remove.assert_called_once()
            mock_save.assert_called_once()

def test_get_schedule_status_keys():
    from src.scheduler import get_schedule_status
    with patch("src.scheduler.load_schedule", return_value={
        "enabled": True, "hour": 8, "minute": 0,
        "timezone": "America/New_York", "tracks": "all"
    }):
        status = get_schedule_status()
        assert "enabled" in status
        assert "hour" in status
        assert "next_run" in status
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_scheduler.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.scheduler'`

- [ ] **Step 3: Implement `src/scheduler.py`**

```python
# src/scheduler.py
"""
scheduler.py — APScheduler integration for daily job searches.
Schedule is persisted to config/schedule.yaml so it survives restarts.
"""

import asyncio
from typing import Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from src.config import load_schedule, save_schedule

scheduler = BackgroundScheduler()


def _run_job_search_sync(tracks: str = "all") -> None:
    """Sync wrapper for the async job search — called by APScheduler."""
    from src.job_picker import run_job_search
    from src import store
    loop = asyncio.new_event_loop()
    try:
        result = loop.run_until_complete(
            run_job_search(track=tracks, triggered_by="schedule")
        )
        store.save_run(result)
    finally:
        loop.close()


def start_scheduler() -> None:
    """Start the scheduler and restore saved schedule from config."""
    if not scheduler.running:
        scheduler.start()
    # Restore saved schedule
    try:
        config = load_schedule()
        if config.get("enabled"):
            set_schedule(
                hour=config["hour"],
                minute=config["minute"],
                enabled=True,
                tracks=config.get("tracks", "all"),
            )
    except Exception:
        pass


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)


def set_schedule(
    hour: int,
    minute: int,
    enabled: bool,
    tracks: str = "all",
) -> None:
    """Set or clear the daily job search schedule."""
    scheduler.remove_all_jobs()
    if enabled:
        scheduler.add_job(
            _run_job_search_sync,
            trigger=CronTrigger(hour=hour, minute=minute, timezone="America/New_York"),
            kwargs={"tracks": tracks},
            id="daily_job_search",
            replace_existing=True,
        )
    save_schedule({
        "enabled": enabled,
        "hour": hour,
        "minute": minute,
        "timezone": "America/New_York",
        "tracks": tracks,
    })


def get_schedule_status() -> dict:
    """Return current schedule config and next run time."""
    config = load_schedule()
    next_run: Optional[str] = None
    job = scheduler.get_job("daily_job_search")
    if job and job.next_run_time:
        next_run = job.next_run_time.isoformat()
    return {
        "enabled": config.get("enabled", False),
        "hour": config.get("hour", 8),
        "minute": config.get("minute", 0),
        "timezone": config.get("timezone", "America/New_York"),
        "tracks": config.get("tracks", "all"),
        "next_run": next_run,
    }
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_scheduler.py -v
```
Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/scheduler.py projects/resume-app/tests/test_scheduler.py
git commit -m "feat: add APScheduler integration for daily job searches"
```

---

### Task 3: FastAPI App (`src/api.py`)

**Files:**
- Create: `src/api.py`
- Create: `tests/test_api.py`

**Interfaces:**
- Consumes:
  - `run_job_search()` from `src/job_picker.py`
  - `save_run()`, `get_run()`, `list_runs()`, `get_latest_run()` from `src/store.py`
  - `load_track()`, `save_track()`, `load_shared_criteria()`, `save_shared_criteria()`, `load_keywords()`, `save_keywords()` from `src/config.py`
  - `set_schedule()`, `get_schedule_status()`, `start_scheduler()` from `src/scheduler.py`
- Produces: FastAPI app with all endpoints from spec section 9

**Endpoints (exact paths):**
- `GET  /api/config/{track}` — load track config
- `POST /api/config/{track}` — save track config
- `GET  /api/config/shared` — load shared filters
- `POST /api/config/shared` — save shared filters
- `POST /api/run` — trigger job search (query params: `track=all`, `source=ui`)
- `GET  /api/run/status` — last run status
- `GET  /api/schedule` — get schedule
- `POST /api/schedule` — save schedule
- `GET  /api/results` — list results (query params: `track`, `limit=20`)
- `GET  /api/results/{run_id}` — get one run

- [ ] **Step 1: Write failing tests**

```python
# tests/test_api.py
import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock, MagicMock
from src.models import JobResult, RunResult

def make_run(run_id="2026-08-27-0800", track="generic-saas"):
    return RunResult(
        run_id=run_id, track=track, triggered_by="ui",
        started_at="2026-08-27T08:00:00", completed_at="2026-08-27T08:02:00",
        jobs=[JobResult(
            title="VP of Engineering", company="Acme", location="Remote, US",
            posted_date="2026-08-25", fit_score=82, gaps=[], url="https://example.com",
            track=track,
        )]
    )

@pytest.fixture
def client():
    from src.api import app
    return TestClient(app)

def test_get_config_track(client):
    mock_config = {"name": "Generic SaaS VP/Director", "enabled": True, "titles": [], "keywords": {}}
    with patch("src.api.load_track", return_value=mock_config):
        resp = client.get("/api/config/generic-saas")
        assert resp.status_code == 200
        assert resp.json()["name"] == "Generic SaaS VP/Director"

def test_post_config_track(client):
    with patch("src.api.save_track") as mock_save:
        resp = client.post("/api/config/generic-saas", json={"name": "test"})
        assert resp.status_code == 200
        mock_save.assert_called_once()

def test_get_config_shared(client):
    mock_criteria = {"location": {"remote": True, "country": "US"}, "posting": {"max_days": 14}}
    with patch("src.api.load_shared_criteria", return_value=mock_criteria):
        resp = client.get("/api/config/shared")
        assert resp.status_code == 200

def test_trigger_run(client):
    mock_run = make_run()
    with patch("src.api.run_job_search", new=AsyncMock(return_value=mock_run)):
        with patch("src.api.store.save_run", return_value="2026-08-27-0800"):
            resp = client.post("/api/run?track=generic-saas&source=ui")
            assert resp.status_code == 200
            data = resp.json()
            assert "run_id" in data

def test_get_results(client):
    mock_run = make_run()
    with patch("src.api.store.list_runs", return_value=[mock_run]):
        resp = client.get("/api/results")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

def test_get_results_by_run_id(client):
    mock_run = make_run()
    with patch("src.api.store.get_run", return_value=mock_run):
        resp = client.get("/api/results/2026-08-27-0800")
        assert resp.status_code == 200
        assert resp.json()["run_id"] == "2026-08-27-0800"

def test_get_schedule(client):
    mock_status = {"enabled": False, "hour": 8, "minute": 0,
                   "timezone": "America/New_York", "tracks": "all", "next_run": None}
    with patch("src.api.get_schedule_status", return_value=mock_status):
        resp = client.get("/api/schedule")
        assert resp.status_code == 200
        assert "enabled" in resp.json()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_api.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.api'`

- [ ] **Step 3: Implement `src/api.py`**

```python
# src/api.py
"""
api.py — FastAPI backend.
Three layers: routes (thin HTTP), service calls, store/config I/O.
"""

import asyncio
from dataclasses import asdict
from typing import Optional

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware

from src import store
from src.config import (
    load_track, save_track,
    load_shared_criteria, save_shared_criteria,
    load_keywords, save_keywords,
)
from src.scheduler import set_schedule, get_schedule_status, start_scheduler
from src.job_picker import run_job_search

app = FastAPI(title="Resume App API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    start_scheduler()


# ── Config endpoints ──────────────────────────────────────────────────────────

@app.get("/api/config/{track}")
def get_track_config(track: str):
    try:
        return load_track(track)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Track not found: {track}")


@app.post("/api/config/{track}")
def post_track_config(track: str, data: dict):
    save_track(track, data)
    return {"status": "saved"}


@app.get("/api/config/shared")
def get_shared_config():
    return load_shared_criteria()


@app.post("/api/config/shared")
def post_shared_config(data: dict):
    save_shared_criteria(data)
    return {"status": "saved"}


# ── Run endpoints ─────────────────────────────────────────────────────────────

@app.post("/api/run")
async def trigger_run(track: str = "all", source: str = "ui"):
    """Trigger a job search run. source = ui | schedule | claude-mobile"""
    result = await run_job_search(track=track, triggered_by=source)
    run_id = store.save_run(result)
    return {"run_id": run_id, "status": "completed", "jobs_found": len(result.jobs)}


@app.get("/api/run/status")
def run_status():
    latest = store.get_latest_run()
    if not latest:
        return {"status": "no_runs"}
    return {
        "run_id": latest.run_id,
        "track": latest.track,
        "triggered_by": latest.triggered_by,
        "completed_at": latest.completed_at,
        "jobs_found": len(latest.jobs),
    }


# ── Schedule endpoints ────────────────────────────────────────────────────────

@app.get("/api/schedule")
def get_schedule():
    return get_schedule_status()


@app.post("/api/schedule")
def post_schedule(data: dict):
    set_schedule(
        hour=data.get("hour", 8),
        minute=data.get("minute", 0),
        enabled=data.get("enabled", False),
        tracks=data.get("tracks", "all"),
    )
    return {"status": "saved"}


# ── Results endpoints ─────────────────────────────────────────────────────────

@app.get("/api/results")
def get_results(track: Optional[str] = None, limit: int = 20):
    runs = store.list_runs(track=track, limit=limit)
    return [asdict(r) for r in runs]


@app.get("/api/results/{run_id}")
def get_result(run_id: str):
    try:
        run = store.get_run(run_id)
        return asdict(run)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_api.py -v
```
Expected: `7 passed`

- [ ] **Step 5: Run full test suite**

```bash
venv/bin/pytest tests/ -v
```
Expected: all tests pass

- [ ] **Step 6: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/api.py projects/resume-app/tests/test_api.py
git commit -m "feat: add FastAPI backend with all endpoints"
```

---

## What comes next

- **Plan 4:** Streamlit UI (3 tabs — Configure, Run & Schedule, Results)
