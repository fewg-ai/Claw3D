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
  ! -name 'history.log' ! -name 'monitor.log' ! -name 'releases' \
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
# Merge with a data-safe rewrite, never sed replacement: a secret
# containing & or | would be mangled by sed's replacement rules
# (this corrupted the client secret once; sessions masked it until
# refresh). Validate shape before writing so a bad secret file
# fails the deploy instead of breaking sign-in later.
for key in OAUTH2_PROXY_CLIENT_ID OAUTH2_PROXY_CLIENT_SECRET; do
  value="$(grep "^${key}=" "$GOOGLE_ENV" | head -n1 | cut -d= -f2-)"
  [ -n "$value" ] || fail "$key is empty in $GOOGLE_ENV"
  case "$key" in
    OAUTH2_PROXY_CLIENT_SECRET)
      case "$value" in
        GOCSPX-????????????????????????????) ;;
        *) fail "$key in $GOOGLE_ENV does not look like a Google client secret (expected GOCSPX- prefix, 35 chars); refusing to deploy a corrupted secret" ;;
      esac
      ;;
  esac
  tmp_env="$(mktemp)"
  grep -v "^${key}=" "$ENV_FILE" >"$tmp_env" || true
  printf '%s=%s\n' "$key" "$value" >>"$tmp_env"
  cat "$tmp_env" >"$ENV_FILE"
  rm -f "$tmp_env"
done
chmod 600 "$ENV_FILE"
log "Google OAuth credentials loaded from VM secret file"

# Gemini API key plumbing (DORMANT since 2026-12-12: the Gemini
# 915-challenger agent was retired — Muse is the 915 Challenger
# now; the plumbing stays so a future Gemini agent needs only a
# seed change): workflow env (FEWG_GEMINI_API_KEY production
# secret) wins, else the VM secrets/gemini.env file. Merged with
# the same data-safe rewrite as the OAuth secret and never logged.
# Absent key = deploy proceeds; no agent currently needs the key.
GEMINI_KEY="${GEMINI_API_KEY:-}"
GEMINI_ENV="$DEPLOY_DIR/secrets/gemini.env"
if [ -z "$GEMINI_KEY" ] && [ -f "$GEMINI_ENV" ]; then
  GEMINI_KEY="$(grep '^GEMINI_API_KEY=' "$GEMINI_ENV" | head -n1 | cut -d= -f2-)"
fi
if [ -n "$GEMINI_KEY" ]; then
  case "$GEMINI_KEY" in
    AIza???????????????????????????????????|AQ.*) ;;
    *) log "WARNING: GEMINI_API_KEY does not match the expected AI Studio key shape; loading it anyway" ;;
  esac
  tmp_env="$(mktemp)"
  grep -v '^GEMINI_API_KEY=' "$ENV_FILE" >"$tmp_env" || true
  printf 'GEMINI_API_KEY=%s\n' "$GEMINI_KEY" >>"$tmp_env"
  cat "$tmp_env" >"$ENV_FILE"
  rm -f "$tmp_env"
  chmod 600 "$ENV_FILE"
  log "Gemini API key loaded (dormant plumbing; value not logged)"
else
  log "Gemini API key not supplied; dormant plumbing, no agent needs it"
fi

# Email allowlist lives outside Git (production environment secret).
printf '%s\n' "$FEWG_ALLOWED_EMAILS" | tr ',' '\n' | tr '[:upper:]' '[:lower:]' | sed 's/^ *//;s/ *$//' | grep -v '^$' | sort -u >"$DEPLOY_DIR/secrets/authenticated-emails.txt"
# oauth2-proxy runs as a non-root user that is not the file owner, so
# the allowlist (email addresses only, no credentials) must be
# world-readable or the proxy crash-loops on startup.
chmod 644 "$DEPLOY_DIR/secrets/authenticated-emails.txt"
[ -s "$DEPLOY_DIR/secrets/authenticated-emails.txt" ] || fail "email allowlist is empty after parsing FEWG_ALLOWED_EMAILS"
log "email allowlist written ($(wc -l <"$DEPLOY_DIR/secrets/authenticated-emails.txt") accounts)"

# --- 3. Backup current config before changing anything --------------------
"$DEPLOY_DIR/scripts/backup.sh" pre-deploy || log "pre-deploy backup skipped (first deploy)"

# --- 3b. Rollback: verify + restore the release bundle (issue #18) -------
# Fail closed: a rollback without a verified bundle for the target tag
# must not proceed, because image-only rollback can pair an old image
# with an incompatible newer config.
if [ "$DEPLOY_MODE" = "rollback" ]; then
  BUNDLE_DIR="$DEPLOY_DIR/releases/$CLAW3D_IMAGE_TAG"
  [ -f "$BUNDLE_DIR/bundle.json" ] || fail "rollback bundle missing for $CLAW3D_IMAGE_TAG ($BUNDLE_DIR/bundle.json); refusing image-only rollback"
  python3 - "$BUNDLE_DIR" <<'PYEOF' || fail "rollback bundle verification failed for $CLAW3D_IMAGE_TAG"
import hashlib, json, os, sys
bundle_dir = sys.argv[1]
bundle = json.load(open(os.path.join(bundle_dir, "bundle.json"), encoding="utf-8"))
assert bundle.get("claw3d_tag"), "bundle has no claw3d_tag"
assert bundle.get("claw3d_digest"), "bundle has no claw3d_digest"
for name, want in bundle.get("config_sha256", {}).items():
    path = os.path.join(bundle_dir, "config", name)
    assert os.path.isfile(path), f"bundle config missing: {name}"
    got = hashlib.sha256(open(path, "rb").read()).hexdigest()
    assert got == want, f"bundle config digest mismatch: {name}"
print("rollback bundle verified")
PYEOF
  log "rollback bundle verified for $CLAW3D_IMAGE_TAG; config will be restored after containers start"
fi

# --- 4. Validate, pull, seed, start ---------------------------------------
# Parse .env as data, never source it as shell: values may contain
# spaces/metacharacters (deploy #11 died sourcing).
while IFS='=' read -r env_key env_value || [ -n "$env_key" ]; do
  case "$env_key" in
    ''|'#'*) continue ;;
    esac
      env_value="${env_value%\"}"
        env_value="${env_value#\"}"
          env_value="${env_value%\'}"
            env_value="${env_value#\'}"
              export "${env_key}=${env_value}"
              done < "$ENV_FILE"

case "${FEWG_BACKTEST_OFFICE:-0}" in
  0)
    # A default deploy recreates Studio without the Backtest control
    # network (#33 item 2: a platform deploy silently detached Studio
    # from the running Backtest gateway). Refuse instead.
    if [[ $(docker inspect -f '{{.State.Running}}' fewg-openclaw-backtest 2>/dev/null || true) == true ]]; then
      fail "the Backtest gateway is running but FEWG_BACKTEST_OFFICE is not 1: this deploy would detach Studio from fewg-backtest-control. Set FEWG_BACKTEST_OFFICE=1 and this release's BACKTEST_STUDIO_DIGEST in $ENV_FILE (docs/fewg/backtest-office.md step 4), or stop the Backtest office first"
    fi
    ;;
  1)
    # Operator-prepared external networks; this deploy never starts the gateway or department.
    bash "$DEPLOY_DIR/backtest/networks.sh" check
    [[ ${BACKTEST_STUDIO_DIGEST:-} =~ ^sha256:[0-9a-f]{64}$ ]] || fail "Invalid BACKTEST_STUDIO_DIGEST"
    release_digest="$(docker buildx imagetools inspect "ghcr.io/fewg-ai/claw3d:$CLAW3D_IMAGE_TAG" --format '{{.Manifest.Digest}}')"
    [[ $release_digest == "$BACKTEST_STUDIO_DIGEST" ]] || fail "Studio digest does not match this platform release"
    COMPOSE+=(-f "$DEPLOY_DIR/backtest/studio.overlay.yml")
    ;;
  *) fail "FEWG_BACKTEST_OFFICE must be 0 or 1" ;;
esac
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

# Prepare volume ownership for the non-root service users, then seed
# config. Service containers run with cap_drop ALL, so a root one-off
# via Compose lacks DAC_OVERRIDE/CHOWN and cannot create directories
# in a volume owned by uid 1000 (deploy runs 47485462749, 47489551396:
# "mkdir: cannot create directory '/home/node/.openclaw'"). A plain
# docker run with those two capabilities added back does the prep
# deterministically; the services themselves keep cap_drop ALL.
prep_volume() {
  local vol="$1" owner="$2" mode="$3" dirs="$4"
  docker volume create "$vol" >/dev/null
  docker run --rm --cap-add DAC_OVERRIDE --cap-add CHOWN \
    -v "$vol:/mnt" alpine:3.22 sh -c \
    "mkdir -p $dirs && chown -R $owner /mnt && chmod $mode /mnt"
}
# Ensure the Strike department network before compose runs: the
# gateway service attaches to it as an external network, so it must
# exist with the exact parameters (internal, pinned subnet). The
# department deploy ensures the same network; whichever runs first
# creates it, and a parameter mismatch fails loudly.
STRIKE_NETWORK="fewg-strike-network"
STRIKE_SUBNET="172.19.0.0/16"
if docker network inspect "$STRIKE_NETWORK" >/dev/null 2>&1; then
  strike_internal="$(docker network inspect "$STRIKE_NETWORK" --format '{{.Internal}}')"
  strike_subnet="$(docker network inspect "$STRIKE_NETWORK" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')"
  [ "$strike_internal" = "true" ] || fail "$STRIKE_NETWORK exists but is not internal"
  [ "$strike_subnet" = "$STRIKE_SUBNET" ] || fail "$STRIKE_NETWORK subnet is $strike_subnet, expected $STRIKE_SUBNET"
  log "department network $STRIKE_NETWORK present (internal, $strike_subnet)"
else
  docker network create --internal --subnet "$STRIKE_SUBNET" "$STRIKE_NETWORK" >/dev/null
  log "department network $STRIKE_NETWORK created (internal, $STRIKE_SUBNET)"
fi
prep_volume fewg-claw3d-openclaw-config 1000:1000 700 "/mnt/workspace /mnt/workspace-pop-amma /mnt/workspace-jega-monitor /mnt/workspace-915-builder /mnt/workspace-915-backtester /mnt/workspace-strategy3-picker /mnt/workspace-strategy3-tracker /mnt/workspace-915-challenger /mnt/workspace-strike-picker /mnt/workspace-strike-checker /mnt/workspace-strike-improver /mnt/workspace-technical-evaluator /mnt/workspace-pooja-priest /mnt/cron /mnt/scripts /mnt/agents/pop-amma/agent /mnt/agents/jega-monitor/agent /mnt/agents/915-builder/agent /mnt/agents/915-backtester/agent /mnt/agents/strategy3-picker/agent /mnt/agents/strategy3-tracker/agent /mnt/agents/915-challenger/agent /mnt/agents/strike-picker/agent /mnt/agents/strike-checker/agent /mnt/agents/strike-improver/agent /mnt/agents/technical-evaluator/agent /mnt/agents/pooja-priest/agent"
prep_volume fewg-claw3d-openclaw-workspace 1000:1000 700 "/mnt"
prep_volume fewg-claw3d-claw3d-data 1000:1000 755 "/mnt/openclaw"
prep_volume fewg-claw3d-caddy-data 0:0 755 "/mnt"
prep_volume fewg-claw3d-caddy-config 0:0 755 "/mnt"
# Seed phases live in seed-lib.sh so tests/seed-race.sh exercises the same code.
# shellcheck source=/dev/null
. "$DEPLOY_DIR/scripts/seed-lib.sh"
seed_configs

# Apply VM-only agent face photos (never in Git; the fork is public).
# Drop a square face crop at secrets/<agent-id>-face.jpg on the VM and
# the next deploy stores it as the agent's avatar faceImage.
for face_file in "$DEPLOY_DIR"/secrets/*-face.jpg; do
  [ -f "$face_file" ] || continue
  face_agent="$(basename "$face_file" -face.jpg)"
  # The claw3d one-off runs as uid 1000 with cap_drop ALL, so a
  # root-owned 600 face file is unreadable (EACCES). Hand ownership to
  # uid 1000 and make the secrets dir traversable (711: no listing).
  docker run --rm --cap-add DAC_OVERRIDE --cap-add CHOWN \
    -v "$DEPLOY_DIR/secrets:/mnt" alpine:3.22 sh -c \
    "chown 1000:1000 /mnt/$(basename "$face_file") && chmod 600 /mnt/$(basename "$face_file") && chmod 711 /mnt"
  "${COMPOSE[@]}" run --rm --no-deps \
    -v "$DEPLOY_DIR/scripts:/fewg-scripts:ro" \
    -v "$DEPLOY_DIR/secrets:/fewg-secrets:ro" \
    --entrypoint node fewg-claw3d /fewg-scripts/set-agent-face.mjs \
    "$face_agent" "/fewg-secrets/$(basename "$face_file")"
  log "face photo applied for agent $face_agent"
done

"${COMPOSE[@]}" up -d --remove-orphans
# The Caddyfile is a single-file bind mount: rsync replaces the host
# file's inode, so a running reverse-proxy keeps serving the old
# config (observed 2026-12-08: /openclaw fell through to Studio for
# two days while every unauthenticated smoke still passed). Recreate
# the proxy so it mounts the current file, and fail closed if the
# mounted config is not the deployed one.
"${COMPOSE[@]}" up -d --force-recreate fewg-reverse-proxy
if ! docker exec fewg-reverse-proxy grep -q '@openclaw' /etc/caddy/Caddyfile; then
  fail "reverse-proxy is not serving the deployed Caddyfile (@openclaw route missing)"
fi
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

# Exec approvals live in the gateway's SQLite store once migrated;
# the seeded exec-approvals.json file alone is ignored (observed
# 2026-12-06: Strike agents had no allowlist in the store and chat
# exec waited on approvals that never came). Push the seeded file
# into the gateway store on every deploy.
# The gateway container reports healthy before its WS endpoint
# accepts CLI connections; Deploy #61 (2026-12-08) failed here on
# that race. Retry for up to 2 minutes before failing.
approvals_applied=0
for attempt in 1 2 3 4 5 6 7 8 9 10 11 12; do
  if "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs approvals set --gateway --file /home/node/.openclaw/exec-approvals.json >/dev/null 2>&1; then
    approvals_applied=1
    break
  fi
  sleep 10
done
if [ "$approvals_applied" = "1" ]; then
  log "exec approvals applied to gateway store"
else
  fail "could not apply exec approvals to gateway store"
fi

# Rollback config restore (issue #18): put the bundle's verified
# config back into the running containers, then restart the gateway
# so it loads exactly the configuration paired with this image.
if [ "$DEPLOY_MODE" = "rollback" ]; then
  BUNDLE_DIR="$DEPLOY_DIR/releases/$CLAW3D_IMAGE_TAG"
  restored=0
  for spec in \
    "fewg-openclaw:/home/node/.openclaw/openclaw.json:openclaw.json" \
    "fewg-openclaw:/home/node/.openclaw/exec-approvals.json:exec-approvals.json" \
    "fewg-claw3d:/data/openclaw/claw3d/settings.json:settings.json"; do
    container="${spec%%:*}"; rest="${spec#*:}"; dst="${rest%:*}"; name="${rest##*:}"
    if [ -f "$BUNDLE_DIR/config/$name" ]; then
      docker cp "$BUNDLE_DIR/config/$name" "$container:$dst"
      restored=$((restored + 1))
    fi
  done
  [ "$restored" -gt 0 ] || fail "rollback bundle contained no restorable config"
  "${COMPOSE[@]}" restart fewg-openclaw fewg-claw3d >/dev/null
  log "rollback config restored ($restored files); gateway and studio restarted"
fi

reconcile_crons
"${COMPOSE[@]}" ps
log "all containers healthy"

# --- 6. Record deployment history -------------------------------------------
{
  printf '%s mode=%s claw3d_tag=%s openclaw_tag=%s commit=%s\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$DEPLOY_MODE" "$CLAW3D_IMAGE_TAG" \
    "${OPENCLAW_IMAGE_TAG:-2026.12.2}" "${GITHUB_SHA:-manual}"
  "${COMPOSE[@]}" images
} >>"$DEPLOY_DIR/history.log"

# --- 7. Release bundle (issue #18) ---------------------------------------
# A rollback must restore the configuration that was verified with the
# image, not only the image. Each successful deploy records an
# immutable bundle: image digests + digests of the seeded config files
# + a VM-only snapshot of those config files (no secret values: the
# gateway config references secrets by env, and token files are never
# copied). Rollback restores image and config together and fails
# closed when the bundle is missing or does not verify.
RELEASES_DIR="$DEPLOY_DIR/releases"
mkdir -p "$RELEASES_DIR"
chmod 700 "$RELEASES_DIR"
BUNDLE_DIR="$RELEASES_DIR/$CLAW3D_IMAGE_TAG"
mkdir -p "$BUNDLE_DIR/config"
for spec in \
  "fewg-openclaw:/home/node/.openclaw/openclaw.json:openclaw.json" \
  "fewg-openclaw:/home/node/.openclaw/exec-approvals.json:exec-approvals.json" \
  "fewg-claw3d:/data/openclaw/claw3d/settings.json:settings.json"; do
  container="${spec%%:*}"; rest="${spec#*:}"; src="${rest%:*}"; name="${rest##*:}"
  if docker cp "$container:$src" "$BUNDLE_DIR/config/$name" 2>/dev/null; then
    chmod 600 "$BUNDLE_DIR/config/$name"
  else
    log "bundle: $name not present in $container (skipped)"
  fi
done
python3 - "$BUNDLE_DIR/bundle.json" "$CLAW3D_IMAGE_TAG" "${GITHUB_SHA:-manual}" "$BUNDLE_DIR/config" <<'PYEOF'
import hashlib, json, os, subprocess, sys
path, tag, commit, config_dir = sys.argv[1:5]
def digest(image, container=None):
    # The deploy pulls digest-pinned references (tag@sha256:...), so no
    # local tag exists to inspect. The running container's image ID is the
    # manifest digest that is actually deployed.
    if container:
        out = subprocess.run(["docker", "inspect", "--format", "{{.Image}}", container],
                             capture_output=True, text=True)
        image_id = out.stdout.strip()
        if image_id.startswith("sha256:"):
            return f"{image.split(':')[0].split('@')[0]}@{image_id}"
    for _ in range(3):
        out = subprocess.run(["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", image],
                             capture_output=True, text=True)
        if out.stdout.strip():
            return out.stdout.strip()
    return None
config = {}
for name in sorted(os.listdir(config_dir)):
    with open(os.path.join(config_dir, name), "rb") as fh:
        config[name] = hashlib.sha256(fh.read()).hexdigest()
bundle = {"claw3d_tag": tag, "commit": commit,
          "claw3d_digest": digest(f"ghcr.io/fewg-ai/claw3d:{tag}", "fewg-claw3d"),
          "openclaw_digest": digest("ghcr.io/openclaw/openclaw:2026.12.2", "fewg-openclaw"),
          "config_sha256": config}
if not bundle["claw3d_digest"] or not bundle["openclaw_digest"]:
    raise SystemExit("release bundle: image digest unresolved; refusing to record an unverifiable bundle")
with open(path, "w", encoding="utf-8") as fh:
    json.dump(bundle, fh, indent=2, sort_keys=True)
print(f"release bundle recorded for {tag}: {len(config)} config files")
PYEOF
log "release bundle recorded in $BUNDLE_DIR"

docker image prune -f >/dev/null 2>&1 || true
log "deployment recorded in $DEPLOY_DIR/history.log"
