# src/api.py
"""
api.py — FastAPI backend.
Thin routes — no business logic in handlers.
All config I/O via src/config.py, all result I/O via src/store.py.
"""

from dataclasses import asdict
from typing import List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from src import store
from src.config import (
    load_track, save_track,
    load_shared_criteria, save_shared_criteria,
    load_keywords, save_keywords,
    load_profile, save_profile,
)
from src.scheduler import set_schedule, get_schedule_status, start_scheduler
from src.job_picker import run_job_search
from src.job_graph import run_ats_search
from src.job_graph.nodes import ATS_REGISTRY
from src.logger import logger
from src.preference_agent import agent as pref_agent
from src.preference_store import (
    add_signal, get_pending_suggestions,
    mark_suggestion_applied, mark_suggestion_dismissed,
)

app = FastAPI(title="Resume App API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    start_scheduler()


# ── Config ────────────────────────────────────────────────────────────────────

@app.get("/api/config/shared")
def get_shared_config():
    return load_shared_criteria()


@app.post("/api/config/shared")
def post_shared_config(data: dict):
    save_shared_criteria(data)
    return {"status": "saved"}


@app.get("/api/config/profile")
def get_profile_endpoint():
    return load_profile()


@app.post("/api/config/profile")
def post_profile_endpoint(data: dict):
    save_profile(data)
    return {"status": "saved"}


@app.get("/api/config/llm")
def get_llm_config_endpoint():
    from src.config import load_llm_config
    return load_llm_config()


@app.post("/api/config/llm")
def post_llm_config_endpoint(data: dict):
    from src.config import save_llm_config
    save_llm_config(data)
    return {"status": "saved"}


@app.get("/api/config/{track}")
def get_track_config(track: str):
    try:
        return load_track(track)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Track not found: {track}")


@app.post("/api/config/{track}")
def post_track_config(track: str, data: dict):
    save_track(track, data)
    return {"status": "saved"}


# ── Runs ──────────────────────────────────────────────────────────────────────

@app.post("/api/run")
async def trigger_run(track: str = "all", source: str = "ui"):
    result = await run_job_search(track=track, triggered_by=source)
    run_id = store.save_run(result)
    return {"run_id": run_id, "status": "completed", "jobs_found": len(result.jobs)}


@app.get("/api/run/status")
def run_status():
    latest = store.get_latest_run()
    if not latest:
        return {"status": "no_runs"}
    return {
        "run_id": latest.run_id,
        "track": latest.track,
        "triggered_by": latest.triggered_by,
        "completed_at": latest.completed_at,
        "jobs_found": len(latest.jobs),
    }


# ── ATS Graph ────────────────────────────────────────────────────────────────

class _ATSRunRequest(BaseModel):
    companies: Optional[List[str]] = None
    track: str = "identity-security"


@app.post("/api/ats/run")
async def trigger_ats_run(body: _ATSRunRequest = _ATSRunRequest()):
    """
    Trigger the LangGraph ATS scraper.
    Scrapes Greenhouse / Lever company job portals in parallel.
    Results land in the same store as LinkedIn runs — Tracking tab sees them.
    """
    result = await run_ats_search(companies=body.companies, track=body.track)
    return {
        "run_id":      result.run_id,
        "status":      "completed",
        "jobs_found":  len(result.jobs),
        "jobs_skipped": len(result.skipped),
        "track":       result.track,
    }


@app.get("/api/ats/companies")
def list_ats_companies():
    """List all companies in the ATS registry with their ATS type."""
    return [
        {"company": name, "ats_type": ats, "slug": slug}
        for name, (ats, slug, _) in ATS_REGISTRY.items()
    ]


# ── Schedule ──────────────────────────────────────────────────────────────────

@app.get("/api/schedule")
def get_schedule():
    return get_schedule_status()


@app.post("/api/schedule")
def post_schedule(data: dict):
    set_schedule(
        hour=data.get("hour", 8),
        minute=data.get("minute", 0),
        enabled=data.get("enabled", False),
        tracks=data.get("tracks", "all"),
    )
    return {"status": "saved"}


# ── Results ───────────────────────────────────────────────────────────────────

@app.get("/api/results")
def get_results(track: Optional[str] = None, limit: int = 20):
    runs = store.list_runs(track=track, limit=limit)
    return [asdict(r) for r in runs]


@app.get("/api/results/{run_id}")
def get_result(run_id: str):
    try:
        run = store.get_run(run_id)
        return asdict(run)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")


# ── Tracking ──────────────────────────────────────────────────────────────────

@app.get("/api/tracking")
def get_tracking():
    jobs = store.get_tracked_jobs()
    return [asdict(j) for j in jobs]


@app.post("/api/tracking")
async def add_tracking(data: dict):
    from src.models import TrackedJob
    from datetime import datetime, timezone
    job = TrackedJob(
        url=data["url"],
        title=data["title"],
        company=data["company"],
        location=data.get("location", ""),
        fit_score=data.get("fit_score", 0),
        track=data.get("track", ""),
        run_id=data.get("run_id", ""),
        added_at=datetime.now(timezone.utc).isoformat(),
        status=data.get("status", "new"),
        notes=data.get("notes", ""),
        description=data.get("description", ""),
        score_rationale=data.get("score_rationale", ""),
        profile_score=data.get("profile_score", 0),
        profile_rationale=data.get("profile_rationale", ""),
        company_size=data.get("company_size", ""),
        industry_priority=data.get("industry_priority", 5),
        industry_label=data.get("industry_label", ""),
        location_priority=data.get("location_priority", 3),
        location_label=data.get("location_label", ""),
        has_connection=data.get("has_connection", False),
        connection_contacts=data.get("connection_contacts", []),
    )
    store.add_tracked_job(job)

    # ── Preference learning hook ───────────────────────────────────────────────
    attributes = {
        "fit_score": data.get("fit_score", 0),
        "profile_score": data.get("profile_score", 0),
        "industry_label": data.get("industry_label", ""),
        "location_label": data.get("location_label", ""),
        "location_priority": data.get("location_priority", 3),
        "company_size": data.get("company_size", ""),
        "has_connection": data.get("has_connection", False),
        "track": data.get("track", ""),
    }
    agent_resp = await pref_agent.on_action(
        url=data["url"],
        title=data["title"],
        company=data["company"],
        action="tracked",
        attributes=attributes,
        rationale=data.get("rationale", ""),
    )
    return {
        "status": "added",
        "agent": {
            "ask": agent_resp.ask,
            "question": agent_resp.question,
            "derived": agent_resp.derived,
            "new_suggestions": len(agent_resp.new_suggestions),
        },
    }


@app.patch("/api/tracking")
def update_tracking(data: dict):
    ok = store.update_tracked_job(
        url=data["url"],
        status=data.get("status"),
        notes=data.get("notes"),
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Job not found in tracking")
    return {"status": "updated"}


@app.delete("/api/tracking")
def delete_tracking(url: str):
    ok = store.remove_tracked_job(url)
    if not ok:
        raise HTTPException(status_code=404, detail="Job not found in tracking")
    return {"status": "removed"}


# ── Discard ───────────────────────────────────────────────────────────────────

@app.post("/api/discard")
async def discard_job(data: dict):
    """Mark a job as discarded — adds to seen_urls so it never reappears."""
    url = data.get("url", "")
    if not url:
        raise HTTPException(status_code=400, detail="url required")
    store.discard_job(url)

    # ── Preference learning hook ───────────────────────────────────────────────
    # Job metadata is optional — the UI should pass it when available
    if data.get("title") or data.get("company"):
        attributes = {
            "fit_score": data.get("fit_score", 0),
            "profile_score": data.get("profile_score", 0),
            "industry_label": data.get("industry_label", ""),
            "location_label": data.get("location_label", ""),
            "company_size": data.get("company_size", ""),
            "has_connection": data.get("has_connection", False),
            "track": data.get("track", ""),
        }
        agent_resp = await pref_agent.on_action(
            url=url,
            title=data.get("title", ""),
            company=data.get("company", ""),
            action="discarded",
            attributes=attributes,
            rationale=data.get("rationale", ""),
        )
        return {
            "status": "discarded",
            "agent": {
                "ask": agent_resp.ask,
                "question": agent_resp.question,
                "derived": agent_resp.derived,
            },
        }

    return {"status": "discarded", "agent": {"ask": False}}


@app.post("/api/discard/auto")
def auto_discard():
    """Auto-discard kept jobs from runs older than 7 days that were never tracked."""
    n = store.auto_discard_old_results(max_age_days=7)
    return {"discarded": n}


# ── Target Companies ──────────────────────────────────────────────────────────

@app.get("/api/companies")
def get_companies_endpoint():
    """Return full target companies list with runtime state merged in."""
    from src.company_store import get_companies
    return get_companies()


@app.patch("/api/companies/{name}")
def patch_company_endpoint(name: str, data: dict):
    """Toggle enabled/disabled for a company."""
    from src.company_store import update_company
    updated = update_company(name, enabled=data.get("enabled"))
    if not updated:
        raise HTTPException(status_code=404, detail=f"Company not found: {name}")
    return updated


@app.post("/api/companies")
def add_company_endpoint(data: dict):
    """Add a new company to target_companies.yaml."""
    import yaml
    from pathlib import Path
    cfg_path = Path(__file__).parent.parent / "config" / "target_companies.yaml"
    with open(cfg_path) as f:
        cfg = yaml.safe_load(f)
    # Check duplicate
    names = [c["name"].lower() for c in cfg.get("companies", [])]
    if data.get("name", "").lower() in names:
        raise HTTPException(status_code=409, detail="Company already exists")
    new_entry = {
        "name":        data.get("name", ""),
        "category":    data.get("category", ""),
        "subcategory": data.get("subcategory", ""),
        "career_url":  data.get("career_url", ""),
        "priority":    data.get("priority", "medium"),
        "enabled":     data.get("enabled", True),
    }
    cfg.setdefault("companies", []).append(new_entry)
    with open(cfg_path, "w") as f:
        yaml.dump(cfg, f, allow_unicode=True, sort_keys=False)
    return new_entry


@app.delete("/api/companies/{name}")
def delete_company_endpoint(name: str):
    """Remove a company from target_companies.yaml."""
    import yaml
    from pathlib import Path
    cfg_path = Path(__file__).parent.parent / "config" / "target_companies.yaml"
    with open(cfg_path) as f:
        cfg = yaml.safe_load(f)
    before = len(cfg.get("companies", []))
    cfg["companies"] = [c for c in cfg.get("companies", []) if c["name"].lower() != name.lower()]
    if len(cfg["companies"]) == before:
        raise HTTPException(status_code=404, detail=f"Company not found: {name}")
    with open(cfg_path, "w") as f:
        yaml.dump(cfg, f, allow_unicode=True, sort_keys=False)
    return {"status": "deleted", "name": name}


@app.patch("/api/companies/frequency")
def update_frequency_endpoint(data: dict):
    """Update global scrape frequency in days."""
    import yaml
    from pathlib import Path
    cfg_path = Path(__file__).parent.parent / "config" / "target_companies.yaml"
    with open(cfg_path) as f:
        cfg = yaml.safe_load(f)
    cfg["scrape_frequency_days"] = int(data.get("days", 7))
    with open(cfg_path, "w") as f:
        yaml.dump(cfg, f, allow_unicode=True, sort_keys=False)
    return {"scrape_frequency_days": cfg["scrape_frequency_days"]}


# ── Logs ──────────────────────────────────────────────────────────────────────

@app.get("/api/logs/latest")
def get_latest_logs():
    latest = store.get_latest_run()
    if not latest:
        return {"events": [], "llm": [], "debug": []}
    return logger.load(latest.run_id)


@app.get("/api/logs/{run_id}")
def get_logs(run_id: str):
    return logger.load(run_id)


# ── Preference Agent ──────────────────────────────────────────────────────────

@app.get("/api/agent/state")
def get_agent_state():
    """Full agent state: signal counts, confidence, rules, pending suggestions."""
    return pref_agent.get_state()


@app.post("/api/agent/signal")
async def record_agent_signal(data: dict):
    """
    Record a preference signal with explicit rationale.
    Used by the UI rationale prompt after track/discard.
    """
    url = data.get("url", "")
    if not url:
        raise HTTPException(status_code=400, detail="url required")
    attributes = data.get("attributes", {})
    agent_resp = await pref_agent.on_action(
        url=url,
        title=data.get("title", ""),
        company=data.get("company", ""),
        action=data.get("action", "tracked"),
        attributes=attributes,
        rationale=data.get("rationale", ""),
    )
    return {
        "status": "recorded",
        "derived": agent_resp.derived,
        "new_suggestions": len(agent_resp.new_suggestions),
    }


@app.post("/api/agent/derive")
async def trigger_derive():
    """Manually trigger rule derivation (ignores signal threshold)."""
    rules = await pref_agent.derive_rules()
    if rules:
        from src.preference_store import set_learned_rules
        set_learned_rules(rules)
        suggestions = await pref_agent.generate_suggestions()
        return {"rules": rules, "new_suggestions": len(suggestions)}
    return {"rules": [], "new_suggestions": 0}


@app.get("/api/agent/suggestions")
def get_agent_suggestions():
    """List pending (not applied, not dismissed) suggestions."""
    return [
        {"id": s.id, "text": s.text, "action_type": s.action_type,
         "payload": s.payload, "evidence": s.evidence}
        for s in get_pending_suggestions()
    ]


@app.post("/api/agent/suggestions/{suggestion_id}/apply")
async def apply_agent_suggestion(suggestion_id: str):
    result = await pref_agent.apply_suggestion(suggestion_id)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@app.post("/api/agent/suggestions/{suggestion_id}/dismiss")
def dismiss_agent_suggestion(suggestion_id: str):
    ok = mark_suggestion_dismissed(suggestion_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Suggestion {suggestion_id} not found")
    return {"status": "dismissed"}
