# src/llm_client.py
"""
llm_client.py — Provider-abstracted LLM completion.
Single entry point: llm_complete(prompt) -> str
Provider selected via LLM_PROVIDER env var: anthropic | openrouter | lmstudio
Falls back to lmstudio if primary provider fails.

Uses native async clients throughout — no sync-in-executor hacks that
conflict with uvicorn's event loop.
"""

import os
from dotenv import load_dotenv

load_dotenv()


async def _anthropic_complete(prompt: str, model: str, max_tokens: int) -> str:
    """Call Anthropic API using the native async client."""
    from anthropic import AsyncAnthropic
    client = AsyncAnthropic(
        api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
        timeout=_LLM_TIMEOUT_SECONDS,
    )
    msg = await client.messages.create(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text


# Hard cap on any single LLM call. Without this, a hung LM Studio connection
# blocks the asyncio event loop indefinitely — confirmed to cause 21-hour deadlocks.
_LLM_TIMEOUT_SECONDS = 90


async def _openai_complete(
    prompt: str, model: str, max_tokens: int, base_url: str, api_key: str,
    timeout: float = _LLM_TIMEOUT_SECONDS,
) -> str:
    """Call an OpenAI-compatible API (LM Studio or OpenRouter) using async client."""
    from openai import AsyncOpenAI
    client = AsyncOpenAI(base_url=base_url, api_key=api_key, timeout=timeout)
    response = await client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=max_tokens,
    )
    return response.choices[0].message.content.strip()


def _strip_markdown_fence(text: str) -> str:
    """
    Strip markdown code fences that some local models wrap around JSON.
    e.g. ```json {...} ``` → {...}
    """
    text = text.strip()
    if text.startswith("```"):
        text = text[text.find("\n") + 1:]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3].rstrip()
    return text.strip()


async def _call_lmstudio(prompt: str, model: str, max_tokens: int) -> str:
    """Call LM Studio with 1 automatic retry on empty response."""
    import asyncio
    from src.logger import logger
    for attempt in range(2):
        raw = await _openai_complete(
            prompt, model, max_tokens,
            base_url="http://localhost:1234/v1",
            api_key="lm-studio",
        )
        result = _strip_markdown_fence(raw)
        if result:
            return result
        if attempt == 0:
            logger.log_event(f"WARN LM Studio returned empty response (attempt 1) — retrying in 1s")
            await asyncio.sleep(1.0)
    logger.log_event(f"WARN LM Studio returned empty response after retry — returning '' (caller will use default)")
    return ""


async def llm_complete(prompt: str) -> str:
    """
    Run a completion with the configured LLM provider.
    Auto-falls back to LM Studio if the primary provider fails.
    LM Studio calls retry once on empty response (handles saturation bursts).
    Strips markdown code fences from responses (local models often wrap JSON in them).
    """
    from src.config import load_llm_config
    from src.logger import logger

    config = load_llm_config()
    provider = os.environ.get("LLM_PROVIDER", config.get("provider", "lmstudio"))
    model = os.environ.get("FILTER_MODEL", config.get("model", "google/gemma-4-12b-qat"))
    max_tokens = int(config.get("max_tokens", 600))
    fallback_model = config.get("fallback_model", "google/gemma-4-12b-qat")

    try:
        if provider == "anthropic":
            raw = await _anthropic_complete(prompt, model, max_tokens)
            return _strip_markdown_fence(raw)
        elif provider == "openrouter":
            raw = await _openai_complete(
                prompt, model, max_tokens,
                base_url=os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
                api_key=os.environ.get("OPENROUTER_API_KEY", ""),
            )
            return _strip_markdown_fence(raw)
        else:  # lmstudio
            return await _call_lmstudio(prompt, model, max_tokens)
    except Exception as e:
        err_str = str(e)
        # Billing/auth errors are permanent — no point hammering LM Studio as fallback
        # for every job when the real fix is topping up credits or fixing the API key.
        if any(code in err_str for code in ("402", "401", "403", "Insufficient credits")):
            logger.log_event(
                f"WARN LLM primary ({provider}) billing/auth error — skipping fallback: {err_str[:120]}"
            )
            return ""
        logger.log_event(f"LLM primary provider failed ({provider}): {err_str[:120]} — falling back to LM Studio")
        try:
            return await _call_lmstudio(prompt, fallback_model, max_tokens)
        except Exception as e2:
            logger.log_event(f"LLM fallback also failed: {e2}")
            return ""
