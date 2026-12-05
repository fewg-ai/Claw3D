#!/usr/bin/env bash
# Backs up FEWG Claw3D persistent configuration (gateway config, Studio
# settings, TLS state, deployment env). Backups contain credentials:
# the backup directory is mode 700 and must stay on the VM.
# Usage: backup.sh [label]   (keeps the newest 7 backups)
set -euo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/opt/fewg/claw3d}"
LABEL="${1:-manual}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$DEPLOY_DIR/backups/fewg-claw3d-${LABEL}-${STAMP}.tar.gz"

mkdir -p "$DEPLOY_DIR/backups"
chmod 700 "$DEPLOY_DIR/backups"

# Volume contents are read through a throwaway container so file ownership
# inside the tarball stays consistent.
docker run --rm \
  -v fewg-claw3d-openclaw-config:/src/openclaw-config:ro \
  -v fewg-claw3d-openclaw-workspace:/src/openclaw-workspace:ro \
  -v fewg-claw3d-claw3d-data:/src/claw3d-data:ro \
  -v fewg-claw3d-caddy-data:/src/caddy-data:ro \
  -v "$DEPLOY_DIR/backups:/dst" \
  alpine:3.22 tar -czf "/dst/$(basename "$OUT")" -C /src . 2>/dev/null || {
    echo "backup skipped: volumes not present yet"
    exit 0
  }

# Deployment env + history (contains tokens; same restricted directory).
tar -czf "$OUT.env.tgz" -C "$DEPLOY_DIR" .env history.log 2>/dev/null || true
chmod 600 "$OUT" "$OUT.env.tgz" 2>/dev/null || true

find "$DEPLOY_DIR/backups" -maxdepth 1 -name 'fewg-claw3d-*.tar.gz' -printf '%T@ %p\n' 2>/dev/null | sort -rn | tail -n +8 | cut -d' ' -f2- | while read -r old; do
  rm -f "$old" "$old.env.tgz"
done

echo "backup written: $OUT"
