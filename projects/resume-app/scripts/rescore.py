#!/usr/bin/env python3
"""
rescore.py — Re-score jobs from an existing run without re-scraping.

Usage:
    python scripts/rescore.py                    # re-scores latest run
    python scripts/rescore.py data/runs/2026-09-03-2042.json

Reads jobs (with descriptions already stored), runs them through filter_jobs(),
writes a new run file and updates tracked_jobs.json so the UI picks it up.
"""

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

# ── project root on sys.path ────────────────────────────────────────────────
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from dotenv import load_dotenv
load_dotenv()


async def main():
    from src.job_filter import filter_jobs
    from src.logger import logger

    # ── pick source run ──────────────────────────────────────────────────────
    runs_dir = ROOT / "data" / "runs"
    if len(sys.argv) > 1:
        src_path = Path(sys.argv[1])
    else:
        src_path = sorted(runs_dir.glob("*.json"))[-1]

    print(f"Source run: {src_path.name}")
    with open(src_path) as f:
        src = json.load(f)

    jobs = src.get("jobs", [])
    print(f"Jobs loaded: {len(jobs)} ({sum(1 for j in jobs if j.get('description','').strip())} with description)")

    # ── build raw_jobs list filter_jobs expects ──────────────────────────────
    # filter_jobs expects plain dicts with: title, company, location,
    # posted_date, url, description, company_size, previously_shown
    raw_jobs = []
    for j in jobs:
        raw_jobs.append({
            "title":           j.get("title", ""),
            "company":         j.get("company", ""),
            "location":        j.get("location", ""),
            "posted_date":     j.get("posted_date", ""),
            "url":             j.get("url", ""),
            "description":     j.get("description", ""),
            "company_size":    j.get("company_size", ""),
            "previously_shown": j.get("previously_shown", False),
        })

    # ── group by track (combined runs use track="all") ───────────────────────
    from collections import defaultdict
    by_track = defaultdict(list)
    for raw, orig in zip(raw_jobs, jobs):
        t = orig.get("track", "generic-saas")
        if t in ("all", "", None):
            t = "generic-saas"   # fallback to a real track config
        by_track[t].append(raw)

    valid_tracks = {"generic-saas", "data-ai", "identity-security"}
    all_kept, all_skipped = [], []

    for track_name, batch in by_track.items():
        if track_name not in valid_tracks:
            track_name = "generic-saas"
        print(f"  Scoring {len(batch):3d} jobs  (track={track_name}) …")
        result = await filter_jobs(batch, track_name, max_concurrent=5)
        all_kept.extend(result.kept)
        all_skipped.extend(result.skipped)

    # Re-sort: location bucket → relevance → connection tiebreaker
    all_kept.sort(
        key=lambda j: (
            -(j.location_priority if j.location_priority else 99),
            j.profile_score if j.profile_score else j.fit_score,
            1 if j.has_connection else 0,
        ),
        reverse=True,
    )

    kept    = all_kept
    skipped = all_skipped
    print(f"\nDone — kept={len(kept)}, skipped={len(skipped)}")

    # ── score distribution ───────────────────────────────────────────────────
    from collections import Counter
    fit_dist     = Counter(j.fit_score     for j in kept)
    profile_dist = Counter(j.profile_score for j in kept)
    print(f"fit_score distribution:     {dict(sorted(fit_dist.items()))}")
    print(f"profile_score distribution: {dict(sorted(profile_dist.items()))}")

    # ── overwrite source run file (keeps it as "latest" in the UI) ──────────
    out_path = src_path

    def job_to_dict(j):
        return {
            "title":             j.title,
            "company":           j.company,
            "location":          j.location,
            "posted_date":       j.posted_date,
            "fit_score":         j.fit_score,
            "gaps":              j.gaps,
            "url":               j.url,
            "track":             j.track,
            "description":       j.description,
            "score_rationale":   j.score_rationale,
            "profile_score":     j.profile_score,
            "profile_rationale": j.profile_rationale,
            "previously_shown":  j.previously_shown,
            "company_size":      j.company_size,
            "industry_priority": j.industry_priority,
            "industry_label":    j.industry_label,
            "location_priority": j.location_priority,
            "location_label":    j.location_label,
            "has_connection":    j.has_connection,
            "connection_contacts": j.connection_contacts,
        }

    def skip_to_dict(s):
        return {"title": s.title, "company": s.company, "url": s.url,
                "reason": s.reason, "track": s.track}

    out_data = {
        "run_id":       src.get("run_id", src_path.stem),
        "track":        track_name,
        "triggered_by": "rescore",
        "started_at":   src.get("started_at", datetime.now().isoformat()),
        "completed_at": datetime.now().isoformat(),
        "jobs":         [job_to_dict(j) for j in kept],
        "skipped":      [skip_to_dict(s) for s in skipped],
    }

    with open(out_path, "w") as f:
        json.dump(out_data, f, indent=2)
    print(f"\nRun file updated in place: {out_path.name}")

    # ── update tracked_jobs.json so the UI shows the fresh results ───────────
    tracked_path = ROOT / "data" / "tracked_jobs.json"
    with open(tracked_path, "w") as f:
        json.dump([job_to_dict(j) for j in kept], f, indent=2)
    print(f"tracked_jobs.json updated ({len(kept)} jobs)")
    print("\nRefresh the Streamlit UI to see new scores.")


if __name__ == "__main__":
    asyncio.run(main())
