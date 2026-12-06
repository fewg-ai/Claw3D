#!/usr/bin/env bash
# Manage only the optional backtest gateway from an immutable release directory.
set -euo pipefail
cd "$(dirname "$0")"
die() { echo "$*" >&2; exit 1; }
svc=fewg-openclaw-backtest
vol=fewg-backtest-office-openclaw-config
project=fewg-backtest-office
case "${1:-}" in
  prepare-networks) exec bash networks.sh ensure ;;
  start|stop) ;;
  *) die 'Usage: office.sh prepare-networks|start|stop' ;;
esac
[[ ${BACKTEST_OPENCLAW_DIGEST:-} =~ ^sha256:[a-f0-9]{64}$ ]] || die "Set reviewed BACKTEST_OPENCLAW_DIGEST"
image="ghcr.io/openclaw/openclaw@$BACKTEST_OPENCLAW_DIGEST"
compose=(docker compose --env-file /dev/null -p "$project" -f compose.yml --profile backtest)
if [[ $1 == stop ]]; then exec "${compose[@]}" stop "$svc"; fi
bash networks.sh check
[[ -f ${BACKTEST_ALLOWED_EMAILS_FILE:?path to gate email allowlist required} ]] || die "Missing gate allowlist"
[[ $(docker inspect --format '{{.State.Running}}' "$svc" 2>/dev/null || true) != true ]] || die "Stop the backtest gateway before changing its seed"
docker pull "$image"
docker volume create --label "io.fewg.office=backtest" "$vol" >/dev/null
[[ $(docker volume inspect -f '{{index .Labels "io.fewg.office"}}' "$vol") == backtest ]] || die "Unexpected volume owner"
base=(docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true --tmpfs "/tmp:size=640m,mode=1777" --mount "type=volume,src=$vol,dst=/home/node/.openclaw")
"${base[@]}" --user 0:0 --cap-add CHOWN --entrypoint chown "$image" 1000:1000 /home/node/.openclaw
seed=("${base[@]}" --user 1000:1000 --mount "type=bind,src=$PWD/bin,dst=/opt/fewg/replay,readonly" --entrypoint sh)
# HOME here belongs to the non-root container, not the operator.
# shellcheck disable=SC2016
"${seed[@]}" --mount "type=bind,src=$PWD/seed.mjs,dst=/fewg-seed.mjs,readonly" \
  --mount "type=bind,src=$(realpath "$BACKTEST_ALLOWED_EMAILS_FILE"),dst=/fewg-allowed-emails,readonly" \
  "$image" -ec '
    test -x /usr/bin/python3 && test -x /opt/fewg/replay/picker
    chmod 700 "$HOME/.openclaw"
    node /fewg-seed.mjs gateway
    node openclaw.mjs config validate
    node openclaw.mjs approvals set --file "$HOME/.openclaw/backtest-exec-policy.json" >/dev/null
  '
"${compose[@]}" up --no-deps --wait -d "$svc"
