# src/preference_agent.py
"""
preference_agent.py — Preference learning agent.

Observes user actions (track / discard / status changes), asks for rationale
when uncertain, derives preference rules via LLM, injects those rules into
scoring, and proposes criteria changes as suggestions.

Autonomy levels (config/agent.yaml):
  suggest          — proposes changes, user approves everything   (default)
  auto_apply       — applies low-risk keyword changes automatically
"""

import json
import logging
from dataclasses import dataclass
from typing import List, Optional

from src.llm_client import llm_complete
from src.preference_store import (
    PreferenceSignal, Suggestion,
    load_preferences, save_preferences,
    add_signal, get_signals,
    add_suggestion, get_pending_suggestions,
    mark_suggestion_applied, mark_suggestion_dismissed,
    set_learned_rules, get_learned_rules,
)

logger = logging.getLogger(__name__)


# ── Config ────────────────────────────────────────────────────────────────────

def _agent_config() -> dict:
    """Load config/agent.yaml, with defaults if missing."""
    try:
        import yaml
        from pathlib import Path
        p = Path(__file__).parent.parent / "config" / "agent.yaml"
        if p.exists():
            with open(p) as f:
                return yaml.safe_load(f) or {}
    except Exception:
        pass
    return {}


def _cfg(key: str, default):
    return _agent_config().get(key, default)


# ── Response dataclass ────────────────────────────────────────────────────────

@dataclass
class AgentResponse:
    """Returned by on_action() — tells the caller what the agent wants next."""
    ask: bool = False           # should the UI show a rationale prompt?
    question: str = ""          # the question to display
    derived: bool = False       # did the agent re-derive rules this call?
    new_suggestions: List[Suggestion] = None

    def __post_init__(self):
        if self.new_suggestions is None:
            self.new_suggestions = []


# ── Core agent ────────────────────────────────────────────────────────────────

class PreferenceAgent:
    """
    Preference learning agent.
    All state lives in preference_store (data/preferences.json).
    This class is stateless between calls — load/save on each operation.
    """

    # ── Observe ───────────────────────────────────────────────────────────────

    async def on_action(
        self,
        url: str,
        title: str,
        company: str,
        action: str,          # "tracked" | "discarded"
        attributes: dict = None,
        rationale: str = "",
    ) -> AgentResponse:
        """
        Called when the user tracks or discards a job.
        Records the signal, decides whether to ask for rationale,
        and triggers rule derivation if threshold reached.
        """
        ask = self.should_ask(action)
        signal = add_signal(
            url=url,
            title=title,
            company=company,
            action=action,
            attributes=attributes or {},
            rationale=rationale,
            agent_asked=ask,
        )
        logger.info(f"preference_agent: recorded {action} for {title} @ {company}")

        derived = False
        new_suggestions: List[Suggestion] = []

        # Re-derive rules if we've accumulated enough new signals
        store = load_preferences()
        derive_every = _cfg("derive_every_n_signals", 10)
        new_since_last = len(store.signals) - store.signals_at_last_derive
        min_signals = _cfg("min_signals_to_derive", 5)

        if len(store.signals) >= min_signals and new_since_last >= derive_every:
            rules = await self.derive_rules()
            if rules:
                set_learned_rules(rules)
                derived = True
                logger.info(f"preference_agent: derived {len(rules)} rules")
                new_suggestions = await self.generate_suggestions()

        question = self.make_question(title, company, action) if ask else ""
        return AgentResponse(
            ask=ask,
            question=question,
            derived=derived,
            new_suggestions=new_suggestions,
        )

    def should_ask(self, action: str) -> bool:
        """
        Decide whether to prompt the user for a rationale.
        - Always ask for discard (high-signal negative feedback).
        - Ask for track when confidence is low.
        """
        ask_below = _cfg("ask_below_confidence", 0.4)
        store = load_preferences()
        confidence = min(1.0, len(store.signals) / max(_cfg("derive_every_n_signals", 10) * 5, 1))

        if action == "discarded":
            return True   # discard reason is always valuable
        if confidence < ask_below:
            return True   # still learning — ask for positive signals too
        return False

    def make_question(self, title: str, company: str, action: str) -> str:
        """Generate a short rationale prompt for the user."""
        verb = "track" if action == "tracked" else "skip"
        return f"Why did you {verb} {title} at {company}?"

    # ── Learn ─────────────────────────────────────────────────────────────────

    async def derive_rules(self) -> List[str]:
        """
        LLM call: analyse signal history and extract preference rules.
        Returns a list of rule strings, or [] on failure.
        """
        store = load_preferences()
        if not store.signals:
            return []

        # Build a compact signal summary for the prompt
        lines = []
        for s in store.signals[-50:]:  # last 50 signals
            attrs = s.attributes
            size = attrs.get("company_size", "?")
            ind = attrs.get("industry_label", "?")
            loc = attrs.get("location_label", "?")
            fit = attrs.get("fit_score", "?")
            prof = attrs.get("profile_score", "?")
            conn = "has connection" if attrs.get("has_connection") else "no connection"
            rationale_part = f' — reason: "{s.rationale}"' if s.rationale else ""
            lines.append(
                f"  {s.action.upper()}: {s.title} @ {s.company} "
                f"[{ind}, {size} employees, {loc}, fit={fit}, profile={prof}, {conn}]"
                f"{rationale_part}"
            )

        signal_text = "\n".join(lines)
        tracked_count = sum(1 for s in store.signals if s.action == "tracked")
        discarded_count = sum(1 for s in store.signals if s.action == "discarded")

        prompt = f"""You are analysing a job seeker's behavior to infer their hiring preferences.

Signal history ({len(store.signals)} total: {tracked_count} tracked, {discarded_count} discarded):
{signal_text}

Based on these signals, identify 3-7 specific, actionable preference rules.
Be concrete: reference actual patterns you see (company sizes, industries, role types, etc.).

Examples of good rules:
- "Prefers companies with 500-5000 employees — has tracked Stripe (2k), Cloudflare (3k), avoided seed-stage startups"
- "Consistently avoids pure IC roles even when fit score is high (discarded 4 SWE roles with score >70)"
- "Strong preference for cybersecurity/identity sector — 80% of tracked jobs in these categories"
- "Discards fintech roles regardless of score — mentioned 'not interested in fintech' twice"

Respond with JSON only:
{{"rules": ["rule 1", "rule 2", ...]}}"""

        raw = ""
        try:
            raw = await llm_complete(prompt, max_tokens=500)
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start >= 0 and end > start:
                data = json.loads(raw[start:end])
                rules = data.get("rules", [])
                return [r for r in rules if isinstance(r, str) and r.strip()]
            logger.warning(f"preference_agent: derive_rules got no JSON | raw={raw[:200]!r}")
        except json.JSONDecodeError as e:
            logger.warning(f"preference_agent: derive_rules JSON error ({e}) | raw={raw[:200]!r}")
        except Exception as e:
            logger.warning(f"preference_agent: derive_rules error ({type(e).__name__}: {e})")
        return []

    # ── Suggest ───────────────────────────────────────────────────────────────

    async def generate_suggestions(self) -> List[Suggestion]:
        """
        LLM call: propose concrete criteria changes based on signal patterns.
        Returns newly created Suggestion objects.
        """
        store = load_preferences()
        if len(store.signals) < _cfg("min_signals_to_derive", 5):
            return []

        rules_text = "\n".join(f"- {r}" for r in store.learned_rules) if store.learned_rules else "(not yet derived)"

        # Summarise current criteria
        try:
            from src.config import load_shared_criteria, load_track
            shared = load_shared_criteria()
            min_size = shared.get("company", {}).get("min_size", 50)
            # Try loading the most recently-mentioned track
            tracked_tracks = [s.attributes.get("track") for s in store.signals if s.attributes.get("track")]
            primary_track = tracked_tracks[-1] if tracked_tracks else "generic-saas"
            try:
                tc = load_track(primary_track)
                preferred = tc.get("keywords", {}).get("preferred", [])
                domain_exclude = tc.get("keywords", {}).get("domain_exclude", [])
            except Exception:
                preferred, domain_exclude = [], []
        except Exception:
            min_size, preferred, domain_exclude, primary_track = 50, [], [], "generic-saas"

        prompt = f"""Based on a job seeker's preference signals, suggest concrete changes to their job search criteria.

Current criteria:
- Min company size: {min_size}
- Preferred keywords: {preferred}
- Domain excludes: {domain_exclude}
- Primary track: {primary_track}

Inferred preference rules:
{rules_text}

Suggest 1-3 specific, actionable changes. Each suggestion must map to one of these action types:
- add_preferred_keyword: add a keyword to the preferred[] scoring list
- add_domain_exclude: add a term to the domain_exclude[] filter list
- update_min_company_size: change the minimum company size filter
- add_profile_note: add a clarifying note to the scoring summary

Respond with JSON only:
{{"suggestions": [
  {{
    "text": "Add 'platform engineering' to preferred keywords?",
    "action_type": "add_preferred_keyword",
    "payload": {{"keyword": "platform engineering", "track": "{primary_track}"}},
    "evidence": "You tracked 4 roles with 'platform' in the title in the last 2 weeks"
  }}
]}}"""

        raw = ""
        created = []
        try:
            raw = await llm_complete(prompt, max_tokens=600)
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start >= 0 and end > start:
                data = json.loads(raw[start:end])
                for s in data.get("suggestions", []):
                    if not all(k in s for k in ("text", "action_type", "payload", "evidence")):
                        continue
                    sug = add_suggestion(
                        text=s["text"],
                        action_type=s["action_type"],
                        payload=s["payload"],
                        evidence=s["evidence"],
                    )
                    created.append(sug)
            else:
                logger.warning(f"preference_agent: generate_suggestions no JSON | raw={raw[:200]!r}")
        except json.JSONDecodeError as e:
            logger.warning(f"preference_agent: generate_suggestions JSON error ({e}) | raw={raw[:200]!r}")
        except Exception as e:
            logger.warning(f"preference_agent: generate_suggestions error ({type(e).__name__}: {e})")
        return created

    # ── Augment scoring ───────────────────────────────────────────────────────

    def augment_profile_context(self, profile_summary: str) -> str:
        """
        Append learned preference rules to a profile summary string.
        Used by job_filter._score_profile_match() to personalise scoring.
        """
        rules = get_learned_rules()
        if not rules:
            return profile_summary
        rules_block = "\n".join(f"- {r}" for r in rules)
        return (
            f"{profile_summary}\n\n"
            f"Additionally, based on this candidate's past behaviour, "
            f"they have shown these preferences:\n{rules_block}\n"
            f"Use these as additional context — weight them alongside the profile above."
        )

    # ── Apply suggestions ─────────────────────────────────────────────────────

    async def apply_suggestion(self, suggestion_id: str) -> dict:
        """
        Apply an approved suggestion to the relevant config file.
        Returns {"ok": bool, "message": str}.
        """
        store = load_preferences()
        suggestion = next((s for s in store.suggestions if s.id == suggestion_id), None)
        if not suggestion:
            return {"ok": False, "message": f"Suggestion {suggestion_id} not found"}

        action_type = suggestion.action_type
        payload = suggestion.payload

        try:
            if action_type == "add_preferred_keyword":
                from src.config import load_track, save_track
                track = payload.get("track", "generic-saas")
                keyword = payload.get("keyword", "")
                tc = load_track(track)
                preferred = tc.setdefault("keywords", {}).setdefault("preferred", [])
                if keyword and keyword not in preferred:
                    preferred.append(keyword)
                    save_track(track, tc)
                msg = f"Added '{keyword}' to preferred keywords in track '{track}'"

            elif action_type == "add_domain_exclude":
                from src.config import load_track, save_track
                track = payload.get("track", "generic-saas")
                term = payload.get("term", "")
                tc = load_track(track)
                excludes = tc.setdefault("keywords", {}).setdefault("domain_exclude", [])
                if term and term not in excludes:
                    excludes.append(term)
                    save_track(track, tc)
                msg = f"Added '{term}' to domain excludes in track '{track}'"

            elif action_type == "update_min_company_size":
                from src.config import load_shared_criteria, save_shared_criteria
                new_size = payload.get("min_size", 50)
                shared = load_shared_criteria()
                shared.setdefault("company", {})["min_size"] = new_size
                save_shared_criteria(shared)
                msg = f"Updated min company size to {new_size}"

            elif action_type == "add_profile_note":
                from src.config import load_profile, save_profile
                note = payload.get("note", "")
                profile = load_profile()
                current = profile.get("scoring_summary", "")
                profile["scoring_summary"] = f"{current}\n\n[Agent note]: {note}".strip()
                save_profile(profile)
                msg = f"Added note to profile scoring summary"

            else:
                return {"ok": False, "message": f"Unknown action type: {action_type}"}

            mark_suggestion_applied(suggestion_id)
            logger.info(f"preference_agent: applied suggestion {suggestion_id} — {msg}")
            return {"ok": True, "message": msg}

        except Exception as e:
            logger.warning(f"preference_agent: apply_suggestion error ({type(e).__name__}: {e})")
            return {"ok": False, "message": str(e)}

    # ── State summary ─────────────────────────────────────────────────────────

    def get_state(self) -> dict:
        """Summary of current agent state for the API and UI."""
        store = load_preferences()
        n = len(store.signals)
        derive_threshold = _cfg("min_signals_to_derive", 5)
        confidence = round(min(1.0, n / max(_cfg("derive_every_n_signals", 10) * 5, 1)), 2)
        return {
            "signal_count": n,
            "tracked": sum(1 for s in store.signals if s.action == "tracked"),
            "discarded": sum(1 for s in store.signals if s.action == "discarded"),
            "confidence": confidence,
            "learned_rules": store.learned_rules,
            "last_derived": store.last_derived,
            "pending_suggestions": [
                {"id": s.id, "text": s.text, "action_type": s.action_type,
                 "payload": s.payload, "evidence": s.evidence}
                for s in get_pending_suggestions()
            ],
            "ready_to_derive": n >= derive_threshold,
            "derive_threshold": derive_threshold,
        }


# ── Module-level singleton ────────────────────────────────────────────────────

agent = PreferenceAgent()
