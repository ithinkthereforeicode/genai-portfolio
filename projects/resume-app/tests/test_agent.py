"""
test_agent.py — Tests for the resume agent.
"""

from src.tools import handle_tool_call, score_fit, identify_gaps
import json


def test_score_fit():
    result = score_fit(score=75, reasoning="Strong Python match but lacks ML experience.")
    assert "75/100" in result
    assert "Python" in result


def test_identify_gaps_with_gaps():
    result = identify_gaps(["PyTorch", "LLM fine-tuning", "MLOps"])
    assert "PyTorch" in result
    assert "LLM fine-tuning" in result


def test_identify_gaps_no_gaps():
    result = identify_gaps([])
    assert "No significant gaps" in result


def test_handle_tool_call_score_fit():
    args = json.dumps({"score": 80, "reasoning": "Good match."})
    result = handle_tool_call("score_fit", args)
    assert "80/100" in result


def test_handle_tool_call_unknown():
    result = handle_tool_call("nonexistent_tool", "{}")
    assert "Unknown tool" in result
