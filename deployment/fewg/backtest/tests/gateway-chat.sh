#!/usr/bin/env bash
# Disposable internal bridge, test-only identities, no operator volumes or ports.
set -euo pipefail
cd "$(dirname "$0")/.."
image=ghcr.io/openclaw/openclaw@sha256:f9b7242693175e4f78ebc2e2a8d531ab774b8e1ec8acdd0859c4c9b166ff90f4
group="fewg-chat-ci-$(cat /proc/sys/kernel/random/uuid)"
peer="$group-peer"
gateway="$group-gateway"
cleanup() {
  docker rm -f "$peer" "$gateway" >/dev/null 2>&1 || true
  docker network rm "$group" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker network create --internal "$group" >/dev/null
run=(docker run -d --network "$group" --user 1000:1000 --read-only --cap-drop ALL --security-opt no-new-privileges:true)
"${run[@]}" --name "$peer" --network-alias fewg-strike-engine-backtest \
  -v "$PWD/tests/chat-peer.cjs:/ci-peer.cjs:ro" --entrypoint sleep "$image" 180 >/dev/null
peer_ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$peer")
"${run[@]}" --name "$gateway" --network-alias fewg-openclaw-backtest --pids-limit 256 --cpus 1 --memory 2g \
  -e "CI_PROXY=$peer_ip" --tmpfs /home/node/.openclaw:uid=1000,gid=1000,mode=700,size=256m \
  --tmpfs /tmp:size=640m,mode=1777 --tmpfs /opt/fewg/replay:uid=1000,gid=1000,mode=0755,exec \
  -v "$PWD/bin:/test-bin:ro" -v "$PWD/seed.mjs:/ci-seed.mjs:ro" \
  -v "$PWD/tests/chat-seed.mjs:/ci-chat-seed.mjs:ro" --entrypoint sh "$image" -ec '
    cp -R /test-bin/. /opt/fewg/replay/
    node /ci-chat-seed.mjs
    node openclaw.mjs approvals set --file /home/node/.openclaw/backtest-exec-policy.json >/dev/null
    exec node openclaw.mjs gateway run --bind custom
  ' >/dev/null
if ! docker exec "$peer" node /ci-peer.cjs; then
  docker logs --tail 25 "$gateway" >&2
  exit 1
fi
