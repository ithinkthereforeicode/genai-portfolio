# src/models.py
from dataclasses import dataclass, field
from typing import List, Literal, Optional

TriggeredBy = Literal["ui", "schedule", "claude-mobile"]
TrackingStatus = Literal["to_apply", "applied", "phone_screen", "interview", "offer", "rejected", "passed", "new"]
# "new" kept for backwards-compatibility with old tracked jobs; "to_apply" is the new entry status

@dataclass
class JobResult:
    title: str
    company: str
    location: str
    posted_date: str
    fit_score: int
    gaps: List[str]
    url: str
    track: str
    description: str = ""          # raw job description text
    score_rationale: str = ""      # LLM explanation of keyword score
    profile_score: int = 0         # 0-100 fit score against candidate's resume
    profile_rationale: str = ""    # LLM explanation of profile fit score
    previously_shown: bool = False  # True if this job appeared in a prior run
    company_size: str = ""          # e.g. "1,001–5,000 employees"
    industry_priority: int = 5      # 1=Cybersecurity 2=Identity 3=Data 4=Software 5=Other
    industry_label: str = ""        # e.g. "Cybersecurity"
    location_priority: int = 3      # 1=Bay Area 2=West Coast 3=US/Remote
    location_label: str = ""        # e.g. "Bay Area"
    has_connection: bool = False    # True if user has senior LinkedIn contact at this company
    connection_contacts: List[str] = field(default_factory=list)  # ["Jane Doe — VP Eng"]
    seniority_level: str = ""       # "VP", "Senior Director", "Director", or ""

@dataclass
class SkippedJob:
    title: str
    company: str
    url: str
    reason: str
    track: str

@dataclass
class TrackedJob:
    """A job the user has chosen to track through their application process."""
    url: str                          # unique key
    title: str
    company: str
    location: str
    fit_score: int
    track: str
    run_id: str
    added_at: str
    status: TrackingStatus = "to_apply"
    notes: str = ""
    description: str = ""
    score_rationale: str = ""
    profile_score: int = 0
    profile_rationale: str = ""
    company_size: str = ""
    industry_priority: int = 5
    industry_label: str = ""
    location_priority: int = 3
    location_label: str = ""
    has_connection: bool = False
    connection_contacts: List[str] = field(default_factory=list)
    seniority_level: str = ""


@dataclass
class RunResult:
    run_id: str
    track: str
    triggered_by: TriggeredBy
    started_at: str
    completed_at: str
    jobs: List[JobResult] = field(default_factory=list)
    skipped: List[SkippedJob] = field(default_factory=list)
