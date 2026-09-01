# Resume App — Improvements v2 Design Spec

**Date:** 2026-08-27  
**Status:** Approved for planning  
**Depends on:** `2026-08-27-resume-app-design.md` (base spec)

---

## 1. Overview

Three improvements to the existing app:

1. **Logging & Screenshots tab** — 4th UI tab with live run observability
2. **Filter transparency** — Results show kept vs filtered-out jobs side by side
3. **Anthropic API integration** — Replace LM Studio/OpenRouter with direct Anthropic API (claude-haiku-4-5)

---

## 2. Logging & Screenshots (Plan 5)

### 2.1 What gets logged

Three distinct log streams, each stored separately and displayed in its own text box:

| Stream | Content | Example |
|--------|---------|---------|
| **Run Events** | High-level milestones | `[08:02:01] Starting run — track: all` `[08:02:03] Scraping generic-saas: found 22 raw jobs` `[08:03:10] Filter complete: 14 kept, 8 filtered` `[08:03:11] Run complete — 14 jobs saved` |
| **LLM Decisions** | Per-job skip/score judgments | `[Job: VP Eng @ Acme] KEEP — score: 82` `[Job: Dir Eng @ FinBank] SKIP — "Requires 5yr fintech experience"` |
| **Full Debug** | Everything: prompts, raw LLM responses, timings, page URLs | `[08:02:05] Playwright navigating to linkedin.com/jobs/...` `[08:02:07] LLM prompt (skip check): "You are screening..."` `[08:02:08] LLM raw response: {"skip": false, "reason": "..."}` |

### 2.2 Log architecture

- **`src/logger.py`** — module-level singleton `RunLogger` class
  - Three in-memory buffers: `events: List[str]`, `llm: List[str]`, `debug: List[str]`
  - Methods: `log_event(msg)`, `log_llm(msg)`, `log_debug(msg)`, `clear()`, `get_all() -> dict`
  - Writes to `data/logs/<run_id>.json` at run end
  - Imported by `job_picker.py`, `scraper.py`, `job_filter.py` — all call logger methods

- **API endpoint:** `GET /api/logs/<run_id>` — returns `{events: [...], llm: [...], debug: [...]}`
- **API endpoint:** `GET /api/logs/latest` — returns logs for most recent run

### 2.3 Screenshots

- `scraper.py` calls `await page.screenshot(path=f"data/screenshots/{run_id}/{step}.png")` at key moments:
  - After navigating to LinkedIn search results
  - After each job card page loads
- **API endpoint:** `GET /api/screenshots/<run_id>` — returns list of base64-encoded PNGs
- **UI:** Screenshot carousel in the Logs tab — thumbnail strip, click to enlarge

### 2.4 UI — 4th tab "🪵 Logs"

```
┌─────────────────────────────────────────────────────────┐
│  Run selector:  [2026-08-27-0800 ▼]   [🔄 Refresh]      │
├────────────────┬────────────────┬───────────────────────┤
│  Run Events    │  LLM Decisions │  Full Debug           │
│  (text box)    │  (text box)    │  (text box)           │
│                │                │                       │
│  scrollable    │  scrollable    │  scrollable           │
└────────────────┴────────────────┴───────────────────────┘
│  Screenshots                                            │
│  [img1] [img2] [img3] ...  (thumbnail strip)           │
└─────────────────────────────────────────────────────────┘
```

---

## 3. Filter Transparency (Plan 5, same plan as logging)

### 3.1 Data model change

`job_filter.py` currently returns `List[JobResult]` (kept only).

New return: `FilterResult` dataclass:
```python
@dataclass
class SkippedJob:
    title: str
    company: str
    url: str
    reason: str      # from LLM: "Requires US citizenship"
    track: str

@dataclass
class FilterResult:
    kept: List[JobResult]      # scored and sorted
    skipped: List[SkippedJob]  # with skip reasons
```

`RunResult` gains a `skipped` field:
```python
@dataclass
class RunResult:
    ...
    jobs: List[JobResult]          # kept (was already here)
    skipped: List[SkippedJob] = field(default_factory=list)  # new
```

`store.py` serializes/deserializes `skipped` alongside `jobs`.

### 3.2 UI change — Results tab, side by side

Each run expands to show two columns:

```
┌─────────────────────────────────────────────────────────┐
│  Run: 2026-08-27-0800  |  Generic SaaS  |  ui           │
├──────────────────────────┬──────────────────────────────┤
│  ✅ Kept  (14)           │  ❌ Filtered out  (8)         │
│                          │                              │
│  VP Eng @ Acme  82/100   │  Dir Eng @ FinBank           │
│  ▸ Remote, US            │   "Requires 5yr fintech"     │
│  [View on LinkedIn]      │                              │
│                          │  VP Eng @ GovCo              │
│  Sr Dir Eng @ Beta 76/100│   "US citizenship required"  │
│  ...                     │  ...                         │
└──────────────────────────┴──────────────────────────────┘
```

---

## 4. Anthropic API Integration (Plan 6)

### 4.1 Model choice

`claude-haiku-4-5-20251001` — fast, cheap (~$0.002/job), sufficient reasoning for skip/score tasks.

### 4.2 Config changes

**`.env`** — add:
```
ANTHROPIC_API_KEY=sk-ant-...
LLM_PROVIDER=anthropic          # options: anthropic | openrouter | lmstudio
FILTER_MODEL=claude-haiku-4-5-20251001
```

**`config/llm.yaml`** (new) — UI-editable LLM settings:
```yaml
provider: anthropic              # anthropic | openrouter | lmstudio
model: claude-haiku-4-5-20251001
max_tokens: 300
temperature: 0.1
# fallback if primary provider fails:
fallback_provider: lmstudio
fallback_model: google/gemma-4-12b-qat
```

### 4.3 Code change — `src/llm_client.py` (new)

Replaces the inline OpenAI client in `job_filter.py`. Abstracts provider selection:

```python
# src/llm_client.py
def get_client() -> LLMClient:
    """Return the configured LLM client based on LLM_PROVIDER env var."""
    provider = os.environ.get("LLM_PROVIDER", "lmstudio")
    if provider == "anthropic":
        return AnthropicClient(...)
    elif provider == "openrouter":
        return OpenRouterClient(...)
    else:
        return LMStudioClient(...)
```

`AnthropicClient` uses `anthropic` Python SDK directly (not OpenAI-compatible shim).

`job_filter.py` imports `from src.llm_client import get_client` instead of building its own OpenAI client.

### 4.4 UI change — Configure tab, new "LLM Settings" section

```
LLM Settings
  Provider:  [Anthropic ▼]   Model: [claude-haiku-4-5 ▼]
  [ ] Enable fallback to LM Studio if API fails
  [💾 Save LLM Config]
```

### 4.5 Cost guardrails

- Log token usage per run in the Run Events stream: `"LLM cost estimate: ~$0.14 (72 jobs × 2 calls)"`
- No hard spending limit in v2 (add in v3 if needed)

---

## 5. Plan breakdown

| Plan | Scope | Dependencies |
|------|-------|--------------|
| Plan 5 | logger.py + scraper screenshots + FilterResult dataclass + Results UI side-by-side + Logs tab | Plans 1–4 |
| Plan 6 | llm_client.py + Anthropic SDK + llm.yaml config + LLM Settings UI section | Plan 5 |

---

## 6. Files touched

### Plan 5
- **New:** `src/logger.py`, `src/models.py` (SkippedJob, update RunResult), `data/logs/` (auto-created)
- **Modify:** `src/job_filter.py` (return FilterResult), `src/job_picker.py` (consume FilterResult, pass logger), `src/scraper.py` (add screenshot calls), `src/api.py` (add /api/logs endpoints), `src/app.py` (Logs tab + side-by-side Results), `src/store.py` (serialize skipped)
- **Modify tests:** test_models.py, test_job_filter.py, test_job_picker.py, test_store.py, test_api.py

### Plan 6
- **New:** `src/llm_client.py`, `config/llm.yaml`
- **Modify:** `src/job_filter.py` (use llm_client), `src/config.py` (load_llm_config, save_llm_config), `src/api.py` (GET/POST /api/config/llm), `src/app.py` (LLM Settings section)
- **Modify tests:** test_llm_client.py (new), test_job_filter.py
