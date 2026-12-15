#!/usr/bin/env bash
# Seed-race regression (Claw3D #33 items 5 and 9). Runs deploy.sh's real
# seed and cron phases (scripts/seed-lib.sh) twice against disposable
# volumes, with a fake Compose that models a stale running Studio and
# the gateway cron store (tests/fake_compose.py). Asserts that both
# floors survive, that the second deploy changes no seeded byte, that
# exactly one chant and one disk cron exist, and that the GitOps
# Telegram seed is valid, closed and secret-free, and that only the
# Picker may spawn, and only the Technical Evaluator. A mutation check then
# seeds Studio before stopping it and requires the race to be detected,
# so this test cannot pass vacuously. No network, .env or operator data.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
fewg="$(dirname "$here")"
lib="$fewg/scripts/seed-lib.sh"
image=ghcr.io/openclaw/openclaw@sha256:f9b7242693175e4f78ebc2e2a8d531ab774b8e1ec8acdd0859c4c9b166ff90f4

work="$(mktemp -d)"
tag="fewg-seedrace-$$"
vol_config="$tag-config" vol_workspace="$tag-workspace" vol_data="$tag-data"
cleanup() {
  docker volume rm -f "$vol_config" "$vol_workspace" "$vol_data" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

log() { printf '[seed-race] %s\n' "$*"; }
check() { printf '[seed-race] FAIL: %s\n' "$*" >&2; exit 1; }

# Disposable deploy directory: the real scripts/agents/backtest, test secrets.
export DEPLOY_DIR="$work/deploy"
mkdir -p "$DEPLOY_DIR/secrets"
cp -R "$fewg/scripts" "$fewg/agents" "$fewg/backtest" "$DEPLOY_DIR/"

rand() { python3 -c 'import secrets, sys; print(secrets.token_urlsafe(64)[:int(sys.argv[1])])' "$1"; }
managed_token="7$(rand 8 | tr -dc 0-9)1:$(rand 35)"
inline_token="8$(rand 8 | tr -dc 0-9)1:$(rand 35)"
printf '%s\n' "$managed_token" > "$DEPLOY_DIR/secrets/telegram-bot-token"
OPENCLAW_GATEWAY_TOKEN="seedrace-$(rand 24)"
STUDIO_ACCESS_TOKEN="seedrace-$(rand 24)"
export OPENCLAW_GATEWAY_TOKEN STUDIO_ACCESS_TOKEN
export FEWG_TELEGRAM_ALLOW_FROM="tg:111111111, 222222222,tg:111111111" FEWG_BACKTEST_OFFICE=1
export FEWG_TELEGRAM_STRATEGY3_GROUP_ID="-1001234567890"
export FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID="12" FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID="34"

export FAKE_STATE="$work/state" FAKE_IMAGE="$image" SEEDRACE_DIR="$here"
export FAKE_CONFIG_VOLUME="$vol_config" FAKE_WORKSPACE_VOLUME="$vol_workspace" FAKE_DATA_VOLUME="$vol_data"
export OPENCLAW_CONFIG_VOLUME="$vol_config"
mkdir -p "$FAKE_STATE"

# deploy.sh's seed, start and cron phases in a fresh errexit shell (an
# `||` around a function would silently disable set -e inside it).
deploy_run() {
  # shellcheck disable=SC2016
  bash -c '
set -euo pipefail
log() { printf "[fewg-deploy] %s\n" "$*"; }
fail() { printf "[fewg-deploy] ERROR: %s\n" "$*" >&2; exit 1; }
COMPOSE=(python3 -B "$SEEDRACE_DIR/fake_compose.py")
. "$1"
seed_configs
"${COMPOSE[@]}" up -d
[ "$2" = seed-only ] || reconcile_crons' deploy "$1" "${3:-full}" >"$2" 2>&1
}

as_node() {
  docker run --rm -i --network none --user 1000:1000 \
    -v "$vol_config:/home/node/.openclaw" -v "$vol_workspace:/home/node/.openclaw/workspace" \
    -v "$vol_data:/data" "$@"
}

# Stale state a pre-2026-12-06 Studio held: a retired strike floor and no
# production floor. Gateway config with an inline token and open access.
stale_settings='{"activeFloorId":"strike","officeFloors":{"strike":{"floorId":"strike","gatewayUrl":"ws://fewg-openclaw:18789"}}}'
reset_volumes() {
  docker volume rm -f "$vol_config" "$vol_workspace" "$vol_data" >/dev/null 2>&1 || true
  for vol in "$vol_config" "$vol_workspace" "$vol_data"; do
    docker volume create "$vol" >/dev/null
    docker run --rm --network none --cap-add DAC_OVERRIDE --cap-add CHOWN -v "$vol:/mnt" alpine:3.22 \
      sh -c 'chown 1000:1000 /mnt && chmod 700 /mnt'
  done
  INLINE="$inline_token" STALE="$stale_settings" as_node -e INLINE -e STALE --entrypoint node "$image" -e '
const fs = require("fs");
fs.mkdirSync("/data/openclaw/claw3d", { recursive: true });
fs.writeFileSync("/data/openclaw/claw3d/settings.json", process.env.STALE);
fs.writeFileSync("/home/node/.openclaw/openclaw.json", JSON.stringify({ channels: { telegram: {
  enabled: true, botToken: process.env.INLINE, dmPolicy: "open", allowFrom: ["*"], groupPolicy: "open",
  accounts: { default: { botToken: process.env.INLINE, dmPolicy: "open", groupAllowFrom: ["*"] } } } } }));'
  rm -f "$FAKE_STATE"/*.json
  python3 -c 'import json,sys; json.dump({"running": True, "memory": sys.argv[1]}, open(sys.argv[2], "w"))' \
    "$stale_settings" "$FAKE_STATE/studio.json"
}

# Hash every seeded file in both volumes plus the gateway cron store
# (logs/ holds the CLI log of this test's own schema check).
state_digest() {
  as_node --entrypoint sh "$image" -c \
    'find /home/node/.openclaw /data -path /home/node/.openclaw/logs -prune -o -type f -print0 | sort -z | xargs -0 sha256sum'
  sha256sum "$FAKE_STATE/cron.json"
}

assert_seeded() {
  as_node -e MANAGED="$managed_token" -e INLINE="$inline_token" --entrypoint node "$image" -e '
const assert = require("node:assert/strict");
const fs = require("fs");
const read = (f) => JSON.parse(fs.readFileSync(f, "utf8"));
const s = read("/data/openclaw/claw3d/settings.json");
assert.equal(s.officeFloors?.production?.gatewayUrl, "ws://fewg-openclaw:18789", "production floor lost");
assert.equal(s.officeFloors.strike, undefined, "retired strike floor survived");
assert.equal(s.activeFloorId, "production");
assert.equal(read("/data/openclaw/claw3d/settings.backtest.json").officeFloors["fewg-backtest"].floorId, "fewg-backtest");
const raw = fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8");
assert.ok(!raw.includes(process.env.MANAGED) && !raw.includes(process.env.INLINE), "token in openclaw.json");
const t = JSON.parse(raw).channels.telegram;
const file = "/home/node/.openclaw/fewg-secrets/telegram-bot-token";
assert.equal(t.enabled, true);
assert.equal(t.tokenFile, file);
assert.ok(!("botToken" in t) && !("botToken" in t.accounts.default) && !("tokenFile" in t.accounts.default));
assert.equal(t.dmPolicy, "pairing");
assert.equal(t.groupPolicy, "allowlist");
assert.equal(t.accounts.default.dmPolicy, "pairing");
assert.deepEqual(t.allowFrom, ["tg:111111111", "222222222"]);
assert.deepEqual(t.accounts.default.groupAllowFrom, []);
const st = fs.lstatSync(file);
assert.ok(st.isFile() && (st.mode & 0o777) === 0o600 && st.uid === 1000, "token file shape");
assert.equal((fs.statSync("/home/node/.openclaw/fewg-secrets").mode & 0o777), 0o700);
assert.equal(fs.readFileSync(file, "utf8").trim(), process.env.MANAGED);
const entries = JSON.parse(raw).agents.entries;
assert.deepEqual(entries["strike-picker"].subagents,
  { allowAgents: ["technical-evaluator"], requireAgentId: true });
assert.equal(JSON.parse(raw).agents.defaults.subagents.maxSpawnDepth, 1, "spawned children must be leaves");
assert.deepEqual(entries["strike-picker"].tools.alsoAllow,
  ["exec", "process", "session_status", "sessions_spawn", "sessions_yield"]);
for (const id of ["strike-checker", "strike-improver", "technical-evaluator"]) {
  assert.equal(entries[id].subagents, undefined, id + " may spawn");
  assert.deepEqual(entries[id].tools.alsoAllow, ["exec", "process", "session_status"], id + " tools");
}
assert.deepEqual(entries["technical-evaluator"].skills, ["technical-evaluate"]);
// Strategy 3 agents: narrow registration, exact approvals, topic
// bindings, owner-only group config, roster roles, seeded workspaces.
const plan = JSON.parse(s.office["ws://fewg-openclaw:18789"].companyPlanJson);
const roleIds = plan.roles.map((r) => r.id);
for (const [id, skill] of [["strategy3-picker", "strategy3-picker"],
                           ["strategy3-tracker", "strategy3-tracker"],
                           ["strategy3-risk-guardian", "strategy3-risk-guardian"],
                           ["strategy3-researcher", "strategy3-researcher"],
                           ["strategy3-index-pricing", "strategy3-index-pricing"]]) {
  const e = entries[id];
  assert.ok(e, id + " not seeded");
  assert.equal(e.workspace, "/home/node/.openclaw/workspace-" + id);
  assert.equal(e.agentDir, "/home/node/.openclaw/agents/" + id + "/agent");
  assert.equal(e.model.primary, "openai/gpt-6-luna", id + " model");
  assert.deepEqual(e.tools.alsoAllow, ["exec", "process", "session_status"], id + " tools");
  assert.deepEqual(e.tools.exec,
    { security: "allowlist", ask: "on-miss", host: "gateway" }, id + " exec");
  assert.deepEqual(e.skills, [skill], id + " skills");
  assert.ok(roleIds.includes(id), id + " roster role missing");
  for (const f of ["AGENTS.md", "IDENTITY.md", "SOUL.md",
                   "skills/" + skill + "/SKILL.md", "skills/" + skill + "/scripts/run.py"]) {
    assert.ok(fs.existsSync("/home/node/.openclaw/workspace-" + id + "/" + f),
      id + " workspace missing " + f);
  }
}
assert.ok(s.office["ws://fewg-openclaw:18789"].companyRoleTitles
  .includes("Strategy 3 Picker"), "picker title missing");
assert.ok(s.office["ws://fewg-openclaw:18789"].companyRoleTitles
  .includes("Strategy 3 Tracker"), "tracker title missing");
assert.ok(s.office["ws://fewg-openclaw:18789"].companyRoleTitles
  .includes("Strategy 3 Risk Guardian"), "risk guardian title missing");
assert.ok(s.office["ws://fewg-openclaw:18789"].companyRoleTitles
  .includes("Strategy 3 Researcher"), "researcher title missing");
assert.ok(s.office["ws://fewg-openclaw:18789"].companyRoleTitles
  .includes("Strategy 3 Index Pricing"), "index-pricing title missing");
const approvals = read("/home/node/.openclaw/exec-approvals.json");
assert.deepEqual(approvals.agents["strategy3-picker"], {
  security: "allowlist", ask: "on-miss",
  allowlist: [{ pattern: "python3",
    argPattern: "^skills/strategy3-picker/scripts/run\\.py --now$" }],
});
assert.deepEqual(approvals.agents["strategy3-risk-guardian"], {
  security: "allowlist", ask: "on-miss",
  allowlist: [{ pattern: "python3",
    argPattern: "^skills/strategy3-risk-guardian/scripts/run\\.py --now$" }],
});
assert.deepEqual(approvals.agents["strategy3-researcher"], {
  security: "allowlist", ask: "on-miss",
  allowlist: [{ pattern: "python3",
    argPattern: "^skills/strategy3-researcher/scripts/run\\.py --now$" }],
});
assert.deepEqual(approvals.agents["strategy3-index-pricing"], {
  security: "allowlist", ask: "on-miss",
  allowlist: [
    { pattern: "python3", argPattern: "^skills/strategy3-index-pricing/scripts/run\\.py --quote [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]+ (CE|PE)( --entry [0-9]+(\\.[0-9]{1,2})?)?( --qty [0-9]+)?$" },
    { pattern: "python3", argPattern: "^skills/strategy3-index-pricing/scripts/run\\.py --top-picks$" },
    { pattern: "python3", argPattern: "^skills/strategy3-index-pricing/scripts/run\\.py --position$" },
  ],
});
assert.deepEqual(approvals.agents["strategy3-tracker"], {
  security: "allowlist", ask: "on-miss",
  allowlist: [
    { pattern: "python3", argPattern: "^skills/strategy3-tracker/scripts/run\\.py --add [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]+ (CE|PE) [0-9]+(\\.[0-9]{1,2})? [0-9]+$" },
    { pattern: "python3", argPattern: "^skills/strategy3-tracker/scripts/run\\.py --status$" },
    { pattern: "python3", argPattern: "^skills/strategy3-tracker/scripts/run\\.py --close( [0-9]+)?$" },
    { pattern: "python3", argPattern: "^skills/strategy3-tracker/scripts/run\\.py --check-alerts$" },
  ],
});
const bindings = JSON.parse(raw).bindings || [];
assert.deepEqual(
  bindings.filter((b) => b.agentId.startsWith("strategy3-")),
  [
    { agentId: "strategy3-picker",
      match: { channel: "telegram", peer: { kind: "group", id: "-1001234567890:topic:12" } } },
    { agentId: "strategy3-tracker",
      match: { channel: "telegram", peer: { kind: "group", id: "-1001234567890:topic:34" } } },
  ], "strategy3 topic bindings");
assert.equal(t.groupPolicy, "allowlist", "group policy must stay allowlist");
assert.deepEqual(t.groupAllowFrom, ["tg:111111111", "222222222"], "groupAllowFrom owner only");
assert.ok(!("*" in (t.groups || {})), "wildcard group entry seeded");
const group = t.groups["-1001234567890"];
assert.ok(group, "strategy3 group config missing");
assert.equal(group.requireMention, false);
assert.equal(group.groupPolicy, "allowlist");
assert.deepEqual(group.allowFrom, ["tg:111111111", "222222222"]);
assert.deepEqual(group.topics["12"],
  { requireMention: false, allowFrom: ["tg:111111111", "222222222"] });
assert.deepEqual(group.topics["34"],
  { requireMention: false, allowFrom: ["tg:111111111", "222222222"] });
console.log("seeded state OK");'
  # Schema-check the seeded channel and agent sections with the pinned
  # gateway (agents covers the Picker's subagents spawn grant).
  as_node --entrypoint sh "$image" -c 'node -e "
const fs = require(\"fs\");
const c = JSON.parse(fs.readFileSync(\"/home/node/.openclaw/openclaw.json\", \"utf8\"));
fs.writeFileSync(\"/tmp/channels.json\", JSON.stringify({ channels: c.channels }));
fs.writeFileSync(\"/tmp/agents.json\", JSON.stringify({ agents: c.agents, bindings: c.bindings }));" &&
    OPENCLAW_CONFIG_PATH=/tmp/channels.json node openclaw.mjs config validate >/dev/null ||
    { echo "seeded Telegram channel config rejected by the pinned gateway schema" >&2; exit 1; }
    OPENCLAW_CONFIG_PATH=/tmp/agents.json node openclaw.mjs config validate >/dev/null ||
    { echo "seeded agents config rejected by the pinned gateway schema" >&2; exit 1; }' ||
    check "seeded config rejected by the pinned gateway schema"
  python3 - "$FAKE_STATE/cron.json" <<'PY'
import json, sys
jobs = json.load(open(sys.argv[1]))
names = [job["name"] for job in jobs]
for name in ("pop-amma daily disk check", "pooja priest hanuman chant",
             "strategy3-tracker alert check",
             "strategy3-risk-guardian hourly update"):
    assert names.count(name) == 1, f"{name}: {names.count(name)} jobs"
tracker = next(job for job in jobs if job["name"] == "strategy3-tracker alert check")
assert tracker["schedule"]["expr"] == "*/5 9-15 * * 1-5", tracker["schedule"]
assert tracker["schedule"]["tz"] == "Asia/Kolkata", tracker["schedule"]
guardian = {job["name"]: job["schedule"]["expr"] for job in jobs
            if job["name"].startswith("strategy3-risk-guardian")}
assert guardian == {
    "strategy3-risk-guardian hourly update": "0 * * * *"}, guardian
print("cron store OK: one disk check, one chant, one strategy3 alert check (trading-window), one hourly risk-guardian update")
PY
}

log "deploy 1 (stale Studio running, inline Telegram token, open access)"
reset_volumes
deploy_run "$lib" "$work/deploy1.log" || { cat "$work/deploy1.log"; check "first deploy failed"; }
assert_seeded
# Tracker state written at runtime must survive the next deploy's seed
# copy (copyTree never deletes extra workspace files).
as_node --entrypoint sh "$image" -c \
  'printf "{\"sentinel\":true}\n" > /home/node/.openclaw/workspace-strategy3-tracker/strategy3-tracker-state.json'
state_digest >"$work/digest1"

log "deploy 2 (unchanged release)"
deploy_run "$lib" "$work/deploy2.log" || { cat "$work/deploy2.log"; check "second deploy failed"; }
assert_seeded
state_digest >"$work/digest2"
diff -u "$work/digest1" "$work/digest2" || check "second deploy changed seeded state"
log "second deploy is byte-identical"

if grep -qF -e "$managed_token" -e "$inline_token" "$work"/deploy*.log; then
  check "a Telegram token appeared in deploy output"
fi

log "strategy3 topic ids unset: no bindings seeded, agents still seeded"
saved_group="$FEWG_TELEGRAM_STRATEGY3_GROUP_ID"
saved_picker="$FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID"
saved_tracker="$FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID"
unset FEWG_TELEGRAM_STRATEGY3_GROUP_ID FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID \
  FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID
deploy_run "$lib" "$work/deploy-unset.log" || { cat "$work/deploy-unset.log"; check "deploy without strategy3 ids failed"; }
grep -q "no bindings seeded" "$work/deploy-unset.log" || { cat "$work/deploy-unset.log"; check "unset strategy3 ids not logged"; }
as_node --entrypoint node "$image" -e '
const c = JSON.parse(require("fs").readFileSync("/home/node/.openclaw/openclaw.json", "utf8"));
const left = (c.bindings || []).filter((b) => b.agentId.startsWith("strategy3-"));
if (left.length) throw new Error("strategy3 bindings seeded without ids: " + JSON.stringify(left));
if (!c.agents.entries["strategy3-picker"] || !c.agents.entries["strategy3-tracker"] ||
    !c.agents.entries["strategy3-risk-guardian"] ||
    !c.agents.entries["strategy3-researcher"] ||
    !c.agents.entries["strategy3-index-pricing"]) {
  throw new Error("strategy3 agents lost when topic ids unset");
}'
export FEWG_TELEGRAM_STRATEGY3_GROUP_ID="$saved_group"
export FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID="$saved_picker"
export FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID="$saved_tracker"

log "withdraw the Telegram secret"
rm "$DEPLOY_DIR/secrets/telegram-bot-token"
deploy_run "$lib" "$work/deploy3.log" || { cat "$work/deploy3.log"; check "deploy without Telegram failed"; }
as_node --entrypoint node "$image" -e '
const fs = require("fs");
if (fs.existsSync("/home/node/.openclaw/fewg-secrets/telegram-bot-token")) throw new Error("token copy kept");
const t = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8")).channels.telegram;
if (t.enabled !== false) throw new Error("withdrawn channel still enabled");'

log "malformed Telegram secret must stop the deploy without echoing it"
printf 'TELEGRAM_BOT_TOKEN=%s\n' "$managed_token" > "$DEPLOY_DIR/secrets/telegram-bot-token"
if deploy_run "$lib" "$work/deploy4.log"; then
  check "malformed Telegram secret was accepted"
fi
grep -q "refusing to seed Telegram" "$work/deploy4.log" || { cat "$work/deploy4.log"; check "wrong failure"; }
if grep -qF "$managed_token" "$work/deploy4.log"; then check "malformed secret echoed"; fi
rm "$DEPLOY_DIR/secrets/telegram-bot-token"

log "mutation: seeding Studio before stopping it must be detected"
mutant="$work/seed-lib.mutant.sh"
python3 - "$lib" "$mutant" <<'PY'
import sys
lines = open(sys.argv[1]).read().splitlines(keepends=True)
stop = [i for i, line in enumerate(lines) if "stop fewg-claw3d" in line]
gate = [i for i, line in enumerate(lines) if "FEWG_BACKTEST_OFFICE:-0} == 1" in line]
assert len(stop) == 1 and len(gate) == 1 and stop[0] < gate[0], "seed-lib.sh layout changed"
line = lines.pop(stop[0])
lines.insert(gate[0] - 1, line)
open(sys.argv[2], "w").write("".join(lines))
PY
reset_volumes
deploy_run "$mutant" "$work/mutant.log" seed-only || { cat "$work/mutant.log"; check "mutant deploy failed"; }
if as_node --entrypoint node "$image" -e '
const s = JSON.parse(require("fs").readFileSync("/data/openclaw/claw3d/settings.json", "utf8"));
process.exit(s.officeFloors?.production ? 0 : 1);'; then
  check "fake Compose no longer models the Studio race (mutant kept the production floor)"
fi
log "mutant lost the production floor as expected"

log "PASS: seed race, idempotent redeploy, single crons, Telegram GitOps seed, evaluator spawn grant, strategy3 agents/bindings/state"
