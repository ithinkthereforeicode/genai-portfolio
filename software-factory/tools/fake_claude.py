#!/usr/bin/env python3
"""Simulated Claude Code for `factory.py run --dry-run`.

It accepts the same arguments the factory passes to `claude -p`, writes plausible artifacts and a
verdict, and prints a JSON result. It costs nothing and lets you see the whole pipeline, the
send-back loops and the dashboard before spending real Claude usage. It replays a realistic story:
  1. Spec review sends the first spec back (one person with two loans would get two texts).
  2. With --inject-fault, Watch finds the job crashes when the consent store is down: the spec never
     said what to do, so Watch sends it back to Specs; the spec adds a fail-closed rule; code is fixed.
"""
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
prompt = args[args.index("-p") + 1]
field = lambda k: re.search(rf"^{k}: (.+)$", prompt, re.M).group(1).strip()
stage, fdir, run_dir, vpath = field("STAGE"), ROOT / field("FEATURE_DIR"), ROOT / field("RUN_DIR"), ROOT / field("VERDICT_PATH")
state_file = run_dir / "fake_state.json"
state = json.loads(state_file.read_text()) if state_file.exists() else {}
state[stage] = state.get(stage, 0) + 1
n = state[stage]
spec_v = state.get("specs", 0)


def verdict(status, reason, to=None):
    vpath.write_text(json.dumps({"status": status, "send_back_to": to, "reason": reason}))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


OUTAGE_RULE = "outage" in prompt.lower() or "consent store" in prompt.lower()

if stage == "specs":
    reqs = [
        "REQ-001 When a payment is due in exactly 3 days and the person has SMS consent, the system shall send one reminder.",
        "REQ-002 If consent is revoked or missing, the system shall not send and shall record the reason.",
        "REQ-003 The system shall mask account numbers to the last 4 digits in every message.",
    ]
    if n >= 2:
        reqs.append("REQ-004 When one person has several loans due the same day, the system shall send one reminder for that person.")
    if OUTAGE_RULE or state.get("outage"):
        state["outage"] = True
        reqs.append("REQ-005 If the consent store is unavailable, the system shall fail closed: send nothing, suppress all with reason consent_store_unavailable.")
    write(fdir / "spec.md", "# Spec: SMS payment reminders\n\nRisk tier: B (customer communication, reads customer data)\n\n## Requirements\n"
          + "\n".join(f"- {r}" for r in reqs) + f"\n\n## Change log\n- v{n}\n")
    write(fdir / "plan.md", "# Plan\n- app/reminder_job.py: load inputs, decide per consumer, print JSON lines.\n")
    write(fdir / "tasks.md", "# Tasks\n" + "\n".join(f"- [ ] {r.split()[0]}" for r in reqs) + "\n")
    write(fdir / "uat-scenarios.md", "# UAT\n1. Run the job on data/ for 2026-12-15. Expect C-1001 sent, C-1002 and C-1006 suppressed.\n")
    tests = '''import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]

def run(consents):
    p = subprocess.run([sys.executable, "-m", "app.reminder_job", "--consumers", str(ROOT / "data/consumers.json"),
                        "--consents", str(consents), "--today", "2026-12-15"], cwd=ROOT, capture_output=True, text=True)
    return p.returncode, [json.loads(l) for l in p.stdout.splitlines() if l.strip()]

def test_req001_sends_to_consented():
    rc, out = run(ROOT / "data/consents.json")
    assert any(o["consumer_id"] == "C-1001" and o["action"] == "sent" for o in out)

def test_req002_revoked_and_missing_suppressed():
    rc, out = run(ROOT / "data/consents.json")
    d = {o["consumer_id"]: o for o in out}
    assert d["C-1002"]["action"] == "suppressed" and d["C-1006"]["action"] == "suppressed"

def test_req003_masked():
    rc, out = run(ROOT / "data/consents.json")
    assert all("4400123412341001" not in (o["message"] or "") for o in out)
'''
    if n >= 2:
        tests += '''
def test_req004_one_message_per_person():
    rc, out = run(ROOT / "data/consents.json")
    assert sum(1 for o in out if o["action"] == "sent" and o["consumer_id"] in ("C-1001", "C-1004")) == 1
'''
    if state.get("outage"):
        tests += '''
def test_req005_fail_closed_when_store_down(tmp_path):
    rc, out = run(tmp_path / "missing.json")
    assert rc == 0 and out and all(o["action"] == "suppressed" for o in out)
'''
    write(ROOT / "tests/acceptance/test_sms_reminder.py", tests)
    verdict("pass", f"Spec v{n} written with {len(reqs)} requirements.")

elif stage == "spec_review":
    write(fdir / "review.md", f"# Review (attempt {n})\nSummary: SMS reminders, risk tier B.\n")
    if spec_v < 2:
        verdict("send_back", "Major: P-01 has two loans due the same day and would get two texts. Add a one-reminder-per-person rule.", "specs")
    else:
        verdict("pass", "No blockers. Minor: confirm message wording with compliance.")

elif stage == "code":
    fail_closed = bool(state.get("outage"))
    load = ('''def load_consents(path):
    try:
        with open(path) as f:
            return json.load(f), True
    except (OSError, json.JSONDecodeError):
        return {}, False  # REQ-005 fail closed
''' if fail_closed else '''def load_consents(path):
    with open(path) as f:
        return json.load(f), True
''')
    write(ROOT / "app/__init__.py", "")
    write(ROOT / "app/reminder_job.py", f'''"""SMS payment reminder job (generated by the coder agent)."""
import argparse
import json
from datetime import date

{load}

def decide(consumers, consents, store_ok, today):
    reminded = set()
    for c in consumers:
        days = (date.fromisoformat(c["due_date"]) - today).days
        consent = consents.get(c["person_id"])
        if days != 3:
            yield c, "suppressed", "not_in_reminder_window"
        elif not store_ok:
            yield c, "suppressed", "consent_store_unavailable"  # REQ-005
        elif not consent:
            yield c, "suppressed", "no_consent_record"  # REQ-002
        elif not consent.get("sms"):
            yield c, "suppressed", "consent_revoked"  # REQ-002
        elif c["person_id"] in reminded:
            yield c, "suppressed", "person_already_reminded"  # REQ-004
        else:
            reminded.add(c["person_id"])
            yield c, "sent", "due_in_3_days"  # REQ-001


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--consumers", required=True)
    ap.add_argument("--consents", required=True)
    ap.add_argument("--today", required=True)
    a = ap.parse_args()
    with open(a.consumers) as f:
        consumers = json.load(f)
    consents, ok = load_consents(a.consents)
    for c, action, reason in decide(consumers, consents, ok, date.fromisoformat(a.today)):
        msg = (f"Reminder: your payment of ${{c['amount_due']:.2f}} for account ending "
               f"{{c['account_number'][-4:]}} is due {{c['due_date']}}.") if action == "sent" else None  # REQ-003
        print(json.dumps({{"consumer_id": c["consumer_id"], "action": action, "reason": reason, "message": msg}}))


if __name__ == "__main__":
    main()
''')
    verdict("pass", "Implemented app/reminder_job.py; acceptance tests pass locally.")

elif stage == "test_eval":
    write(ROOT / "tests/unit/test_window.py", '''from datetime import date
from app.reminder_job import decide

def test_not_in_window():
    c = {"consumer_id": "X", "person_id": "P", "due_date": "2026-12-30"}
    assert list(decide([c], {"P": {"sms": True}}, True, date(2026, 12, 15)))[0][1] == "suppressed"
''')
    write(fdir / "test-report.md", "# Test report\n- Added boundary test for reminder window.\n")
    verdict("pass", "Edge cases covered; suite green.")

elif stage == "uat":
    write(fdir / "uat-report.md", "# UAT report\nScenario 1: pass.\n")
    verdict("pass", "All UAT scenarios pass and match the purpose.")

elif stage == "quality_security":
    write(fdir / "security-review.md", "# Security review\nNo high or medium findings. Masking verified.\n")
    verdict("pass", "No high/medium findings.")

elif stage == "deploy":
    write(fdir / "release.md", "# Release\nFlag sms_reminders at canary 10%. Roll back if any message sent without consent.\n")
    verdict("pass", "Release notes and rollback plan written.")

elif stage == "watch":
    obs = (run_dir / "watch-observations.md").read_text()
    fault = obs.split("FAULT INJECTION")[1] if "FAULT INJECTION" in obs else ""
    write(fdir / "watch-report.md", f"# Watch report (attempt {n})\n")
    if fault and ("Traceback" in fault or "exit code: 0" not in fault):
        state["outage"] = True
        verdict("send_back", "Under a consent store outage the job crashes. The spec never defined this case. "
                "Add a fail-closed rule for consent store outage: send nothing, record consent_store_unavailable.", "specs")
    else:
        verdict("pass", "Healthy. Fail-closed behaviour confirmed." if fault else "Healthy under normal conditions.")

state_file.write_text(json.dumps(state))
time.sleep(0.2)
print(json.dumps({"type": "result", "is_error": False, "num_turns": 3 + n, "total_cost_usd": 0.0,
                  "duration_ms": 200, "result": f"simulated {stage}"}))
