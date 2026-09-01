"""
agent.py — Resume-tailoring agent using OpenRouter.

Uses the OpenAI-compatible API so you can swap models by changing MODEL below.
"""

import os
from dotenv import load_dotenv
from openai import OpenAI
from src.tools import TOOLS, handle_tool_call

load_dotenv()  # loads OPENROUTER_API_KEY from .env

# ── Model config ──────────────────────────────────────────────────────────────
# Change this one line to switch models. Examples:
#   Free:  "google/gemini-2.0-flash-exp:free"
#   Cheap: "anthropic/claude-haiku-4-5"
#   Best:  "anthropic/claude-sonnet-5"
MODEL = "google/gemma-4-12b-qat"

# ── Client setup ──────────────────────────────────────────────────────────────
# Using LM Studio local server — free, private, no rate limits
client = OpenAI(
    base_url="http://localhost:1234/v1",
    api_key="lm-studio",  # required by the client but not checked locally
)

SYSTEM_PROMPT = """You are an expert resume coach and recruiter.
Given a resume and a job description, you:
1. Score the fit (0-100) with reasoning
2. Identify gaps — skills or experience missing from the resume
3. Suggest concrete edits to tailor the resume for the role

Be specific, actionable, and concise."""


def run_agent(resume: str, job_description: str) -> str:
    """
    Run the resume-tailoring agent loop.

    Args:
        resume: The candidate's resume text.
        job_description: The target job description text.

    Returns:
        Final tailored advice from the agent.
    """
    messages = [
        {
            "role": "user",
            "content": (
                f"Here is my resume:\n\n{resume}\n\n"
                f"Here is the job description:\n\n{job_description}\n\n"
                "Please score my fit, identify gaps, and suggest edits."
            ),
        }
    ]

    # Agent loop — keeps running until model stops calling tools
    while True:
        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOLS,
        )

        choice = response.choices[0]
        # Convert to plain dict, dropping None fields (e.g. refusal=None) that
        # some providers reject when echoed back.
        messages.append(choice.message.model_dump(exclude_none=True))

        # If no tool calls, we have the final answer
        if choice.finish_reason != "tool_calls":
            return choice.message.content

        # Handle each tool call and feed results back
        for tool_call in choice.message.tool_calls:
            result = handle_tool_call(tool_call.function.name, tool_call.function.arguments)
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result,
            })


if __name__ == "__main__":
    # Quick smoke test — replace with real resume/JD to try it out
    sample_resume = "Software engineer with 3 years Python experience. Built REST APIs."
    sample_jd = "Looking for a senior ML engineer with Python, PyTorch, and LLM experience."

    print(f"Using model: {MODEL}\n")
    print(run_agent(sample_resume, sample_jd))
