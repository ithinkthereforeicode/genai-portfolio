# src/job_classifier.py
"""
job_classifier.py — Rule-based industry and location classification.
No LLM call — fast keyword matching against JD text + location string.

Industry priorities (user-defined):
  1 = Cybersecurity
  2 = Identity
  3 = Data & AI
  4 = Generic Software / SaaS
  5 = Other

Location priorities (user-defined):
  1 = Bay Area
  2 = West Coast
  3 = America (US, remote)
"""

import re
from typing import Tuple


# ── Industry rules (checked in priority order, first match wins) ──────────────

_INDUSTRY_RULES = [
    (1, "Cybersecurity", [
        "cybersecurity", "cyber security", "security company", "security vendor",
        "security platform", "threat detection", "threat intelligence",
        "endpoint security", "network security", "cloud security",
        "application security", "zero trust", "firewall", "intrusion detection",
        "malware", "ransomware", "vulnerability management", "penetration testing",
        "siem", "soc platform", "xdr", "edr", "casb", "sase",
        "security operations", "devsecops", "appsec", "data loss prevention",
        "identity threat", "security posture", "attack surface",
        "crowdstrike", "sentinelone", "palo alto networks", "fortinet",
        "check point", "qualys", "tenable", "rapid7", "darktrace",
        "zscaler", "lacework", "orca security", "wiz.io", "snyk",
    ]),
    (2, "Identity", [
        "identity company", "identity platform", "identity provider",
        "identity management", "identity security", "identity governance",
        "access management", "iam company", "ciam", "workforce identity",
        "customer identity", "privileged access", "pam solution",
        "zero trust access", "ztna", "single sign-on company",
        "multi-factor authentication company", "directory services",
        "okta", "ping identity", "forgerock", "sailpoint", "saviynt",
        "cyberark", "beyond trust", "one identity", "stealthbits",
    ]),
    (3, "Data & AI", [
        "data platform", "data cloud", "analytics platform",
        "data infrastructure", "data warehouse", "lakehouse", "data lake",
        "business intelligence company", "bi platform",
        "ml platform", "mlops", "machine learning platform",
        "ai company", "artificial intelligence company", "llm company",
        "generative ai company", "foundation model", "observability platform",
        "data pipeline company", "data integration", "data quality",
        "snowflake", "databricks", "dbt labs", "fivetran", "confluent",
        "datadog", "splunk", "monte carlo", "great expectations",
        "hugging face", "scale ai", "weights & biases",
    ]),
    (4, "Software / SaaS", [
        "saas company", "b2b software", "enterprise software",
        "cloud company", "cloud-native", "developer platform",
        "devops platform", "productivity software", "collaboration platform",
        "erp company", "crm company", "hr software", "fintech",
        "proptech", "edtech", "healthtech", "legaltech",
    ]),
]

_INDUSTRY_OTHER = (5, "Other")


# ── Location rules (checked in priority order, first match wins) ───────────────

_BAY_AREA_SIGNALS = [
    "san francisco", "sf,", "sf bay", "bay area",
    "san jose", "oakland", "palo alto", "mountain view",
    "sunnyvale", "santa clara", "cupertino", "redwood city",
    "menlo park", "fremont", "berkeley", "emeryville",
    "south san francisco", "san mateo", "foster city",
    "burlingame", "walnut creek", "silicon valley",
    "south bay, ca",
]

_WEST_COAST_SIGNALS = [
    # Cities
    "seattle", "bellevue", "redmond", "kirkland", "tacoma",
    "los angeles", "l.a.", " la,", "west la", "santa monica",
    "el segundo", "manhattan beach", "culver city", "venice, ca",
    "san diego", "irvine", "anaheim", "long beach",
    "portland", "beaverton", "eugene",
    "sacramento", "fresno",
    "denver", "boulder", "fort collins", "colorado springs",
    "phoenix", "scottsdale", "tempe", "tucson",
    "las vegas", "henderson",
    "salt lake city", "provo",
    "boise",
    # States (for remote with state preference)
    "california", "washington state", "wa,", "oregon", "or,",
    "colorado", "nevada", "utah", "arizona", "idaho",
    # Time zone signals in JD
    "pacific time", "pacific timezone", "pst", "pdt", "pt zone",
    "west coast preferred", "west coast only",
]


def _normalise(text: str) -> str:
    return text.lower()


def classify_industry(jd: str, company: str = "") -> Tuple[int, str]:
    """
    Return (priority, label) for the job's industry.
    Checks combined JD + company name text against keyword rules.
    """
    haystack = _normalise(f"{company} {jd}")
    for priority, label, keywords in _INDUSTRY_RULES:
        for kw in keywords:
            if kw in haystack:
                return priority, label
    return _INDUSTRY_OTHER


def classify_location(location: str, jd: str = "") -> Tuple[int, str]:
    """
    Return (priority, label) for the job's location.
    Checks the location field first; for remote roles also scans the JD
    for city/state/timezone preferences.
    """
    loc_lower = _normalise(location)
    jd_lower = _normalise(jd)

    # For non-remote roles, location field is definitive
    is_remote = any(w in loc_lower for w in ["remote", "anywhere", "distributed"])

    # Check Bay Area (P1)
    for signal in _BAY_AREA_SIGNALS:
        if signal in loc_lower or (is_remote and signal in jd_lower):
            return 1, "Bay Area"

    # Check West Coast (P2)
    for signal in _WEST_COAST_SIGNALS:
        if signal in loc_lower or (is_remote and signal in jd_lower):
            return 2, "West Coast"

    # Anything US / remote = P3
    if any(w in loc_lower for w in ["united states", "usa", "us,", "u.s.", "remote", "anywhere"]):
        return 3, "US / Remote"

    # Non-US → still P3 but labelled
    return 3, "Other"


def classify_job(jd: str, company: str, location: str) -> dict:
    """
    Run both classifiers. Returns:
      {
        "industry_priority": int,   # 1–5
        "industry_label": str,      # e.g. "Cybersecurity"
        "location_priority": int,   # 1–3
        "location_label": str,      # e.g. "Bay Area"
      }
    """
    ind_p, ind_l = classify_industry(jd, company)
    loc_p, loc_l = classify_location(location, jd)
    return {
        "industry_priority": ind_p,
        "industry_label": ind_l,
        "location_priority": loc_p,
        "location_label": loc_l,
    }
