# FEWG Claw3D deployment

Production deployment for the FEWG Claw3D base platform on `fewgvm`.
Deployed only through GitHub Actions (FEWG Deploy / FEWG Rollback).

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
