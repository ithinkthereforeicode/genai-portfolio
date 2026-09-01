"""
tools.py — Tool definitions for the resume agent.

Each tool is defined in OpenAI function-calling format (works with OpenRouter).
Add new tools here and register them in TOOLS + handle_tool_call().
"""

import json

# ── Tool schemas (sent to the model) ─────────────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "score_fit",
            "description": "Score how well the resume matches the job description on a 0-100 scale.",
            "parameters": {
                "type": "object",
                "properties": {
                    "score": {
                        "type": "integer",
                        "description": "Fit score from 0 (no match) to 100 (perfect match).",
                    },
                    "reasoning": {
                        "type": "string",
                        "description": "Brief explanation of the score.",
                    },
                },
                "required": ["score", "reasoning"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "identify_gaps",
            "description": "Identify skills or experience in the job description missing from the resume.",
            "parameters": {
                "type": "object",
                "properties": {
                    "gaps": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of missing skills or experiences.",
                    },
                },
                "required": ["gaps"],
            },
        },
    },
]

# ── Tool handlers (called when the model invokes a tool) ─────────────────────

def score_fit(score: int, reasoning: str) -> str:
    return f"Fit score recorded: {score}/100. Reasoning: {reasoning}"


def identify_gaps(gaps: list[str]) -> str:
    if not gaps:
        return "No significant gaps identified."
    formatted = "\n".join(f"- {g}" for g in gaps)
    return f"Gaps identified:\n{formatted}"


def handle_tool_call(name: str, arguments: str) -> str:
    """Dispatch a tool call by name and return the result as a string."""
    args = json.loads(arguments)
    if name == "score_fit":
        return score_fit(**args)
    elif name == "identify_gaps":
        return identify_gaps(**args)
    else:
        return f"Unknown tool: {name}"
