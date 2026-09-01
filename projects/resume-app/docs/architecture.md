# Architecture

## Overview

The resume-app is an agentic AI tool that takes a resume and job description,
then scores fit, identifies gaps, and suggests edits.

## Model / API

Uses **OpenRouter** (https://openrouter.ai) with the OpenAI-compatible API.
Switch models by changing the `MODEL` constant in `src/agent.py` — no other
code changes needed.

| Phase | Model | Cost |
|---|---|---|
| Development | `google/gemini-2.0-flash-exp:free` | Free |
| Testing | `anthropic/claude-haiku-4-5` | ~pennies |
| Production | `anthropic/claude-sonnet-5` | Small |

## Agent loop

```
User input (resume + JD)
        ↓
  LLM call (with tools)
        ↓
  Tool calls? ──yes──→ handle_tool_call() → feed result back → repeat
        ↓ no
  Final response returned
```

## Files

- `src/agent.py` — agent loop, OpenRouter client, model config
- `src/tools.py` — tool schemas + handlers (score_fit, identify_gaps)
- `tests/test_agent.py` — unit tests for tools
- `docs/architecture.md` — this file

## Adding a new tool

1. Add its JSON schema to `TOOLS` in `tools.py`
2. Write the handler function
3. Register it in `handle_tool_call()`
4. Add a test in `test_agent.py`
