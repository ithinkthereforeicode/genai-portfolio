# src/job_graph/nodes.py
from __future__ import annotations
"""
LangGraph node functions for the ATS job search graph.

Graph shape:
    START → init_run → [Send("scrape_company", …) × N]  ← parallel fan-out
                               ↓  (operator.add merges raw_jobs)
                         score_jobs
                               ↓
                         persist_result
                               ↓
                             END

Nodes:
  init_run       — no-op that seeds the parallel fan-out via a conditional edge
  scrape_company — fetches jobs from one company's ATS portal (runs N times in parallel)
  score_jobs     — LLM scoring via job_filter._process_one_job (same as LinkedIn pipeline)
  persist_result — writes RunResult to store; Tracking tab sees it automatically
"""

import asyncio
from datetime import datetime, timezone
from typing import List

from langgraph.types import Send

from src.models import JobResult, SkippedJob, RunResult
from src.store import save_run as _save_run_to_store
from src.logger import logger
from src.job_graph.state import JobSearchState, CompanyScrapeInput
from src.job_graph.telemetry import traced
from src.job_graph.ats_scrapers import fetch_greenhouse, fetch_lever, fetch_workday


# ── ATS Registry ──────────────────────────────────────────────────────────────
# Maps company display name → (ats_type, slug, extra_config).
# Add new companies here — no other code changes needed.

ATS_REGISTRY: dict[str, tuple[str, str, dict]] = {
    # ── Greenhouse (public JSON API) ──────────────────────────────────────────
    "Okta":              ("greenhouse", "okta",              {}),
    "Zscaler":           ("greenhouse", "zscaler",           {}),
    "Netskope":          ("greenhouse", "netskope",          {}),
    "Rubrik":            ("greenhouse", "rubrik",            {}),
    "Abnormal Security": ("greenhouse", "abnormalsecurity",  {}),
    "Orca Security":     ("greenhouse", "orcasecurity",      {}),
    "Lookout":           ("greenhouse", "lookout",           {}),
    "CrowdStrike":       ("greenhouse", "crowdstrike",       {}),
    "SentinelOne":       ("greenhouse", "sentinelone",       {}),
    "Cloudflare":        ("greenhouse", "cloudflare",        {}),
    "Palo Alto Networks":("greenhouse", "paloaltonetworks",  {}),
    "Wiz":               ("greenhouse", "wiz",               {}),
    "Snyk":              ("greenhouse", "snyk",              {}),
    # ── Lever (public JSON API) ───────────────────────────────────────────────
    "Sysdig":            ("lever",      "sysdig",            {}),
    "Semgrep":           ("lever",      "semgrep",           {}),
    # ── Workday (stub — per-company implementation needed) ────────────────────
    "Proofpoint":        ("workday",    "proofpoint",        {"tenant": "proofpoint"}),
}


# ── Node: init_run ────────────────────────────────────────────────────────────

def init_run(state: JobSearchState) -> dict:
    """
    No-op initialiser.  Its only job is to exist so the conditional edge
    that triggers the parallel fan-out has a source node to attach to.
    """
    known   = [c for c in state["companies"] if c in ATS_REGISTRY]
    unknown = [c for c in state["companies"] if c not in ATS_REGISTRY]
    if unknown:
        logger.log_event(
            f"[graph] init_run: {len(unknown)} companies not in ATS registry — "
            f"skipping: {unknown}"
        )
    logger.log_event(
        f"[graph] init_run: run_id={state['run_id']}  "
        f"companies={len(known)}  track={state['track']}"
    )
    return {}


# ── Conditional edge: fan_out ─────────────────────────────────────────────────

def fan_out(state: JobSearchState) -> List[Send]:
    """
    Conditional edge function — called after init_run.
    Returns one Send per registered company; LangGraph dispatches them in parallel.
    """
    return [
        Send("scrape_company", {
            "company":  company,
            "track":    state["track"],
            "run_id":   state["run_id"],
        })
        for company in state["companies"]
        if company in ATS_REGISTRY
    ]


# ── Node: scrape_company (runs N times in parallel) ───────────────────────────

@traced("scrape_company")
async def scrape_company(state: CompanyScrapeInput) -> dict:
    """
    Fetch jobs from one company's ATS portal.
    Dispatched in parallel by fan_out; results are merged into
    JobSearchState.raw_jobs via the operator.add reducer.
    """
    company = state["company"]
    ats_type, slug, extra = ATS_REGISTRY[company]

    if ats_type == "greenhouse":
        jobs = await fetch_greenhouse(slug, company)
    elif ats_type == "lever":
        jobs = await fetch_lever(slug, company)
    elif ats_type == "workday":
        jobs = await fetch_workday(slug, company, extra)
    else:
        logger.log_event(f"WARN scrape_company: unknown ATS type '{ats_type}' for {company}")
        jobs = []

    return {
        "raw_jobs":     jobs,
        "_trace_detail": f"{company}={len(jobs)} jobs",
    }


# ── Node: score_jobs ──────────────────────────────────────────────────────────

@traced("score_jobs")
async def score_jobs(state: JobSearchState) -> dict:
    """
    LLM-score all raw_jobs accumulated from parallel scrapes.
    Reuses job_filter._process_one_job unchanged — identical logic to the
    LinkedIn pipeline so both pipelines produce comparable scores.
    """
    from src.job_filter import _process_one_job
    from src.config import load_track, load_keywords, load_profile, load_shared_criteria

    raw_jobs   = state.get("raw_jobs", [])
    track_name = state.get("track", "identity-security")

    if not raw_jobs:
        logger.log_event("[graph] score_jobs: no raw jobs to score")
        return {
            "results": [], "skipped": [],
            "_trace_detail": "0 raw jobs",
        }

    track        = load_track(track_name)
    keywords     = load_keywords()
    preferred    = track.get("keywords", {}).get("preferred", [])
    profile      = load_profile()
    profile_sum  = profile.get("scoring_summary", "").strip()
    domain_excl  = [kw.lower() for kw in track.get("keywords", {}).get("domain_exclude", [])]
    shared       = load_shared_criteria()
    excl_ic      = shared.get("filters", {}).get("exclude_ic_roles", False)

    # Slightly higher concurrency than LinkedIn pipeline — descriptions already fetched
    sem = asyncio.Semaphore(5)

    tasks = [
        _process_one_job(
            raw, track, keywords, preferred, profile_sum,
            domain_excl, track_name, sem, exclude_ic_roles=excl_ic,
        )
        for raw in raw_jobs
    ]
    pairs = await asyncio.gather(*tasks)

    kept:    List[JobResult]    = [r for r, s in pairs if r is not None]
    skipped: List[SkippedJob]   = [s for r, s in pairs if s is not None]

    logger.log_event(
        f"[graph] score_jobs: {len(kept)} kept, "
        f"{len(skipped)} skipped / {len(raw_jobs)} total"
    )
    return {
        "results": kept,
        "skipped": skipped,
        "_trace_detail": f"{len(kept)}/{len(raw_jobs)} kept",
    }


# ── Node: persist_result ──────────────────────────────────────────────────────

@traced("persist_result")
async def persist_result(state: JobSearchState) -> dict:
    """
    Write RunResult to the file store.
    Same format as the LinkedIn pipeline's RunResult — the Tracking tab
    sees ATS jobs and LinkedIn jobs in one unified list automatically.
    """
    run_id  = state["run_id"]
    results = state.get("results", [])
    skipped = state.get("skipped", [])

    run = RunResult(
        run_id       = run_id,
        track        = state.get("track", "identity-security"),
        triggered_by = "ui",
        started_at   = state.get("started_at", datetime.now(timezone.utc).isoformat()),
        completed_at = datetime.now(timezone.utc).isoformat(),
        jobs         = results,
        skipped      = skipped,
    )
    _save_run_to_store(run)

    logger.log_event(
        f"[graph] persist_result: saved run_id={run_id}  "
        f"jobs={len(results)}  skipped={len(skipped)}"
    )
    return {"_trace_detail": f"run_id={run_id}"}
