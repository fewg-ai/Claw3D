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
  sanjaiAI/915-jackpot checkout (`/home/node/915-jackpot`) plus the
  exact spec commit SHA, relayed by Muse after a Challenger READY
  verdict and owner finalization. The script enforces the gate:
  the spec file must hash-match the named commit, and a verdict
  file recording READY for that SHA must exist in the repo.
- Data: completed-day NIFTY spot/option 1-minute candles via the
  read-only Dhan bridge socket (`/run/fewg-candles/candles.sock`,
  fewg-candles group). No live feed, no account or order APIs, no
  direct Dhan credentials in this agent.
- Outputs: `backtests/<spec-id>/ledger.csv` and
  `backtests/<spec-id>/report.md` in the checkout, committed and
  pushed to `main` with the VM-only deploy key
  (`/opt/fewg/915-backtester/deploy_key`, referenced by path only),
  plus one JSON summary on stdout. Missing data is recorded
  missing, never as a loss.

## Status

The seeded `run.py` implements the contract, the gate checks and
the JSON reporting, and refuses to fabricate results: until the
versioned backtest engine for the first READY spec lands in the
915-jackpot repo, `--run` stops after gate + coverage checks with
`status: awaiting_engine`. `--check` is the smoke-safe form: it
verifies checkout, gate files and bridge reachability and never
commits.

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
