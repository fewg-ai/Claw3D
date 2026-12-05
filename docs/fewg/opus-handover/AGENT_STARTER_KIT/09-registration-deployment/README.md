# Agent registration and deployment

Durable FEWG agents are deployed through GitOps, not by hand-editing
the running VM.

## Add an agent

1. Add workspace files under `deployment/fewg/agents/<agent-id>/`:
   `AGENTS.md`, `IDENTITY.md`, `SOUL.md`, optionally `USER.md` and
   `MEMORY.md`. Avoid required behavior in `TOOLS.md`/`HEARTBEAT.md`.
2. Extend `deployment/fewg/scripts/seed-config.mjs`:
   - add the agent entry with `workspace`, `agentDir`, `identity`,
     `model`, and `tools`;
   - add exec approvals if shell access is needed;
   - copy workspace files from `/fewg-agents/<agent-id>`;
   - add cron jobs if scheduled.
3. Extend `deployment/fewg/scripts/deploy.sh` volume preparation if
   the agent needs new workspace/agentDir directories.
4. Add smoke assertions for the agent, company identity, cron job,
   and any required settings.
5. Open a PR. Required checks must pass. Merge to `main` triggers
   FEWG Deploy on the self-hosted `fewg-prod` runner.
6. Verify after deploy:
   - `docker ps` shows all containers healthy;
   - smoke tests pass;
   - OpenClaw CLI lists the agent;
   - the office shows the agent connected/idle;
   - a test chat or scheduled run produces the expected result.

## Runtime-only experiments

Gateway APIs such as `agents.create`, `agents.files.set`,
`config.patch`, and `cron.add` are useful for experiments, but
runtime-only changes can be overwritten or missed by the next seed.
Promote anything durable into the FEWG deployment package.
