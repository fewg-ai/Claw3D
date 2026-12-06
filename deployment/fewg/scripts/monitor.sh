#!/usr/bin/env bash
# Lightweight deterministic monitoring for the FEWG Claw3D platform.
# No LLM calls. Appends one status line per run to monitor.log and
# restarts any FEWG container that is not running (Docker's restart
# policy normally handles this first; this is the safety net).
set -uo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/opt/fewg/claw3d}"
LOG="$DEPLOY_DIR/monitor.log"
COMPOSE=(docker compose --project-name fewg-claw3d --project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/compose.yml")
STAMP="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

status="$("${COMPOSE[@]}" ps --format '{{.Name}}={{.State}}/{{.Health}}' 2>/dev/null | tr '\n' ' ')"
disk_used="$(df --output=pcent / | tail -n1 | tr -d ' %')"
mem_used="$(free -m | awk '/^Mem:/ {printf "%d", $3*100/$2}')"

printf '%s containers=[%s] disk=%s%% mem=%s%%\n' "$STAMP" "$status" "$disk_used" "$mem_used" >>"$LOG"

if [ "${disk_used:-0}" -ge 85 ]; then
  printf '%s ALERT disk usage %s%% — prune old images/backups\n' "$STAMP" "$disk_used" >>"$LOG"
  docker image prune -f >/dev/null 2>&1 || true
fi

# Restart the deployed containers; never recreate a gateway from just the base
# Compose file and silently drop an enrolled office's read-only plugin mount.
if "${COMPOSE[@]}" ps --all --format '{{.State}}' 2>/dev/null | grep -qv '^running$'; then
  "${COMPOSE[@]}" start >>"$LOG" 2>&1 ||
    printf '%s ALERT could not restart the deployed stack; use reviewed deploy\n' "$STAMP" >>"$LOG"
fi

# Settings guard: Studio settings are shared server-side. If the
# gateway backend or Fewg company identity drifts (for example the
# office is switched to a localhost/custom backend), re-seed the
# known-good settings and restart Studio.
settings_ok() {
  "${COMPOSE[@]}" exec -T fewg-claw3d node -e 'const fs=require("fs"); const s=JSON.parse(fs.readFileSync("/data/openclaw/claw3d/settings.json","utf8")); const o=s.office?.["ws://fewg-openclaw:18789"]; if (s.gateway?.url!=="ws://fewg-openclaw:18789" || s.gateway?.adapterType!=="openclaw" || !o || o.companyName!=="Fewg" || o.title!=="Fewg Headquarters") process.exit(1);' >/dev/null 2>&1
}
if ! settings_ok; then
  printf '%s ALERT studio settings drifted; re-seeding gateway/company settings\n' "$STAMP" >>"$LOG"
  if ! broker_flag="$("${COMPOSE[@]}" exec -T fewg-openclaw node -e '
    const fs = require("node:fs");
    const c = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json"));
    const on = !!c.agents?.entries?.["broker-manager"];
    if (on !== fs.existsSync("/opt/fewg/broker-market/index.js")) process.exit(1);
    process.stdout.write(on ? "1" : "0");')"; then
    printf '%s ALERT cannot verify deployed Broker Manager enrollment; not reseeding Studio\n' "$STAMP" >>"$LOG"
    exit 1
  fi
  while IFS='=' read -r env_key env_value || [ -n "$env_key" ]; do
    if [ "$env_key" = "OPENCLAW_GATEWAY_TOKEN" ]; then
      env_value="${env_value%\"}"; env_value="${env_value#\"}"
      env_value="${env_value%\'}"; env_value="${env_value#\'}"
      export OPENCLAW_GATEWAY_TOKEN="$env_value"
    fi
  done < "$DEPLOY_DIR/.env"
  "${COMPOSE[@]}" run --rm --no-deps -e OPENCLAW_GATEWAY_TOKEN -e "FEWG_BROKER_MANAGER=$broker_flag" -v "$DEPLOY_DIR/scripts:/fewg-scripts:ro" --entrypoint node fewg-claw3d /fewg-scripts/seed-config.mjs claw3d >>"$LOG" 2>&1 || { printf '%s ALERT Studio reseed failed\n' "$STAMP" >>"$LOG"; exit 1; }
  "${COMPOSE[@]}" restart fewg-claw3d >>"$LOG" 2>&1 || true
  if settings_ok; then
    printf '%s studio settings restored (gateway ws://fewg-openclaw:18789, company Fewg)\n' "$STAMP" >>"$LOG"
  else
    printf '%s ALERT studio settings still drifted after re-seed\n' "$STAMP" >>"$LOG"
  fi
fi

# Keep the log bounded.
if [ -f "$LOG" ] && [ "$(stat -c%s "$LOG" 2>/dev/null || echo 0)" -gt 5242880 ]; then
  tail -n 2000 "$LOG" >"$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi
