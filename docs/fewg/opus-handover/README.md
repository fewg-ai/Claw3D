# FEWG Opus Handover Pack

This folder is the prompt-ready infrastructure handover for Opus.
It describes the live FEWG Claw3D/OpenClaw platform, what is
verified, what is documented but untested, what is unsupported,
what needs custom implementation, and what is blocked by owner
approval.

## Start here

1. `PROMPT_FOR_OPUS.md` — paste-ready operating prompt.
2. `CLAW3D_PLATFORM_CONTRACT.json` — machine-readable contract.
3. `CLAW3D_INFRA_HANDOVER.md` — full handover with diagrams.
4. `AGENT_DEVELOPMENT_GUIDE.md` — build guide.
5. `verify_platform.sh` — read-only platform verification.

## Deliverables

| File | Purpose |
| --- | --- |
| `CLAW3D_INFRA_HANDOVER.md` | Self-contained infrastructure + capability handover |
| `CLAW3D_PLATFORM_CONTRACT.json` | Machine-readable platform contract for coding agents |
| `PLATFORM_CAPABILITIES.json` | Capability classifications and evidence |
| `AGENT_DEVELOPMENT_GUIDE.md` | Agent/skill/script/worker development guide |
| `AGENT_STARTER_KIT/` | Validated examples for agents, skills, scripts, scheduling, A2A, workers, deployment, logs |
| `INFRA_RESOURCE_REPORT.md` | Measured resources and Strike Pickers capacity |
| `SECURITY_AND_PERMISSIONS.md` | Auth, secrets, permissions, isolation, Dhan rules |
| `CICD_INTEGRATION_GUIDE.md` | GitHub/runner/GHCR/deploy template |
| `FAILURE_RECOVERY_RUNBOOK.md` | Backup/restore and incident procedures |
| `verify_platform.sh` | Read-only JSON platform verification |
| `config-examples/` | Sanitized compose/OpenClaw/Studio config shapes |
| `PROMPT_FOR_OPUS.md` | Prompt entrypoint for Opus |

## Validation performed

- Starter JSON files parse.
- Python source-check example returns HTTP 200 for
  `https://example.com`.
- REST example returns structured JSON.
- Deterministic task example returns `modelCalls: 0`,
  `tokenUsage: 0`.
- Registration planner dry-run works; write mode is idempotent
  (first write changes files, second write changes none).
- `verify_platform.sh` syntax-checks and ran read-only on the FEWG
  VM: 34 PASS, 1 WARNING (Lobster optional plugin absent), 0 FAIL.

## Read-only scope

Discovery did not modify, restart, install, deploy, create
business agents, request credentials, or read secret values.
Owner-approved tests still required for Lobster, A2A, isolated
zero-token gateway proof, memory-index live status, reboot
persistence, and remaining Google sign-in proofs.
