# src/llm_client.py
"""
llm_client.py — Provider-abstracted LLM completion.
Single entry point: llm_complete(prompt) -> str
Provider selected via config/llm.yaml (or LLM_PROVIDER env var override).
Supported providers: anthropic | openrouter | moonshot | lmstudio
Fallback provider read from config: fallback_provider (defaults to lmstudio).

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


def _is_rate_limit(err_str: str) -> bool:
    """True if the error looks like a 429 rate-limit response."""
    return any(s in err_str for s in ("429", "rate limit", "rate_limit", "RateLimitError", "too many requests"))


def _paid_model(model: str) -> str:
    """Strip :free suffix to get the paid variant of the same model."""
    return model[:-5] if model.endswith(":free") else model


async def _openrouter_complete(
    prompt: str, model: str, max_tokens: int,
) -> str:
    """
    OpenRouter with automatic free → paid fallback.

    If the model name ends with :free, attempts the free tier first.
    On a 429 rate-limit response, retries transparently with the paid
    variant (same model, :free suffix stripped). Any other error propagates.

    This means you get free inference when quota allows and seamless
    paid fallback the moment it doesn't — no manual intervention needed.
    """
    from src.logger import logger
    base_url = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    api_key  = os.environ.get("OPENROUTER_API_KEY", "")
    is_free  = model.endswith(":free")

    try:
        raw = await _openai_complete(prompt, model, max_tokens, base_url, api_key)
        return _strip_markdown_fence(raw)
    except Exception as e:
        err_str = str(e)
        if is_free and _is_rate_limit(err_str):
            paid = _paid_model(model)
            logger.log_event(
                f"OpenRouter free tier rate-limited ({model}) — "
                f"falling back to paid: {paid}"
            )
            raw = await _openai_complete(prompt, paid, max_tokens, base_url, api_key)
            return _strip_markdown_fence(raw)
        raise


async def llm_complete(prompt: str) -> str:
    """
    Run a completion with the configured LLM provider.

    Provider priority:
      1. Primary provider (LLM_PROVIDER env / llm.yaml provider)
         - openrouter: free tier first (:free suffix), auto-upgrades to paid on 429
      2. Fallback provider (llm.yaml fallback_provider) on any non-billing error
      3. Returns "" on billing/auth errors (permanent — retrying wastes money)

    Strips markdown code fences from responses (local models wrap JSON in them).
    """
    from src.config import load_llm_config
    from src.logger import logger

    config   = load_llm_config()
    provider = os.environ.get("LLM_PROVIDER", config.get("provider", "lmstudio"))
    model    = os.environ.get("FILTER_MODEL", config.get("model", "google/gemma-4-12b-qat"))
    max_tokens       = int(config.get("max_tokens", 600))
    fallback_provider = config.get("fallback_provider", "lmstudio")
    fallback_model    = config.get("fallback_model",    "google/gemma-4-12b-qat")

    try:
        if provider == "anthropic":
            raw = await _anthropic_complete(prompt, model, max_tokens)
            return _strip_markdown_fence(raw)

        elif provider == "openrouter":
            # free → paid auto-fallback handled inside _openrouter_complete
            return await _openrouter_complete(prompt, model, max_tokens)

        elif provider == "groq":
            raw = await _openai_complete(
                prompt, model, max_tokens,
                base_url="https://api.groq.com/openai/v1",
                api_key=os.environ.get("GROQ_API_KEY", ""),
            )
            return _strip_markdown_fence(raw)

        else:  # lmstudio (default)
            return await _call_lmstudio(prompt, model, max_tokens)

    except Exception as e:
        err_str = str(e)
        # Billing / auth errors are permanent — skip fallback, surface immediately
        if any(code in err_str for code in (
            "402", "401", "403",
            "Insufficient credits", "insufficient balance", "suspended",
        )):
            logger.log_event(
                f"WARN LLM primary ({provider}) billing/auth error — "
                f"skipping fallback: {err_str[:120]}"
            )
            return ""

        logger.log_event(
            f"LLM primary ({provider}/{model}) failed: {err_str[:120]} "
            f"— falling back to {fallback_provider}/{fallback_model}"
        )
        try:
            if fallback_provider == "openrouter":
                return await _openrouter_complete(prompt, fallback_model, max_tokens)
            elif fallback_provider == "groq":
                raw = await _openai_complete(
                    prompt, fallback_model, max_tokens,
                    base_url="https://api.groq.com/openai/v1",
                    api_key=os.environ.get("GROQ_API_KEY", ""),
                )
                return _strip_markdown_fence(raw)
            else:  # lmstudio
                return await _call_lmstudio(prompt, fallback_model, max_tokens)
        except Exception as e2:
            logger.log_event(f"LLM fallback ({fallback_provider}) also failed: {e2}")
            return ""
