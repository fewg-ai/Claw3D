#!/usr/bin/env bash
set -euo pipefail

# Template only. Review paths, agent id, tools, and delivery before
# enabling. Command payloads are operator-admin automations: they run
# on the gateway host without a model call and are not governed by
# agent exec approvals.
#
# Run inside the OpenClaw container or through an approved operator
# path. The job is created disabled so an operator can inspect it
# before enabling.

openclaw automations add \
  --name "researcher deterministic source check" \
  --cron "0 9 * * *" \
  --tz "Asia/Kolkata" \
  --agent researcher \
  --command-argv '["python3","skills/source-check/scripts/check_source.py","--input","skills/source-check/examples/input.json","--output","state/source-check-output.json"]' \
  --command-cwd "/home/node/.openclaw/workspace-researcher" \
  --timeout-seconds 60 \
  --output-max-bytes 65536 \
  --no-deliver \
  --disabled \
  --json
