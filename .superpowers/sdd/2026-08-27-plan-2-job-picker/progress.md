# SDD ledger — plan: docs/superpowers/plans/2026-08-27-plan-2-job-picker.md

MERGE_BASE: a10733e
Branch: feat/plan-2-job-picker

## Pre-flight scan

| Tasks | Shared files/interfaces | Finding |
|---|---|---|
| Task 1 → Tasks 2-4 | playwright package | Tasks 2-4 import playwright — Task 1 must complete first |
| Task 2 → Task 4 | search_linkedin() | Task 4 calls search_linkedin — signature must match |
| Task 3 → Task 4 | filter_jobs() | Task 4 calls filter_jobs — signature must match |
| Task 1 (Plan 1) → Task 3 | config.py | job_filter.py calls load_track, load_keywords — already built |
| Task 1 (Plan 1) → Task 3 | models.py | job_filter.py returns JobResult — already built |

Scan clean. Proceeding to Task 1.

## Task log

