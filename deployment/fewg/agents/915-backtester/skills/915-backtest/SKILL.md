---
name: 915-backtest
description: Deterministic backtest execution for sanjaiAI/915-jackpot - run a frozen Challenger-READY spec through its versioned engine over the recorded Dhan archive, publish the ledger and report, commit and push. Research/paper only.
metadata: {"openclaw":{"skillKey":"915-backtest","requires":{"bins":["python3","git"]}}}
---

# 915-backtest

When Muse relays a frozen spec, run exactly one of (from this
workspace):

```sh
python3 skills/915-backtest/scripts/run.py --check
python3 skills/915-backtest/scripts/run.py --run <spec-path> <spec-sha> <mode>
```

`<mode>` is `counts-phaseB` (operational counts only; all P&L fields
suppressed by the engine) or `dev` (full development ledger +
kill-rule evaluation).

`--check` syncs the bind-mounted sanjaiAI/915-jackpot checkout,
verifies the gate files, engine import, frozen inputs and archive
readability, and never commits (smoke-safe). `--run` enforces the
gate in code — the spec file must match the named commit, a
Challenger READY verdict for that SHA must exist in the repo, and
the spec must not carry a gate-retirement record (a retired spec is
refused with status `retired` even though its READY verdict remains
on record). It then runs the spec's versioned engine
(`python3 -m jackpot.s6` for S6-OD2) over the read-only recorded
archive with the frozen inputs committed in the repo and the
calibrated spread allowance `h` from the calibration freeze (never
invented: `awaiting_calibration` until the freeze lands), writes
`backtests/<spec-id>/<mode>/ledger.csv` and
`backtests/<spec-id>/<mode>/report.md`, commits only that directory
and pushes with the VM-only deploy key, verifying the push against
`git ls-remote`.

Output: one JSON object with `status` (`updated` / `check_ok` /
`gate_refused` / `retired` / `awaiting_engine` /
`awaiting_calibration` / `error`), `spec_id`, `spec_sha`, `mode`,
`coverage`, `commit`, `report_url` and `detail`.

Rules:
- Every figure comes from the script and the engine. Never compute
  a signal, premium, fill or P&L yourself, and never edit the
  ledger or report by hand.
- Only Challenger-READY specs relayed by Muse may run. The frozen
  spec is never edited or tuned here.
- Research/paper only: no orders, no account APIs, no recommendation.
- Completed trading days only. Missing data stays missing, never a
  loss; on `error`, `gate_refused` or `retired`, report `detail`
  verbatim and stop.
- Never print or request credentials; the deploy key is VM-only.
