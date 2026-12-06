#!/usr/bin/env bash
# Plain chat through the pinned gateway; only the provider and engine are doubles.
set -euo pipefail
cd "$(dirname "$0")/../.."
surface=${1:-default}
case "$surface" in default|direct) ;; *) exit 2 ;; esac
image=ghcr.io/openclaw/openclaw@sha256:f9b7242693175e4f78ebc2e2a8d531ab774b8e1ec8acdd0859c4c9b166ff90f4
group="fewg-broker-ci-$(cat /proc/sys/kernel/random/uuid)"
peer="$group-peer"; gateway="$group-gateway"
cleanup() {
  docker rm -f "$peer" "$gateway" >/dev/null 2>&1 || true
  docker network rm "$group" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker network create --internal "$group" >/dev/null
run=(docker run -d --network "$group" --user 1000:1000 --read-only --cap-drop ALL --security-opt no-new-privileges:true)
"${run[@]}" --name "$peer" --network-alias fewg-strike-engine -e "CI_SURFACE=$surface" \
  -v "$PWD/broker-manager/tests/peer.mjs:/peer.mjs:ro" --entrypoint sleep "$image" 360 >/dev/null
peer_ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$peer")
"${run[@]}" --name "$gateway" --network-alias fewg-openclaw --pids-limit 256 --memory 2g \
  --tmpfs /home/node/.openclaw:uid=1000,gid=1000,mode=700,size=256m --tmpfs /tmp:size=640m,mode=1777 \
  --tmpfs /home/node/.cache:uid=1000,gid=1000,mode=700,size=64m \
  --tmpfs /data:uid=1000,gid=1000,mode=700 --tmpfs /opt/fewg/broker-market:uid=1000,gid=1000,mode=755 \
  -e "CI_PROXY=$peer_ip" -e "CI_SURFACE=$surface" \
  -v "$PWD/agents:/fewg-agents:ro" -v "$PWD/scripts:/fewg-scripts:ro" \
  -v "$PWD/broker-manager:/ci-broker:ro" --entrypoint sh "$image" -ec '
    cp /ci-broker/index.js /ci-broker/openclaw.plugin.json /opt/fewg/broker-market/
    OPENCLAW_GATEWAY_TOKEN=isolated-ci-only node /ci-broker/tests/seed.mjs
    node openclaw.mjs config validate
    exec node openclaw.mjs gateway run --bind custom
  ' >/dev/null
if ! docker exec "$peer" node /peer.mjs; then
  docker logs --tail 30 "$gateway" >&2
  exit 1
fi
