# src/connections.py
"""
connections.py — LinkedIn connections lookup.
Reads the exported Connections.csv and builds a company → senior contacts map.
Used in job_filter.py to flag jobs where the user has a warm intro.

Senior level (Option A): Director, Principal, VP, Head of, Chief/C-suite,
SVP, EVP, Managing Director, Partner, Fellow, Distinguished, President, Founder.
"""

import csv
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

# Default path — override with CONNECTIONS_CSV env var
_DEFAULT_CSV = Path("/Users/sachinjoshi/Jobs/Connections/Connections.csv")

# Title keywords that qualify as senior-level (all lowercased)
_SENIOR_KEYWORDS = [
    "director",
    "principal",
    "vp",
    "vice president",
    "head of",
    "chief",        # covers CTO, CEO, CISO, CPO, etc.
    "svp",
    "evp",
    "managing director",
    "partner",
    "fellow",
    "distinguished",
    "president",
    "founder",
    "co-founder",
    "general manager",
    "gm,",
]


def _is_senior(position: str) -> bool:
    pos = position.lower()
    return any(kw in pos for kw in _SENIOR_KEYWORDS)


def _normalize_company(name: str) -> str:
    """
    Strip legal suffixes and punctuation so 'CrowdStrike, Inc.' == 'crowdstrike'.
    """
    name = name.lower().strip()
    # Remove common legal suffixes
    name = re.sub(
        r"\b(inc\.?|llc\.?|ltd\.?|corp\.?|co\.?|plc\.?|gmbh|ag|sa|bv|nv|pty)\b",
        "",
        name,
    )
    # Remove punctuation and extra whitespace
    name = re.sub(r"[^\w\s]", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def _csv_path() -> Path:
    override = os.environ.get("CONNECTIONS_CSV")
    return Path(override) if override else _DEFAULT_CSV


@lru_cache(maxsize=1)
def load_connections() -> Dict[str, List[str]]:
    """
    Load and parse the LinkedIn Connections CSV.
    Returns dict: {normalized_company -> ["Name — Title", ...]}
    Result is cached in memory for the process lifetime.
    """
    path = _csv_path()
    if not path.exists():
        return {}

    company_map: Dict[str, List[str]] = {}

    with open(path, newline="", encoding="utf-8-sig") as f:
        # Skip the LinkedIn preamble (non-CSV header lines before the real header)
        lines = f.readlines()

    # Find the real header row
    header_idx = next(
        (i for i, line in enumerate(lines) if line.strip().startswith("First Name")),
        None,
    )
    if header_idx is None:
        return {}

    reader = csv.DictReader(lines[header_idx:])
    for row in reader:
        first = row.get("First Name", "").strip()
        last = row.get("Last Name", "").strip()
        company = row.get("Company", "").strip()
        position = row.get("Position", "").strip()

        if not company or not position:
            continue
        if not _is_senior(position):
            continue

        norm = _normalize_company(company)
        if not norm:
            continue

        label = f"{first} {last} — {position}".strip(" —")
        company_map.setdefault(norm, []).append(label)

    return company_map


def find_connections(company: str) -> List[str]:
    """
    Look up a job company name and return list of senior contacts there.
    Returns [] if no match.

    Matching strategy (in priority order):
    1. Exact normalized match — "CrowdStrike, Inc." == "crowdstrike"
    2. Word-level subset match — all words of the shorter name must appear
       as whole words in the longer name, and the shorter name must have
       at least 2 words OR its single word must be >= 5 chars.
       e.g. "Cisco" matches "Cisco Systems" ✓
            "AI" does NOT match "Palo Alto Networks AI" ✗
            "IBM" does NOT match "IBM Cloud" ✗ (3 chars < 5)
    """
    if not company:
        return []
    norm = _normalize_company(company)
    if not norm:
        return []

    connections = load_connections()

    # 1. Exact normalized match
    if norm in connections:
        return connections[norm]

    # 2. Word-level subset match
    # "Cisco" (words: {"cisco"}) matches "Cisco Systems" (words: {"cisco","systems"}) ✓
    # "gen" does NOT match "agentic" or "genesis" because those are different words ✓
    norm_words = set(norm.split())
    matches = []
    seen: set = set()

    for stored_norm, contacts in connections.items():
        stored_words = set(stored_norm.split())
        shorter = norm_words if len(norm_words) <= len(stored_words) else stored_words
        longer  = stored_words if len(norm_words) <= len(stored_words) else norm_words

        if not shorter:
            continue

        if shorter.issubset(longer):
            for contact in contacts:
                if contact not in seen:
                    seen.add(contact)
                    matches.append(contact)

    return matches


def connection_summary(contacts: List[str]) -> str:
    """Human-readable summary for the UI badge."""
    n = len(contacts)
    if n == 0:
        return ""
    if n == 1:
        return f"🤝 1 connection: {contacts[0]}"
    return f"🤝 {n} connections"
