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
