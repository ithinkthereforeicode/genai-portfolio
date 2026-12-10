# src/api_client.py
"""
api_client.py — HTTP client for the FastAPI backend.
Used by app.py (Streamlit). Never imports src modules directly.
API_URL defaults to http://localhost:8000, overrideable via env var.
"""

import os
from typing import Optional
import requests

API_URL = os.environ.get("API_URL", "http://localhost:8000")


def _get(path: str, params: dict = None) -> dict:
    resp = requests.get(f"{API_URL}{path}", params=params or {})
    resp.raise_for_status()
    return resp.json()


def _post(path: str, data: dict = None, params: dict = None):
    resp = requests.post(f"{API_URL}{path}", json=data or {}, params=params or {})
    resp.raise_for_status()
    return resp.json()


def _patch(path: str, data: dict = None):
    resp = requests.patch(f"{API_URL}{path}", json=data or {})
    resp.raise_for_status()
    return resp.json()


def _delete(path: str, params: dict = None):
    resp = requests.delete(f"{API_URL}{path}", params=params or {})
    resp.raise_for_status()
    return resp.json()


def get_track_config(track: str) -> dict:
    return _get(f"/api/config/{track}")


def save_track_config(track: str, data: dict) -> bool:
    try:
        _post(f"/api/config/{track}", data)
        return True
    except requests.HTTPError:
        return False


def get_shared_config() -> dict:
    return _get("/api/config/shared")


def save_shared_config(data: dict) -> bool:
    try:
        _post("/api/config/shared", data)
        return True
    except requests.HTTPError:
        return False


def trigger_run(track: str = "all", source: str = "ui") -> dict:
    return _post("/api/run", params={"track": track, "source": source})


def get_run_status() -> dict:
    try:
        return _get("/api/run/status")
    except Exception:
        return {"status": "unknown"}


def get_schedule() -> dict:
    return _get("/api/schedule")


def save_schedule(data: dict) -> bool:
    try:
        _post("/api/schedule", data)
        return True
    except requests.HTTPError:
        return False


def get_results(track: Optional[str] = None, limit: int = 20) -> list:
    params = {"limit": limit}
    if track:
        params["track"] = track
    return _get("/api/results", params=params)


def get_result(run_id: str) -> dict:
    return _get(f"/api/results/{run_id}")


def get_logs(run_id: str = "latest") -> dict:
    """Fetch logs for a run_id, or 'latest' for the most recent run."""
    return _get(f"/api/logs/{run_id}")


def get_profile() -> dict:
    """Fetch candidate profile (scoring_summary etc.)."""
    try:
        return _get("/api/config/profile")
    except Exception:
        return {"scoring_summary": "", "name": ""}


def save_profile(data: dict) -> bool:
    """Save candidate profile."""
    try:
        _post("/api/config/profile", data)
        return True
    except Exception:
        return False


def get_llm_config() -> dict:
    """Fetch LLM provider config."""
    return _get("/api/config/llm")


def save_llm_config(data: dict) -> bool:
    """Save LLM provider config."""
    try:
        _post("/api/config/llm", data)
        return True
    except requests.HTTPError:
        return False


# ── Tracking ──────────────────────────────────────────────────────────────────

def get_tracked_jobs() -> list:
    """Fetch all tracked jobs."""
    return _get("/api/tracking")


def add_tracked_job(job: dict) -> bool:
    """Add a job to tracking."""
    try:
        _post("/api/tracking", job)
        return True
    except requests.HTTPError:
        return False


def track_job_and_signal(job: dict) -> dict:
    """Add a job to tracking and return full response including agent info."""
    try:
        return _post("/api/tracking", job)
    except Exception:
        return {"status": "error", "agent": {"ask": False, "question": ""}}


def update_tracked_job(url: str, status: str = None, notes: str = None) -> bool:
    """Update status/notes for a tracked job."""
    try:
        data = {"url": url}
        if status is not None:
            data["status"] = status
        if notes is not None:
            data["notes"] = notes
        _patch("/api/tracking", data)
        return True
    except requests.HTTPError:
        return False


def remove_tracked_job(url: str) -> bool:
    """Remove a job from tracking."""
    try:
        _delete("/api/tracking", params={"url": url})
        return True
    except requests.HTTPError:
        return False


# ── Discard ───────────────────────────────────────────────────────────────────

def discard_job(url: str) -> bool:
    """Discard a job — marks seen so it never reappears in Results."""
    try:
        _post("/api/discard", {"url": url})
        return True
    except requests.HTTPError:
        return False


def discard_job_with_metadata(data: dict) -> dict:
    """Discard a job passing full job metadata for preference learning. Returns agent response."""
    try:
        return _post("/api/discard", data)
    except Exception:
        return {"status": "discarded", "agent": {"ask": False, "question": ""}}


def auto_discard_old(max_age_days: int = 7) -> int:
    """Trigger auto-discard of unactioned jobs from runs older than max_age_days."""
    try:
        result = _post("/api/discard/auto")
        return result.get("discarded", 0)
    except Exception:
        return 0


# ── Preference Agent ──────────────────────────────────────────────────────────

def get_agent_state() -> dict:
    """Return full agent state: signal counts, confidence, rules, suggestions."""
    try:
        return _get("/api/agent/state")
    except Exception:
        return {"signal_count": 0, "confidence": 0, "learned_rules": [],
                "pending_suggestions": [], "ready_to_derive": False}


def record_preference_signal(
    url: str,
    title: str,
    company: str,
    action: str,
    rationale: str = "",
    attributes: dict = None,
) -> dict:
    """Record a preference signal (with optional user-provided rationale)."""
    try:
        return _post("/api/agent/signal", {
            "url": url, "title": title, "company": company,
            "action": action, "rationale": rationale,
            "attributes": attributes or {},
        })
    except Exception:
        return {"status": "error"}


def trigger_derive() -> dict:
    """Manually trigger preference rule derivation."""
    try:
        return _post("/api/agent/derive")
    except Exception:
        return {"rules": [], "new_suggestions": 0}


def get_agent_suggestions() -> list:
    """Return pending suggestions."""
    try:
        return _get("/api/agent/suggestions")
    except Exception:
        return []


def apply_agent_suggestion(suggestion_id: str) -> bool:
    """Apply a suggestion. Returns True on success."""
    try:
        _post(f"/api/agent/suggestions/{suggestion_id}/apply")
        return True
    except Exception:
        return False


def dismiss_agent_suggestion(suggestion_id: str) -> bool:
    """Dismiss a suggestion. Returns True on success."""
    try:
        _post(f"/api/agent/suggestions/{suggestion_id}/dismiss")
        return True
    except Exception:
        return False


# ── ATS Graph ────────────────────────────────────────────────────────────────

def list_ats_companies() -> list:
    """Return all companies in the ATS registry with ats_type and slug."""
    try:
        return _get("/api/ats/companies")
    except Exception:
        return []


def trigger_ats_run(companies: list = None, track: str = "identity-security") -> dict:
    """Trigger the LangGraph ATS scraper. Returns run summary."""
    data = {"track": track}
    if companies:
        data["companies"] = companies
    return _post("/api/ats/run", data)


# ── Target Companies ──────────────────────────────────────────────────────────

def get_companies() -> list:
    """Return full target companies list with runtime state."""
    try:
        return _get("/api/companies")
    except Exception:
        return []


def toggle_company(name: str, enabled: bool) -> dict:
    """Enable or disable a target company."""
    try:
        return _patch(f"/api/companies/{name}", {"enabled": enabled})
    except Exception:
        return {}


def add_company(data: dict) -> dict:
    """Add a new company to the target list."""
    try:
        return _post("/api/companies", data)
    except Exception:
        return {}


def delete_company(name: str) -> bool:
    """Remove a company from the target list."""
    try:
        _delete(f"/api/companies/{name}")
        return True
    except Exception:
        return False


def update_scrape_frequency(days: int) -> bool:
    """Update the global scrape frequency in days."""
    try:
        _patch("/api/companies/frequency", {"days": days})
        return True
    except Exception:
        return False
