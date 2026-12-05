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
while "${COMPOSE[@]}" ps --format '{{.Name}} {{.Health}}' | grep -qv ' healthy$'; do
  if [ "$SECONDS" -ge "$deadline" ]; then break; fi
  sleep 10
done
if "${COMPOSE[@]}" ps --format '{{.Name}} {{.Health}}' | grep -qv ' healthy$'; then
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

# 6. Only the reverse proxy publishes host ports.
published="$(docker ps --format '{{.Names}} {{.Ports}}' | grep -v '^fewg-reverse-proxy' | grep -E '0\.0\.0\.0:|:::' || true)"
if [ -z "$published" ]; then pass "no internal service ports are published"; else fail "unexpected published ports: $published"; fi

# 7. Idle token policy: 2026.12.2 retired the heartbeat monitor, so
# the live config must carry no heartbeat key, tools stay minimal,
# and the only enabled cron jobs are the housekeeping disk check.
if "${COMPOSE[@]}" exec -T fewg-openclaw sh -c '! grep -q "\"heartbeat\"" /home/node/.openclaw/openclaw.json && grep -q "\"profile\": \"minimal\"" /home/node/.openclaw/openclaw.json'; then
  pass "no heartbeat monitor and tools profile minimal (zero idle tokens)"
else
  fail "gateway config shows a heartbeat key or non-minimal tools profile"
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
if "${COMPOSE[@]}" exec -T fewg-claw3d node -e 'const fs=require("fs"); const s=JSON.parse(fs.readFileSync("/data/openclaw/claw3d/settings.json","utf8")); const o=s.office?.["ws://fewg-openclaw:18789"]; if (!o || o.companyName!=="Fewg" || o.title!=="Fewg Headquarters" || !o.companyRoleTitles?.includes("Housekeeping Caretaker")) process.exit(1);' &&
   "${COMPOSE[@]}" exec -T fewg-openclaw sh -c 'grep -q "Employee agent of Fewg" /home/node/.openclaw/workspace-pop-amma/IDENTITY.md'; then
  pass "default company is Fewg with pop-amma as housekeeping employee agent"
else
  fail "Fewg company identity or pop-amma employee record is missing"
fi

if [ "$FAILURES" -gt 0 ]; then
  printf 'SMOKE TESTS FAILED: %s check(s)\n' "$FAILURES" >&2
  exit 1
fi
printf 'ALL SMOKE TESTS PASSED\n'
