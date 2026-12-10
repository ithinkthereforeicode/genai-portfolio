# src/job_graph/__init__.py
"""
job_graph — LangGraph-based ATS job scraper.

Scrapes company ATS portals (Greenhouse, Lever, Workday) directly — no LinkedIn.
Runs company scrapes in parallel, merges results, scores with the same LLM pipeline
as the LinkedIn job_picker, and writes to the same store (Tracking tab sees both).

Entry point:
    from src.job_graph import run_ats_search
    result = await run_ats_search(companies=["Okta", "Zscaler"], track="identity-security")
"""

from src.job_graph.graph import run_ats_search

__all__ = ["run_ats_search"]
