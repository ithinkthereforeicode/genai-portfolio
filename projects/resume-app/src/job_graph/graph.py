# src/job_graph/graph.py
"""
StateGraph assembly and public entry point for the ATS job search graph.

Graph topology:
    START
      │
    init_run  ──(fan_out conditional edge)──▶  scrape_company × N  (parallel)
                                                        │
                                               [operator.add merge]
                                                        │
                                                   score_jobs
                                                        │
                                                 persist_result
                                                        │
                                                       END

Entry point:
    result = await run_ats_search(
        companies=["Okta", "Zscaler", "CrowdStrike"],
        track="identity-security",
    )
    # result is a RunResult — same shape as the LinkedIn pipeline's output
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from langgraph.graph import StateGraph, END

from src.models import RunResult
from src.store import save_run as _save_run_to_store
from src.logger import logger

from src.job_graph.state import JobSearchState
from src.job_graph.nodes import (
    init_run,
    fan_out,
    scrape_company,
    score_jobs,
    persist_result,
    ATS_REGISTRY,
)


def _build_graph() -> StateGraph:
    """Assemble and compile the StateGraph.  Called once at module load."""
    builder = StateGraph(JobSearchState)

    # Nodes
    builder.add_node("init_run",        init_run)
    builder.add_node("scrape_company",  scrape_company)
    builder.add_node("score_jobs",      score_jobs)
    builder.add_node("persist_result",  persist_result)

    # Edges
    builder.set_entry_point("init_run")
    builder.add_conditional_edges("init_run", fan_out)   # fan-out: one Send per company
    builder.add_edge("scrape_company", "score_jobs")     # merge point: after all parallel scrapes
    builder.add_edge("score_jobs",     "persist_result")
    builder.add_edge("persist_result", END)

    return builder.compile()


# Compile once — reused across all invocations
_graph = _build_graph()


def _run_id() -> str:
    return "ats-" + datetime.now(timezone.utc).strftime("%Y-%m-%d-%H%M")


async def run_ats_search(
    companies: Optional[List[str]] = None,
    track: str = "identity-security",
) -> RunResult:
    """
    Run the ATS job search graph.

    Args:
        companies: List of company display names to scrape.
                   Must match keys in ATS_REGISTRY.
                   Defaults to all registered companies.
        track:     Scoring track (must match a config/tracks/*.yaml file).

    Returns:
        RunResult — same shape as run_job_search() in job_picker.py.
        Already persisted to the file store; Tracking tab sees it immediately.
    """
    if companies is None:
        companies = list(ATS_REGISTRY.keys())

    run_id     = _run_id()
    started_at = datetime.now(timezone.utc).isoformat()

    logger.log_event(
        f"[graph] run_ats_search start  "
        f"run_id={run_id}  companies={len(companies)}  track={track}"
    )

    initial_state: JobSearchState = {
        "companies":  companies,
        "track":      track,
        "run_id":     run_id,
        "started_at": started_at,
        "raw_jobs":   [],
        "results":    [],
        "skipped":    [],
        "telemetry":  [],
    }

    final_state = await _graph.ainvoke(initial_state)

    results  = final_state.get("results",  [])
    skipped  = final_state.get("skipped",  [])
    telemetry = final_state.get("telemetry", [])

    logger.log_event(
        f"[graph] run_ats_search complete  "
        f"run_id={run_id}  jobs={len(results)}  skipped={len(skipped)}"
    )
    _log_telemetry(telemetry)

    # Return the RunResult that persist_result already wrote to disk
    return RunResult(
        run_id       = run_id,
        track        = track,
        triggered_by = "ui",
        started_at   = started_at,
        completed_at = datetime.now(timezone.utc).isoformat(),
        jobs         = results,
        skipped      = skipped,
    )


def _log_telemetry(entries: list[dict]) -> None:
    if not entries:
        return
    logger.log_event("[graph] telemetry summary:")
    for e in sorted(entries, key=lambda x: x.get("elapsed_s", 0), reverse=True):
        status  = e.get("status", "?")
        node    = e.get("node", "?")
        elapsed = e.get("elapsed_s", 0)
        detail  = e.get("detail", "")
        logger.log_event(
            f"  [{status}] {node:20s}  {elapsed:6.2f}s"
            + (f"  {detail}" if detail else "")
        )
