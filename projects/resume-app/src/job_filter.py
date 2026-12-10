# src/job_filter.py
"""
job_filter.py — LLM-based job filtering and scoring.
Uses llm_client.llm_complete() — provider-agnostic (Anthropic/OpenRouter/LMStudio).
Returns FilterResult(kept, skipped) so callers can see what was filtered and why.
"""

import asyncio
import json
import re
from typing import List, Optional, Tuple, NamedTuple

from src.models import JobResult, SkippedJob
from src.config import load_track, load_keywords, load_profile, load_shared_criteria
from src.logger import logger
from src.llm_client import llm_complete
from src.job_classifier import classify_job
from src.connections import find_connections


class FilterResult(NamedTuple):
    kept: List[JobResult]
    skipped: List[SkippedJob]


def _title_excluded(title: str, domain_excludes: List[str]) -> Optional[str]:
    """Return the matched exclude keyword if the job title contains it, else None."""
    title_lower = title.lower()
    return next((kw for kw in domain_excludes if kw in title_lower), None)


def _detect_seniority(title: str) -> str:
    """Detect seniority level from job title: VP, Senior Director, Director, or empty."""
    t = title.lower()
    if any(x in t for x in ("vp", "vice president", "v.p.")):
        return "VP"
    if "senior director" in t or "sr. director" in t or "sr director" in t:
        return "Senior Director"
    if "director" in t:
        return "Director"
    return ""


async def _llm_judge(prompt: str) -> str:
    """Call the configured LLM provider via llm_client."""
    logger.log_debug(f"LLM prompt ({len(prompt)} chars): {prompt[:100]}...")
    result = await llm_complete(prompt)
    logger.log_debug(f"LLM response: {result[:200]}")
    return result


async def should_skip_job(
    jd: str, track: dict, keywords: dict, exclude_ic_roles: bool = False
) -> Tuple[bool, str]:
    """
    LLM judgment: should this job be skipped?
    Returns (should_skip, reason).
    """
    citizenship_signals = ", ".join(keywords.get("citizenship_exclude", []))
    domain_excludes = ", ".join(track.get("keywords", {}).get("domain_exclude", []))
    domain_rule = keywords.get("domain_experience_rule", "")

    ic_rule = ""
    if exclude_ic_roles:
        ic_rule = """
4. SKIP if this is an individual contributor (IC) role with no management or leadership scope.
   IC signals: role focuses on personally writing code, building features, or doing analysis;
   no direct reports; no mention of team management, hiring, or budget ownership;
   titles like "Software Engineer", "Data Scientist", "ML Engineer", "Analyst", "Designer".
   KEEP if: title includes VP, Director, Head of, Manager, Chief, or JD mentions managing a
   team, direct reports, people management, or organizational leadership.
   A "Tech Lead" or "Staff Engineer" with no people management is IC — skip.
"""

    prompt = f"""You are screening a job description for an engineering executive candidate. Answer with JSON only.

Screening rules:
1. SKIP if the JD explicitly requires US citizenship or security clearance. Signals: {citizenship_signals}
2. SKIP if the JD explicitly requires 3+ years of specific domain experience as a hard requirement. Rule: {domain_rule}
3. SKIP if the JD explicitly requires the CANDIDATE to have deep prior expertise in these domains: {domain_excludes}

CRITICAL DISTINCTION for rule 3:
- A company that operates in healthcare/fintech/etc. does NOT by itself trigger a skip.
- Only skip if the JD uses language like "must have X years in healthcare", "deep healthcare domain knowledge required", "HIPAA compliance background required" as a hard requirement on the candidate.
- An engineering leadership role at a healthtech or fintech company that does NOT require the candidate to have prior industry experience → do NOT skip.
{ic_rule}
General: A passing mention or "nice to have" does NOT trigger a skip — only explicit hard requirements on the candidate.

Job description:
\"\"\"
{jd[:2000]}
\"\"\"

Respond with JSON:
{{"skip": true/false, "reason": "one sentence explanation starting with the rule that triggered it, e.g. \\"IC role —\\" or \\"Citizenship —\\" or \\"Domain —\\""}}"""

    raw = ""
    try:
        raw = await _llm_judge(prompt)
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start >= 0 and end > start:
            data = json.loads(raw[start:end])
            return bool(data.get("skip", False)), str(data.get("reason", ""))
        logger.log_event(f"WARN should_skip_job: no JSON in response | raw={raw[:200]!r}")
    except json.JSONDecodeError as e:
        logger.log_event(f"WARN should_skip_job: JSON parse error ({e}) | raw={raw[:200]!r}")
    except Exception as e:
        logger.log_event(f"WARN should_skip_job: unexpected error ({type(e).__name__}: {e}) | raw={raw[:200]!r}")
    return False, ""


async def _score_job(jd: str, preferred_keywords: List[str]) -> Tuple[int, str]:
    """
    Score a job 0-100 based on preferred keyword alignment.
    Returns (score, rationale) — rationale explains which criteria drove the score.
    """
    keywords_str = ", ".join(preferred_keywords)
    prompt = f"""Score this job description from 0-100 based on how well it matches these preferred keywords: {keywords_str}

Scoring guide — use the FULL range, not just 50:
85-100 = 4+ keywords matched explicitly and centrally (core focus of the role)
65-84  = 2-3 keywords matched clearly
40-64  = 1-2 keywords mentioned tangentially or adjacent topics only
15-39  = topic is loosely related but keywords largely absent
0-14   = no meaningful connection to any keyword

Do NOT default to 50. Pick the band that best fits the evidence.

Job description:
\"\"\"
{jd[:2000]}
\"\"\"

Respond with JSON only:
{{"score": <integer 0-100>, "rationale": "2-3 sentences citing which specific keywords matched or were absent"}}"""

    raw = ""
    try:
        raw = await _llm_judge(prompt)
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start >= 0 and end > start:
            data = json.loads(raw[start:end])
            score = min(100, max(0, int(data.get("score", 50))))
            rationale = str(data.get("rationale", ""))
            return score, rationale
        # fallback: try to parse a bare integer
        match = re.search(r"\d+", raw)
        if match:
            logger.log_event(f"WARN _score_job: no JSON, using bare int | raw={raw[:200]!r}")
            return min(100, max(0, int(match.group()))), ""
        logger.log_event(f"WARN _score_job: no parseable score in response | raw={raw[:200]!r}")
    except json.JSONDecodeError as e:
        logger.log_event(f"WARN _score_job: JSON parse error ({e}) | raw={raw[:200]!r}")
    except Exception as e:
        logger.log_event(f"WARN _score_job: unexpected error ({type(e).__name__}: {e}) | raw={raw[:200]!r}")
    return 50, ""


async def _score_profile_match(jd: str, profile_summary: str) -> Tuple[int, str]:
    """
    Score 0-100 how well the JD matches the candidate's actual background.
    Augments the profile summary with learned preference rules when available.
    Returns (score, rationale).
    """
    # Augment profile with learned preferences
    try:
        from src.preference_agent import agent as _pref_agent
        augmented_summary = _pref_agent.augment_profile_context(profile_summary)
    except Exception:
        augmented_summary = profile_summary

    prompt = f"""You are evaluating a job description against a specific candidate's background.
Score 0-100 how well this job matches THIS candidate.

Candidate background:
\"\"\"
{augmented_summary[:3500]}
\"\"\"

Job description:
\"\"\"
{jd[:2000]}
\"\"\"

Scoring guide:
90-100 = Near-perfect match — role needs exactly what this candidate has built
70-89  = Strong match — most requirements align with candidate's experience
50-69  = Partial match — some alignment but notable gaps or mismatches
30-49  = Weak match — role direction diverges from candidate's strengths
0-29   = Poor match — wrong industry, wrong scale, or wrong function

Consider: Does the role need what this person has built? Is the scale/org-size right?
Does the domain match their background? Are the technical requirements aligned?

Respond with JSON only:
{{"score": <integer 0-100>, "rationale": "2-3 sentences explaining the match or mismatch"}}"""

    raw = ""
    try:
        raw = await _llm_judge(prompt)
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start >= 0 and end > start:
            data = json.loads(raw[start:end])
            score = min(100, max(0, int(data.get("score", 50))))
            rationale = str(data.get("rationale", ""))
            return score, rationale
        logger.log_event(f"WARN _score_profile_match: no JSON in response | raw={raw[:200]!r}")
    except json.JSONDecodeError as e:
        logger.log_event(f"WARN _score_profile_match: JSON parse error ({e}) | raw={raw[:200]!r}")
    except Exception as e:
        logger.log_event(f"WARN _score_profile_match: unexpected error ({type(e).__name__}: {e}) | raw={raw[:200]!r}")
    return 50, ""


async def _process_one_job(
    raw: dict,
    track: dict,
    keywords: dict,
    preferred: List[str],
    profile_summary: str,
    domain_excludes: List[str],
    track_name: str,
    sem: asyncio.Semaphore,
    exclude_ic_roles: bool = False,
) -> Tuple[Optional[JobResult], Optional[SkippedJob]]:
    """
    Process a single job through all LLM calls.
    Returns (JobResult, None) if kept, (None, SkippedJob) if skipped.
    """
    async with sem:
        jd = raw.get("description", "")
        title = raw.get("title", "")
        company = raw.get("company", "")

        if not jd.strip():
            logger.log_llm(f"[{title} @ {company}] SKIP (no description fetched)")
            return None, SkippedJob(
                title=title, company=company, url=raw.get("url", ""),
                reason="No job description available (LinkedIn may have blocked the fetch)",
                track=track_name,
            )

        title_lower = title.lower()
        title_skip_kw = next((kw for kw in domain_excludes if kw in title_lower), None)
        if title_skip_kw:
            reason = f'Job title contains excluded domain: "{title_skip_kw}"'
            logger.log_llm(f"[{title} @ {company}] SKIP (title filter) — {reason}")
            return None, SkippedJob(
                title=title, company=company, url=raw.get("url", ""),
                reason=reason, track=track_name,
            )

        skip, reason = await should_skip_job(jd, track, keywords, exclude_ic_roles=exclude_ic_roles)
        if skip:
            logger.log_llm(f"[{title} @ {company}] SKIP — {reason}")
            return None, SkippedJob(
                title=title, company=company, url=raw.get("url", ""),
                reason=reason, track=track_name,
            )

        score, rationale = await _score_job(jd, preferred)

        min_score = track.get("min_score", 20)
        if score < min_score:
            reason = f"Fit score too low ({score}/100 < minimum {min_score}) — {rationale[:120]}"
            logger.log_llm(f"[{title} @ {company}] SKIP (low score={score}) — {rationale[:80]}")
            return None, SkippedJob(
                title=title, company=company, url=raw.get("url", ""),
                reason=reason, track=track_name,
            )

        profile_score, profile_rationale = 0, ""
        if profile_summary:
            profile_score, profile_rationale = await _score_profile_match(jd, profile_summary)

        logger.log_llm(
            f"[{title} @ {company}] KEEP — "
            f"keyword={score} | profile={profile_score} | {rationale[:80]}"
        )
        classification = classify_job(jd, company, raw.get("location", ""))
        contacts = find_connections(company)

        return JobResult(
            title=title,
            company=company,
            location=raw.get("location", ""),
            posted_date=raw.get("posted_date", ""),
            fit_score=score,
            gaps=[],
            url=raw.get("url", ""),
            track=track_name,
            description=jd[:3000],
            score_rationale=rationale,
            profile_score=profile_score,
            profile_rationale=profile_rationale,
            previously_shown=bool(raw.get("previously_shown", False)),
            company_size=raw.get("company_size", ""),
            industry_priority=classification["industry_priority"],
            industry_label=classification["industry_label"],
            location_priority=classification["location_priority"],
            location_label=classification["location_label"],
            has_connection=len(contacts) > 0,
            connection_contacts=contacts,
            seniority_level=_detect_seniority(title),
        ), None


async def filter_jobs(raw_jobs: List[dict], track_name: str, max_concurrent: int = 3) -> FilterResult:
    """
    Filter and score raw job dicts against a track's criteria.
    Processes up to max_concurrent jobs in parallel to speed up LLM scoring.
    Returns FilterResult(kept, skipped).
    """
    track = load_track(track_name)
    keywords = load_keywords()
    preferred = track.get("keywords", {}).get("preferred", [])
    profile = load_profile()
    profile_summary = profile.get("scoring_summary", "").strip()
    domain_excludes = [kw.lower() for kw in track.get("keywords", {}).get("domain_exclude", [])]
    shared = load_shared_criteria()
    exclude_ic_roles = shared.get("filters", {}).get("exclude_ic_roles", False)

    sem = asyncio.Semaphore(max_concurrent)

    tasks = [
        _process_one_job(
            raw, track, keywords, preferred, profile_summary,
            domain_excludes, track_name, sem, exclude_ic_roles=exclude_ic_roles,
        )
        for raw in raw_jobs
    ]
    results = await asyncio.gather(*tasks)

    kept: List[JobResult] = [r for r, s in results if r is not None]
    skipped: List[SkippedJob] = [s for r, s in results if s is not None]

    # Sort: location bucket → relevance score → connection flag
    # location_priority: 1=Bay Area, 2=West Coast, 3=USA/Remote (lower = better)
    # negate location_priority so that 1 (Bay Area) sorts first when reverse=True
    kept.sort(
        key=lambda j: (
            -(j.location_priority if j.location_priority else 99),   # Bay Area first
            j.profile_score if j.profile_score else j.fit_score,     # then best match
            1 if j.has_connection else 0,                            # connection as tiebreaker
        ),
        reverse=True,
    )
    return FilterResult(kept=kept, skipped=skipped)
