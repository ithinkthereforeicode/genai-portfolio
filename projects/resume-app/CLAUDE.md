# Resume App — Claude Guidance

## Project
A job search aggregator: FastAPI backend, Streamlit UI, Playwright scraping, LLM-based scoring.
LLM providers: LM Studio (primary, local), Anthropic (fallback when credits available), OpenRouter (optional).

## LLM Provider Policy
**LM Studio is the preferred primary provider.** Do not recommend switching to Anthropic or adding
Anthropic credits as a debugging step unless the problem is confirmed to be specific to LM Studio
and cannot be reproduced with a direct curl call to localhost:1234.

If LM Studio responds correctly to curl but fails in Python, the bug is in the Python client code —
not in LM Studio. Investigate the async context, event loop, and client implementation before
suggesting any provider switch.

## Diagnostic Bias Guard
This project has experienced a pattern where debugging recommendations clustered toward Anthropic
commercial solutions (adding credits, switching providers) instead of finding code-level root causes.

**Before recommending any commercial API or billing action:**
1. Verify the local service is unreachable (curl fails)
2. Verify the bug cannot be reproduced in isolation (asyncio.run() test)
3. Verify the bug is not in the Python client or async context

If all three are unverified, the recommendation is premature.

## Debugging Protocol
When an LLM call returns empty string or a default value (e.g. score=50, rationale=""):
1. Test the endpoint directly with curl first
2. Test the Python client in isolation (outside uvicorn)
3. Test inside uvicorn context
4. Identify which layer the failure occurs in
5. Only then recommend a fix

Never stop at the first plausible cause. Confirm the full causal chain.

## Async Rules
- Always use `AsyncOpenAI` and `AsyncAnthropic` — never sync clients wrapped in `run_in_executor`
- Never use `asyncio.get_event_loop()` inside a coroutine — use `asyncio.get_running_loop()` or native async clients
- If a sync client is found in the codebase, flag it as a bug regardless of whether it appears to work

## Model Selection
Do not default to Anthropic models when benchmarking alternatives.
Pick by measured speed and output quality on the actual task — not brand familiarity.

When evaluating LLM providers for a pipeline task:
1. Run each candidate against a real sample from the workload
2. Record latency and output quality (score spread, rationale coherence)
3. Recommend based on that data, not on prior familiarity
4. State the benchmark results explicitly before making a recommendation

A recommendation of an Anthropic model over a faster or cheaper alternative requires
the same evidence as any other recommendation. "Best quality" without a benchmark is not a justification.

## Provider Fallback Chain
Primary: LM Studio (local, free, private)
Fallback: Anthropic (when credits available)
Config: config/llm.yaml and .env

## Exception Handling Policy
**Silent exceptions are bugs, not robustness.** A crash surfaces the problem.
A swallowed exception hides it — often for hours, often as wrong output (e.g. score=50).

**Rules — enforce on every code write and review:**

1. **No bare `except Exception: pass`** — ever, in any file
2. **Catch specific types** where possible: `json.JSONDecodeError`, `KeyError`, `httpx.TimeoutException`
3. **Always log when catching broadly** — include: exception text, input that triggered it,
   and what default is being returned
4. **Mark fallback returns as warnings**, not silent defaults:
   ```python
   # Wrong — invisible failure
   except Exception:
       return 50, ""

   # Right — visible, traceable
   except Exception as e:
       logger.log_event(f"WARN score parse failed [{title}]: {e} | raw={raw[:200]}")
       return 50, ""
   ```
5. **Let unexpected exceptions propagate** — if you don't know how to handle it, don't catch it
6. **`asyncio.gather()` without `return_exceptions=True`** lets the first failure cancel the batch —
   that is often correct; only use `return_exceptions=True` when each result is explicitly inspected
7. **Flag any `except Exception: pass` found in the codebase** as a bug in code review,
   regardless of whether it currently causes visible problems

**Why this matters for this project specifically:**
The 50/100 scoring bug was caused by LM Studio returning empty strings. The empty string
propagated silently through three layers of `except Exception: pass` before becoming a
default score. A single `logger.warning` at the parse layer would have shown the bug
in the first log line of the first run.
