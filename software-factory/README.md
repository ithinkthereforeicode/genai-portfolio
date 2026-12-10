# Software factory: spec-driven, agentic delivery

A small, working version of an agentic software factory. A person writes the **purpose**; eight Claude Code agents, each with one job, turn it into a spec, code, tests and a release; a person approves at the gates that matter; production findings flow back into the spec. Every stage run is measured.

```
Purpose (you)
 → Specs → Spec review → [HUMAN GATE] → Code → Test & eval → UAT → Quality & security → Deploy → Watch
     ↑__________ send-backs: any stage can return work to an earlier one with a reason __________|
```

| Stage | Agent | Produces | Exit check by the factory |
|---|---|---|---|
| Specs | spec-writer | spec.md, plan.md, tasks.md, uat-scenarios.md, acceptance tests | required files exist |
| Spec review | spec-reviewer | review.md | **human approves**; acceptance tests then **locked** (read-only + hash) |
| Code | coder | app/ | acceptance tests pass; tamper check on locked tests |
| Test & eval | tester | tests/unit/, test-report.md | full suite passes; tamper check |
| UAT | uat-tester | uat-report.md | scenarios match the purpose |
| Quality & security | security-reviewer | security-review.md | semgrep / bandit / gitleaks output reviewed (separation of duties) |
| Deploy | deployer | release.md | **human gate for risk tier A**; release copied, feature flag at canary % |
| Watch | watcher | watch-report.md | smoke run + optional fault injection; unsafe behaviour goes back to Specs |

Guardrails: loop caps per stage with escalation to a human, a total loop budget, locked acceptance tests, deny rules for the coder, a constitution every spec inherits, and risk tiers that decide the gates.

## Quick start

```bash
pip install pytest                     # only dependency
python factory.py run purpose/001-sms-reminder.md --dry-run --auto-approve --inject-fault   # free simulation
python factory.py report               # open metrics/dashboard.html

python factory.py reset                # clear generated files
python factory.py run purpose/001-sms-reminder.md --inject-fault                            # real run with Claude Code
```

Requires Claude Code (`claude`) logged in. Optional scanners: `pip install bandit semgrep`, `brew install gitleaks`.

## What it measures (`metrics/runs.csv`)

Per stage run: attempt, pass or send-back (and to where), reason, agent turns, duration, cost, model, and human wait time at gates. `python factory.py report` turns this into first-pass yield, send-back counts per loop, cost per stage and total human wait.

## Experiments

See [EXPERIMENTS.md](EXPERIMENTS.md): spec quality vs loops, shifting UAT left, model tiering, guardrail tampering, and fault injection.

## Files

- `constitution.md`: org-wide rules every spec and agent follows (consent fail-closed, masking, idempotency, risk tiers).
- `purpose/`: inputs written by a person. `001` is detailed; `002` is deliberately vague.
- `.claude/agents/`: one agent per stage. Also usable interactively in Claude Code as subagents.
- `factory.json`: models per stage, loop caps, gates, canary percent.
- `tools/fake_claude.py`: free simulator used by `--dry-run`.
