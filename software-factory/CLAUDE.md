# Software factory (project rules for Claude Code)

This repo is a mini software factory. `factory.py` runs eight stages, each a Claude Code agent from `.claude/agents/`.
- Always follow `constitution.md`.
- Never edit `tests/acceptance/` after the spec is approved; those tests are locked.
- Each agent writes its verdict JSON to the path it is given, last.
- Keep `app/` standard library only.
