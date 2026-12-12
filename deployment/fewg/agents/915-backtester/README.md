# 915-backtester workspace seed

Seed files for the FEWG Production OpenClaw agent `915-backtester`
(Strategy Research). Seeded into
`/home/node/.openclaw/workspace-915-backtester` on every deploy by
`deployment/fewg/scripts/seed-config.mjs`; seed wins over runtime
edits.

## Runner contract

The agent is a thin face over one deterministic script,
`skills/915-backtest/scripts/run.py`. The LLM never estimates
prices, fills or P&L.

- Inputs: a frozen spec file inside the bind-mounted
  sanjaiAI/915-jackpot checkout (`/home/node/915-jackpot`), the
  exact spec commit SHA, and a mode (`counts-phaseB` or `dev`),
  relayed by Muse after a Challenger READY verdict. The script
  enforces the gate: the spec file must hash-match the named
  commit, a verdict file recording READY for that SHA must exist
  in the repo, and the spec must not carry a gate-retirement
  record (retired specs — e.g. S1-CB2 after its B2 counts-gate
  failure — are refused with `status: retired`).
- Data: the recorded-data archive `/home/node/915-archive`
  (bind-mounted read-only from
  `/opt/fewg/recorded-data/915-dev`; completed-day NIFTY spot/option
  1-minute candles) plus the frozen inputs committed in the repo
  (`docs/round2/frozen/`: sessions, expiry map, lot/tick, fees) and
  the calibrated spread allowance `h` from the calibration freeze
  (`/home/node/915-calibration/freeze/h.json`, read-only; the
  runner stops at `awaiting_calibration` until it exists and never
  invents `h`). The Dhan bridge socket remains available for
  bounded read-only diagnostics. No live feed, no account or order
  APIs, no direct Dhan credentials in this agent.
- Outputs: `backtests/<spec-id>/<mode>/ledger.csv` and
  `backtests/<spec-id>/<mode>/report.md` in the checkout, committed
  and pushed to `main` with the VM-only deploy key
  (`/opt/fewg/915-backtester/deploy_key`, referenced by path only),
  plus one JSON summary on stdout. Missing data is recorded
  missing, never as a loss.

## Status

The seeded `run.py` implements the contract, the gate checks
(including retired-spec refusal) and the JSON reporting, and runs
the versioned engine registered for the spec (`jackpot.s6` for
S6-OD2; unregistered specs stop at `awaiting_engine`). `--check`
is the smoke-safe form: it verifies checkout, engine import,
frozen inputs and archive readability and never commits; a
missing calibration freeze is reported in coverage, not a check
failure.

## VM provisioning (outside Git)

- `/opt/fewg/915-backtester/deploy_key` — deploy key for
  sanjaiAI/915-jackpot (read/write), fewg-runner 600. The public
  key must be added to the repo by the owner; pushes fail closed
  until then.
- `/opt/fewg/915-backtester/repo` — checkout of
  sanjaiAI/915-jackpot, remote
  `ssh://git@ssh.github.com:443/sanjaiAI/915-jackpot.git`.
- `/opt/fewg/jega-monitor/known_hosts` is reused for the pinned
  GitHub host key (same host).
- `/opt/fewg/recorded-data/915-dev` and
  `/opt/fewg/recorded-data/915-calibration` — bind-mounted
  read-only into the gateway container; both trees must stay
  readable by group `fewg-candles` (gid 985, the container's
  `group_add`): `chgrp -R 985` + `chmod -R g+rX` after archival
  writes (new root-written files are 644/755, so only pre-existing
  750 directories needed the fix).
