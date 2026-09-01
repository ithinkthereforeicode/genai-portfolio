# Foundation Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking. Work through tasks in order — each task's output is consumed by the next.

**Goal:** Build the data models, config loader, and result store that every other subsystem depends on.

**Architecture:** Three focused modules — `models.py` defines shared dataclasses, `config.py` loads YAML config files, `store.py` reads/writes results as JSON. No business logic here — pure data and I/O.

**Tech Stack:** Python 3.9+, dataclasses, PyYAML, pytest

**Spec:** `docs/superpowers/specs/2026-08-27-resume-app-design.md`

## Global Constraints

- Python 3.9+ (no walrus operator in type hints — use `Optional[X]` not `X | None`)
- All file paths relative to the project root (`resume-app/`)
- No business logic in this plan — models, config loading, and file I/O only
- Every task follows RED → GREEN → COMMIT

---

### Task 1: Data Models (`src/models.py`)

**Files:**
- Create: `src/models.py`
- Create: `tests/test_models.py`

**Interfaces:**
- Produces:
  - `JobResult(title, company, location, posted_date, fit_score, gaps, url, track)`
  - `RunResult(run_id, track, triggered_by, started_at, completed_at, jobs)`
  - `TriggeredBy = Literal["ui", "schedule", "claude-mobile"]`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_models.py
from src.models import JobResult, RunResult

def test_job_result_fields():
    job = JobResult(
        title="VP of Engineering",
        company="Acme Corp",
        location="Remote, US",
        posted_date="2026-08-25",
        fit_score=82,
        gaps=["MLOps", "team size >50"],
        url="https://linkedin.com/jobs/123",
        track="generic-saas",
    )
    assert job.title == "VP of Engineering"
    assert job.fit_score == 82
    assert "MLOps" in job.gaps

def test_run_result_fields():
    job = JobResult(
        title="VP of Engineering", company="Acme", location="Remote, US",
        posted_date="2026-08-25", fit_score=82, gaps=[], url="https://example.com",
        track="generic-saas",
    )
    run = RunResult(
        run_id="2026-08-27-0800",
        track="generic-saas",
        triggered_by="ui",
        started_at="2026-08-27T08:00:00",
        completed_at="2026-08-27T08:02:00",
        jobs=[job],
    )
    assert run.run_id == "2026-08-27-0800"
    assert len(run.jobs) == 1
    assert run.triggered_by == "ui"
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_models.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.models'`

- [ ] **Step 3: Write minimal implementation**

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
class RunResult:
    run_id: str
    track: str
    triggered_by: TriggeredBy
    started_at: str
    completed_at: str
    jobs: List[JobResult] = field(default_factory=list)
```

- [ ] **Step 4: Run test to verify it passes**

```bash
venv/bin/pytest tests/test_models.py -v
```
Expected: `2 passed`

- [ ] **Step 5: Commit**

```bash
git add src/models.py tests/test_models.py
git commit -m "feat: add JobResult and RunResult data models"
```

---

### Task 2: Install Dependencies

**Files:**
- Modify: `requirements.txt`

**Interfaces:**
- Produces: `pyyaml` available for import as `yaml`

- [ ] **Step 1: Install PyYAML**

```bash
venv/bin/pip install pyyaml
```

- [ ] **Step 2: Update requirements.txt**

```
openai>=1.30.0
python-dotenv>=1.0.0
pyyaml>=6.0.0
```

- [ ] **Step 3: Verify install**

```bash
venv/bin/python -c "import yaml; print(yaml.__version__)"
```
Expected: prints a version string like `6.0.2`

- [ ] **Step 4: Commit**

```bash
git add requirements.txt
git commit -m "chore: add pyyaml dependency"
```

---

### Task 3: Track Config YAML Files

**Files:**
- Create: `config/tracks/generic-saas.yaml`
- Create: `config/tracks/data-ai.yaml`
- Create: `config/tracks/identity-security.yaml`
- Modify: `config/job_criteria.yaml` (replace placeholder content)
- Modify: `config/keywords.yaml` (replace placeholder content)
- Create: `config/schedule.yaml`

**Interfaces:**
- Produces: YAML files with exact structure consumed by Task 4 (`config.py`)

- [ ] **Step 1: Write `config/job_criteria.yaml`**

```yaml
# Shared filters — apply to all tracks
location:
  remote: true
  country: "US"

posting:
  max_days: 14

company:
  min_size: 50

keywords_file: "config/keywords.yaml"
```

- [ ] **Step 2: Write `config/keywords.yaml`**

```yaml
# Global exclusions — apply to all tracks
exclude:
  - "contract"
  - "freelance"
  - "intern"
  - "entry level"

citizenship_exclude:
  - "US citizen required"
  - "security clearance required"
  - "must be authorized to work"
  - "active clearance required"

# Handled by LLM judgment — these are signals, not exact strings
domain_experience_rule: >
  Skip if JD explicitly requires 3+ years of specific
  domain experience as a hard requirement.
```

- [ ] **Step 3: Write `config/tracks/generic-saas.yaml`**

```yaml
name: "Generic SaaS VP/Director"
enabled: true

titles:
  - "VP of Engineering"
  - "Senior Director of Engineering"
  - "Director of Engineering"

title_aliases:
  - "VP Engineering"
  - "Vice President of Engineering"
  - "Vice President Engineering"
  - "Sr. Director of Engineering"

keywords:
  required:
    - "software"
    - "engineering team"
    - "engineering organization"
  preferred:
    - "B2B"
    - "cloud"
    - "platform"
    - "scale"
    - "distributed systems"
    - "agile"
    - "SaaS"
    - "product engineering"
    - "technical leadership"
  domain_exclude:
    - "fintech"
    - "banking"
    - "healthcare"
    - "HIPAA"
    - "legal tech"
    - "legaltech"
    - "insurance"
    - "regulated industry"
```

- [ ] **Step 4: Write `config/tracks/data-ai.yaml`**

```yaml
name: "Data + AI"
enabled: true

titles:
  - "VP of Data & AI"
  - "VP of Artificial Intelligence"
  - "VP of Machine Learning"
  - "Senior Director of Data & AI"
  - "Director of Data & AI"
  - "Director of Machine Learning"

title_aliases:
  - "VP of Data"
  - "VP AI"
  - "VP ML"
  - "Sr. Director of Data"

keywords:
  required:
    - "data"
    - "AI"
    - "machine learning"
    - "LLM"
    - "analytics"
  preferred:
    - "MLOps"
    - "data platform"
    - "data engineering"
    - "GenAI"
    - "foundation models"
    - "RAG"
    - "fine-tuning"
    - "PyTorch"
    - "Spark"
    - "data infrastructure"
    - "AI strategy"
  domain_exclude:
    - "fintech"
    - "banking"
    - "healthcare"
    - "HIPAA"
    - "legal tech"
    - "insurance"
    - "regulated industry"
```

- [ ] **Step 5: Write `config/tracks/identity-security.yaml`**

```yaml
name: "Identity + Security"
enabled: true

titles:
  - "VP of Identity"
  - "VP of Security Engineering"
  - "VP of Cybersecurity"
  - "Senior Director of Identity"
  - "Director of Identity & Access Management"
  - "Director of Security Engineering"

title_aliases:
  - "VP Security"
  - "VP IAM"
  - "VP of InfoSec"
  - "Sr. Director of Security"

keywords:
  required:
    - "identity"
    - "security"
    - "IAM"
    - "authentication"
    - "authorization"
  preferred:
    - "zero trust"
    - "CIAM"
    - "SSO"
    - "OAuth"
    - "SAML"
    - "PAM"
    - "cybersecurity"
    - "cloud security"
    - "security platform"
    - "SIEM"
    - "access management"
  domain_exclude:
    - "government"
    - "defense"
    - "ITAR"
    - "classified"
    - "clearance required"
```

- [ ] **Step 6: Write `config/schedule.yaml`**

```yaml
enabled: false
hour: 8
minute: 0
timezone: "America/New_York"
tracks: "all"
```

- [ ] **Step 7: Commit**

```bash
git add config/
git commit -m "feat: add track config YAML files and schedule config"
```

---

### Task 4: Config Loader (`src/config.py`)

**Files:**
- Create: `src/config.py`
- Create: `tests/test_config.py`

**Interfaces:**
- Consumes: YAML files from Task 3
- Produces:
  - `load_shared_criteria() -> dict`
  - `load_keywords() -> dict`
  - `load_track(track_name: str) -> dict` — `track_name` is `"generic-saas"`, `"data-ai"`, or `"identity-security"`
  - `load_all_tracks() -> dict[str, dict]`
  - `load_schedule() -> dict`
  - `save_track(track_name: str, data: dict) -> None`
  - `save_keywords(data: dict) -> None`
  - `save_shared_criteria(data: dict) -> None`
  - `save_schedule(data: dict) -> None`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_config.py
import pytest
from src.config import (
    load_shared_criteria, load_keywords, load_track,
    load_all_tracks, load_schedule,
)

def test_load_shared_criteria():
    criteria = load_shared_criteria()
    assert criteria["location"]["remote"] is True
    assert criteria["location"]["country"] == "US"
    assert criteria["posting"]["max_days"] == 14
    assert criteria["company"]["min_size"] == 50

def test_load_keywords():
    kw = load_keywords()
    assert "contract" in kw["exclude"]
    assert "US citizen required" in kw["citizenship_exclude"]
    assert "domain_experience_rule" in kw

def test_load_track_generic_saas():
    track = load_track("generic-saas")
    assert track["name"] == "Generic SaaS VP/Director"
    assert "VP of Engineering" in track["titles"]
    assert "software" in track["keywords"]["required"]

def test_load_track_data_ai():
    track = load_track("data-ai")
    assert "VP of Data & AI" in track["titles"]
    assert "LLM" in track["keywords"]["required"]

def test_load_track_identity_security():
    track = load_track("identity-security")
    assert "VP of Identity" in track["titles"]
    assert "IAM" in track["keywords"]["required"]

def test_load_all_tracks():
    tracks = load_all_tracks()
    assert "generic-saas" in tracks
    assert "data-ai" in tracks
    assert "identity-security" in tracks

def test_load_schedule():
    schedule = load_schedule()
    assert "enabled" in schedule
    assert "hour" in schedule
    assert "minute" in schedule
    assert "timezone" in schedule

def test_load_track_unknown_raises():
    with pytest.raises(FileNotFoundError):
        load_track("nonexistent-track")
```

- [ ] **Step 2: Run test to verify it fails**

```bash
venv/bin/pytest tests/test_config.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.config'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/config.py
"""
config.py — Load and save YAML config files.
All paths are relative to the project root.
"""

import yaml
from pathlib import Path

# Project root = two levels up from this file (src/config.py → resume-app/)
ROOT = Path(__file__).parent.parent
CONFIG_DIR = ROOT / "config"


def _load(path: Path) -> dict:
    with open(path, "r") as f:
        return yaml.safe_load(f)


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)


def load_shared_criteria() -> dict:
    return _load(CONFIG_DIR / "job_criteria.yaml")


def save_shared_criteria(data: dict) -> None:
    _save(CONFIG_DIR / "job_criteria.yaml", data)


def load_keywords() -> dict:
    return _load(CONFIG_DIR / "keywords.yaml")


def save_keywords(data: dict) -> None:
    _save(CONFIG_DIR / "keywords.yaml", data)


def load_track(track_name: str) -> dict:
    path = CONFIG_DIR / "tracks" / f"{track_name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Track config not found: {path}")
    return _load(path)


def save_track(track_name: str, data: dict) -> None:
    _save(CONFIG_DIR / "tracks" / f"{track_name}.yaml", data)


def load_all_tracks() -> dict:
    tracks_dir = CONFIG_DIR / "tracks"
    return {
        p.stem: _load(p)
        for p in sorted(tracks_dir.glob("*.yaml"))
    }


def load_schedule() -> dict:
    return _load(CONFIG_DIR / "schedule.yaml")


def save_schedule(data: dict) -> None:
    _save(CONFIG_DIR / "schedule.yaml", data)
```

- [ ] **Step 4: Run test to verify it passes**

```bash
venv/bin/pytest tests/test_config.py -v
```
Expected: `8 passed`

- [ ] **Step 5: Commit**

```bash
git add src/config.py tests/test_config.py
git commit -m "feat: add config loader for YAML files"
```

---

### Task 5: Result Store (`src/store.py`)

**Files:**
- Create: `src/store.py`
- Modify: `tests/test_agent.py` → rename to keep, add new `tests/test_store.py`
- Create: `tests/test_store.py`
- Create: `results/.gitkeep`

**Interfaces:**
- Consumes: `JobResult`, `RunResult` from `src/models.py` (Task 1)
- Produces:
  - `save_run(run: RunResult) -> str`
  - `get_run(run_id: str) -> RunResult`
  - `list_runs(track: str = None, limit: int = 20) -> List[RunResult]`
  - `get_latest_run(track: str = None) -> Optional[RunResult]`

- [ ] **Step 1: Create `results/` folder with `.gitkeep`**

```bash
mkdir -p /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app/results
touch /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app/results/.gitkeep
```

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_store.py
import pytest
from pathlib import Path
from src.models import JobResult, RunResult
from src import store

# Use a temp results dir so tests don't pollute real results/
@pytest.fixture(autouse=True)
def tmp_results(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "RESULTS_DIR", tmp_path)

def make_run(run_id="2026-08-27-0800", track="generic-saas"):
    job = JobResult(
        title="VP of Engineering", company="Acme", location="Remote, US",
        posted_date="2026-08-25", fit_score=82, gaps=["MLOps"],
        url="https://example.com", track=track,
    )
    return RunResult(
        run_id=run_id, track=track, triggered_by="ui",
        started_at="2026-08-27T08:00:00",
        completed_at="2026-08-27T08:02:00",
        jobs=[job],
    )

def test_save_and_get_run():
    run = make_run()
    run_id = store.save_run(run)
    assert run_id == "2026-08-27-0800"
    loaded = store.get_run(run_id)
    assert loaded.run_id == run_id
    assert loaded.track == "generic-saas"
    assert len(loaded.jobs) == 1
    assert loaded.jobs[0].title == "VP of Engineering"

def test_list_runs_all():
    store.save_run(make_run("run-1", "generic-saas"))
    store.save_run(make_run("run-2", "data-ai"))
    runs = store.list_runs()
    assert len(runs) == 2

def test_list_runs_filtered_by_track():
    store.save_run(make_run("run-1", "generic-saas"))
    store.save_run(make_run("run-2", "data-ai"))
    runs = store.list_runs(track="generic-saas")
    assert len(runs) == 1
    assert runs[0].track == "generic-saas"

def test_get_latest_run():
    store.save_run(make_run("run-1", "generic-saas"))
    store.save_run(make_run("run-2", "generic-saas"))
    latest = store.get_latest_run(track="generic-saas")
    assert latest is not None

def test_get_latest_run_none_when_empty():
    result = store.get_latest_run()
    assert result is None

def test_get_run_not_found_raises():
    with pytest.raises(FileNotFoundError):
        store.get_run("nonexistent-run-id")
```

- [ ] **Step 3: Run test to verify it fails**

```bash
venv/bin/pytest tests/test_store.py -v
```
Expected: `FAILED` — `ModuleNotFoundError: No module named 'src.store'`

- [ ] **Step 4: Write minimal implementation**

```python
# src/store.py
"""
store.py — Result storage abstraction.
v1: reads/writes JSON files in results/.
To swap to a DB later, replace the functions below — nothing else changes.
"""

import json
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional

from src.models import JobResult, RunResult

RESULTS_DIR = Path(__file__).parent.parent / "results"


def _run_path(run_id: str) -> Path:
    return RESULTS_DIR / f"{run_id}.json"


def _dict_to_job(d: dict) -> JobResult:
    return JobResult(**d)


def _dict_to_run(d: dict) -> RunResult:
    jobs = [_dict_to_job(j) for j in d.pop("jobs", [])]
    return RunResult(**d, jobs=jobs)


def save_run(run: RunResult) -> str:
    """Save a completed run to JSON. Returns run_id."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = _run_path(run.run_id)
    with open(path, "w") as f:
        json.dump(asdict(run), f, indent=2)
    return run.run_id


def get_run(run_id: str) -> RunResult:
    """Load a single run by ID."""
    path = _run_path(run_id)
    if not path.exists():
        raise FileNotFoundError(f"Run not found: {run_id}")
    with open(path) as f:
        return _dict_to_run(json.load(f))


def list_runs(track: str = None, limit: int = 20) -> List[RunResult]:
    """List runs, newest first, optionally filtered by track."""
    paths = sorted(RESULTS_DIR.glob("*.json"), reverse=True)[:limit * 2]
    runs = []
    for p in paths:
        with open(p) as f:
            data = json.load(f)
        if track and data.get("track") != track:
            continue
        runs.append(_dict_to_run(data))
        if len(runs) >= limit:
            break
    return runs


def get_latest_run(track: str = None) -> Optional[RunResult]:
    """Get the most recent run, optionally filtered by track."""
    runs = list_runs(track=track, limit=1)
    return runs[0] if runs else None
```

- [ ] **Step 5: Run test to verify it passes**

```bash
venv/bin/pytest tests/test_store.py -v
```
Expected: `6 passed`

- [ ] **Step 6: Commit**

```bash
git add src/store.py tests/test_store.py results/.gitkeep
git commit -m "feat: add result store with JSON file backend"
```

---

### Task 6: Full Test Run + Plan Completion

- [ ] **Step 1: Run all tests**

```bash
venv/bin/pytest tests/ -v
```
Expected: all tests pass (models, config, store, existing agent tests)

- [ ] **Step 2: Verify file structure matches spec**

```bash
find /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app \
  -not -path '*/venv/*' -not -path '*/__pycache__/*' -not -path '*/.git/*' \
  | sort
```

Expected to see:
- `src/models.py` ✅
- `src/config.py` ✅
- `src/store.py` ✅
- `config/job_criteria.yaml` ✅
- `config/keywords.yaml` ✅
- `config/schedule.yaml` ✅
- `config/tracks/generic-saas.yaml` ✅
- `config/tracks/data-ai.yaml` ✅
- `config/tracks/identity-security.yaml` ✅
- `results/` ✅

- [ ] **Step 3: Final commit**

```bash
git add -A
git commit -m "feat: Plan 1 complete — foundation layer (models, config, store)"
```

---

## What comes next

- **Plan 2:** Job Picker — Playwright + LinkedIn scraping + LLM filtering
- **Plan 3:** FastAPI backend + APScheduler
- **Plan 4:** Streamlit UI (3 tabs)
