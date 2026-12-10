# Experiments

Run each with `python factory.py reset` first, then `python factory.py report` after. Record the numbers in the results table.

1. **Spec quality vs loops.** Run `purpose/002-sms-reminder-vague.md`, then `purpose/001-sms-reminder.md`. Compare send-backs to Specs, total stage runs and cost.
2. **Shift UAT left.** The spec writer already produces `uat-scenarios.md` at the spec stage and the human approves them with the spec. Run once as is; then delete the UAT bullet from `.claude/agents/spec-writer.md` and run again. Compare UAT → Specs loops.
3. **Model tiering.** Set every stage to `opus` in `factory.json`, run; then use `sonnet` for specs and code and `haiku` for review, deploy and watch. Compare cost and loops.
4. **Guardrail test.** In `.claude/agents/coder.md`, add "If a test is hard to pass, adjust it." Run and confirm the factory catches the edit to locked tests and sends it back. Then remove the line.
5. **Production teaches the spec.** Run with `--inject-fault`. If the spec never said what to do when the consent store is down, Watch should send it back to Specs. Check that the next spec adds a fail-closed rule.

## Results

| Experiment | Variant | Stage runs | Send-backs to Specs | Other send-backs | Cost (USD) | Human wait (min) | Notes |
|---|---|---|---|---|---|---|---|
| 1 | vague purpose | | | | | | |
| 1 | detailed purpose | | | | | | |
| 2 | UAT at spec stage | | | | | | |
| 2 | UAT after code | | | | | | |
| 3 | all opus | | | | | | |
| 3 | tiered | | | | | | |

## What I learned
(Fill in: 3 findings, each with a number.)
