# Agent logs and status inspection

Run these on the FEWG VM. They are read-only status checks.

```bash
ssh fewg-vm
docker ps --format '{{.Names}} | {{.Image}} | {{.Status}}'
docker compose --project-name fewg-claw3d -f /opt/fewg/claw3d/compose.yml ps
/opt/fewg/claw3d/scripts/smoke-test.sh
tail -n 100 /opt/fewg/claw3d/history.log
tail -n 100 /opt/fewg/claw3d/monitor.log
docker logs --tail 200 fewg-claw3d
docker logs --tail 200 fewg-openclaw
docker logs --tail 200 fewg-reverse-proxy
docker logs --tail 200 fewg-oauth2-proxy
docker exec fewg-openclaw node openclaw.mjs agents list
docker exec fewg-openclaw node openclaw.mjs cron list
docker exec fewg-openclaw node openclaw.mjs models status
```

In Claw3D, agent status is derived from gateway state: `idle`,
`running`, or `error`, plus session preview/transcript data. A green
container healthcheck proves the process is up; it does not prove an
agent turn succeeded. Verify the real user action: chat reply, cron
run, script output, or external result.
