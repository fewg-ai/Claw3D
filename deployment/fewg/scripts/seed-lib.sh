# shellcheck shell=bash
# Seed and cron-reconciliation phases of deploy.sh. Kept in a sourced
# library so tests/seed-race.sh can run the exact same code twice
# against a fake Compose (Claw3D #33 item 5). The caller defines
# COMPOSE (array), DEPLOY_DIR, log and fail.
# shellcheck disable=SC2154

# Gateway config volume that receives the Telegram token copy.
OPENCLAW_CONFIG_VOLUME="${OPENCLAW_CONFIG_VOLUME:-fewg-claw3d-openclaw-config}"

# Telegram (#33 item 9). The VM secret secrets/telegram-bot-token is the
# operator opt-in. It is copied into the gateway volume as a regular
# uid-1000 0600 file (OpenClaw rejects symlinked token files), so the
# seeded config references it by path and openclaw.json, which release
# bundles snapshot, never holds the token. Withdrawing the secret
# removes the copy and the seed disables the managed channel. The
# token is shape-checked inside the container and never printed.
provision_telegram_token() {
  local secret="$DEPLOY_DIR/secrets/telegram-bot-token"
  if [ -f "$secret" ]; then
    # Single quotes are intentional: the script runs in the container.
    # shellcheck disable=SC2016
    docker run --rm --network none --cap-add DAC_OVERRIDE --cap-add CHOWN \
      -v "$OPENCLAW_CONFIG_VOLUME:/mnt" -v "$secret:/fewg-telegram-token:ro" alpine:3.22 sh -ec '
        [ "$(grep -c "" /fewg-telegram-token)" = 1 ]
        grep -Eq "^[0-9]+:[A-Za-z0-9_-]{30,}$" /fewg-telegram-token
        mkdir -p /mnt/fewg-secrets
        install -o 1000 -g 1000 -m 600 /fewg-telegram-token /mnt/fewg-secrets/.telegram-bot-token.new
        mv -f /mnt/fewg-secrets/.telegram-bot-token.new /mnt/fewg-secrets/telegram-bot-token
        chown 1000:1000 /mnt/fewg-secrets
        chmod 700 /mnt/fewg-secrets' >/dev/null 2>&1 ||
      fail "secrets/telegram-bot-token must hold exactly one Telegram bot token line; refusing to seed Telegram"
    log "Telegram bot token provisioned into the gateway volume (value not logged)"
  else
    docker run --rm --network none --cap-add DAC_OVERRIDE -v "$OPENCLAW_CONFIG_VOLUME:/mnt" alpine:3.22 \
      rm -f /mnt/fewg-secrets/telegram-bot-token
    log "Telegram not provisioned (no secrets/telegram-bot-token)"
  fi
}

seed_configs() {
  provision_telegram_token
  # The gateway service env must not carry the token (trusted-proxy); pass it explicitly for the seed run only.
  "${COMPOSE[@]}" run --rm --no-deps \
    -e OPENCLAW_GATEWAY_TOKEN \
    -e STUDIO_ACCESS_TOKEN \
    -e FEWG_TELEGRAM_ALLOW_FROM \
    -e FEWG_TELEGRAM_STRATEGY3_GROUP_ID \
    -e FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID \
    -e FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID \
    -v "$DEPLOY_DIR/scripts:/fewg-scripts:ro" \
    -v "$DEPLOY_DIR/agents:/fewg-agents:ro" \
    --entrypoint node fewg-openclaw /fewg-scripts/seed-config.mjs openclaw
  # Stop Studio before seeding its settings: a running Studio persists
  # its in-memory settings and can overwrite the seed (observed
  # 2026-12-06: the old image, which does not know the strike floor,
  # normalized the seeded officeFloors and dropped the strike
  # gatewayUrl before the new container started). Studio stays stopped
  # until the caller's `up -d`; tests/seed-race.sh guards this order.
  "${COMPOSE[@]}" stop fewg-claw3d >/dev/null 2>&1 || true
  # The claw3d service env has no gateway token (runtime reads it from the
  # seeded settings); pass it explicitly for the seed run only.
  "${COMPOSE[@]}" run --rm --no-deps \
    -e OPENCLAW_GATEWAY_TOKEN \
    -v "$DEPLOY_DIR/scripts:/fewg-scripts:ro" \
    --entrypoint node fewg-claw3d /fewg-scripts/seed-config.mjs claw3d
  if [[ ${FEWG_BACKTEST_OFFICE:-0} == 1 ]]; then
    "${COMPOSE[@]}" run --rm --no-deps -v "$DEPLOY_DIR/backtest/seed.mjs:/fewg-backtest-seed.mjs:ro" \
      --entrypoint node fewg-claw3d /fewg-backtest-seed.mjs studio
  fi
  log "gateway and studio configuration seeded"
}

# Cron reconciliation (issue #21): parse the JSON properly and fail
# closed on lookup errors. A failed or unparseable `cron list` must
# never be read as "job absent" — that is how duplicate jobs happen.
cron_list_json() {
  local out
  if ! out="$("${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron list --json 2>/dev/null)"; then
    fail "cron list lookup failed; refusing to reconcile crons on unknown state"
  fi
  if ! printf '%s' "$out" | python3 -c 'import json,sys; json.load(sys.stdin)' 2>/dev/null; then
    fail "cron list returned unparseable JSON; refusing to reconcile crons"
  fi
  printf '%s' "$out"
}
cron_id_by_name() {
  # Exact-name lookup over parsed JSON (scripts/cron_id.py); prints
  # the id, or nothing when the job is genuinely absent. A parse
  # failure exits non-zero and fails the deploy (issue #21).
  cron_list_json | python3 "$DEPLOY_DIR/scripts/cron_id.py" "$1"
}

reconcile_crons() {
  # Every lookup is a plain assignment so a failed or unparseable
  # `cron list` aborts the deploy under `set -e`. Inside `[ -n "$(…)" ]`
  # the substitution's exit status is ignored and a failed lookup reads
  # as "absent", which adds a duplicate job (issue #21).
  local disk_id chant_id dream_id jega_id tracker_id

  # Ensure pop-amma's daily disk-check cron exists in the gateway's
  # canonical store (the legacy jobs.json seed alone is not reliable
  # once the gateway has migrated cron state into SQLite).
  disk_id="$(cron_id_by_name "pop-amma daily disk check")"
  if [ -n "$disk_id" ]; then
    log "pop-amma daily disk cron already present"
  else
    "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron add \
      --name "pop-amma daily disk check" --cron "0 9 * * *" --tz Asia/Kolkata \
      --agent pop-amma --session isolated \
      --message "Run the daily housekeeping disk check now: execute df -h / and df -h, then report in the format from AGENTS.md (root used/size/percent/available, status OK/WARNING/CRITICAL)." >/dev/null
    log "pop-amma daily disk cron created"
    disk_id="$(cron_id_by_name "pop-amma daily disk check")"
  fi

  # Record the inference account on the disk-check job. A job created
  # before the one-time ChatGPT Plus device-code login has no account
  # bound and its runs fail with "No API key found for provider
  # openai"; binding the model to the Plus profile fixes that. The
  # edit is a no-op once bound, and tolerates failure while the Plus
  # login has not happened yet (re-run any deploy after login).
  if [ -n "$disk_id" ]; then
    if "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron edit "$disk_id" \
      --model "openai/gpt-6-luna@openai:virtualsanjai@gmail.com" >/dev/null 2>&1; then
      log "pop-amma disk cron bound to ChatGPT Plus profile"
    else
      log "pop-amma disk cron account binding deferred (Plus login pending?)"
    fi
  fi

  # jega-monitor daily strategy check: same canonical-store ensure
  # and Plus-profile binding as the disk check above.
  jega_id="$(cron_id_by_name "jega-monitor daily strategy check")"
  if [ -n "$jega_id" ]; then
    log "jega-monitor daily strategy cron already present"
  else
    "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron add \
      --name "jega-monitor daily strategy check" --cron "45 9 * * *" --tz Asia/Kolkata \
      --agent jega-monitor --session isolated \
      --message "Run the daily jega-strategy check now: execute python3 skills/jega-monitor/scripts/run.py --daily, then report per AGENTS.md (date(s) evaluated, signal or no-signal with checkpoint/prior15, priced-trade details when present, running forward tally and gate progress x/30, commit SHA and report link). On error, report the detail verbatim and stop." >/dev/null
    log "jega-monitor daily strategy cron created"
    jega_id="$(cron_id_by_name "jega-monitor daily strategy check")"
  fi
  if [ -n "$jega_id" ]; then
    if "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron edit "$jega_id" \
      --model "openai/gpt-6-luna@openai:virtualsanjai@gmail.com" >/dev/null 2>&1; then
      log "jega-monitor strategy cron bound to ChatGPT Plus profile"
    else
      log "jega-monitor strategy cron account binding deferred (Plus login pending?)"
    fi
  fi

  # Pooja chant: zero-AI command payload every 5 minutes. The script
  # injects the mantra into the priest session via the gateway's
  # chat.inject (totalTokens 0); no model turn runs. Presence is checked
  # in JSON output: the text table truncates long names, which made the
  # old grep miss existing jobs and add a duplicate on every deploy.
  chant_id="$(cron_id_by_name "pooja priest hanuman chant")"
  if [ -n "$chant_id" ]; then
    log "pooja chant cron already present"
  else
    "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron add \
      --name "pooja priest hanuman chant" --cron "*/5 * * * *" --tz Asia/Kolkata \
      --agent pooja-priest --session isolated \
      --command "node /home/node/.openclaw/scripts/pooja-chant.mjs" >/dev/null
    log "pooja chant cron created"
  fi

  # Strategy 3 tracker alert checker: zero-AI command payload every
  # 5 minutes in trading window weekdays 09:15-15:30 IST (cron
  # */5 9-15 Mon-Fri, script gates exact window + market_open;
  # owner side-ask 2026-12-14 supersedes 24x7; pooja-chant
  # pattern). The script quotes open positions and alerts first
  # Target1/Target2/stop-loss crossings to the Telegram tracker
  # topic; no model turn runs. Ensured in the canonical store here
  # as well as seeded into legacy jobs.json, so exactly one job
  # exists whichever store the gateway migrated from. An existing
  # job is edited in place so a schedule change (market-hours to
  # trading-window) actually lands on redeploy instead of being skipped.
  tracker_id="$(cron_id_by_name "strategy3-tracker alert check")"
  if [ -n "$tracker_id" ]; then
    "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron edit "$tracker_id" \
      --cron "*/5 9-15 * * 1-5" --tz Asia/Kolkata >/dev/null
    log "strategy3-tracker alert cron present; schedule reconciled to trading window"
  else
    "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron add \
      --name "strategy3-tracker alert check" --cron "*/5 9-15 * * 1-5" --tz Asia/Kolkata \
      --agent strategy3-tracker --session isolated \
      --command "cd /home/node/.openclaw/workspace-strategy3-tracker && python3 skills/strategy3-tracker/scripts/run.py --check-alerts" >/dev/null
    log "strategy3-tracker alert cron created"
  fi


  # Strategy 3 Risk Guardian hourly update (owner directive
  # 2026-12-14): ONE agentTurn summary every hour, every day incl.
  # weekends, no quiet hours. Replaces the weekday
  # premarket/intraday/close/overnight briefs; legacy jobs are
  # removed from the canonical store (disabled if remove is
  # unsupported) so no duplicate guardian turns survive a redeploy.
  # Same ensure + schedule reconcile + Plus-profile binding as
  # jega-monitor. Delivery is the isolated office session (mobile
  # app); Telegram topic bindings are pending ids.
  local guardian_legacy guardian_legacy_id
  for guardian_legacy in "strategy3-risk-guardian premarket brief" \
      "strategy3-risk-guardian intraday check" \
      "strategy3-risk-guardian close check" \
      "strategy3-risk-guardian overnight brief"; do
    guardian_legacy_id="$(cron_id_by_name "$guardian_legacy")"
    if [ -n "$guardian_legacy_id" ]; then
      if "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron remove \
          "$guardian_legacy_id" >/dev/null 2>&1; then
        log "$guardian_legacy legacy cron removed"
      else
        "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron disable \
          "$guardian_legacy_id" >/dev/null 2>&1 || true
        log "$guardian_legacy legacy cron disabled (remove unsupported)"
      fi
    fi
  done
  local guardian_id
  guardian_id="$(cron_id_by_name "strategy3-risk-guardian hourly update")"
  if [ -n "$guardian_id" ]; then
    "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron edit "$guardian_id" \
      --cron "0 * * * *" --tz Asia/Kolkata >/dev/null
    log "strategy3-risk-guardian hourly update cron present; schedule reconciled"
  else
    "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron add \
      --name "strategy3-risk-guardian hourly update" --cron "0 * * * *" --tz Asia/Kolkata \
      --agent strategy3-risk-guardian --session isolated \
      --message "Run the Strategy 3 Risk Guardian hourly update now: execute python3 skills/strategy3-risk-guardian/scripts/run.py --now, then report per AGENTS.md hourly summary format (what we bought + P&L, market direction, risk score with reasons, positive/negative outlook, top news for the position, unavailable sources). On error, report the detail verbatim and stop. No orders." >/dev/null
    log "strategy3-risk-guardian hourly update cron created"
    guardian_id="$(cron_id_by_name "strategy3-risk-guardian hourly update")"
  fi
  if [ -n "$guardian_id" ]; then
    if "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron edit "$guardian_id" \
      --model "openai/gpt-6-luna@openai:virtualsanjai@gmail.com" >/dev/null 2>&1; then
      log "strategy3-risk-guardian hourly update cron bound to ChatGPT Plus profile"
    else
      log "strategy3-risk-guardian hourly update cron account binding deferred (Plus login pending?)"
    fi
  fi

  # Zero idle tokens: disable the memory-core dreaming promotion job
  # the gateway auto-creates; the disk check stays the only enabled
  # scheduled agent turn.
  dream_id="$(cron_id_by_name "memory-core:memory-dreaming-promotion")"
  if [ -n "$dream_id" ]; then
    "${COMPOSE[@]}" exec -T fewg-openclaw node openclaw.mjs cron disable "$dream_id" >/dev/null 2>&1 || true
    log "memory dreaming job disabled (zero idle tokens)"
  fi
}
