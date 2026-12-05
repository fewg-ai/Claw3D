#!/usr/bin/env bash
# FEWG Claw3D deployment. Runs on fewgvm from the GitHub Actions deploy job.
# Idempotent: re-running repairs state without rotating existing secrets.
#
# Required environment:
#   CLAW3D_IMAGE_TAG   image tag to deploy (commit SHA, or "main")
#   FEWG_ALLOWED_EMAILS comma-separated Google emails allowed to sign in
# Optional:
#   DEPLOY_MODE        "deploy" (default) or "rollback" (history label only)
set -euo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/opt/fewg/claw3d}"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLAW3D_IMAGE_TAG="${CLAW3D_IMAGE_TAG:-main}"
DEPLOY_MODE="${DEPLOY_MODE:-deploy}"
COMPOSE=(docker compose --project-name fewg-claw3d --project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/compose.yml")

log() { printf '[fewg-deploy] %s\n' "$*"; }
fail() { printf '[fewg-deploy] ERROR: %s\n' "$*" >&2; exit 1; }

[ "$(hostname)" = "fewg.publicvm.com" ] || fail "refusing to deploy: hostname is $(hostname), expected fewg.publicvm.com"
[ -n "${FEWG_ALLOWED_EMAILS:-}" ] || fail "FEWG_ALLOWED_EMAILS is empty; set the production environment secret"

# --- 1. Sync deployment files, preserving VM-only state -------------------
sudo mkdir -p "$DEPLOY_DIR"
sudo chown "$(id -un):$(id -gn)" "$DEPLOY_DIR"
mkdir -p "$DEPLOY_DIR/secrets" "$DEPLOY_DIR/backups"
chmod 700 "$DEPLOY_DIR/secrets"
# tar-based sync (no rsync dependency): clear managed entries, keep VM-only
# state (secrets/, backups/, .env, logs), then copy the source tree in.
find "$DEPLOY_DIR" -mindepth 1 -maxdepth 1 \
  ! -name 'secrets' ! -name 'backups' ! -name '.env' \
  ! -name 'history.log' ! -name 'monitor.log' \
  -exec rm -rf {} +
tar -cf - -C "$SRC_DIR" . | tar -xf - -C "$DEPLOY_DIR"
log "deployment files synced to $DEPLOY_DIR"

# --- 2. Secrets: generate once, never rotate implicitly -------------------
ENV_FILE="$DEPLOY_DIR/.env"
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

ensure_env() {
  local key="$1" value="$2"
  if ! grep -q "^${key}=" "$ENV_FILE"; then
    printf '%s=%s\n' "$key" "$value" >>"$ENV_FILE"
    log "generated $key"
  fi
}

ensure_env STUDIO_ACCESS_TOKEN "$(openssl rand -hex 32)"
ensure_env OPENCLAW_GATEWAY_TOKEN "$(openssl rand -hex 32)"
ensure_env OAUTH2_PROXY_COOKIE_SECRET "$(openssl rand -hex 16)"
ensure_env ACME_EMAIL "virtualsanjai@gmail.com"
ensure_env OPENCLAW_IMAGE_TAG "2026.12.2"

# Image tag is the one value each deploy updates.
if grep -q '^CLAW3D_IMAGE_TAG=' "$ENV_FILE"; then
  sed -i "s|^CLAW3D_IMAGE_TAG=.*|CLAW3D_IMAGE_TAG=${CLAW3D_IMAGE_TAG}|" "$ENV_FILE"
else
  printf 'CLAW3D_IMAGE_TAG=%s\n' "$CLAW3D_IMAGE_TAG" >>"$ENV_FILE"
fi

# Google OAuth credentials are placed on the VM by the owner (see
# docs/fewg/authentication.md). They are merged into .env, never logged.
GOOGLE_ENV="$DEPLOY_DIR/secrets/google-oauth.env"
[ -f "$GOOGLE_ENV" ] || fail "missing $GOOGLE_ENV — create the FEWG Google OAuth client and place OAUTH2_PROXY_CLIENT_ID / OAUTH2_PROXY_CLIENT_SECRET there (mode 600), then re-run"
grep -q '^OAUTH2_PROXY_CLIENT_ID=' "$GOOGLE_ENV" || fail "$GOOGLE_ENV has no OAUTH2_PROXY_CLIENT_ID"
grep -q '^OAUTH2_PROXY_CLIENT_SECRET=' "$GOOGLE_ENV" || fail "$GOOGLE_ENV has no OAUTH2_PROXY_CLIENT_SECRET"
for key in OAUTH2_PROXY_CLIENT_ID OAUTH2_PROXY_CLIENT_SECRET; do
  value="$(grep "^${key}=" "$GOOGLE_ENV" | head -n1 | cut -d= -f2-)"
  [ -n "$value" ] || fail "$key is empty in $GOOGLE_ENV"
  if grep -q "^${key}=" "$ENV_FILE"; then
    sed -i "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
  else
    printf '%s=%s\n' "$key" "$value" >>"$ENV_FILE"
  fi
done
chmod 600 "$ENV_FILE"
log "Google OAuth credentials loaded from VM secret file"

# Email allowlist lives outside Git (production environment secret).
printf '%s\n' "$FEWG_ALLOWED_EMAILS" | tr ',' '\n' | tr '[:upper:]' '[:lower:]' | sed 's/^ *//;s/ *$//' | grep -v '^$' | sort -u >"$DEPLOY_DIR/secrets/authenticated-emails.txt"
chmod 600 "$DEPLOY_DIR/secrets/authenticated-emails.txt"
[ -s "$DEPLOY_DIR/secrets/authenticated-emails.txt" ] || fail "email allowlist is empty after parsing FEWG_ALLOWED_EMAILS"
log "email allowlist written ($(wc -l <"$DEPLOY_DIR/secrets/authenticated-emails.txt") accounts)"

# --- 3. Backup current config before changing anything --------------------
"$DEPLOY_DIR/scripts/backup.sh" pre-deploy || log "pre-deploy backup skipped (first deploy)"

# --- 4. Validate, pull, seed, start ---------------------------------------
set -a
# shellcheck disable=SC1090,SC1091
. "$ENV_FILE"
set +a

"${COMPOSE[@]}" config --quiet
log "compose configuration valid"

# Pull with retries: tolerate registry propagation delays right after CI
# pushes a fresh image tag.
pull_ok=0
for attempt in $(seq 1 20); do
  if "${COMPOSE[@]}" pull; then
    pull_ok=1
    break
  fi
  log "image pull attempt $attempt failed; retrying in 30s"
  sleep 30
done
[ "$pull_ok" = "1" ] || fail "image pull failed after 20 attempts"
log "images pulled"

# Fix volume ownership for the non-root service users, then seed config.
# Done host-side: containers run with cap_drop ALL, so even a root
# one-off container lacks DAC_OVERRIDE/CHOWN and cannot repair a
# volume owned by the runner user (deploy run 47485462749 attempt 2).
for vol in fewg-claw3d-openclaw-config fewg-claw3d-openclaw-workspace fewg-claw3d-claw3d-data; do
  docker volume create "$vol" >/dev/null
  sudo chown -R 1000:1000 "$(docker volume inspect -f '{{.Mountpoint}}' "$vol")"
done
for vol in fewg-claw3d-caddy-data fewg-claw3d-caddy-config; do
  docker volume create "$vol" >/dev/null
  sudo chown -R 0:0 "$(docker volume inspect -f '{{.Mountpoint}}' "$vol")"
done
"${COMPOSE[@]}" run --rm --no-deps \
  -v "$DEPLOY_DIR/scripts:/fewg-scripts:ro" \
  -v "$DEPLOY_DIR/agents:/fewg-agents:ro" \
  --entrypoint node fewg-openclaw /fewg-scripts/seed-config.mjs openclaw
"${COMPOSE[@]}" run --rm --no-deps \
  -v "$DEPLOY_DIR/scripts:/fewg-scripts:ro" \
  --entrypoint node fewg-claw3d /fewg-scripts/seed-config.mjs claw3d
log "gateway and studio configuration seeded"

"${COMPOSE[@]}" up -d --remove-orphans
log "containers started"

# --- 5. Wait for health -----------------------------------------------------
deadline=$((SECONDS + 420))
while true; do
  unhealthy="$("${COMPOSE[@]}" ps --format '{{.Name}} {{.Health}}' | grep -v ' healthy$' | grep -v ' $' || true)"
  starting="$("${COMPOSE[@]}" ps --format '{{.Name}} {{.Health}}' | grep ' starting$' || true)"
  if [ -z "$unhealthy" ] && [ -z "$starting" ]; then
    break
  fi
  if [ "$SECONDS" -ge "$deadline" ]; then
    "${COMPOSE[@]}" ps
    fail "containers did not become healthy within 7 minutes"
  fi
  sleep 10
done
"${COMPOSE[@]}" ps
log "all containers healthy"

# --- 6. Record deployment history -------------------------------------------
{
  printf '%s mode=%s claw3d_tag=%s openclaw_tag=%s commit=%s\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$DEPLOY_MODE" "$CLAW3D_IMAGE_TAG" \
    "${OPENCLAW_IMAGE_TAG:-2026.12.2}" "${GITHUB_SHA:-manual}"
  "${COMPOSE[@]}" images
} >>"$DEPLOY_DIR/history.log"

docker image prune -f >/dev/null 2>&1 || true
log "deployment recorded in $DEPLOY_DIR/history.log"
