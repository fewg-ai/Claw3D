#!/usr/bin/env bash
# FEWG Claw3D smoke tests. Runs on fewgvm after deployment.
# Exits non-zero on the first failed check; prints one line per check.
set -uo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/opt/fewg/claw3d}"
COMPOSE=(docker compose --project-name fewg-claw3d --project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/compose.yml")
BASE="https://fewg.publicvm.com"
FAILURES=0

pass() { printf 'PASS: %s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; FAILURES=$((FAILURES + 1)); }
# Substring test without a pipe: grep -q in a pipefail pipeline races.
contains() {
  case "$1" in *"$2"*) return 0 ;; *) return 1 ;; esac
}

# Parse .env as data, never source it as shell (see deploy.sh).
while IFS='=' read -r env_key env_value || [ -n "$env_key" ]; do
  case "$env_key" in
    ''|'#'*) continue ;;
    esac
      env_value="${env_value%\"}"
        env_value="${env_value#\"}"
          env_value="${env_value%\'}"
            env_value="${env_value#\'}"
              export "${env_key}=${env_value}"
              done < "$DEPLOY_DIR/.env"

# 1. All containers healthy (allow up to 3 minutes to settle; a
# container in a restart loop still fails the check).
deadline=$((SECONDS + 180))
unhealthy_lines() {
  "${COMPOSE[@]}" ps --format '{{.Name}} {{.Health}}' | grep -v ' healthy$' || true
}
while [ -n "$(unhealthy_lines)" ]; do
  if [ "$SECONDS" -ge "$deadline" ]; then break; fi
  sleep 10
done
if [ -n "$(unhealthy_lines)" ]; then
  fail "not all containers are healthy"
  "${COMPOSE[@]}" ps
else
  pass "all containers healthy"
fi

# 2. Internal Studio health with and without the access cookie.
code="$("${COMPOSE[@]}" exec -T fewg-claw3d node -e "fetch('http://127.0.0.1:3000/api/health',{headers:{Cookie:'studio_access='+process.env.STUDIO_ACCESS_TOKEN}}).then(r=>console.log(r.status)).catch(()=>console.log(0))")"
if [ "$code" = "200" ]; then pass "Studio /api/health returns 200 with access cookie"; else fail "Studio /api/health with cookie returned $code"; fi
code="$("${COMPOSE[@]}" exec -T fewg-claw3d node -e "fetch('http://127.0.0.1:3000/api/health').then(r=>console.log(r.status)).catch(()=>console.log(0))")"
if [ "$code" = "401" ]; then pass "Studio /api/health returns 401 without access cookie"; else fail "Studio /api/health without cookie returned $code (expected 401)"; fi

# 3. Gateway WebSocket through the Studio proxy (browser-equivalent path).
if "${COMPOSE[@]}" exec -T fewg-claw3d node /fewg-scripts/ws-probe.mjs 2>/dev/null ||
   "${COMPOSE[@]}" run --rm --no-deps -v "$DEPLOY_DIR/scripts:/fewg-scripts:ro" --entrypoint node fewg-claw3d /fewg-scripts/ws-probe.mjs; then
  pass "gateway WebSocket connect succeeds via Studio proxy"
else
  fail "gateway WebSocket probe failed"
fi

# 4. Public HTTPS: valid TLS, HTTP redirects to HTTPS.
if curl -fsS --max-time 20 "$BASE/oauth2/ping" >/dev/null 2>&1 || curl -sS --max-time 20 -o /dev/null "$BASE/" 2>/dev/null; then
  pass "HTTPS responds with a trusted certificate"
else
  fail "HTTPS request failed (certificate or connectivity)"
fi
redirect="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code} %{redirect_url}' http://fewg.publicvm.com/ || true)"
case "$redirect" in
  301*https://*|302*https://*|307*https://*|308*https://*) pass "HTTP redirects to HTTPS ($redirect)" ;;
  *) fail "HTTP did not redirect to HTTPS ($redirect)" ;;
esac

# 5. Unauthenticated access is blocked (Google sign-in redirect, no app data).
code="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$BASE/" || echo 000)"
case "$code" in
  302|303|401) pass "unauthenticated / is blocked ($code)" ;;
  *) fail "unauthenticated / returned $code (expected redirect/401)" ;;
esac
code="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$BASE/api/health" || echo 000)"
case "$code" in
  302|303|401) pass "unauthenticated /api/health is blocked ($code)" ;;
  *) fail "unauthenticated /api/health returned $code (expected redirect/401)" ;;
esac
code="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' "$BASE/api/gateway/ws" || echo 000)"
if [ "$code" != "101" ]; then pass "unauthenticated WebSocket upgrade is blocked ($code)"; else fail "unauthenticated WebSocket upgrade succeeded (101)"; fi
# OpenClaw Control UI sits behind the same Google gate.
# The unauthenticated redirect below also fires via the Studio
# catch-all, so it cannot prove the /openclaw route exists. Assert
# the running proxy mounted the deployed Caddyfile (stale single-file
# bind mounts served a pre-route config on 2026-12-08).
if docker exec fewg-reverse-proxy grep -q '@openclaw' /etc/caddy/Caddyfile 2>/dev/null; then
  pass "reverse-proxy serves the deployed Caddyfile (@openclaw route present)"
else
  fail "reverse-proxy Caddyfile is stale (@openclaw route missing)"
fi
code="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$BASE/openclaw/" || echo 000)"
case "$code" in
  302|303|401) pass "unauthenticated /openclaw/ is blocked ($code)" ;;
  *) fail "unauthenticated /openclaw/ returned $code (expected redirect/401)" ;;
esac
code="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' "$BASE/openclaw/ws" || echo 000)"
if [ "$code" != "101" ]; then pass "unauthenticated /openclaw/ws upgrade is blocked ($code)"; else fail "unauthenticated /openclaw/ws upgrade succeeded (101)"; fi

# Mobile app gateway route (/gateway): the one route without the
# Google gate. The WebSocket upgrade itself succeeds, but the
# gateway must reject the connect without a bootstrap token +
# paired device, and a spoofed trusted-proxy identity header must
# not authenticate (Caddy strips it on this route).
if docker exec fewg-reverse-proxy grep -q '@gateway' /etc/caddy/Caddyfile 2>/dev/null; then
  pass "reverse-proxy serves the deployed Caddyfile (@gateway route present)"
else
  fail "reverse-proxy Caddyfile is stale (@gateway route missing)"
fi
if "${COMPOSE[@]}" exec -T fewg-claw3d node /fewg-scripts/mobile-gateway-probe.mjs 2>/dev/null ||
   "${COMPOSE[@]}" run --rm --no-deps -v "$DEPLOY_DIR/scripts:/fewg-scripts:ro" --entrypoint node fewg-claw3d /fewg-scripts/mobile-gateway-probe.mjs; then
  pass "mobile /gateway route rejects unauthenticated and spoofed-identity connects"
else
  fail "mobile /gateway probe failed (unauthenticated or spoofed connect may have been accepted)"
fi
if "${COMPOSE[@]}" exec -T fewg-openclaw sh -c 'grep -q "\"publicUrl\": \"wss://fewg.publicvm.com/gateway\"" /home/node/.openclaw/openclaw.json'; then
  pass "device-pair publicUrl seeded for mobile setup codes"
else
  fail "device-pair publicUrl missing from gateway config"
fi

# 6. Only the reverse proxy publishes host ports.
published="$(docker ps --format '{{.Names}} {{.Ports}}' | grep -v '^fewg-reverse-proxy' | grep -E '0\.0\.0\.0:|:::' || true)"
if [ -z "$published" ]; then pass "no internal service ports are published"; else fail "unexpected published ports: $published"; fi

# 7. Idle token policy: 2026.12.2 retired the heartbeat monitor, so
# the live config must carry no heartbeat key, tools stay minimal,
# the only scheduled agent turns are the housekeeping disk check and
# the jega-monitor daily strategy check (section 20), and no Strike
# agent has a cron job.
if "${COMPOSE[@]}" exec -T fewg-openclaw sh -c '! grep -q "\"heartbeat\"" /home/node/.openclaw/openclaw.json && grep -q "\"profile\": \"minimal\"" /home/node/.openclaw/openclaw.json'; then
  pass "no heartbeat monitor and tools profile minimal (zero idle tokens)"
else
  fail "gateway config shows a heartbeat key or non-minimal tools profile"
fi
if "${COMPOSE[@]}" exec -T fewg-openclaw sh -c 'test -f /home/node/.openclaw/cron/jobs.json && ! grep -q "strike-" /home/node/.openclaw/cron/jobs.json'; then
  pass "no Strike cron jobs (zero idle tokens)"
else
  fail "cron jobs reference a Strike agent"
fi

# 8. Gateway auth mode: trusted-proxy (Google-gate identity). A
# token-mode config would leave the office connected but scopeless.
if "${COMPOSE[@]}" exec -T fewg-openclaw sh -c 'grep -q "\"mode\": \"trusted-proxy\"" /home/node/.openclaw/openclaw.json'; then
  pass "gateway auth mode is trusted-proxy"
else
  fail "gateway auth mode is not trusted-proxy"
fi

# 9. Default company identity: Fewg is the seeded company and
# pop-amma is recorded as its housekeeping employee agent.
if "${COMPOSE[@]}" exec -T fewg-claw3d node -e 'const fs=require("fs"); const s=JSON.parse(fs.readFileSync("/data/openclaw/claw3d/settings.json","utf8")); const o=s.office?.["ws://fewg-openclaw:18789"]; const titles=["Housekeeping Caretaker","Strike Picker","Strike Checker","Strike Improver","Technical Evaluator","Strategy Monitor","Strategy Builder","Strategy Backtester","Strategy 3 Picker","Strategy 3 Tracker","Strategy 3 Risk Guardian","Strategy 3 Researcher","Strategy 3 Index Pricing","Pooja Priest"]; if (!o || o.companyName!=="Fewg" || o.title!=="Fewg Headquarters" || !titles.every(t=>o.companyRoleTitles?.includes(t))) process.exit(1); const plan=JSON.parse(o.companyPlanJson); const ids=(plan.roles||[]).map(r=>r.id); if (!["pop-amma","strike-picker","strike-checker","strike-improver","technical-evaluator","jega-monitor","915-builder","915-backtester","strategy3-picker","strategy3-tracker","strategy3-risk-guardian","strategy3-researcher","strategy3-index-pricing","pooja-priest"].every(id=>ids.includes(id))) process.exit(1); if (ids.includes("915-challenger")) process.exit(1); if ((o.companyRoleTitles||[]).includes("Strategy Challenger")) process.exit(1); if (s.officeFloors?.production?.gatewayUrl!=="ws://fewg-openclaw:18789" || s.officeFloors?.production?.provider!=="openclaw") process.exit(1); if (s.officeFloors?.strike || s.officeFloors?.pooja || s.officeFloors?.housekeeping) process.exit(1); const av=s.avatars?.["ws://fewg-openclaw:18789"]?.["pooja-priest"]; if (!av || av.clothing?.topColor!=="#f5f5f4" || av.hair?.style!=="short" || av.accessories?.hatStyle!=="none") process.exit(1);' &&
   "${COMPOSE[@]}" exec -T fewg-openclaw sh -c 'grep -q "Employee agent of Fewg" /home/node/.openclaw/workspace-pop-amma/IDENTITY.md'; then
  pass "default company is Fewg with pop-amma and Strike department roles; Production floor bound, retired floors absent"
else
  fail "Fewg company identity, roles, Production floor binding, or priest avatar is missing"
fi

# 10. Strike agent registration in gateway config: the four Strike
# agents, explicit one-key skills allowlists, Luna utility model,
# exec-only tool grant. Only the Picker may spawn, only the Technical
# Evaluator, and spawned children are leaves. The single-quoted node script uses JS
# template literals; shell expansion must NOT happen (SC2016).
# shellcheck disable=SC2016
if "${COMPOSE[@]}" exec -T fewg-openclaw node -e '
const fs = require("fs");
const c = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8"));
const expect = {
  "strike-picker": "strike-pick",
  "strike-checker": "strike-check",
  "strike-improver": "strike-improve",
  "technical-evaluator": "technical-evaluate",
};
const tools = ["exec", "process", "session_status"];
for (const [id, skill] of Object.entries(expect)) {
  const e = c.agents?.entries?.[id];
  if (!e) process.exit(1);
  if (e.workspace !== `/home/node/.openclaw/workspace-${id}`) process.exit(1);
  if (e.agentDir !== `/home/node/.openclaw/agents/${id}/agent`) process.exit(1);
  if (e.model?.primary !== "openai/gpt-6-luna") process.exit(1);
  const picker = id === "strike-picker";
  const allowed = picker ? [...tools, "sessions_spawn", "sessions_yield"] : tools;
  if (JSON.stringify(e.tools?.alsoAllow) !== JSON.stringify(allowed)) process.exit(1);
  const sa = e.subagents;
  if (picker) {
    if (JSON.stringify(Object.keys(sa || {}).sort()) !== JSON.stringify(["allowAgents", "requireAgentId"])) process.exit(1);
    if (JSON.stringify(sa.allowAgents) !== JSON.stringify(["technical-evaluator"]) || sa.requireAgentId !== true) process.exit(1);
  } else if (sa !== undefined) process.exit(1);
  const ex = e.tools?.exec;
  if (ex?.mode !== "full" || ex?.host !== "gateway") process.exit(1);
  if (JSON.stringify(e.skills) !== JSON.stringify([skill])) process.exit(1);
}
if (c.agents?.defaults?.subagents?.maxSpawnDepth !== 1) process.exit(1);
'; then
  pass "Strike agents registered with one-key skills, exec-only grants, Picker->Evaluator spawn only"
else
  fail "Strike agent registration in gateway config is incomplete or widened"
fi

# 11. Gateway roster normalization: agents list shows all three Strike
# agents plus main and pop-amma (this is the office visibility source).
agents_json="$("${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs agents list --json 2>/dev/null || true)"
if contains "$agents_json" '"strike-picker"' &&
   contains "$agents_json" '"strike-checker"' &&
   contains "$agents_json" '"strike-improver"' &&
   contains "$agents_json" '"technical-evaluator"' &&
   contains "$agents_json" '"jega-monitor"' &&
   contains "$agents_json" '"915-builder"' &&
   contains "$agents_json" '"915-backtester"' &&
   contains "$agents_json" '"strategy3-picker"' &&
   contains "$agents_json" '"strategy3-tracker"' &&
   contains "$agents_json" '"strategy3-risk-guardian"' &&
   contains "$agents_json" '"strategy3-researcher"' &&
   contains "$agents_json" '"strategy3-index-pricing"' &&
   ! contains "$agents_json" '"915-challenger"' &&
   contains "$agents_json" '"pooja-priest"' &&
   contains "$agents_json" '"pop-amma"'; then
  pass "gateway agents list includes the four Strike agents, jega-monitor, 915-builder, 915-backtester, strategy3-picker, strategy3-tracker, strategy3-risk-guardian, strategy3-researcher, strategy3-index-pricing and pooja-priest (915-challenger retired)"
else
  fail "gateway agents list does not include all Strike agents, jega-monitor, 915-builder, 915-backtester, strategy3 agents and pooja-priest, or retired 915-challenger is still listed"
fi

# 12. Strike workspace files seeded (recursive copy proof). The
# single-quoted script expands in the container shell, not here.
# shellcheck disable=SC2016
if "${COMPOSE[@]}" exec -T fewg-openclaw sh -c '
for pair in "strike-picker strike-pick" "strike-checker strike-check" "strike-improver strike-improve" "technical-evaluator technical-evaluate"; do
  agent="${pair%% *}"
  skill="${pair##* }"
  ws="/home/node/.openclaw/workspace-$agent"
  test -f "$ws/IDENTITY.md" && test -f "$ws/AGENTS.md" && test -f "$ws/SOUL.md" &&
  grep -q "Employee agent of Fewg" "$ws/IDENTITY.md" &&
  grep -q "Strike Pickers" "$ws/IDENTITY.md" &&
  test -f "$ws/skills/$skill/SKILL.md" && test -f "$ws/skills/$skill/scripts/run.py" || exit 1
done
test -f /home/node/.openclaw/workspace-strike-picker/skills/strike-pick/examples/good.json &&
test -f /home/node/.openclaw/workspace-strike-checker/skills/strike-check/examples/unresolved-health.json &&
test -f /home/node/.openclaw/workspace-strike-improver/skills/strike-improve/examples/replay.json &&
test -f /home/node/.openclaw/workspace-technical-evaluator/skills/technical-evaluate/examples/synthetic-evaluated.json &&
grep -q "sessions_spawn" /home/node/.openclaw/workspace-strike-picker/AGENTS.md
'; then
  pass "Strike workspaces seeded with identity, skill, script, and fixtures"
else
  fail "Strike workspace files are missing"
fi

# 13. Skills eligibility: only the intended key per Strike agent.
skills_ok=1
for pair in "strike-picker strike-pick" "strike-checker strike-check" "strike-improver strike-improve" "technical-evaluator technical-evaluate"; do
  agent="${pair%% *}"
  skill="${pair##* }"
  skills_json="$("${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs skills check --agent "$agent" --json 2>/dev/null || true)"
  if ! contains "$skills_json" "\"$skill\""; then
    skills_ok=0
  fi
done
if [ "$skills_ok" = "1" ]; then
  pass "skills check reports each Strike agent skill eligible"
else
  fail "skills check does not report a Strike agent skill eligible"
fi

# 14. Exec approvals stay narrow: one exact --now command and bounded
# replay forms for the Picker; one script prefix for each other agent.
if "${COMPOSE[@]}" exec -T fewg-openclaw node -e '
const fs = require("fs");
const a = JSON.parse(fs.readFileSync("/home/node/.openclaw/exec-approvals.json", "utf8"));
if (a.version !== 1) process.exit(1);
const expect = {
  "strike-picker": [
    "python3 skills/strike-pick/scripts/run.py --now",
    "python3 skills/strike-pick/scripts/run.py --now *",
    "python3 skills/strike-pick/scripts/run.py --input * --mode REPLAY --decision-time *",
    "python3 skills/strike-pick/scripts/run.py --input * --mode REPLAY --decision-time * --output *",
  ],
  "strike-checker": ["python3 skills/strike-check/scripts/run.py *"],
  "strike-improver": ["python3 skills/strike-improve/scripts/run.py *"],
  "technical-evaluator": [
    "python3 skills/technical-evaluate/scripts/run.py --snapshot-id *",
    "python3 skills/technical-evaluate/scripts/run.py --latest",
  ],
};
for (const [id, patterns] of Object.entries(expect)) {
  const e = a.agents?.[id];
  if (!e || e.security !== "full" || e.ask !== "off") process.exit(1);
  const actual = (e.allowlist || []).map((x) => x.pattern);
  if (JSON.stringify(actual) !== JSON.stringify(patterns)) process.exit(1);
}
'; then
  pass "Strike Picker has exact --now and bounded REPLAY approvals; Evaluator takes only a snapshot id"
else
  fail "Strike exec approvals are missing or widened"
fi
# The gateway enforces approvals from its SQLite store, not the
# seeded file; assert the store carries the Strike allowlist too.
if "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs approvals get --json 2>/dev/null | grep -q 'strike-picker'; then
  pass "gateway approvals store carries Strike allowlist"
else
  fail "gateway approvals store is missing Strike allowlist"
fi

# 15. Department network boundary: gateway attached to the internal
# Strike network, Studio not attached, trustedProxies unchanged.
openclaw_nets="$(docker inspect fewg-openclaw --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' 2>/dev/null || true)"
claw3d_nets="$(docker inspect fewg-claw3d --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' 2>/dev/null || true)"
strike_net="$(docker network inspect fewg-strike-network --format '{{.Internal}} {{range .IPAM.Config}}{{.Subnet}}{{end}}' 2>/dev/null || true)"
case " $openclaw_nets " in *" fewg-strike-network "*) net_ok=1 ;; *) net_ok=0 ;; esac
case " $claw3d_nets " in *" fewg-strike-network "*) net_ok=0 ;; esac
[ "$strike_net" = "true 172.19.0.0/16" ] || net_ok=0
if [ "$net_ok" = "1" ]; then
  pass "gateway on internal Strike network (172.19.0.0/16); Studio not attached"
else
  fail "Strike network boundary wrong (openclaw: $openclaw_nets; claw3d: $claw3d_nets; net: $strike_net)"
fi
if "${COMPOSE[@]}" exec -T fewg-openclaw node -e '
const fs = require("fs");
const c = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8"));
const tp = c.gateway?.trustedProxies;
if (JSON.stringify(tp) !== JSON.stringify(["172.18.0.0/16"])) process.exit(1);
'; then
  pass "trustedProxies stays exactly 172.18.0.0/16"
else
  fail "trustedProxies changed"
fi

# 16. Deterministic agent invocations (zero model calls). When the
# department services are deployed, the three fixture verdicts must
# match; when they are not deployed yet, scripts must fail closed
# with a structured engine_unavailable result instead of erroring
# unstructured.
invoke_agent() {
  # $1 agent dir, $2 skill key, $3.. script args
  local agent="$1" key="$2"; shift 2
  "${COMPOSE[@]}" exec -T fewg-openclaw sh -c "cd /home/node/.openclaw/workspace-$agent && python3 skills/$key/scripts/run.py $*" 2>/dev/null
}
picker_help="$("${COMPOSE[@]}" exec -T fewg-openclaw sh -c \
  'cd /home/node/.openclaw/workspace-strike-picker && python3 skills/strike-pick/scripts/run.py --help' 2>/dev/null || true)"
if contains "$picker_help" "--now"; then
  pass "Picker workspace exposes the read-only --now command"
else
  fail "Picker workspace is missing the --now command"
fi
picker_out="$(invoke_agent strike-picker strike-pick '--input skills/strike-pick/examples/good.json --mode REPLAY --decision-time 2026-12-05T10:00:01+05:30' || true)"
checker_out="$(invoke_agent strike-checker strike-check '--input skills/strike-check/examples/good.json --mode REPLAY --decision-time 2026-12-05T10:00:01+05:30' || true)"
unknown_out="$(invoke_agent strike-checker strike-check '--input skills/strike-check/examples/unresolved-health.json --mode REPLAY --decision-time 2026-12-05T10:00:01+05:30' || true)"
improver_out="$(invoke_agent strike-improver strike-improve '--input skills/strike-improve/examples/replay.json' || true)"
# An all-zero snapshot id never names a real pick, so this refuses before
# any Dhan read: 403 outside dhan_readonly, otherwise no such pick (or
# market closed). --latest is not used because a user's recent pick
# would trigger a live bar read.
zero_id="0000000000000000000000000000000000000000000000000000000000000000"
evaluator_out="$(invoke_agent technical-evaluator technical-evaluate "--snapshot-id $zero_id" || true)"
case "$evaluator_out" in
  *'"live_lookup_not_enabled"'*|*'"pick_not_found_or_expired"'*|*'"market_status": "CLOSED"'*)
    if contains "$evaluator_out" '"stop_loss"' || ! contains "$evaluator_out" '"publishable": false'; then
      fail "Technical Evaluator returned levels or a publishable result without a pick"
    else
      pass "Technical Evaluator fails closed without a recent checked pick"
    fi ;;
  *) fail "Technical Evaluator returned an unexpected result without a pick: $evaluator_out" ;;
esac
if contains "$picker_out" '"CANDIDATES_READY"' &&
   contains "$picker_out" '"publishable": false' &&
   contains "$checker_out" '"PASS"' &&
   contains "$checker_out" '"WITHHELD"' &&
   contains "$unknown_out" '"UNKNOWN"' &&
   contains "$improver_out" '"REPLAYED_TEST_ONLY"' &&
   contains "$improver_out" '"NOT_TESTABLE"'; then
  pass "Strike agents callable: Picker candidates, Checker PASS/WITHHELD, Checker UNKNOWN, Improver test-only"
elif contains "$picker_out" '"engine_unavailable"' &&
     contains "$checker_out" '"engine_unavailable"' &&
     contains "$improver_out" '"engine_unavailable"'; then
  pass "Strike skill scripts fail closed (department services not deployed yet)"
else
  fail "Strike agent fixture invocations did not return expected verdicts"
  printf 'picker: %s\nchecker: %s\nunknown: %s\nimprover: %s\n' "$picker_out" "$checker_out" "$unknown_out" "$improver_out" >&2
fi

# 17. Pooja priest: workspace seeded, no exec grant, chant cron is a
# zero-AI command payload, and a chant injection lands with
# totalTokens 0.
if "${COMPOSE[@]}" exec -T fewg-openclaw sh -c '
test -f /home/node/.openclaw/workspace-pooja-priest/IDENTITY.md &&
test -f /home/node/.openclaw/workspace-pooja-priest/AGENTS.md &&
test -f /home/node/.openclaw/workspace-pooja-priest/SOUL.md &&
grep -q "Om Hanumate Namah" /home/node/.openclaw/workspace-pooja-priest/AGENTS.md &&
test -f /home/node/.openclaw/scripts/pooja-chant.mjs &&
test -f /home/node/.openclaw/studio-access-token
' && "${COMPOSE[@]}" exec -T fewg-openclaw node -e '
const fs = require("fs");
const c = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8"));
const e = c.agents?.entries?.["pooja-priest"];
if (!e) process.exit(1);
const allow = e.tools?.alsoAllow || [];
if (allow.includes("exec")) process.exit(1);
if (JSON.stringify(e.skills) !== JSON.stringify([])) process.exit(1);
'; then
  pass "pooja-priest workspace seeded with no exec grant and no skills"
else
  fail "pooja-priest workspace or least-privilege registration is missing"
fi

chant_cron="$("${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron list --json 2>/dev/null || true)"
chant_count="$(printf '%s' "$chant_cron" | grep -o '"name": "pooja priest hanuman chant"' | wc -l)"
disk_count="$(printf '%s' "$chant_cron" | grep -o '"name": "pop-amma daily disk check"' | wc -l)"
jega_count="$(printf '%s' "$chant_cron" | grep -o '"name": "jega-monitor daily strategy check"' | wc -l)"
tracker_count="$(printf '%s' "$chant_cron" | grep -o '"name": "strategy3-tracker alert check"' | wc -l)"
if [ "$chant_count" -eq 1 ] && [ "$disk_count" -eq 1 ] && [ "$jega_count" -eq 1 ] && [ "$tracker_count" -eq 1 ]; then
  pass "exactly one pooja chant cron, one pop-amma disk cron, one jega-monitor strategy cron and one strategy3-tracker alert cron (no deploy duplicates)"
else
  fail "cron duplicates: pooja chant x$chant_count, pop-amma disk x$disk_count, jega-monitor strategy x$jega_count, strategy3-tracker alert x$tracker_count (expected 1 each)"
fi
# Strategy 3 tracker alerts run trading-window only (owner
# side-ask 2026-12-14): weekdays, cron */5 9-15, script gates
# 09:15-15:30 + market_open.
if printf '%s' "$chant_cron" | python3 -c '
import json, sys
doc = json.load(sys.stdin)
jobs = doc.get("jobs", doc) if isinstance(doc, dict) else doc
tracker = [j for j in jobs if isinstance(j, dict)
           and j.get("name") == "strategy3-tracker alert check"]
assert len(tracker) == 1, tracker
schedule = tracker[0].get("schedule") or {}
expr = schedule.get("expr") if isinstance(schedule, dict) else schedule
assert expr == "*/5 9-15 * * 1-5", schedule
'; then
  pass "strategy3-tracker alert cron schedule is trading-window (*/5 9-15 * * 1-5)"
else
  fail "strategy3-tracker alert cron schedule is not trading-window (expected */5 9-15 * * 1-5)"
fi
# Risk Guardian: exactly one hourly update cron (every hour, every
# day), and no enabled legacy weekday-brief jobs.
if printf '%s' "$chant_cron" | python3 -c '
import json, sys
doc = json.load(sys.stdin)
jobs = doc.get("jobs", doc) if isinstance(doc, dict) else doc
want = {"strategy3-risk-guardian hourly update": "0 * * * *"}
for name, expr in want.items():
    found = [j for j in jobs if isinstance(j, dict) and j.get("name") == name]
    assert len(found) == 1, (name, len(found))
    schedule = found[0].get("schedule") or {}
    got = schedule.get("expr") if isinstance(schedule, dict) else schedule
    assert got == expr, (name, schedule)
legacy = {"strategy3-risk-guardian premarket brief",
          "strategy3-risk-guardian intraday check",
          "strategy3-risk-guardian close check",
          "strategy3-risk-guardian overnight brief"}
enabled_legacy = [j for j in jobs if isinstance(j, dict)
                  and j.get("name") in legacy and j.get("enabled", True)]
assert not enabled_legacy, enabled_legacy
'; then
  pass "exactly one strategy3-risk-guardian hourly update cron (0 * * * * IST), no enabled legacy briefs"
else
  fail "strategy3-risk-guardian crons missing, duplicated or mis-scheduled"
fi
if contains "$chant_cron" "pooja priest hanuman chant" &&
   "${COMPOSE[@]}" exec -T fewg-openclaw node /home/node/.openclaw/scripts/pooja-chant.mjs >/dev/null 2>&1 &&
   "${COMPOSE[@]}" exec -T fewg-openclaw node /home/node/.openclaw/scripts/pooja-chant.mjs --verify >/dev/null 2>&1; then
  pass "pooja chant cron present; zero-AI chant injected and verified (totalTokens 0)"
else
  fail "pooja chant cron or zero-AI chant injection failed"
fi

# 18. Telegram channel (when provisioned): the bot token secret file
# on the VM is the operator opt-in marker (#33 item 9). The seeded
# config must reference the managed token copy (never an inline
# token), keep DMs and groups closed, carry any VM-seeded owner
# allowlist, and the gateway must report the channel connected. The
# probe prints only condition names, never config or token values.
if [ -f "$DEPLOY_DIR/secrets/telegram-bot-token" ]; then
  tg_seed="$("${COMPOSE[@]}" exec -T -e "FEWG_TELEGRAM_ALLOW_FROM=${FEWG_TELEGRAM_ALLOW_FROM:-}" fewg-openclaw node -e '
const fs = require("fs");
const file = "/home/node/.openclaw/fewg-secrets/telegram-bot-token";
const t = (JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8")).channels || {}).telegram || {};
const d = (t.accounts || {}).default || {};
const scopes = [t, ...Object.values(t.accounts || {})].map((s) => s || {});
let st = null;
try { st = fs.lstatSync(file); } catch {}
const allow = (t.allowFrom || []).map(String);
const want = (process.env.FEWG_TELEGRAM_ALLOW_FROM || "").split(",").map((s) => s.trim()).filter(Boolean);
const bad = Object.entries({
  enabled: t.enabled === true,
  tokenFile: t.tokenFile === file,
  noInlineToken: !("botToken" in t) && !("botToken" in d) && !("tokenFile" in d),
  dmPolicy: ["pairing", "allowlist", "disabled"].includes(t.dmPolicy) &&
    scopes.every((s) => s.dmPolicy === undefined || ["pairing", "allowlist", "disabled"].includes(s.dmPolicy)),
  groupPolicy: scopes.every((s) => s.groupPolicy !== "open"),
  noWildcard: scopes.every((s) => ![...(s.allowFrom || []), ...(s.groupAllowFrom || [])].some((e) => String(e).trim() === "*")),
  tokenFileShape: !!st && st.isFile() && (st.mode & 0o777) === 0o600 && st.uid === 1000,
  allowFrom: want.every((w) => allow.includes(w)),
}).filter(([, ok]) => !ok).map(([name]) => name);
console.log(bad.length ? "drift: " + bad.join(",") : "seeded");
' 2>/dev/null || true)"
  if [ "$tg_seed" = "seeded" ]; then
    pass "Telegram channel seeded from GitOps (managed tokenFile, closed DM/group policy)"
  else
    fail "Telegram channel seed drift (${tg_seed:-probe failed})"
  fi
  tg_status="$("${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs channels status 2>/dev/null || true)"
  if contains "$tg_status" "Telegram default: enabled, configured, running, connected"; then
    pass "Telegram channel configured and connected"
  else
    fail "Telegram channel is provisioned but not connected"
  fi
else
  pass "Telegram channel not provisioned (skipped)"
fi

# 19. Backtest enrollment (#33 item 2): while the Backtest gateway
# runs, Studio must stay attached to fewg-backtest-control at its
# pinned address; deploy.sh refuses a default deploy in that state.
if [ "$(docker inspect -f '{{.State.Running}}' fewg-openclaw-backtest 2>/dev/null || true)" = "true" ]; then
  studio_control_ip="$(docker inspect -f '{{with index .NetworkSettings.Networks "fewg-backtest-control"}}{{.IPAddress}}{{end}}' fewg-claw3d 2>/dev/null || true)"
  if [ "$studio_control_ip" = "172.30.254.2" ]; then
    pass "Studio attached to fewg-backtest-control at 172.30.254.2 (Backtest gateway running)"
  else
    fail "Backtest gateway is running but Studio is not on fewg-backtest-control at 172.30.254.2 (got '${studio_control_ip:-none}')"
  fi
else
  pass "Backtest gateway not running; Studio control-network attachment not required (skipped)"
fi

# 20. jega-monitor (Strategy Research): registration stays narrow
# (pop-amma exec pattern, one-key skills allowlist), approvals carry
# exactly the two runner commands, the workspace is seeded, and the
# dry --check either passes or fails closed with a structured
# host-prep error before /opt/fewg/jega-monitor is provisioned. The
# check never commits, so it is safe to run on every deploy.
# shellcheck disable=SC2016
if "${COMPOSE[@]}" exec -T fewg-openclaw node -e '
const fs = require("fs");
const c = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8"));
const e = c.agents?.entries?.["jega-monitor"];
if (!e) process.exit(1);
if (e.workspace !== "/home/node/.openclaw/workspace-jega-monitor") process.exit(1);
if (e.agentDir !== "/home/node/.openclaw/agents/jega-monitor/agent") process.exit(1);
if (e.model?.primary !== "openai/gpt-6-luna") process.exit(1);
if (JSON.stringify(e.tools?.alsoAllow) !== JSON.stringify(["exec", "process", "session_status"])) process.exit(1);
const ex = e.tools?.exec;
if (ex?.security !== "allowlist" || ex?.ask !== "on-miss" || ex?.host !== "gateway") process.exit(1);
if (JSON.stringify(e.skills) !== JSON.stringify(["jega-monitor"])) process.exit(1);
const a = JSON.parse(fs.readFileSync("/home/node/.openclaw/exec-approvals.json", "utf8"));
const ap = a.agents?.["jega-monitor"];
if (!ap || ap.security !== "allowlist" || ap.ask !== "on-miss") process.exit(1);
// Approval entries are executable glob + argPattern regex; a full
// command string in `pattern` never matches (path-selector rule).
if (JSON.stringify(ap.allowlist || []) !== JSON.stringify([
  { pattern: "python3", argPattern: "^skills/jega-monitor/scripts/run\\.py --daily$" },
  { pattern: "python3", argPattern: "^skills/jega-monitor/scripts/run\\.py --check$" },
])) process.exit(1);
' && "${COMPOSE[@]}" exec -T fewg-openclaw sh -c '
ws="/home/node/.openclaw/workspace-jega-monitor"
test -f "$ws/IDENTITY.md" && test -f "$ws/AGENTS.md" && test -f "$ws/SOUL.md" &&
grep -q "Employee agent of Fewg" "$ws/IDENTITY.md" &&
grep -q "Strategy Research" "$ws/IDENTITY.md" &&
test -f "$ws/skills/jega-monitor/SKILL.md" && test -f "$ws/skills/jega-monitor/scripts/run.py"
'; then
  pass "jega-monitor registered narrowly with exact runner approvals and seeded workspace"
else
  fail "jega-monitor registration, approvals or workspace is missing or widened"
fi
jega_check="$("${COMPOSE[@]}" exec -T fewg-openclaw sh -c 'cd /home/node/.openclaw/workspace-jega-monitor && python3 skills/jega-monitor/scripts/run.py --check' 2>/dev/null || true)"
case "$jega_check" in
  *'"status": "check_ok"'*)
    pass "jega-monitor --check passes (fetch + evaluator report verification, no commit)" ;;
  *'"status": "error"'*'"repo_unavailable"'*)
    pass "jega-monitor --check fails closed (host prep /opt/fewg/jega-monitor not provisioned yet)" ;;
  *) fail "jega-monitor --check returned an unexpected result: $jega_check" ;;
esac
if contains "$jega_check" "PRIVATE KEY"; then
  fail "jega-monitor --check output leaked key material"
fi

# 21. 915-builder (Strategy Research) registered text-only (no
# exec widening, no skills) on the flagship GPT model with its
# workspace seeded; the Gemini 915-challenger agent retired
# 2026-12-12 (Muse is the Challenger now, outside the gateway):
# it must be ABSENT from the agent entries, and no google/* model
# may remain in the defaults catalog or model policy allowlist.
# The Google provider plugin stays enabled (dormant key plumbing).
# shellcheck disable=SC2016
if "${COMPOSE[@]}" exec -T fewg-openclaw node -e '
const fs = require("fs");
const c = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8"));
const b = c.agents?.entries?.["915-builder"];
if (!b) process.exit(1);
if (c.agents?.entries?.["915-challenger"]) process.exit(1);
if (b.workspace !== "/home/node/.openclaw/workspace-915-builder") process.exit(1);
if (b.agentDir !== "/home/node/.openclaw/agents/915-builder/agent") process.exit(1);
if (b.model?.primary !== "openai/gpt-6-astra") process.exit(1);
const allow = b.tools?.alsoAllow || [];
if (allow.includes("exec") || allow.includes("process")) process.exit(1);
if (b.tools?.exec) process.exit(1);
if ((b.skills || []).length !== 0) process.exit(1);
if (c.agents?.defaults?.models?.["google/gemini-3.1-pro-preview"]) process.exit(1);
const pol = c.agents?.defaults?.modelPolicy?.allow || [];
if (pol.some((id) => id.startsWith("google/"))) process.exit(1);
if (!pol.includes("openai/gpt-6-astra")) process.exit(1);
if (c.plugins?.entries?.google?.enabled !== true) process.exit(1);
' && "${COMPOSE[@]}" exec -T fewg-openclaw sh -c '
ws=/home/node/.openclaw/workspace-915-builder
test -f "$ws/IDENTITY.md" && test -f "$ws/AGENTS.md" && test -f "$ws/SOUL.md" &&
grep -q "Employee agent of Fewg" "$ws/IDENTITY.md" &&
grep -q "Strategy Research" "$ws/IDENTITY.md"
'; then
  pass "915-builder registered text-only with seeded workspace; 915-challenger retired and no google model in policy"
else
  fail "915-builder registration missing/widened, or retired 915-challenger/google policy still present"
fi

# 22. 915-backtester (Strategy Research) registered narrowly on
# the Luna utility model (all maths script-side) with the exact
# runner + read-only bridge approvals and seeded workspace; its
# --check must pass (or fail closed before VM host prep) and never
# leak key material. The runner enforces the Challenger-READY gate
# in code; the agent holds no order or account capability.
# shellcheck disable=SC2016
if "${COMPOSE[@]}" exec -T fewg-openclaw node -e '
const fs = require("fs");
const c = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8"));
const e = c.agents?.entries?.["915-backtester"];
if (!e) process.exit(1);
if (e.workspace !== "/home/node/.openclaw/workspace-915-backtester") process.exit(1);
if (e.agentDir !== "/home/node/.openclaw/agents/915-backtester/agent") process.exit(1);
if (e.model?.primary !== "openai/gpt-6-luna") process.exit(1);
if (JSON.stringify(e.tools?.alsoAllow) !== JSON.stringify(["exec", "process", "session_status"])) process.exit(1);
const ex = e.tools?.exec;
if (ex?.security !== "allowlist" || ex?.ask !== "on-miss" || ex?.host !== "gateway") process.exit(1);
if (JSON.stringify(e.skills) !== JSON.stringify(["915-backtest"])) process.exit(1);
const a = JSON.parse(fs.readFileSync("/home/node/.openclaw/exec-approvals.json", "utf8"));
const ap = a.agents?.["915-backtester"];
if (!ap || ap.security !== "allowlist" || ap.ask !== "on-miss") process.exit(1);
// Approval entries are executable glob + argPattern regex; a full
// command string in `pattern` never matches (path-selector rule).
if (JSON.stringify(ap.allowlist || []) !== JSON.stringify([
  { pattern: "python3", argPattern: "^skills/915-backtest/scripts/run\\.py --check$" },
  { pattern: "python3", argPattern: "^skills/915-backtest/scripts/run\\.py --run [A-Za-z0-9._/-]+ [0-9a-f]{40} (counts-phaseB|dev)$" },
  { pattern: "nifty-candles", argPattern: "^[0-9]{4}-[0-9]{2}-[0-9]{2}$" },
  { pattern: "nifty-option-candles", argPattern: "^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]+ (CE|PE) [0-9]{4}-[0-9]{2}-[0-9]{2}$" },
  { pattern: "nifty-rolling-option", argPattern: "^[A-Za-z0-9._/-]+$" },
])) process.exit(1);
' && "${COMPOSE[@]}" exec -T fewg-openclaw sh -c '
ws="/home/node/.openclaw/workspace-915-backtester"
test -f "$ws/IDENTITY.md" && test -f "$ws/AGENTS.md" && test -f "$ws/SOUL.md" &&
grep -q "Employee agent of Fewg" "$ws/IDENTITY.md" &&
grep -q "Strategy Research" "$ws/IDENTITY.md" &&
test -f "$ws/skills/915-backtest/SKILL.md" && test -f "$ws/skills/915-backtest/scripts/run.py"
'; then
  pass "915-backtester registered narrowly with exact runner/bridge approvals and seeded workspace"
else
  fail "915-backtester registration, approvals or workspace is missing or widened"
fi
bt_check="$("${COMPOSE[@]}" exec -T fewg-openclaw sh -c 'cd /home/node/.openclaw/workspace-915-backtester && python3 skills/915-backtest/scripts/run.py --check' 2>/dev/null || true)"
case "$bt_check" in
  *'"status": "check_ok"'*)
    pass "915-backtester --check passes (checkout sync + gate/bridge verification, no commit)" ;;
  *'"status": "error"'*'"repo_unavailable"'*)
    pass "915-backtester --check fails closed (host prep /opt/fewg/915-backtester not provisioned yet)" ;;
  *) fail "915-backtester --check returned an unexpected result: $bt_check" ;;
esac
if contains "$bt_check" "PRIVATE KEY"; then
  fail "915-backtester --check output leaked key material"
fi

# 23. Strategy 3 picker + tracker (Strategy Research): narrow
# registration (pop-amma exec pattern, one-key skills allowlists),
# exact runner approvals, seeded workspaces, and Telegram topic
# bindings exactly when the FEWG_TELEGRAM_STRATEGY3_* ids are set in
# the deploy .env (absent cleanly when unset; group access owner-only
# allowlist, never open, never "*").
# shellcheck disable=SC2016
if "${COMPOSE[@]}" exec -T \
    -e "FEWG_TELEGRAM_STRATEGY3_GROUP_ID=${FEWG_TELEGRAM_STRATEGY3_GROUP_ID:-}" \
    -e "FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID=${FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID:-}" \
    -e "FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID=${FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID:-}" \
    fewg-openclaw node -e '
const fs = require("fs");
const c = JSON.parse(fs.readFileSync("/home/node/.openclaw/openclaw.json", "utf8"));
for (const id of ["strategy3-picker", "strategy3-tracker", "strategy3-risk-guardian", "strategy3-researcher", "strategy3-index-pricing"]) {
  const e = c.agents?.entries?.[id];
  if (!e) process.exit(1);
  if (e.workspace !== `/home/node/.openclaw/workspace-${id}`) process.exit(1);
  if (e.agentDir !== `/home/node/.openclaw/agents/${id}/agent`) process.exit(1);
  if (e.model?.primary !== "openai/gpt-6-luna") process.exit(1);
  if (JSON.stringify(e.tools?.alsoAllow) !== JSON.stringify(["exec", "process", "session_status"])) process.exit(1);
  const ex = e.tools?.exec;
  if (ex?.security !== "allowlist" || ex?.ask !== "on-miss" || ex?.host !== "gateway") process.exit(1);
  if (JSON.stringify(e.skills) !== JSON.stringify([id])) process.exit(1);
}
const a = JSON.parse(fs.readFileSync("/home/node/.openclaw/exec-approvals.json", "utf8"));
const expect = {
  "strategy3-picker": [
    { pattern: "python3", argPattern: "^skills/strategy3-picker/scripts/run\\.py --now$" },
  ],
  "strategy3-risk-guardian": [
    { pattern: "python3", argPattern: "^skills/strategy3-risk-guardian/scripts/run\\.py --now$" },
  ],
  "strategy3-researcher": [
    { pattern: "python3", argPattern: "^skills/strategy3-researcher/scripts/run\\.py --now$" },
  ],
  "strategy3-index-pricing": [
    { pattern: "python3", argPattern: "^skills/strategy3-index-pricing/scripts/run\\.py --quote [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]+ (CE|PE)( --entry [0-9]+(\\.[0-9]{1,2})?)?( --qty [0-9]+)?$" },
    { pattern: "python3", argPattern: "^skills/strategy3-index-pricing/scripts/run\\.py --top-picks$" },
    { pattern: "python3", argPattern: "^skills/strategy3-index-pricing/scripts/run\\.py --position$" },
  ],
  "strategy3-tracker": [
    { pattern: "python3", argPattern: "^skills/strategy3-tracker/scripts/run\\.py --add [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]+ (CE|PE) [0-9]+(\\.[0-9]{1,2})? [0-9]+$" },
    { pattern: "python3", argPattern: "^skills/strategy3-tracker/scripts/run\\.py --status$" },
    { pattern: "python3", argPattern: "^skills/strategy3-tracker/scripts/run\\.py --close( [0-9]+)?$" },
    { pattern: "python3", argPattern: "^skills/strategy3-tracker/scripts/run\\.py --check-alerts$" },
  ],
};
for (const [id, allowlist] of Object.entries(expect)) {
  const ap = a.agents?.[id];
  if (!ap || ap.security !== "allowlist" || ap.ask !== "on-miss") process.exit(1);
  if (JSON.stringify(ap.allowlist || []) !== JSON.stringify(allowlist)) process.exit(1);
}
const group = process.env.FEWG_TELEGRAM_STRATEGY3_GROUP_ID || "";
const pickerTopic = process.env.FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID || "";
const trackerTopic = process.env.FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID || "";
const bound = (c.bindings || []).filter((b) => b.agentId?.startsWith("strategy3-"));
if (group && pickerTopic && trackerTopic) {
  const want = [
    { agentId: "strategy3-picker",
      match: { channel: "telegram", peer: { kind: "group", id: `${group}:topic:${pickerTopic}` } } },
    { agentId: "strategy3-tracker",
      match: { channel: "telegram", peer: { kind: "group", id: `${group}:topic:${trackerTopic}` } } },
  ];
  if (JSON.stringify(bound) !== JSON.stringify(want)) process.exit(1);
  const t = c.channels?.telegram || {};
  if (t.groupPolicy !== "allowlist") process.exit(1);
  const owner = t.groupAllowFrom || [];
  if (owner.some((entry) => String(entry).trim() === "*")) process.exit(1);
  const g = (t.groups || {})[group];
  if (!g || g.groupPolicy !== "allowlist" || g.requireMention !== false) process.exit(1);
  if (JSON.stringify(g.allowFrom || []) !== JSON.stringify(owner)) process.exit(1);
  for (const topic of [pickerTopic, trackerTopic]) {
    const entry = (g.topics || {})[topic];
    if (!entry || entry.requireMention !== false) process.exit(1);
    if (JSON.stringify(entry.allowFrom || []) !== JSON.stringify(owner)) process.exit(1);
  }
} else if (bound.length !== 0) {
  process.exit(1);
}
' && "${COMPOSE[@]}" exec -T fewg-openclaw sh -c '
for id in strategy3-picker strategy3-tracker strategy3-risk-guardian strategy3-researcher strategy3-index-pricing; do
  ws="/home/node/.openclaw/workspace-$id"
  test -f "$ws/IDENTITY.md" && test -f "$ws/AGENTS.md" && test -f "$ws/SOUL.md" &&
  grep -q "Employee agent of Fewg" "$ws/IDENTITY.md" &&
  grep -q "Strategy Research" "$ws/IDENTITY.md" &&
  test -f "$ws/skills/$id/SKILL.md" && test -f "$ws/skills/$id/scripts/run.py" || exit 1
done
'; then
  pass "strategy3-picker/tracker/risk-guardian/researcher/index-pricing registered narrowly with exact approvals, seeded workspaces and topic bindings matching deploy env"
else
  fail "strategy3 registration, approvals, workspace or topic bindings are missing or widened"
fi

if [ "$FAILURES" -gt 0 ]; then
  printf 'SMOKE TESTS FAILED: %s check(s)\n' "$FAILURES" >&2
  exit 1
fi
printf 'ALL SMOKE TESTS PASSED\n'
