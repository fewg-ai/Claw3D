# FEWG Agent Development Guide

This guide tells Opus how to build agents, subagents, skills,
scripts, workers, and integrations for the FEWG Claw3D/OpenClaw
platform without re-inspecting the VM.

## Golden rules

1. Deterministic first. Use workers, cron command/script payloads,
   trigger gates, SQLite/JSON state, and narrow scripts before
   spending model tokens.
2. Agents are for judgment. Invoke an agent turn only for
   synthesis, ambiguity, exception handling, or human-facing
   explanation.
3. Durable means GitOps. Runtime-only gateway changes are
   experiments until promoted into the FEWG deployment package or
   department repo.
4. Default deny tools. Start from `tools.profile: minimal`; add
   only named tools and narrow exec approvals.
5. No required behavior in `TOOLS.md` or `HEARTBEAT.md`.
6. No secrets in Git, prompts, workspace files, images, or chat.
7. No Dhan credentials in agents. Dhan belongs behind
   `fewg-market-data`.
8. Verify the real action: chat reply, cron run history, script
   JSON, office visibility, usage fields, and smoke tests.

## Choose the right execution surface

| Need | Use | Token behavior |
| --- | --- | --- |
| Poll/check on schedule | Cron command payload or worker | Zero-token if deterministic |
| Quiet tick should skip work | Cron trigger script `fire: false` | Zero-token on quiet ticks |
| Run Python deterministically | Command payload `--command-argv` or worker | Zero-token |
| Headless JS checks/actions | Cron script payload | Zero-token only if tools avoid LLM-backed calls |
| Ask an agent to reason | Cron `--message` agentTurn or chat | Model-backed |
| Inject context into a session | `sessions_send mode: notify` | Zero-token until next turn |
| Supervisor delegates to workers | Separate agents + sessions_spawn if granted | Model-backed |
| Durable task queue | SQLite/JSON task store or worker service | Custom |
| Typed approval workflow | Lobster after owner approval | Blocked today |
| External agent protocol | A2A after owner approval | Blocked today |
| Tool server integration | MCP after config/probe | Documented, none configured |

## Create a durable agent

Use the starter kit:

- `AGENT_STARTER_KIT/01-standalone-agent/`
- `AGENT_STARTER_KIT/09-registration-deployment/register_agent.py`
- `AGENT_STARTER_KIT/09-registration-deployment/agent-spec.example.json`

Dry-run:

```bash
python3 AGENT_STARTER_KIT/09-registration-deployment/register_agent.py \
  --spec AGENT_STARTER_KIT/09-registration-deployment/agent-spec.example.json
```

Write GitOps files into a repo checkout:

```bash
python3 AGENT_STARTER_KIT/09-registration-deployment/register_agent.py \
  --spec AGENT_STARTER_KIT/09-registration-deployment/agent-spec.example.json \
  --write-gitops /path/to/Claw3D
```

Then extend `deployment/fewg/scripts/seed-config.mjs`, add smoke
assertions, open a PR, merge, deploy, and verify.

Agent spec conventions:

```json
{
  "id": "strike-picker-supervisor",
  "name": "strike-picker-supervisor",
  "department": "strike",
  "role": "Strike Picker Supervisor",
  "theme": "Fewg Strike Picker Supervisor",
  "model": {
    "primary": "openai/gpt-6-luna",
    "fallbacks": ["openai/gpt-5-mini", "openai/gpt-6-astra"]
  },
  "tools": { "alsoAllow": ["session_status"] },
  "skills": ["strike-source-check"],
  "execApprovals": []
}
```

Workspace files:

- `IDENTITY.md`: name, company Fewg, department, employment, role.
- `AGENTS.md`: operating rules, output format, escalation rules.
- `SOUL.md`: tone and boundaries.
- `USER.md`: stable user preferences.
- `MEMORY.md`: curated long-term memory; keep it small.
- `memory/YYYY-MM-DD.md`: daily evidence logs.
- `skills/<skillKey>/SKILL.md`: reusable skills.

## Supervisor and workers

OpenClaw subagents are platform-supported but not currently
granted to pop-amma under `minimal`. For department work, model
supervisor/workers as separate agents first:

- `strike-picker-supervisor`: decomposes work, routes tasks,
  collects results, escalates exceptions.
- `strike-market-checker`: deterministic source/market checks.
- `strike-risk-checker`: deterministic risk gates.

If native subagents are needed, grant only the supervisor
`sessions_spawn`, `sessions_yield`, and `subagents` through
`tools.alsoAllow` after review. Set subagent model/timeouts
explicitly. Remember: subagent runs consume model tokens.

For durable orchestration, persist task state:

```json
{
  "taskId": "strike-2026-12-05-001",
  "department": "strike",
  "status": "pending",
  "idempotencyKey": "strike-2026-12-05-001",
  "input": {},
  "result": null,
  "history": []
}
```

Agents read/write task state through narrow tools or APIs. Do not
use chat history as the task database.

## Skills

Create workspace skills under:

```text
<workspace>/skills/<skillKey>/
  SKILL.md
  scripts/
  examples/
```

`SKILL.md` frontmatter:

```md
---
name: strike-source-check
description: Check one source and return structured JSON evidence.
metadata: {"openclaw":{"skillKey":"strike-source-check","requires":{"bins":["python3"]}}}
---
```

Skill body must state:

- trigger/use case;
- exact command;
- input JSON schema/path;
- output JSON schema/path;
- validation rules;
- failure behavior;
- what the agent must not do.

Per-agent access: set `agents.entries.<id>.skills` or
`agents.list[].skills` after verifying gateway normalization.
Missing skills field means all allowed; `[]` means none; array
means allowlist.

Shared skills: promote to managed skills or `skills.load.extraDirs`
only with a reviewed seed/volume design. Department skill keys
should be prefixed, e.g. `strike-source-check`,
`risk-limit-check`, `shared-source-check`.

## Scripts

Script contract:

```bash
python3 skills/<skillKey>/scripts/run.py --input input.json --output output.json
```

Rules:

- Dependency-free Python/Node stdlib preferred.
- JSON in, JSON out. Exit non-zero on failure.
- Print the same JSON result to stdout for run-history capture.
- No credentials in argv. Use env/secret files through the
  approved service path.
- Set timeouts in cron/worker config.
- Include `modelCalls: 0` and `tokenUsage: 0` only when the script
  truly does not invoke OpenClaw/a model.

Exec approvals example:

```json
{
  "version": 1,
  "agents": {
    "strike-market-checker": {
      "security": "allowlist",
      "ask": "on-miss",
      "allowlist": [
        { "pattern": "python3 skills/strike-source-check/scripts/check_source.py *" }
      ]
    }
  }
}
```

## Scheduling

Agent-turn job (model-backed):

```bash
openclaw automations add \
  --name "researcher daily check" \
  --cron "0 9 * * *" \
  --tz "Asia/Kolkata" \
  --agent researcher \
  --message "Run the daily check and report in the format from AGENTS.md." \
  --session isolated \
  --json
```

Deterministic command job (zero-token path; create disabled first):

```bash
openclaw automations add \
  --name "researcher deterministic source check" \
  --cron "0 9 * * *" \
  --tz "Asia/Kolkata" \
  --agent researcher \
  --command-argv '["python3","skills/source-check/scripts/check_source.py","--input","skills/source-check/examples/input.json","--output","state/source-check-output.json"]' \
  --command-cwd "/home/node/.openclaw/workspace-researcher" \
  --timeout-seconds 60 \
  --no-deliver \
  --disabled \
  --json
```

Condition trigger:

```bash
openclaw automations add \
  --name "Disk threshold watcher" \
  --every 5m \
  --trigger-script ./trigger-disk.js \
  --message "Respond to the disk threshold event" \
  --session isolated
```

Trigger scripts are OpenClaw code-mode snippets. They return
`{ fire, message?, state? }`; they are not standalone Node modules.
Keep them read-only and put actions in the payload.

Verify zero-token runs from `cron runs`: no model/provider/usage
fields, no new token-bearing session, quiet trigger ticks produce
no payload run history.

## External integrations

REST: prefer deterministic scripts/workers. Use timeouts,
structured JSON errors, idempotency keys for writes, and approval
design for side effects. Keep API keys in secret paths only.

MCP: OpenClaw supports stdio/HTTP MCP with include/exclude tool
filters, OAuth/mTLS/headers/env, probe/reload/doctor. FEWG has no
MCP servers configured. Add MCP only through reviewed config;
probe before granting tools to agents.

Webhooks: cron `--webhook` sends outbound completion POSTs.
Generic inbound webhooks require a custom Caddy route/service or
channel plugin. Document auth exceptions explicitly.

Databases/caches/queues: add compose services with external
volumes, internal networks, healthchecks, resource limits, and
backup/restore procedures. OpenClaw native storage is SQLite;
Parquet is custom ETL/export only.

## Dhan market-data service

Build one `fewg-market-data` service:

- Owns Dhan credentials and upstream WebSocket.
- Exposes internal REST/SSE with per-department read-only tokens.
- Publishes heartbeat and last-tick age.
- Caches in SQLite/Parquet with retention by date.
- Handles reconnect/backoff and rate-limit logging.
- Never publishes host ports.
- Agents call it through narrow tools/MCP/scripts; agents never
  receive Dhan credentials.

Suggested internal endpoints:

```text
GET /health
GET /v1/freshness
GET /v1/instruments
GET /v1/bars?symbol=<symbol>&from=<iso>&to=<iso>&interval=1m
GET /v1/stream?symbols=<csv>   (SSE or WebSocket after review)
```

## Model and budget design

Use Luna for routine agent turns, mini as first fallback, astra
for harder reasoning/default office work. Set per-agent model and
fallbacks explicitly. Use `--light-context` for cron agent turns
that do not need workspace bootstrap injection. Disable model
invocation for skills that should be command-only.

Budget enforcement is custom:

1. Meter with `gateway usage-cost` and session token fields.
2. Store per-department daily/monthly counters in deterministic
   storage.
3. Gate agent-turn enqueueing in the router/worker when budget is
   exhausted.
4. Alert before hard stop; never rotate accounts or bypass quotas.

## Testing checklist

Before calling an agent ready:

- `verify_platform.sh` has no FAIL.
- `agents list --json` shows the agent with correct workspace/model.
- `skills check --agent <id> --json` shows intended skills eligible.
- Exec approvals allow only intended commands; a disallowed command
  is blocked or asks.
- Cron list shows intended payload kind; zero-token jobs have no
  usage fields after a due run.
- Office shows the agent connected/idle and chat works.
- Script examples run locally and in the agent workspace.
- Usage/cost is visible after an agent turn.
- Backup/restore for the agent workspace is documented.
- PR CI passes; deploy smoke tests pass; rollback SHA is known.

## Avatar note

Claw3D avatars are Studio-owned profiles with skin/hair/clothing/
accessories. OpenClaw identity may carry `avatarUrl`, but the
current FEWG/Claw3D code prioritizes the generated profile for 2D
portraits and ignores photo URLs in the 3D head texture. A human
photo face requires a Claw3D patch: add a face image field/upload,
use it in `AgentAvatar`, and load it as the 3D head-front texture
with crop/size/privacy controls.
