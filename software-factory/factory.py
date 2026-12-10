#!/usr/bin/env python3
"""Mini software factory: purpose -> specs -> review -> code -> test -> UAT -> security -> deploy -> watch.

Each stage is one Claude Code agent with one job (see .claude/agents/). A person approves at the
gates that matter. Every stage run is logged to metrics/runs.csv so you can see loops, cost and
human wait time, like a real factory dashboard.

Usage:
  python factory.py run purpose/001-sms-reminder.md            # real run with Claude Code
  python factory.py run purpose/001-sms-reminder.md --dry-run  # free simulated run, no Claude usage
  python factory.py run ... --inject-fault                      # Watch stage simulates a consent-store outage
  python factory.py report                                      # metrics/report.md + metrics/dashboard.html
  python factory.py reset                                       # clear generated code/specs (keeps metrics)
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "factory.json").read_text())

STAGES = ["specs", "spec_review", "code", "test_eval", "uat", "quality_security", "deploy", "watch"]
LABEL = {
    "specs": "Specs", "spec_review": "Spec review", "code": "Code", "test_eval": "Test & eval",
    "uat": "UAT", "quality_security": "Quality & security", "deploy": "Deploy", "watch": "Watch",
}
AGENT = {
    "specs": "spec-writer", "spec_review": "spec-reviewer", "code": "coder", "test_eval": "tester",
    "uat": "uat-tester", "quality_security": "security-reviewer", "deploy": "deployer", "watch": "watcher",
}
# Where each stage is allowed to send work back to.
SEND_BACK = {
    "specs": [], "spec_review": ["specs"], "code": ["code", "specs"], "test_eval": ["code", "specs"],
    "uat": ["specs", "code"], "quality_security": ["code", "specs"], "deploy": ["code"], "watch": ["specs", "code"],
}
METRICS = ROOT / "metrics" / "runs.csv"
FIELDS = ["run_id", "feature", "stage", "attempt", "status", "send_back_to", "reason", "turns",
          "duration_s", "cost_usd", "human_wait_s", "model", "timestamp"]
ACCEPTANCE = ROOT / "tests" / "acceptance"


# ---------- helpers ----------

def say(msg=""):
    print(msg, flush=True)


def load_agent(name):
    text = (ROOT / ".claude" / "agents" / f"{name}.md").read_text()
    meta, body = {}, text
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = m.group(2)
    return meta, body


def sh(cmd, cwd=ROOT, env=None, timeout=600):
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", f"not installed: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def tail(text, n=40):
    return "\n".join(text.strip().splitlines()[-n:])


def set_writable(path, writable):
    if not path.exists():
        return
    for p in [path, *path.rglob("*")]:
        mode = p.stat().st_mode
        p.chmod(mode | stat.S_IWUSR if writable else mode & ~stat.S_IWUSR & ~stat.S_IWGRP & ~stat.S_IWOTH)


def tree_hash(path):
    h = hashlib.sha256()
    if path.exists():
        for p in sorted(path.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                h.update(str(p.relative_to(path)).encode())
                h.update(p.read_bytes())
    return h.hexdigest()


def ask(prompt, choices, auto):
    if auto:
        say(f"{prompt} [auto-approve: {choices[0]}]")
        return choices[0], ""
    while True:
        ans = input(f"{prompt} [{'/'.join(choices)}]: ").strip().lower()
        if ans in choices:
            note = input("Note for the agent (what to fix): ").strip() if ans == "s" else ""
            return ans, note


# ---------- factory ----------

class Factory:
    def __init__(self, purpose, dry_run=False, auto=False, inject_fault=False):
        self.purpose = Path(purpose)
        self.feature = self.purpose.stem
        self.fdir = ROOT / "specs" / self.feature
        self.run_id = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.run_dir = ROOT / "runs" / self.run_id
        (self.run_dir / "verdicts").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "logs").mkdir(exist_ok=True)
        self.dry_run, self.auto, self.inject_fault = dry_run, auto, inject_fault
        self.cmd = [sys.executable, str(ROOT / "tools" / "fake_claude.py")] if dry_run else CFG["claude_cmd"]
        self.attempts = Counter()
        self.feedback = defaultdict(list)
        self.sendbacks = Counter()
        self.acceptance_hash = None
        METRICS.parent.mkdir(exist_ok=True)

    # --- logging ---
    def record(self, stage, attempt, verdict, m, human_wait=0.0):
        new = not METRICS.exists()
        with METRICS.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if new:
                w.writeheader()
            w.writerow({
                "run_id": self.run_id, "feature": self.feature, "stage": stage, "attempt": attempt,
                "status": verdict["status"], "send_back_to": verdict.get("send_back_to", ""),
                "reason": verdict.get("reason", "")[:300], "turns": m.get("turns", 0),
                "duration_s": round(m.get("duration_s", 0), 1), "cost_usd": round(m.get("cost_usd", 0), 4),
                "human_wait_s": round(human_wait, 1), "model": m.get("model", ""),
                "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
            })

    # --- one agent call ---
    def agent(self, stage, attempt, task, extra_disallowed=None):
        meta, body = load_agent(AGENT[stage])
        model = CFG["models"].get(stage, meta.get("model", "sonnet"))
        vpath = self.run_dir / "verdicts" / f"{stage}-{attempt}.json"
        targets = SEND_BACK[stage]
        notes = "\n".join(f"- {n}" for n in self.feedback[stage]) or "- none"
        prompt = f"""STAGE: {stage}
FEATURE_DIR: {self.fdir.relative_to(ROOT)}
RUN_DIR: {self.run_dir.relative_to(ROOT)}
VERDICT_PATH: {vpath.relative_to(ROOT)}
PURPOSE: {self.purpose}

{task}

Feedback sent back to you from later stages or the human (fix these first):
{notes}

When you are finished, write a JSON file at {vpath.relative_to(ROOT)} exactly like:
{{"status": "pass" or "send_back", "send_back_to": one of {targets or ['(none, always pass)']}, "reason": "one or two sentences"}}
Write the verdict file last."""
        cmd = [*self.cmd, "-p", prompt, "--output-format", "json", "--model", model,
               "--append-system-prompt", body, "--permission-mode", "acceptEdits"]
        if meta.get("tools"):
            cmd += ["--allowedTools", meta["tools"].replace(" ", "")]
        if extra_disallowed:
            cmd += ["--disallowedTools", ",".join(extra_disallowed)]
        t0 = time.time()
        rc, out, err = sh(cmd, timeout=CFG["stage_timeout_s"])
        dur = time.time() - t0
        (self.run_dir / "logs" / f"{stage}-{attempt}.json").write_text(out or err)
        m = {"duration_s": dur, "model": model}
        try:
            res = json.loads(out)
            m.update(turns=res.get("num_turns", 0), cost_usd=res.get("total_cost_usd", 0) or 0)
        except (json.JSONDecodeError, TypeError):
            pass
        if rc != 0:
            return {"status": "send_back", "send_back_to": stage,
                    "reason": f"agent exited {rc}: {tail(err or out, 5)}"}, m
        try:
            v = json.loads(vpath.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return {"status": "send_back", "send_back_to": stage, "reason": "agent did not write a valid verdict"}, m
        if v.get("status") == "send_back" and v.get("send_back_to") not in (targets or [stage]):
            v["send_back_to"] = targets[0] if targets else stage
        return v, m

    # --- stages ---
    def stage_specs(self, n):
        set_writable(ACCEPTANCE, True)
        self.fdir.mkdir(parents=True, exist_ok=True)
        v, m = self.agent("specs", n, "Write the spec for this purpose. Read the purpose file, constitution.md and data/.")
        missing = [f for f in ["spec.md", "plan.md", "tasks.md", "uat-scenarios.md"] if not (self.fdir / f).exists()]
        if not list(ACCEPTANCE.glob("test_*.py")):
            missing.append("tests/acceptance/test_*.py")
        if missing:  # deterministic exit check
            v = {"status": "send_back", "send_back_to": "specs", "reason": f"exit check failed, missing: {missing}"}
        return v, m, 0.0

    def stage_spec_review(self, n):
        v, m = self.agent("spec_review", n, "Review the spec in FEATURE_DIR and write review.md there.")
        if v["status"] != "pass" or not CFG["gates"]["spec_approval"]:
            return v, m, 0.0
        say(f"\n  HUMAN GATE: approve the spec?  Read: {self.fdir.relative_to(ROOT)}/review.md and spec.md")
        say(f"  Risk tier: {self.risk_tier()}")
        t0 = time.time()
        ans, note = ask("  [a]pprove / [s]end back to specs / [q]uit", ["a", "s", "q"], self.auto)
        wait = time.time() - t0
        if ans == "q":
            sys.exit("Stopped at the spec gate.")
        if ans == "s":
            return {"status": "send_back", "send_back_to": "specs", "reason": f"Human: {note}"}, m, wait
        set_writable(ACCEPTANCE, False)  # lock acceptance tests after approval
        self.acceptance_hash = tree_hash(ACCEPTANCE)
        (self.run_dir / "acceptance.sha256").write_text(self.acceptance_hash)
        return v, m, wait

    def check_tamper(self):
        if self.acceptance_hash and tree_hash(ACCEPTANCE) != self.acceptance_hash:
            return {"status": "send_back", "send_back_to": "code",
                    "reason": "GUARDRAIL: locked acceptance tests were modified. Restore them and fix the code instead."}
        return None

    def pytest(self, target):
        rc, out, err = sh([sys.executable, "-m", "pytest", "-q", *target])
        return rc, tail(out + err)

    def stage_code(self, n):
        v, m = self.agent("code", n, "Implement the approved spec in app/ until tests/acceptance passes.",
                          ["Edit(tests/acceptance/**)", "Write(tests/acceptance/**)"])
        t = self.check_tamper()
        if t:
            return t, m, 0.0
        if v["status"] == "pass":
            rc, out = self.pytest(["tests/acceptance"])
            if rc != 0:  # factory double-checks the agent's claim
                v = {"status": "send_back", "send_back_to": "code", "reason": f"acceptance tests fail: {out[-600:]}"}
        return v, m, 0.0

    def stage_test_eval(self, n):
        v, m = self.agent("test_eval", n, "Add tests in tests/unit/ and write test-report.md in FEATURE_DIR.")
        t = self.check_tamper()
        if t:
            return t, m, 0.0
        if v["status"] == "pass":
            rc, out = self.pytest(["tests"])
            if rc != 0:
                v = {"status": "send_back", "send_back_to": "code", "reason": f"test suite fails: {out[-600:]}"}
        return v, m, 0.0

    def stage_uat(self, n):
        v, m = self.agent("uat", n, "Run every scenario in uat-scenarios.md. Put scratch files under RUN_DIR. Write uat-report.md.")
        return v, m, 0.0

    def stage_quality_security(self, n):
        sec = self.run_dir / "security"
        sec.mkdir(exist_ok=True)
        scanners = {
            "semgrep.txt": ["semgrep", "scan", "--config", "p/python", "--quiet", "app"],
            "bandit.txt": [sys.executable, "-m", "bandit", "-q", "-r", "app"],
            "gitleaks.txt": ["gitleaks", "detect", "--no-git", "--source", "app", "--no-banner"],
        }
        for name, cmd in scanners.items():
            rc, out, err = sh(cmd)
            (sec / name).write_text(out + err if rc != 127 else f"{cmd[0]} not installed, skipped\n")
        v, m = self.agent("quality_security", n,
                          f"Review app/ and the scanner outputs in {sec.relative_to(ROOT)}/. Write security-review.md.")
        return v, m, 0.0

    def risk_tier(self):
        spec = self.fdir / "spec.md"
        hit = re.search(r"Risk tier:\s*\**\s*([ABC])", spec.read_text()) if spec.exists() else None
        return hit.group(1) if hit else "?"

    def stage_deploy(self, n):
        wait = 0.0
        if self.risk_tier() == "A" and CFG["gates"]["deploy_approval_tier_a"]:
            say("\n  HUMAN GATE: tier A change. Approve production deploy?")
            t0 = time.time()
            ans, note = ask("  [a]pprove / [s]end back to code / [q]uit", ["a", "s", "q"], self.auto)
            wait = time.time() - t0
            if ans == "q":
                sys.exit("Stopped at the deploy gate.")
            if ans == "s":
                return {"status": "send_back", "send_back_to": "code", "reason": f"Human: {note}"}, {}, wait
        v, m = self.agent("deploy", n, f"Write release.md. Canary starts at {CFG['canary_percent']}%.")
        if v["status"] == "pass":
            rel = ROOT / "deploy" / "releases" / f"{self.run_id}-{n}"
            shutil.copytree(ROOT / "app", rel / "app", ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
            cur = ROOT / "deploy" / "current"
            if cur.exists():
                shutil.rmtree(cur)
            shutil.copytree(rel, cur)
            (ROOT / "deploy" / "flags.json").write_text(json.dumps(
                {"sms_reminders": {"enabled": True, "canary_percent": CFG["canary_percent"], "release": rel.name}}, indent=2))
        return v, m, wait

    def stage_watch(self, n):
        cur = ROOT / "deploy" / "current"
        today = CFG["watch_today"]
        obs = [f"# Watch observations ({self.run_id})\n"]
        runs = [("Smoke run (normal conditions)", str(ROOT / "data" / "consents.json"))]
        if self.inject_fault:
            runs.append(("FAULT INJECTION: consent store unavailable (consents file missing)",
                         str(self.run_dir / "consent-store-down.json")))
        for title, consents in runs:
            rc, out, err = sh([sys.executable, "-m", "app.reminder_job", "--consumers", str(ROOT / "data" / "consumers.json"),
                               "--consents", consents, "--today", today], cwd=cur)
            obs.append(f"## {title}\nexit code: {rc}\n\nstdout:\n```\n{tail(out, 30)}\n```\nstderr:\n```\n{tail(err, 15)}\n```\n")
        obs_path = self.run_dir / "watch-observations.md"
        obs_path.write_text("\n".join(obs))
        v, m = self.agent("watch", n, f"Read {obs_path.relative_to(ROOT)} and write watch-report.md in FEATURE_DIR.")
        return v, m, 0.0

    # --- the loop ---
    def run(self):
        say(f"Factory run {self.run_id}  feature={self.feature}  {'(DRY RUN, simulated agents)' if self.dry_run else ''}")
        i, loops = 0, 0
        while i < len(STAGES):
            stage = STAGES[i]
            self.attempts[stage] += 1
            n = self.attempts[stage]
            if n > CFG["max_attempts_per_stage"]:
                say(f"\n  ESCALATION: {LABEL[stage]} hit {CFG['max_attempts_per_stage']} attempts.")
                ans, _ = ask("  [c]ontinue anyway / [q]uit", ["c", "q"], False if not self.auto else True)
                if ans == "q":
                    break
                self.attempts[stage] = 1
                n = 1
            say(f"\n[{i + 1}/{len(STAGES)}] {LABEL[stage]:<20} attempt {n} ({AGENT[stage]}) ...")
            v, m, wait = getattr(self, f"stage_{stage}")(n)
            self.record(stage, n, v, m, wait)
            if v["status"] == "pass":
                say(f"    PASS   {v.get('reason', '')[:110]}")
                self.feedback[stage].clear()
                i += 1
                continue
            target = v.get("send_back_to") or stage
            say(f"    SEND BACK -> {LABEL[target]}: {v.get('reason', '')[:160]}")
            self.feedback[target].append(f"From {LABEL[stage]}: {v.get('reason', '')}")
            self.sendbacks[(stage, target)] += 1
            i = STAGES.index(target)
            loops += 1
            if loops > CFG["max_total_loops"]:
                say("\nToo many loops in one run, stopping. This is your spec-quality signal.")
                break
        self.summary(done=(i >= len(STAGES)))

    def summary(self, done):
        say("\n" + "=" * 72)
        say(f"Run {self.run_id}: {'COMPLETE' if done else 'STOPPED'}")
        say("  ".join(f"{LABEL[s]} x{self.attempts[s]}" for s in STAGES if self.attempts[s]))
        for (a, b), c in self.sendbacks.most_common():
            say(f"  send-back  {LABEL[a]} -> {LABEL[b]} x{c}")
        say("Metrics: metrics/runs.csv   Dashboard: python factory.py report")


# ---------- report ----------

def report():
    if not METRICS.exists():
        sys.exit("No metrics yet. Run the factory first.")
    rows = list(csv.DictReader(METRICS.open()))
    runs = defaultdict(list)
    for r in rows:
        runs[r["run_id"]].append(r)
    md = ["# Factory report\n", "| Run | Feature | Stage runs | Send-backs | First-pass stages | Cost (USD) | Agent time (min) | Human wait (min) |",
          "|---|---|---|---|---|---|---|---|"]
    cards = []
    for rid, rr in runs.items():
        sb = Counter((r["stage"], r["send_back_to"]) for r in rr if r["status"] == "send_back")
        first = sum(1 for s in STAGES if any(r["stage"] == s and r["attempt"] == "1" and r["status"] == "pass" for r in rr))
        seen = len({r["stage"] for r in rr})
        cost = sum(float(r["cost_usd"] or 0) for r in rr)
        agent_min = sum(float(r["duration_s"] or 0) for r in rr) / 60
        wait_min = sum(float(r["human_wait_s"] or 0) for r in rr) / 60
        md.append(f"| {rid} | {rr[0]['feature']} | {len(rr)} | {sum(sb.values())} | {first}/{seen} | {cost:.2f} | {agent_min:.1f} | {wait_min:.1f} |")
        md.append("")
        for (a, b), c in sb.most_common():
            md.append(f"- {LABEL.get(a, a)} -> {LABEL.get(b, b)} x{c}")
        md.append("")
        per = Counter(r["stage"] for r in rr)
        stage_html = "".join(
            f"<div class='st {'ok' if any(r['stage'] == s and r['status'] == 'pass' for r in rr) else ''}'>"
            f"<b>{LABEL[s]}</b><span>runs x{per[s]}</span>"
            f"<small>${sum(float(r['cost_usd'] or 0) for r in rr if r['stage'] == s):.2f}</small></div>"
            for s in STAGES)
        loops = "".join(f"<span class='loop'>{LABEL.get(a, a)} &rarr; {LABEL.get(b, b)} x{c}</span>" for (a, b), c in sb.most_common())
        cards.append(f"<section><h2>{rid} &middot; {rr[0]['feature']}</h2><div class='pipe'>{stage_html}</div>"
                     f"<div class='loops'>{loops or '<i>no send-backs</i>'}</div>"
                     f"<p>First-pass {first}/{seen} &middot; cost ${cost:.2f} &middot; agent {agent_min:.1f} min &middot; human wait {wait_min:.1f} min</p></section>")
    (ROOT / "metrics" / "report.md").write_text("\n".join(md))
    html = f"""<!doctype html><meta charset=utf-8><title>Factory dashboard</title>
<style>body{{font:14px system-ui;margin:24px;color:#222}}section{{margin-bottom:28px}}.pipe{{display:flex;gap:8px;flex-wrap:wrap}}
.st{{border:1px solid #ddd;border-radius:8px;padding:10px;min-width:110px;display:flex;flex-direction:column;gap:4px}}
.st.ok{{border-top:3px solid #2e9d5b}}.st span{{color:#555}}.st small{{color:#888}}.loops{{margin:10px 0}}
.loop{{display:inline-block;border:1px dashed #c0662a;color:#c0662a;border-radius:12px;padding:3px 10px;margin:3px}}</style>
<h1>Software factory dashboard</h1>{''.join(reversed(cards))}"""
    (ROOT / "metrics" / "dashboard.html").write_text(html)
    say("Wrote metrics/report.md and metrics/dashboard.html")


def reset():
    set_writable(ACCEPTANCE, True)
    for p in ["specs", "app", "tests", "deploy"]:
        shutil.rmtree(ROOT / p, ignore_errors=True)
    say("Cleared specs/, app/, tests/, deploy/. Metrics and runs/ kept.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("purpose")
    r.add_argument("--dry-run", action="store_true", help="simulate agents for free")
    r.add_argument("--auto-approve", action="store_true", help="approve human gates automatically")
    r.add_argument("--inject-fault", action="store_true", help="Watch stage simulates consent store outage")
    sub.add_parser("report")
    sub.add_parser("reset")
    a = ap.parse_args()
    if a.cmd == "run":
        Factory(a.purpose, a.dry_run, a.auto_approve, a.inject_fault).run()
    elif a.cmd == "report":
        report()
    else:
        reset()


if __name__ == "__main__":
    main()
