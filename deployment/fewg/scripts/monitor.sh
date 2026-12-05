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

# Safety net: bring the stack up if any service is down.
if "${COMPOSE[@]}" ps --format '{{.State}}' 2>/dev/null | grep -qv '^running$'; then
  printf '%s ALERT a service is not running; running compose up\n' "$STAMP" >>"$LOG"
  "${COMPOSE[@]}" up -d >>"$LOG" 2>&1 || true
fi

# Keep the log bounded.
if [ -f "$LOG" ] && [ "$(stat -c%s "$LOG" 2>/dev/null || echo 0)" -gt 5242880 ]; then
  tail -n 2000 "$LOG" >"$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi
