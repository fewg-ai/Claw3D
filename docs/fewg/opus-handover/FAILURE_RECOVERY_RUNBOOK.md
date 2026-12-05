# FEWG Failure Recovery Runbook

Evidence date: 2026-12-05. Use this runbook for FEWG Claw3D/OpenClaw
platform recovery. Department services should add their own section
without changing platform recovery steps.

## First checks

Run read-only checks before restarting anything:

```bash
ssh fewg-vm
docker ps --format '{{.Names}} | {{.Image}} | {{.Status}}'
docker compose --project-name fewg-claw3d -f /opt/fewg/claw3d/compose.yml ps
/opt/fewg/claw3d/scripts/smoke-test.sh
./verify_platform.sh
tail -n 100 /opt/fewg/claw3d/history.log
tail -n 100 /opt/fewg/claw3d/monitor.log
docker logs --tail 200 fewg-claw3d
docker logs --tail 200 fewg-openclaw
docker logs --tail 200 fewg-reverse-proxy
docker logs --tail 200 fewg-oauth2-proxy
```

Verify the real user action after recovery: Google sign-in, office
CONNECTED state, agent list, pop-amma chat, cron list, and smoke
tests. Container health alone is not proof.

## Backup state

| Item | Current state |
| --- | --- |
| Backup timer | `fewg-claw3d-backup.timer` daily 21:00 UTC = 02:30 IST |
| Monitor timer | `fewg-claw3d-monitor.timer` every 5 minutes |
| Backup location | `/opt/fewg/claw3d/backups/` |
| Measured backup size | 729 MB total; 7 pre-deploy tarballs about 104–105 MB each |
| Retention | Keep newest 7 `fewg-claw3d-*.tar.gz` backups and matching env tarballs |
| Contents | Volumes `openclaw-config`, `openclaw-workspace`, `claw3d-data`, `caddy-data`, plus `.env` + `history.log` in env tarball |
| Permissions | Backup dir mode 700; tarballs chmod 600 |
| Off-VM copy | Not present; VM loss would lose local backups unless owner adds encrypted offsite copy |
| Deploy history | `/opt/fewg/claw3d/history.log` records commit/image per deploy |

Backups include env tarballs. Treat them as secret-bearing: restrict
access, never copy them into Git or chat, and restore secrets only
on the VM.

## Recovery procedures

### VM restart

1. Confirm Docker is enabled and containers use `unless-stopped`.
2. After boot, run `docker ps`, smoke tests, and `verify_platform.sh`.
3. Confirm Caddy TLS, Google gate redirect, office CONNECTED, and
   pop-amma cron next run.
4. Boot persistence by actual VM reboot is not yet tested; do not
   reboot production for a test without owner approval.

### Docker restart

1. Record `docker ps` and recent logs.
2. Restart Docker only if the daemon is unhealthy; prefer restarting
   the affected container first.
3. After Docker returns, verify external volumes still mount and
   Compose project `fewg-claw3d` is healthy.
4. Run smoke tests and office verification.

### Individual department failure

1. Identify the department compose project/container.
2. Check its logs, healthcheck, volume, and internal API.
3. Restart only that department service:
   `docker compose --project-name fewg-<dept> restart <service>`.
4. Verify platform containers were not restarted and OpenClaw agent
   sessions still work.
5. Roll back the department image by SHA if the failure followed a
   department deploy.

### OpenClaw gateway failure

1. Check `docker logs fewg-openclaw`, config parse, and gateway
   auth mode.
2. Confirm `gateway.auth.mode=trusted-proxy`,
   `gateway.trustedProxies=["172.18.0.0/16"]`, and no
   `OPENCLAW_GATEWAY_TOKEN` env on the gateway service.
3. Restart `fewg-openclaw` only.
4. Verify `openclaw agents list`, `cron list`, office CONNECTED,
   and pop-amma chat.
5. If config is corrupt, restore `openclaw.json` from the latest
   good backup or re-run the FEWG seed through a reviewed deploy.

### Claw3D failure

1. Check `docker logs fewg-claw3d` and Studio settings.
2. Confirm settings gateway URL is `ws://fewg-openclaw:18789` and
   adapter is `openclaw`; a localhost/custom backend causes
   “No local gateway found”.
3. Restart `fewg-claw3d` only. Restart recovery was verified:
   healthy in about 20 seconds with Google gate intact.
4. If settings drift recurs, deploy the monitor settings guard and
   verify company settings remain Fewg/Fewg Headquarters.

### Model authentication failure

1. Check OpenClaw model status and gateway logs for auth expiry.
2. Confirm the ChatGPT Plus OAuth profile is usable; re-login is an
   owner-approved device-code action.
3. Do not rotate accounts or bypass quotas. Fallbacks are
   `openai/gpt-5-mini` then `openai/gpt-6-astra` for pop-amma;
   gateway default is `openai/gpt-6-astra`.
4. After re-login, run one small agent turn and verify usage/cost
   reporting.

### Network interruption

1. Check DNS for `fewg.publicvm.com`, Caddy logs, and host listening
   ports 80/443.
2. Confirm only Caddy publishes public ports.
3. Check Docker network `fewg-claw3d-network` subnet
   `172.18.0.0/16` and internal DNS between containers.
4. For department services, verify Docker DNS names and internal
   service tokens before changing firewall rules.

### Database or state corruption

FEWG platform state is JSON/SQLite/volume based; there is no
platform database service in Compose.

1. Stop only the affected service if corruption is actively
   worsening.
2. Copy the corrupt file aside with timestamp for diagnosis.
3. Restore the latest good backup for that volume/file.
4. Start the service and run smoke tests plus the real user action.
5. For department SQLite/Parquet data, restore the department
   volume snapshot and replay from source data if the department
   design supports it.

### Disk exhaustion

1. Run `df -h /`, `docker system df`, and `du -sh /opt/fewg/claw3d/backups`.
2. Identify growth: Docker images, backups, datasets, logs, or
   department volumes.
3. Remove only reviewed old images/backups; never delete FEWG
   volumes casually.
4. If datasets caused growth, archive to department storage policy
   and add a disk threshold alert.

### Failed deployment

1. Read the GitHub Actions deploy log and `history.log`.
2. Determine whether failure happened before or after containers
   were replaced.
3. If the new version is unhealthy, run FEWG Rollback with the
   previous SHA.
4. Verify smoke tests, office CONNECTED, agent chat, and cron.
5. Fix forward through a PR; do not hand-edit production config as
   the permanent fix.

## Backup and restoration templates

Agent workspace backup (run on VM, secret-aware):

```bash
AGENT_ID=researcher
TS=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p /opt/fewg/claw3d/backups/agents
tar -czf /opt/fewg/claw3d/backups/agents/${AGENT_ID}-${TS}.tar.gz \
  -C /var/lib/docker/volumes/fewg-claw3d-openclaw-config/_data \
  workspace-${AGENT_ID} agents/${AGENT_ID}
```

Agent workspace restore:

```bash
AGENT_ID=researcher
BACKUP=/opt/fewg/claw3d/backups/agents/${AGENT_ID}-<timestamp>.tar.gz
docker stop fewg-openclaw
tar -xzf "$BACKUP" -C /var/lib/docker/volumes/fewg-claw3d-openclaw-config/_data
docker start fewg-openclaw
docker exec fewg-openclaw node openclaw.mjs agents list
```

Application state backup template for a department volume:

```bash
DEPT=strike
TS=$(date -u +%Y%m%dT%H%M%SZ)
docker run --rm -v fewg-${DEPT}-data:/data:ro -v /opt/fewg/claw3d/backups:/backup alpine:3.20 \
  tar -czf /backup/fewg-${DEPT}-data-${TS}.tar.gz -C /data .
```

Use the department's reviewed backup image instead of `alpine:3.20`
if the platform image policy changes. Restore by stopping only the
department service, replacing the volume contents from the tarball,
starting the service, and running its smoke test.
