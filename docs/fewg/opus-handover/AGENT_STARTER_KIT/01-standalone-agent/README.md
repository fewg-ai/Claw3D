# Standalone agent example

This is a FEWG GitOps-style standalone agent. It is not deployed by
copying files into a running container; durable agents are seeded
from the FEWG deployment package during a reviewed deploy.

Files in this folder:

- `IDENTITY.md`, `AGENTS.md`, `SOUL.md`, `USER.md`: workspace files
  copied to `/home/node/.openclaw/workspace-researcher` by the seed.
- `seed-entry.js`: the `agents.entries.researcher` object shape used
  by `deployment/fewg/scripts/seed-config.mjs`.
- `exec-approvals.json`: narrow approval example for the source-check
  Python script.

Do not put required behavior in `TOOLS.md` or `HEARTBEAT.md` on FEWG:
OpenClaw 2026.12.2 rejects those names through `agents.files`, and the
FEWG Studio proxy no-ops writes for them.
