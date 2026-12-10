# Purpose: SMS payment reminders with consent check

**Owner:** Sachin (product + engineering)

## Problem
Consumers who are about to miss a payment often just forgot. A short SMS reminder a few days before the due date reduces late payments. We must only message people who have given SMS consent.

## Who it's for
Consumers with an upcoming payment who opted in to SMS.

## Success metric
On-time payment rate for reminded consumers up versus a holdout group. Zero messages sent without consent.

## Scope
- A daily job decides, for each consumer record, whether to send a reminder 3 days before the due date.
- Consent is looked up by **person**, not by loan or application. One person may have several loans.
- Every decision (sent or suppressed) is output with a reason.

## Non-goals
- Actually sending SMS through a carrier (we output the decisions).
- Collections, payment processing, new channels (email, voice).

## Interface contract (must be honoured exactly)
Command:
```
python -m app.reminder_job --consumers <consumers.json> --consents <consents.json> --today YYYY-MM-DD
```
- `consumers.json`: list of `{consumer_id, person_id, phone, account_number, due_date, amount_due}`.
- `consents.json`: object keyed by `person_id`: `{ "sms": true|false, "updated_at": "YYYY-MM-DD" }`.
- Output: one JSON object per line on stdout: `{"consumer_id": ..., "action": "sent"|"suppressed", "reason": ..., "message": <text or null>}`.
- Exit code 0 on success.

Sample data is in `data/`.
