# FEWG Claw3D deployment

Production deployment for the FEWG Claw3D base platform on `fewgvm`.
Deployed only through GitHub Actions (FEWG Deploy / FEWG Rollback).

The [optional Fewg Backtest office](../../docs/fewg/backtest-office.md) has a separate
gateway project and manual workflow. A department deployment never enrolls Studio
or restarts either gateway.

```text
compose.yml              services, network, volumes, health checks
Dockerfile.fewg          production image (upstream + runtime fixes)
.env.example             placeholders only; real .env lives on the VM
reverse-proxy/Caddyfile  TLS, Google-auth gate, routing
authentication/          auth notes (allowlist itself is VM-only)
scripts/
  deploy.sh              sync, secrets, seed, start, health-wait
  smoke-test.sh          post-deploy verification (also standalone)
  ws-probe.mjs           gateway WebSocket probe via Studio proxy
  seed-config.mjs        gateway + Studio config seeding
  backup.sh              config backups (daily timer + pre-deploy)
  monitor.sh             5-minute health/disk monitor (timer)
  install-timers.sh      systemd timers for monitor + backup
```

Runtime state on the VM: `/opt/fewg/claw3d/` (`.env`, `secrets/`,
`backups/`, `history.log`, `monitor.log`).

Docs: `docs/fewg/` — architecture, installation, authentication,
operations, integration, rollback.

## Strike Pickers department agents

`agents/strike-picker`, `agents/strike-checker`, and
`agents/strike-improver` register the Strike Pickers department
(replay by default, with Dhan lookup explicitly gated; source of truth for agent content is
fewg-ai/development `deploy/agents/`). Each agent has one skill
(`strike-pick`, `strike-check`, `strike-improve`) whose script calls
the department engine (`fewg-strike-engine`) over the internal
`fewg-strike-network` (172.19.0.0/16), which only the gateway
container joins. The Strike floor is a labelled landing floor;
floors do not filter the roster. Department services deploy from
fewg-ai/development and roll back independently; unregistering the
agents requires a revert PR here with explicit seed deletes (image
rollback alone does not remove seeded entries).

The Picker's fixed `--now` command is available only after the
fewg-ai/development Dhan-readonly feature and deployment changes are
merged and the VM is explicitly switched to the `dhan_readonly` profile.
The default deployment remains replay-only. This platform change does not
provide Dhan credentials or start the host-side recorder bridge.

`agents/technical-evaluator` (skill `technical-evaluate`) grades a
Checker-PASS live paper pick from the same engine. After a `--now` pick
the Picker hands over once with `sessions_spawn` (agentId
`technical-evaluator`, task `Evaluate pick <snapshot_id>`) and relays the
reply. The engine reads Dhan 1-minute bars for that pick's own contracts
and returns, per leg, a verdict, an uncalibrated confidence grade
(HIGH/MEDIUM/LOW/UNKNOWN, not a probability), entry cap, stop-loss,
target, time stop and a factor-by-factor justification. The evaluator
accepts only a snapshot id (or `--latest`), never strikes or prices; it
works only in `dhan_readonly` (403 `live_lookup_not_enabled` otherwise)
and output stays `publishable:false`, WITHHELD, with no orders. Only the
Picker may spawn, only this agent, and
`agents.defaults.subagents.maxSpawnDepth: 1` keeps spawned children
leaves. Rules and fail-closed codes: the department's
`docs/strike-pickers/DEPLOYMENT_GUIDE.md`.
