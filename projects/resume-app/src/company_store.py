# src/company_store.py
"""
company_store.py — Manages the target companies watch list.

Config lives in config/target_companies.yaml (edited by humans or UI).
Runtime state (last_scraped, enabled overrides) lives in data/company_state.json.

The separation lets humans edit the YAML freely without losing runtime state.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import yaml

_CONFIG_PATH = Path(__file__).parent.parent / "config" / "target_companies.yaml"
_STATE_PATH  = Path(__file__).parent.parent / "data" / "company_state.json"


# ── Data helpers ──────────────────────────────────────────────────────────────

def _load_config() -> dict:
    with open(_CONFIG_PATH) as f:
        return yaml.safe_load(f)


def _load_state() -> dict:
    """Load runtime state (last_scraped, enabled overrides). Returns {} if missing."""
    if _STATE_PATH.exists():
        with open(_STATE_PATH) as f:
            return json.load(f)
    return {}


def _save_state(state: dict) -> None:
    _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(_STATE_PATH, "w") as f:
        json.dump(state, f, indent=2)


# ── Public API ────────────────────────────────────────────────────────────────

def get_companies() -> List[dict]:
    """
    Return merged list of companies: config fields + runtime state overlay.
    Each entry has: name, category, subcategory, career_url, priority,
                    enabled, last_scraped (ISO string or None).
    """
    cfg   = _load_config()
    state = _load_state()
    freq  = cfg.get("scrape_frequency_days", 7)

    result = []
    for c in cfg.get("companies", []):
        name = c["name"]
        s    = state.get(name, {})
        result.append({
            "name":         name,
            "category":     c.get("category", ""),
            "subcategory":  c.get("subcategory", ""),
            "career_url":   c.get("career_url", ""),
            "priority":     c.get("priority", "medium"),
            # enabled: state overrides config
            "enabled":      s.get("enabled", c.get("enabled", True)),
            "last_scraped": s.get("last_scraped"),
            "scrape_frequency_days": freq,
        })
    return result


def get_company_names(enabled_only: bool = True) -> List[str]:
    """Return company names (optionally only enabled ones)."""
    return [c["name"] for c in get_companies() if not enabled_only or c["enabled"]]


def is_target_company(company_name: str) -> bool:
    """True if company_name matches any enabled target company (case-insensitive)."""
    names = {n.lower() for n in get_company_names(enabled_only=True)}
    return company_name.strip().lower() in names


def update_company(name: str, enabled: Optional[bool] = None) -> dict:
    """
    Update runtime state for a company (enable/disable toggle).
    Returns the updated company entry.
    """
    state = _load_state()
    if name not in state:
        state[name] = {}
    if enabled is not None:
        state[name]["enabled"] = enabled
    _save_state(state)
    # Return the updated entry
    companies = {c["name"]: c for c in get_companies()}
    return companies.get(name, {})


def mark_scraped(name: str) -> None:
    """Record the current UTC timestamp as last_scraped for a company."""
    state = _load_state()
    if name not in state:
        state[name] = {}
    state[name]["last_scraped"] = datetime.now(timezone.utc).isoformat()
    _save_state(state)


def due_for_scrape(name: str, frequency_days: Optional[int] = None) -> bool:
    """
    True if the company has never been scraped or was last scraped
    more than frequency_days ago.
    """
    cfg  = _load_config()
    freq = frequency_days or cfg.get("scrape_frequency_days", 7)
    state = _load_state()
    last = state.get(name, {}).get("last_scraped")
    if not last:
        return True
    last_dt = datetime.fromisoformat(last)
    delta   = datetime.now(timezone.utc) - last_dt
    return delta.days >= freq


def get_scrape_frequency() -> int:
    """Return the global scrape frequency in days."""
    return _load_config().get("scrape_frequency_days", 7)
