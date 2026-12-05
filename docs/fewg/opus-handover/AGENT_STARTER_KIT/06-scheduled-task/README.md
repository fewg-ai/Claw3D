# Scheduled task examples

OpenClaw cron is the FEWG scheduling mechanism. Payload kind decides
whether a model is invoked:

| Payload | CLI flag | Model call? | FEWG use |
| --- | --- | --- | --- |
| Agent message | `--message` | Yes | pop-amma daily disk report today |
| System event | `--system-event` | Yes, ordinary main-session turn | Inject an event into an agent session |
| Command | `--command` / `--command-argv` | No | Deterministic Python/shell checks |
| Script | `--script` | No conversational turn | Headless JS code-mode checks/actions |
| Condition trigger | `--trigger-script` | No on `fire: false` | Quiet ticks skip payload/model |

Current FEWG pop-amma job is an `agentTurn`; its recorded run usage
included 26,118 total tokens for one successful run. Do not describe
agent-invoked skills as zero-token.

For durable FEWG scheduling:

1. Seed agent-turn jobs in `deployment/fewg/scripts/seed-config.mjs`
   and ensure them through the gateway CLI in `deploy.sh` when
   gateway state migration could drop legacy jobs.
2. For deterministic jobs, prefer command/script payloads or a
   department worker service. Treat command payload creation as
   operator-admin code execution.
3. Add a smoke assertion or CLI check that the job exists, is
   enabled, and has the intended payload kind.
4. Verify zero-token claims from run history: a command/script run
   should have no model/provider/usage fields and should not create
   a new agent session with token counters. Quiet trigger ticks
   should not create payload run history.

Examples in this folder:

- `cron-job.json`: agent-turn job shape used by FEWG seed patterns.
- `command-job.sh`: CLI template for a deterministic Python command
  payload. It creates a disabled job by default; review before
  enabling in production.
- `trigger-disk.js`: condition-trigger script returning
  `{ fire, message?, state? }`.
- `deterministic_task.py`: local Python proof script with
  `modelCalls: 0`, `tokenUsage: 0` by construction.
