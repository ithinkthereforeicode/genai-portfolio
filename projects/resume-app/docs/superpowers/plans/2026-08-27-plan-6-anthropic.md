# Plan 6 — Anthropic API Integration

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax. Work through tasks in order.

**Goal:** Replace the inline OpenAI client in `job_filter.py` with a provider-abstracted `llm_client.py`. Default provider is Anthropic (`claude-haiku-4-5-20251001`), with LM Studio as fallback. Add LLM config to UI.

**Spec:** `docs/superpowers/specs/2026-08-27-improvements-v2.md`
**Depends on:** Plan 5 (logger available, models updated)
**Branch:** `feat/plan-6-anthropic` (branch off main after Plan 5 merges)

## Global Constraints
- Python 3.9+
- `anthropic` SDK for Anthropic calls — NOT the OpenAI-compatible shim
- `LLM_PROVIDER` env var controls which client is used: `anthropic` | `openrouter` | `lmstudio`
- `ANTHROPIC_API_KEY` must be set when provider=anthropic
- `job_filter.py` must not import `openai` or `anthropic` directly — only via `llm_client`
- Do NOT spawn subagents or reviewers

---

### Task 1: Install `anthropic` SDK

**Step 1: Install**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pip install anthropic
```

**Step 2: Update `requirements.txt`**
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
anthropic>=0.40.0
```

**Step 3: Verify**
```bash
venv/bin/python -c "import anthropic; print('anthropic sdk ok')"
```

**Step 4: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/requirements.txt
git commit -m "chore: add anthropic SDK dependency"
```

---

### Task 2: `config/llm.yaml` + `src/config.py` additions

**Step 1: Create `config/llm.yaml`**
```yaml
provider: anthropic              # anthropic | openrouter | lmstudio
model: claude-haiku-4-5-20251001
max_tokens: 300
temperature: 0.1
fallback_provider: lmstudio
fallback_model: google/gemma-4-12b-qat
```

**Step 2: Add to `src/config.py`**

```python
def load_llm_config() -> dict:
    """Load LLM provider config from config/llm.yaml."""
    path = _config_dir() / "llm.yaml"
    if not path.exists():
        return {
            "provider": "lmstudio",
            "model": "google/gemma-4-12b-qat",
            "max_tokens": 300,
            "temperature": 0.1,
        }
    with open(path, "r") as f:
        return yaml.safe_load(f) or {}

def save_llm_config(data: dict) -> None:
    """Write LLM config back to llm.yaml."""
    path = _config_dir() / "llm.yaml"
    with open(path, "w") as f:
        yaml.safe_dump(data, f, default_flow_style=False, allow_unicode=True)
```

**Step 3: Add tests to `tests/test_config.py`**

```python
def test_load_llm_config(tmp_path, monkeypatch):
    from src.config import load_llm_config
    import yaml
    f = tmp_path / "llm.yaml"
    f.write_text(yaml.dump({"provider": "anthropic", "model": "claude-haiku-4-5-20251001"}))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    result = load_llm_config()
    assert result["provider"] == "anthropic"

def test_load_llm_config_missing_returns_default(tmp_path, monkeypatch):
    from src.config import load_llm_config
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    result = load_llm_config()
    assert "provider" in result
```

**Step 4: Run tests**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/test_config.py -v
```

**Step 5: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/config/llm.yaml projects/resume-app/src/config.py \
    projects/resume-app/tests/test_config.py
git commit -m "feat: add llm.yaml config and load_llm_config/save_llm_config"
```

---

### Task 3: `src/llm_client.py` — provider abstraction

**Files:**
- Create: `src/llm_client.py`
- Create: `tests/test_llm_client.py`

**Interfaces produced:**
- `async def llm_complete(prompt: str) -> str` — single entry point, picks provider from env/config

**Step 1: Write failing tests**

```python
# tests/test_llm_client.py
import pytest
from unittest.mock import patch, MagicMock, AsyncMock

@pytest.mark.asyncio
async def test_llm_complete_anthropic():
    """llm_complete uses Anthropic client when provider=anthropic."""
    from src import llm_client
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text='{"skip": false, "reason": "ok"}')]
    with patch.dict("os.environ", {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "sk-ant-test"}):
        with patch("src.llm_client._anthropic_complete", new=AsyncMock(return_value='{"skip": false}')):
            result = await llm_client.llm_complete("test prompt")
            assert isinstance(result, str)

@pytest.mark.asyncio
async def test_llm_complete_lmstudio():
    """llm_complete uses LM Studio client when provider=lmstudio."""
    from src import llm_client
    with patch.dict("os.environ", {"LLM_PROVIDER": "lmstudio"}):
        with patch("src.llm_client._openai_complete", new=AsyncMock(return_value="some response")):
            result = await llm_client.llm_complete("test prompt")
            assert isinstance(result, str)

@pytest.mark.asyncio
async def test_llm_complete_fallback_on_error():
    """llm_complete falls back to lmstudio if primary provider raises."""
    from src import llm_client
    with patch.dict("os.environ", {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "sk-ant-test"}):
        with patch("src.llm_client._anthropic_complete", new=AsyncMock(side_effect=Exception("API error"))):
            with patch("src.llm_client._openai_complete", new=AsyncMock(return_value="fallback response")):
                result = await llm_client.llm_complete("test prompt")
                assert result == "fallback response"
```

**Step 2: Run to verify failure**
```bash
venv/bin/pytest tests/test_llm_client.py -v 2>&1 | head -20
```

**Step 3: Implement `src/llm_client.py`**

```python
# src/llm_client.py
"""
llm_client.py — Provider-abstracted LLM completion.
Provider selected via LLM_PROVIDER env var: anthropic | openrouter | lmstudio
Single entry point: llm_complete(prompt) -> str
"""

import asyncio
import os
from dotenv import load_dotenv

load_dotenv()

# Lazy imports — only load the SDK that's actually used
_anthropic_sdk = None
_openai_sdk = None


def _get_anthropic():
    global _anthropic_sdk
    if _anthropic_sdk is None:
        import anthropic
        _anthropic_sdk = anthropic
    return _anthropic_sdk


def _get_openai():
    global _openai_sdk
    if _openai_sdk is None:
        from openai import OpenAI
        _openai_sdk = OpenAI
    return _openai_sdk


async def _anthropic_complete(prompt: str, model: str, max_tokens: int) -> str:
    """Call Anthropic API using the anthropic SDK."""
    anthropic = _get_anthropic()
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    def _sync_call():
        msg = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return msg.content[0].text

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _sync_call)


async def _openai_complete(prompt: str, model: str, max_tokens: int, base_url: str, api_key: str) -> str:
    """Call OpenAI-compatible API (LM Studio or OpenRouter)."""
    OpenAI = _get_openai()
    client = OpenAI(base_url=base_url, api_key=api_key)

    def _sync_call():
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
        )
        return response.choices[0].message.content.strip()

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _sync_call)


async def llm_complete(prompt: str) -> str:
    """
    Run a completion with the configured provider.
    Falls back to LM Studio if the primary provider fails.
    """
    from src.config import load_llm_config
    config = load_llm_config()

    provider = os.environ.get("LLM_PROVIDER", config.get("provider", "lmstudio"))
    model = os.environ.get("FILTER_MODEL", config.get("model", "google/gemma-4-12b-qat"))
    max_tokens = int(config.get("max_tokens", 300))

    fallback_model = config.get("fallback_model", "google/gemma-4-12b-qat")
    fallback_url = "http://localhost:1234/v1"

    try:
        if provider == "anthropic":
            return await _anthropic_complete(prompt, model, max_tokens)
        elif provider == "openrouter":
            return await _openai_complete(
                prompt, model, max_tokens,
                base_url=os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
                api_key=os.environ.get("OPENROUTER_API_KEY", ""),
            )
        else:  # lmstudio
            return await _openai_complete(
                prompt, model, max_tokens,
                base_url="http://localhost:1234/v1",
                api_key="lm-studio",
            )
    except Exception as e:
        from src.logger import logger
        logger.log_event(f"LLM primary provider failed ({provider}): {e} — falling back to LM Studio")
        return await _openai_complete(
            prompt, fallback_model, max_tokens,
            base_url=fallback_url,
            api_key="lm-studio",
        )
```

**Step 4: Run tests**
```bash
venv/bin/pytest tests/test_llm_client.py -v
```
Expected: 3 passed

**Step 5: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/llm_client.py projects/resume-app/tests/test_llm_client.py
git commit -m "feat: add llm_client.py with Anthropic/OpenRouter/LMStudio provider abstraction"
```

---

### Task 4: Wire `job_filter.py` to use `llm_client`

**Files:**
- Modify: `src/job_filter.py`
- Modify: `tests/test_job_filter.py`

**Step 1: Replace the inline client in `job_filter.py`**

Remove the `_client`, `_MODEL`, `_llm_call`, `_llm_judge` block. Replace with:

```python
from src.llm_client import llm_complete
from src.logger import logger

async def _llm_judge(prompt: str) -> str:
    """Call the configured LLM provider."""
    logger.log_debug(f"LLM prompt ({len(prompt)} chars)")
    result = await llm_complete(prompt)
    logger.log_debug(f"LLM response: {result[:200]}")
    return result
```

Also add logger calls in `should_skip_job` and `_score_job`:
```python
# After skip decision:
logger.log_llm(f"[{raw.get('title','?')} @ {raw.get('company','?')}] {'SKIP' if skip else 'KEEP'} — {reason or f'score={score}'}")
```
(Add the log_llm call inside `filter_jobs()` after each decision.)

**Step 2: Update `tests/test_job_filter.py`**

Change mock target from `src.job_filter._llm_judge` to `src.job_filter.llm_complete` where needed:
```python
with patch("src.job_filter.llm_complete", new=AsyncMock(return_value='{"skip": true, "reason": "Requires US citizenship"}')):
```

**Step 3: Run full suite**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio/projects/resume-app
venv/bin/pytest tests/ -v 2>&1 | tail -15
```
Expected: all pass

**Step 4: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/job_filter.py projects/resume-app/tests/test_job_filter.py
git commit -m "feat: wire job_filter to llm_client — supports Anthropic/OpenRouter/LMStudio"
```

---

### Task 5: API + UI — LLM Settings

**Files:**
- Modify: `src/api.py`
- Modify: `src/api_client.py`
- Modify: `src/app.py`

**Step 1: Add to `src/api.py`**
```python
from src.config import load_llm_config, save_llm_config

@app.get("/api/config/llm")
def get_llm_config():
    return load_llm_config()

@app.post("/api/config/llm")
def post_llm_config(data: dict):
    save_llm_config(data)
    return {"status": "saved"}
```

**Step 2: Add to `src/api_client.py`**
```python
def get_llm_config() -> dict:
    return _get("/api/config/llm")

def save_llm_config(data: dict) -> bool:
    try:
        _post("/api/config/llm", data)
        return True
    except requests.HTTPError:
        return False
```

**Step 3: Add LLM Settings section to Configure tab in `src/app.py`**

After the Shared Filters section, before the Save Config button:
```python
st.subheader("LLM Settings")
try:
    llm_cfg = api_client.get_llm_config()
except Exception:
    llm_cfg = {"provider": "lmstudio", "model": "google/gemma-4-12b-qat", "max_tokens": 300}

llm_col1, llm_col2, llm_col3 = st.columns(3)
with llm_col1:
    llm_provider = st.selectbox(
        "Provider",
        options=["anthropic", "openrouter", "lmstudio"],
        index=["anthropic", "openrouter", "lmstudio"].index(llm_cfg.get("provider", "lmstudio")),
    )
with llm_col2:
    llm_model = st.text_input("Model", value=llm_cfg.get("model", ""))
with llm_col3:
    llm_max_tokens = st.number_input("Max tokens", min_value=50, max_value=2000,
                                      value=int(llm_cfg.get("max_tokens", 300)))

if st.button("💾 Save LLM Config"):
    updated_llm = {**llm_cfg, "provider": llm_provider, "model": llm_model,
                   "max_tokens": int(llm_max_tokens)}
    ok = api_client.save_llm_config(updated_llm)
    st.success("LLM config saved!") if ok else st.error("Save failed.")
```

**Step 4: Run full suite**
```bash
venv/bin/pytest tests/ -v 2>&1 | tail -10
```

**Step 5: Commit**
```bash
cd /Users/sachinjoshi/Code/genai-portfolio
git add projects/resume-app/src/api.py projects/resume-app/src/api_client.py \
    projects/resume-app/src/app.py
git commit -m "feat: add LLM Settings UI and /api/config/llm endpoints"
```

---

## How to run with Anthropic

Ensure `.env` contains:
```
ANTHROPIC_API_KEY=sk-ant-...
LLM_PROVIDER=anthropic
FILTER_MODEL=claude-haiku-4-5-20251001
```

Then:
```bash
# Terminal 1
venv/bin/uvicorn src.api:app --reload --port 8000

# Terminal 2
venv/bin/streamlit run src/app.py
```

Each job filter call uses claude-haiku-4-5. If the API is unreachable, it automatically falls back to LM Studio.
