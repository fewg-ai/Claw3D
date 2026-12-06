#!/usr/bin/env bash
# Disposable offline test of the actual pinned gateway parser, command loader
# and canonical (SQLite) exec policy. No operator volume, .env, identity or DB.
set -euo pipefail
cd "$(dirname "$0")/.."
image=ghcr.io/openclaw/openclaw@sha256:f9b7242693175e4f78ebc2e2a8d531ab774b8e1ec8acdd0859c4c9b166ff90f4
docker run --rm -i --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --user 1000:1000 --tmpfs /home/node/.openclaw:uid=1000,gid=1000,mode=700,size=256m \
  --tmpfs /tmp:size=640m,mode=1777 --tmpfs /opt/fewg/replay:uid=1000,gid=1000,mode=0755,exec \
  -v "$PWD/bin:/test-bin:ro" \
  -v "$PWD/seed.mjs:/fewg-seed.mjs:ro" --entrypoint sh "$image" -es <<'SH'
cp -R /test-bin/. /opt/fewg/replay/
node --input-type=module -e 'import {seedGateway,root} from "/fewg-seed.mjs"; seedGateway(root,"ci@example.test")'
node openclaw.mjs config validate
node openclaw.mjs approvals set --file "$HOME/.openclaw/backtest-exec-policy.json" >/dev/null
node openclaw.mjs approvals get --json > "$HOME/.openclaw/test-approvals.json"
node openclaw.mjs agents list --json > "$HOME/.openclaw/test-agents.json"
node openclaw.mjs plugins inspect fewg-recorded-replay --runtime --json > "$HOME/.openclaw/test-plugin.json"
node --input-type=module <<'JS'
import assert from "node:assert/strict";
import fs from "node:fs";
import {root,roles,argPattern} from "/fewg-seed.mjs";
const read = file => JSON.parse(fs.readFileSync(root + "/" + file));
const ids = Object.keys(roles).map(role => `backtest-strike-${role}`).sort();
assert.deepEqual(read("test-agents.json").map(a => a.id).sort(), ids);
const policy = read("test-approvals.json").file;
assert.deepEqual(Object.keys(policy.agents).sort(), ids);
for (const role of Object.keys(roles)) {
  const a = policy.agents[`backtest-strike-${role}`];
  assert.equal(a.ask, "off"); assert.equal(a.security, "allowlist");
  assert.deepEqual(a.allowlist.map(e => [e.pattern, e.argPattern]), [[`/opt/fewg/replay/${role}`, argPattern]]);
  assert.equal(fs.statSync(`/opt/fewg/replay/${role}`).mode & 0o111, 0o111);
}
const plugin = read("test-plugin.json");
assert.match(JSON.stringify(plugin), /"replay"/);
console.log("Gateway registrations + canonical approvals OK");
JS
if /opt/fewg/replay/picker --now; then exit 1; else test "$?" = 3; fi
SH
