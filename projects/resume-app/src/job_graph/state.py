# src/job_graph/state.py
"""
LangGraph state definitions for the ATS job search graph.

JobSearchState is the top-level graph state shared across all nodes.
operator.add reducers on raw_jobs / results / skipped / telemetry allow
parallel scrape_company nodes to each append their results, which
LangGraph automatically merges when the parallel fan-out completes.

CompanyScrapeInput is the payload passed to scrape_company via Send().
It contains only what that node needs — the full state is NOT forwarded
to parallel nodes.
"""

import operator
from typing import Annotated, List, TypedDict

from src.models import JobResult, SkippedJob


class JobSearchState(TypedDict):
    """Top-level graph state.  Fields with Annotated[List, operator.add] are
    merge-reduced automatically when parallel nodes write to them."""

    # ── Inputs (set at invocation time, read-only during execution) ──────────
    companies: List[str]    # company display names to scrape, e.g. ["Okta", "Zscaler"]
    track: str              # scoring track, e.g. "identity-security"
    run_id: str             # shared across all nodes; becomes the RunResult run_id
    started_at: str         # ISO-8601 timestamp of graph invocation

    # ── Parallel-merge fields (appended to by each scrape_company node) ──────
    raw_jobs:  Annotated[List[dict],       operator.add]   # raw dicts from ATS scrapers
    results:   Annotated[List[JobResult],  operator.add]   # kept, scored jobs
    skipped:   Annotated[List[SkippedJob], operator.add]   # filtered-out jobs
    telemetry: Annotated[List[dict],       operator.add]   # per-node timing records


class CompanyScrapeInput(TypedDict):
    """Payload sent to scrape_company via Send().
    Contains only what a single company scrape node needs."""
    company: str
    track: str
    run_id: str
