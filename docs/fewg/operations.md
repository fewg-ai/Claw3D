# FEWG Claw3D — Operations

## Day-to-day checks

```bash
ssh fewg-vm   # root@109.122.43.137
docker ps --format '{{.Names}} | {{.Status}}'
docker compose --project-name fewg-claw3d -f /opt/fewg/claw3d/compose.yml ps
/opt/fewg/claw3d/scripts/smoke-test.sh
tail -n 50 /opt/fewg/claw3d/history.log
tail -n 50 /opt/fewg/claw3d/monitor.log
```

## Availability

- Containers use `restart: unless-stopped`; Docker is enabled at
  boot, so the platform returns after a VM reboot without action.
- Health checks run every 30s per container. The monitor timer
  (5 min) logs state, restarts the stack if a service is down, and
  guards Studio settings: if the gateway backend or Fewg company
  identity drifts, it re-seeds `settings.json` and restarts Studio.
- TLS certificates renew automatically via Caddy (state in the
  `caddy-data` volume). Certificate expiry is visible in
  `docker logs fewg-reverse-proxy`.
- Logs rotate at 10 MB × 3 files per container.

## Production Broker Manager (opt-in)

The Broker Manager answers current NIFTY questions. The model interprets the
question; its market-data tool calls the internal Strike engine. Only the
host-side Dhan REST bridge handles broker credentials. A strike answer is a
dated **paper** result from the existing Picker and independent Checker. CE
and PE may differ or have no candidate. Publication stays `WITHHELD`.
There are no orders, accounts, historical queries or background polling.

1. Deploy the reviewed Strike department first. After any automatic
   `offline_replay` deploy, manually run **Strike Deploy** for `production` /
   `dhan_readonly` on the reviewed main revision. Verify the existing bridge,
   profile and private socket. No new Dhan files or grants are needed.
2. Confirm the HQ gateway's approved model account can use the **OpenClaw**
   runtime with `openai/gpt-6-luna` and tool calling on the intended billing
   route. The desk has no model fallback. Do not grant shell or admin access,
   copy Dhan credentials, or switch billing routes to make a chat succeed.
3. Keep `FEWG_BROKER_MANAGER` unset or `0` until both reviews and required
   checks pass. Set `FEWG_BROKER_MANAGER=1` in the existing mode-0600 platform
   environment file and run **FEWG Deploy** on the reviewed main revision.
   Check the HQ roster, Studio and smoke output. Do not deploy the Backtest
   gateway for this change.
4. In a **new, signed-in Production** chat ask “What is the NIFTY spot and
   when was it fetched?” During an eligible session expect index points and a
   REST receipt time; outside the session expect a refusal without a price.
   Test expiry, one exact option, and a checked paper pick. A prior receipt,
   direct engine call or green no-broker smoke is not live chat evidence.
5. To remove the desk, set the flag to `0` and redeploy the reviewed platform.
   Check it is absent from HQ and Backtest; the existing Production Picker and
   recorded history are not removed. An image rollback requires a bundle with
   matching enrollment and plugin/instruction fingerprint.

## Backups and restore

Daily 02:30 Asia/Kolkata, `backup.sh` archives the OpenClaw config,
workspace, Studio data, Caddy TLS state, `.env` and history to
`/opt/fewg/claw3d/backups/` (mode 700, newest 7 kept). Backups
contain credentials — keep them on the VM or move them only to
encrypted storage.

Restore:

```bash
cd /opt/fewg/claw3d
docker compose --project-name fewg-claw3d down
docker run --rm -v fewg-claw3d-openclaw-config:/dst \
  -v "$PWD/backups:/src" alpine:3.22 \
  sh -c 'tar -xzf /src/<backup>.tar.gz -C /dst --strip-components=1 openclaw-config 2>/dev/null || tar -xzf /src/<backup>.tar.gz -C /'
# repeat per volume (openclaw-workspace, claw3d-data, caddy-data),
# restore .env from <backup>.tar.gz.env.tgz, then:
docker compose --project-name fewg-claw3d up -d
/opt/fewg/claw3d/scripts/smoke-test.sh
```

## Resource limits

| Service | Memory | CPU |
| --- | --- | --- |
| fewg-claw3d | 1 GiB | 1.0 |
| fewg-openclaw | 2 GiB | 1.5 |
| fewg-reverse-proxy | 256 MiB | 0.5 |
| fewg-oauth2-proxy | 128 MiB | 0.25 |

Adjust in `deployment/fewg/compose.yml` and redeploy.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Sign-in loops | Consent screen test users; `docker logs fewg-oauth2-proxy` |
| 401 from Studio | Caddy cookie injection; `STUDIO_ACCESS_TOKEN` matches in `.env` for both Caddy and Claw3D |
| Office loads, gateway disconnected | `docker logs fewg-claw3d` (proxy), `docker logs fewg-openclaw`; run ws-probe via smoke test |
| "No local gateway found" | Studio settings were switched to a localhost/custom backend; the monitor guard re-seeds `ws://fewg-openclaw:18789` within 5 minutes, or run the claw3d seed from deploy.sh manually |
| TLS errors | DNS still points to VM; ports 80/443 open; `docker logs fewg-reverse-proxy` |
| Deploy blocked: missing google-oauth.env | Create the OAuth client (authentication.md) |
