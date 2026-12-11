---
name: 915-backtest
description: Deterministic backtest execution for sanjaiAI/915-jackpot - run a frozen Challenger-READY spec against completed-day Dhan bridge candles, publish the ledger and report, commit and push. Research/paper only.
metadata: {"openclaw":{"skillKey":"915-backtest","requires":{"bins":["python3","git"]}}}
---

# 915-backtest

When Muse relays a frozen spec, run exactly one of (from this
workspace):

```sh
python3 skills/915-backtest/scripts/run.py --check
python3 skills/915-backtest/scripts/run.py --run <spec-path> <spec-sha>
```

`--check` syncs the bind-mounted sanjaiAI/915-jackpot checkout,
verifies the gate files and bridge-socket reachability, and never
commits (smoke-safe). `--run` enforces the gate (spec file matches
the named commit; a Challenger READY verdict for that SHA exists in
the repo), fetches completed-day candles through the read-only
Dhan bridge socket, runs the versioned backtest engine, writes
`backtests/<spec-id>/ledger.csv` and `backtests/<spec-id>/report.md`,
commits only that directory and pushes with the VM-only deploy key,
verifying the push against `git ls-remote`.

Output: one JSON object with `status` (`updated` / `check_ok` /
`awaiting_engine` / `gate_refused` / `error`), `spec_id`,
`spec_sha`, `coverage`, `commit`, `report_url` and `detail`.

Rules:
- Every figure comes from the script and the engine. Never compute
  a signal, premium, fill or P&L yourself, and never edit the
  ledger or report by hand.
- Only Challenger-READY specs relayed by Muse may run. The frozen
  spec is never edited or tuned here.
- Research/paper only: no orders, no account APIs, no recommendation.
- Completed trading days only. Missing data stays missing, never a
  loss; on `error` or `gate_refused`, report `detail` verbatim and stop.
- Never print or request credentials; the deploy key is VM-only.
