# Streamlit UI Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking. Work through tasks in order.

**Goal:** Build the Streamlit web UI with three tabs — Configure (job tracks + keywords), Run & Schedule, and Results — that calls the FastAPI backend.

**Architecture:** `app.py` is a single Streamlit file with three tabs. It communicates exclusively with the FastAPI backend via HTTP (never imports src modules directly). All state is in `st.session_state`. The FastAPI backend must be running on `http://localhost:8000` when the UI is used.

**Tech Stack:** Python 3.9+, Streamlit, requests

**Spec:** `docs/superpowers/specs/2026-08-27-resume-app-design.md`

**Depends on:** Plan 3 (api.py running on port 8000)

## Global Constraints

- Python 3.9+ — use `List[X]`, `Optional[X]` from typing where needed
- `app.py` MUST NOT import anything from `src/` — only talks to the API via HTTP
- API base URL is configurable via env var `API_URL` (default: `http://localhost:8000`)
- Keep each tab self-contained — no shared state between tabs except session_state
- Do NOT spawn subagents or reviewers

---

### Task 1: Install Streamlit

**Files:**
- Modify: `requirements.txt`

- [ ] **Step 1: Install streamlit and requests**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pip install streamlit requests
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
streamlit>=1.32.0
requests>=2.31.0
```

- [ ] **Step 3: Verify**

```bash
venv/bin/python -c "import streamlit; print(streamlit.__version__)"
```
Expected: version string

- [ ] **Step 4: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/requirements.txt
git commit -m "chore: add streamlit and requests dependencies"
```

---

### Task 2: API Client Helper (`src/api_client.py`)

**Files:**
- Create: `src/api_client.py`
- Create: `tests/test_api_client.py`

**Interfaces:**
- Produces:
  - `API_URL: str` — base URL, defaults to `http://localhost:8000`
  - `def get_track_config(track: str) -> dict`
  - `def save_track_config(track: str, data: dict) -> bool`
  - `def get_shared_config() -> dict`
  - `def save_shared_config(data: dict) -> bool`
  - `def trigger_run(track: str = "all", source: str = "ui") -> dict`
  - `def get_run_status() -> dict`
  - `def get_schedule() -> dict`
  - `def save_schedule(data: dict) -> bool`
  - `def get_results(track: str = None, limit: int = 20) -> list`
  - `def get_result(run_id: str) -> dict`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_api_client.py
from unittest.mock import patch, MagicMock
import requests

def make_mock_response(json_data, status_code=200):
    mock = MagicMock()
    mock.status_code = status_code
    mock.json.return_value = json_data
    mock.raise_for_status = MagicMock()
    return mock

def test_get_track_config():
    from src.api_client import get_track_config
    mock_data = {"name": "Generic SaaS", "titles": [], "keywords": {}}
    with patch("requests.get", return_value=make_mock_response(mock_data)):
        result = get_track_config("generic-saas")
        assert result["name"] == "Generic SaaS"

def test_save_track_config_returns_true_on_success():
    from src.api_client import save_track_config
    with patch("requests.post", return_value=make_mock_response({"status": "saved"})):
        result = save_track_config("generic-saas", {"name": "test"})
        assert result is True

def test_save_track_config_returns_false_on_error():
    from src.api_client import save_track_config
    mock_resp = make_mock_response({}, status_code=500)
    mock_resp.raise_for_status.side_effect = requests.HTTPError()
    with patch("requests.post", return_value=mock_resp):
        result = save_track_config("generic-saas", {})
        assert result is False

def test_trigger_run():
    from src.api_client import trigger_run
    mock_data = {"run_id": "2026-08-27-0800", "status": "completed", "jobs_found": 5}
    with patch("requests.post", return_value=make_mock_response(mock_data)):
        result = trigger_run(track="all", source="ui")
        assert result["run_id"] == "2026-08-27-0800"

def test_get_results():
    from src.api_client import get_results
    mock_data = [{"run_id": "2026-08-27-0800", "track": "generic-saas", "jobs": []}]
    with patch("requests.get", return_value=make_mock_response(mock_data)):
        result = get_results()
        assert isinstance(result, list)
        assert result[0]["run_id"] == "2026-08-27-0800"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_api_client.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.api_client'`

- [ ] **Step 3: Implement `src/api_client.py`**

```python
# src/api_client.py
"""
api_client.py — HTTP client for the FastAPI backend.
Used by app.py (Streamlit) — the UI never imports src modules directly.
"""

import os
from typing import Optional
import requests

API_URL = os.environ.get("API_URL", "http://localhost:8000")


def _get(path: str, params: dict = None) -> dict:
    resp = requests.get(f"{API_URL}{path}", params=params or {})
    resp.raise_for_status()
    return resp.json()


def _post(path: str, data: dict = None, params: dict = None):
    resp = requests.post(f"{API_URL}{path}", json=data or {}, params=params or {})
    resp.raise_for_status()
    return resp.json()


def get_track_config(track: str) -> dict:
    return _get(f"/api/config/{track}")


def save_track_config(track: str, data: dict) -> bool:
    try:
        _post(f"/api/config/{track}", data)
        return True
    except requests.HTTPError:
        return False


def get_shared_config() -> dict:
    return _get("/api/config/shared")


def save_shared_config(data: dict) -> bool:
    try:
        _post("/api/config/shared", data)
        return True
    except requests.HTTPError:
        return False


def trigger_run(track: str = "all", source: str = "ui") -> dict:
    return _post("/api/run", params={"track": track, "source": source})


def get_run_status() -> dict:
    try:
        return _get("/api/run/status")
    except Exception:
        return {"status": "unknown"}


def get_schedule() -> dict:
    return _get("/api/schedule")


def save_schedule(data: dict) -> bool:
    try:
        _post("/api/schedule", data)
        return True
    except requests.HTTPError:
        return False


def get_results(track: Optional[str] = None, limit: int = 20) -> list:
    params = {"limit": limit}
    if track:
        params["track"] = track
    return _get("/api/results", params=params)


def get_result(run_id: str) -> dict:
    return _get(f"/api/results/{run_id}")
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_api_client.py -v
```
Expected: `5 passed`

- [ ] **Step 5: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/api_client.py projects/resume-app/tests/test_api_client.py
git commit -m "feat: add API client helper for Streamlit UI"
```

---

### Task 3: Streamlit App (`src/app.py`)

**Files:**
- Create: `src/app.py`

Note: Streamlit apps are not unit-testable in the traditional sense — we verify by running the app. The test for this task is a smoke import test.

- [ ] **Step 1: Implement `src/app.py`**

```python
# src/app.py
"""
app.py — Streamlit UI for the Resume App.
Three tabs: Configure, Run & Schedule, Results.
Talks to FastAPI backend via src/api_client.py — never imports src/ modules directly.
"""

import streamlit as st
from src import api_client

st.set_page_config(
    page_title="Resume App",
    page_icon="📋",
    layout="wide",
)

st.title("📋 Resume App")

TRACKS = {
    "generic-saas": "Generic SaaS VP/Director",
    "data-ai": "Data + AI",
    "identity-security": "Identity + Security",
}

tab_configure, tab_run, tab_results = st.tabs(["⚙️ Configure", "▶ Run & Schedule", "📊 Results"])

# ── Tab 1: Configure ──────────────────────────────────────────────────────────
with tab_configure:
    st.header("Job Criteria Configuration")

    selected_track = st.radio(
        "Job Track",
        options=list(TRACKS.keys()),
        format_func=lambda k: TRACKS[k],
        horizontal=True,
    )

    try:
        track_config = api_client.get_track_config(selected_track)
    except Exception:
        st.error("Could not load config — is the API running?")
        track_config = {"titles": [], "title_aliases": [], "keywords": {
            "required": [], "preferred": [], "domain_exclude": []
        }}

    st.subheader("Job Titles")
    titles = st.text_area(
        "Titles (one per line)",
        value="\n".join(track_config.get("titles", [])),
        height=120,
    )

    st.subheader("Keywords")
    col1, col2 = st.columns(2)
    with col1:
        kw = track_config.get("keywords", {})
        required = st.text_area(
            "Required (one per line)",
            value="\n".join(kw.get("required", [])),
            height=150,
        )
        domain_exclude = st.text_area(
            "Domain Exclude (one per line)",
            value="\n".join(kw.get("domain_exclude", [])),
            height=150,
        )
    with col2:
        preferred = st.text_area(
            "Preferred (one per line)",
            value="\n".join(kw.get("preferred", [])),
            height=150,
        )

    st.subheader("Shared Filters")
    try:
        shared = api_client.get_shared_config()
    except Exception:
        shared = {"location": {"remote": True, "country": "US"},
                  "posting": {"max_days": 14}, "company": {"min_size": 50}}

    col3, col4, col5 = st.columns(3)
    with col3:
        remote = st.checkbox("Remote only", value=shared.get("location", {}).get("remote", True))
        country = st.text_input("Country", value=shared.get("location", {}).get("country", "US"))
    with col4:
        max_days = st.number_input(
            "Posted within (days)", min_value=1, max_value=90,
            value=shared.get("posting", {}).get("max_days", 14)
        )
    with col5:
        min_size = st.number_input(
            "Min company size", min_value=1,
            value=shared.get("company", {}).get("min_size", 50)
        )

    if st.button("💾 Save Config", type="primary"):
        def parse_lines(text): return [l.strip() for l in text.strip().splitlines() if l.strip()]

        updated_track = {
            **track_config,
            "titles": parse_lines(titles),
            "keywords": {
                "required": parse_lines(required),
                "preferred": parse_lines(preferred),
                "domain_exclude": parse_lines(domain_exclude),
            },
        }
        ok1 = api_client.save_track_config(selected_track, updated_track)
        updated_shared = {
            "location": {"remote": remote, "country": country},
            "posting": {"max_days": int(max_days)},
            "company": {"min_size": int(min_size)},
            "keywords_file": "config/keywords.yaml",
        }
        ok2 = api_client.save_shared_config(updated_shared)
        if ok1 and ok2:
            st.success("Config saved!")
        else:
            st.error("Save failed — check API connection.")


# ── Tab 2: Run & Schedule ─────────────────────────────────────────────────────
with tab_run:
    st.header("Run & Schedule")

    col_run, col_status = st.columns([1, 2])
    with col_run:
        run_track = st.selectbox(
            "Track to run",
            options=["all"] + list(TRACKS.keys()),
            format_func=lambda k: "All tracks" if k == "all" else TRACKS[k],
        )
        if st.button("▶ Run Now", type="primary"):
            with st.spinner("Running job search..."):
                try:
                    result = api_client.trigger_run(track=run_track, source="ui")
                    st.success(f"Done! Found {result.get('jobs_found', 0)} jobs. Run ID: {result.get('run_id')}")
                except Exception as e:
                    st.error(f"Run failed: {e}")

    with col_status:
        st.subheader("Last Run Status")
        try:
            status = api_client.get_run_status()
            if status.get("status") == "no_runs":
                st.info("No runs yet.")
            else:
                st.metric("Jobs Found", status.get("jobs_found", 0))
                st.caption(f"Run ID: {status.get('run_id')}")
                st.caption(f"Track: {status.get('track')}")
                st.caption(f"Completed: {status.get('completed_at', 'unknown')}")
        except Exception:
            st.warning("Could not load run status.")

    st.divider()
    st.subheader("Daily Schedule")
    try:
        schedule = api_client.get_schedule()
    except Exception:
        schedule = {"enabled": False, "hour": 8, "minute": 0, "tracks": "all", "next_run": None}

    col_sched1, col_sched2, col_sched3 = st.columns(3)
    with col_sched1:
        enabled = st.checkbox("Enable daily schedule", value=schedule.get("enabled", False))
    with col_sched2:
        hour = st.number_input("Hour (24h)", min_value=0, max_value=23, value=schedule.get("hour", 8))
    with col_sched3:
        minute = st.number_input("Minute", min_value=0, max_value=59, value=schedule.get("minute", 0))

    if schedule.get("next_run"):
        st.caption(f"Next run: {schedule['next_run']}")

    if st.button("💾 Save Schedule"):
        ok = api_client.save_schedule({
            "enabled": enabled,
            "hour": int(hour),
            "minute": int(minute),
            "tracks": "all",
        })
        st.success("Schedule saved!") if ok else st.error("Save failed.")


# ── Tab 3: Results ────────────────────────────────────────────────────────────
with tab_results:
    st.header("Results")

    col_filter1, col_filter2 = st.columns(2)
    with col_filter1:
        filter_track = st.selectbox(
            "Filter by track",
            options=["all"] + list(TRACKS.keys()),
            format_func=lambda k: "All tracks" if k == "all" else TRACKS[k],
        )
    with col_filter2:
        result_limit = st.number_input("Max results", min_value=5, max_value=100, value=20)

    if st.button("🔄 Refresh Results"):
        st.session_state["results_loaded"] = True

    track_param = None if filter_track == "all" else filter_track
    try:
        runs = api_client.get_results(track=track_param, limit=int(result_limit))
    except Exception:
        runs = []
        st.warning("Could not load results — is the API running?")

    if not runs:
        st.info("No results yet. Run a job search first.")
    else:
        for run in runs:
            st.subheader(f"Run: {run.get('run_id')} — {TRACKS.get(run.get('track', ''), run.get('track', ''))}")
            st.caption(f"Triggered by: {run.get('triggered_by')} · Completed: {run.get('completed_at', '')}")
            jobs = run.get("jobs", [])
            if not jobs:
                st.write("_No matching jobs in this run._")
            for job in jobs:
                with st.expander(f"**{job.get('title')}** — {job.get('company')} · Fit: {job.get('fit_score', '?')}/100"):
                    st.write(f"📍 {job.get('location')} · Posted: {job.get('posted_date')}")
                    if job.get("gaps"):
                        st.write("**Gaps:**", ", ".join(job["gaps"]))
                    if job.get("url"):
                        st.link_button("View on LinkedIn", job["url"])
            st.divider()
```

- [ ] **Step 2: Smoke import test**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/python -c "import src.app; print('import ok')"
```
Expected: `import ok`

- [ ] **Step 3: Commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/app.py
git commit -m "feat: add Streamlit UI with Configure, Run and Results tabs"
```

---

### Task 4: Verify Full App Runs

- [ ] **Step 1: Run full test suite**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/ -v
```
Expected: all tests pass

- [ ] **Step 2: Verify file structure**

```bash
find /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app/src -name "*.py" | sort
```
Expected:
- `src/__init__.py`
- `src/agent.py`
- `src/api.py`
- `src/api_client.py`
- `src/app.py`
- `src/config.py`
- `src/job_filter.py`
- `src/job_picker.py`
- `src/models.py`
- `src/scheduler.py`
- `src/scraper.py`
- `src/store.py`
- `src/tools.py`

- [ ] **Step 3: Final commit**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add -A
git commit -m "feat: Plan 4 complete — Streamlit UI"
```

---

## How to run the full app

```bash
# Terminal 1 — start FastAPI backend
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/uvicorn src.api:app --reload --port 8000

# Terminal 2 — start Streamlit UI
venv/bin/streamlit run src/app.py
```

Then open http://localhost:8501 in your browser.
