# Constitution (org-wide rules every spec and every agent must follow)

These rules are the "paved path". Specs inherit them; reviewers check against them.

## Product and safety
1. **Never contact a consumer without valid consent.** If consent cannot be confirmed (missing, revoked, store unavailable), **fail closed**: do not send, record why.
2. **No sensitive data in messages or logs.** Never print full account numbers or full phone numbers. Mask to last 4.
3. **Idempotent jobs.** Running a job twice for the same day must not send duplicate messages.
4. Every decision (send or suppress) is recorded with a reason, so it can be audited.

## Engineering
5. Python 3.11+, **standard library only** in `app/` (pytest is the only dev dependency).
6. Code lives in the `app/` package. Tests live in `tests/`.
7. Acceptance tests live in `tests/acceptance/`. They are written from the acceptance criteria at the spec stage and are **locked after spec approval**. Nobody downstream may edit them.
8. Every requirement has an ID (`REQ-001`...). Acceptance tests, tasks and code comments reference requirement IDs (traceability).
9. Small, readable functions. No dead code. No network calls.

## Specs
10. A spec states: purpose, success metric, non-goals, requirements (EARS style: "When <trigger>, the system shall <response>"), acceptance criteria (Given / When / Then), interface contract, error handling, non-functional requirements, observability, rollout, and a **risk tier**.
11. **Risk tiers:** A = money movement, credit decisions, regulated customer data. B = customer communication or customer data reads. C = internal tooling.
12. Open questions must be listed explicitly, never silently assumed.
