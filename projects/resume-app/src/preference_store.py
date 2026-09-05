# src/preference_store.py
"""
preference_store.py — Persistence layer for the preference learning agent.

Stores:
  - PreferenceSignal: one per user action (track / discard / status change)
  - Suggestion: agent-proposed criteria changes awaiting user approval
  - PreferenceStore: the full state, saved as data/preferences.json

Single I/O boundary — all disk access goes through load/save here.
"""

import json
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Literal, Optional


ActionType = Literal["tracked", "discarded", "rejected", "offer", "interview"]
SuggestionAction = Literal[
    "add_preferred_keyword",
    "add_domain_exclude",
    "update_min_company_size",
    "add_profile_note",
]


@dataclass
class PreferenceSignal:
    """A single observed user action on a job listing."""
    url: str
    title: str
    company: str
    action: ActionType
    rationale: str = ""                        # user-provided or agent-inferred
    attributes: dict = field(default_factory=dict)  # extracted from JobResult
    timestamp: str = ""
    agent_asked: bool = False                  # did the agent prompt for this?

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()


@dataclass
class Suggestion:
    """An agent-proposed change to scoring criteria."""
    id: str
    text: str                   # human-readable: "Add 'platform' to preferred keywords?"
    action_type: SuggestionAction
    payload: dict               # {"keyword": "platform", "track": "generic-saas"}
    evidence: str               # brief explanation: "You've tracked 4 roles with 'platform' in title"
    created_at: str = ""
    dismissed: bool = False
    applied: bool = False

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()


@dataclass
class PreferenceStore:
    """Full preference state. Serialised to data/preferences.json."""
    signals: List[PreferenceSignal] = field(default_factory=list)
    learned_rules: List[str] = field(default_factory=list)
    suggestions: List[Suggestion] = field(default_factory=list)
    last_derived: str = ""      # ISO timestamp of last rule derivation
    signals_at_last_derive: int = 0
    version: int = 1


# ── Paths ─────────────────────────────────────────────────────────────────────

def _prefs_path() -> Path:
    override = __import__("os").environ.get("PREFERENCES_JSON")
    if override:
        return Path(override)
    return Path(__file__).parent.parent / "data" / "preferences.json"


# ── Load / Save ───────────────────────────────────────────────────────────────

def load_preferences() -> PreferenceStore:
    """Load the preference store from disk. Returns a blank store if not found."""
    path = _prefs_path()
    if not path.exists():
        return PreferenceStore()
    try:
        with open(path) as f:
            data = json.load(f)
        signals = [PreferenceSignal(**s) for s in data.get("signals", [])]
        suggestions = [Suggestion(**s) for s in data.get("suggestions", [])]
        return PreferenceStore(
            signals=signals,
            learned_rules=data.get("learned_rules", []),
            suggestions=suggestions,
            last_derived=data.get("last_derived", ""),
            signals_at_last_derive=data.get("signals_at_last_derive", 0),
            version=data.get("version", 1),
        )
    except Exception as e:
        import logging
        logging.warning(f"preference_store: failed to load ({e}), starting fresh")
        return PreferenceStore()


def save_preferences(store: PreferenceStore) -> None:
    """Persist the preference store to disk."""
    path = _prefs_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(asdict(store), f, indent=2)


# ── Signal operations ─────────────────────────────────────────────────────────

def add_signal(
    url: str,
    title: str,
    company: str,
    action: ActionType,
    attributes: dict = None,
    rationale: str = "",
    agent_asked: bool = False,
) -> PreferenceSignal:
    """Record a user action and save it. Returns the created signal."""
    store = load_preferences()
    signal = PreferenceSignal(
        url=url,
        title=title,
        company=company,
        action=action,
        rationale=rationale,
        attributes=attributes or {},
        agent_asked=agent_asked,
    )
    store.signals.append(signal)
    save_preferences(store)
    return signal


def get_signals(
    action: Optional[ActionType] = None,
    limit: int = 200,
) -> List[PreferenceSignal]:
    """Return signals, optionally filtered by action type, newest first."""
    store = load_preferences()
    sigs = store.signals
    if action:
        sigs = [s for s in sigs if s.action == action]
    return list(reversed(sigs))[:limit]


# ── Suggestion operations ─────────────────────────────────────────────────────

def add_suggestion(
    text: str,
    action_type: SuggestionAction,
    payload: dict,
    evidence: str,
) -> Suggestion:
    """Add a new suggestion (deduplicating by action_type + payload key)."""
    store = load_preferences()
    # Dedup: don't add the same suggestion if one is pending
    payload_key = json.dumps(payload, sort_keys=True)
    for s in store.suggestions:
        if (
            s.action_type == action_type
            and json.dumps(s.payload, sort_keys=True) == payload_key
            and not s.dismissed
            and not s.applied
        ):
            return s  # already pending

    suggestion = Suggestion(
        id=str(uuid.uuid4())[:8],
        text=text,
        action_type=action_type,
        payload=payload,
        evidence=evidence,
    )
    store.suggestions.append(suggestion)
    save_preferences(store)
    return suggestion


def get_pending_suggestions() -> List[Suggestion]:
    """Return suggestions that haven't been applied or dismissed."""
    store = load_preferences()
    return [s for s in store.suggestions if not s.dismissed and not s.applied]


def mark_suggestion_applied(suggestion_id: str) -> bool:
    store = load_preferences()
    for s in store.suggestions:
        if s.id == suggestion_id:
            s.applied = True
            save_preferences(store)
            return True
    return False


def mark_suggestion_dismissed(suggestion_id: str) -> bool:
    store = load_preferences()
    for s in store.suggestions:
        if s.id == suggestion_id:
            s.dismissed = True
            save_preferences(store)
            return True
    return False


# ── Rule operations ───────────────────────────────────────────────────────────

def set_learned_rules(rules: List[str]) -> None:
    store = load_preferences()
    store.learned_rules = rules
    store.last_derived = datetime.now(timezone.utc).isoformat()
    store.signals_at_last_derive = len(store.signals)
    save_preferences(store)


def get_learned_rules() -> List[str]:
    return load_preferences().learned_rules
