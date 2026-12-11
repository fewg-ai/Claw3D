---
name: jega-monitor
description: Daily paper-strategy monitoring for sanjaiAI/jega-strategy issue #9 - evaluate new completed trading days under the frozen 14:30 NIFTY ITM Call rule, update the ledger and report, commit and push.
metadata: {"openclaw":{"skillKey":"jega-monitor","requires":{"bins":["python3","git"]}}}
---

# jega-monitor

Once a day, run exactly one of (from this workspace):

```sh
python3 skills/jega-monitor/scripts/run.py --daily
python3 skills/jega-monitor/scripts/run.py --check
```

`--daily` syncs the bind-mounted sanjaiAI/jega-strategy checkout to
`origin/main`, runs the repository's frozen evaluator
(`daily_monitoring/evaluate.py --daily`) over every completed trading
day not yet in the ledger, and — only when `daily_monitoring/ledger.csv`
or `daily_monitoring/report.md` changed — commits `daily_monitoring/`
and pushes it with the VM-only deploy key, verifying the push against
`git ls-remote`. Re-running a day is idempotent: no duplicate rows, no
empty commit. `--check` is the dry smoke form: fetch plus the
evaluator's `--report` verification, never a commit.

Output: one JSON object with `status`
(`updated` / `no_new_data` / `check_ok` / `error`), `evaluated`,
`new_priced`, `commit`, `report_url` and `detail`.

Rules:
- Every figure comes from the evaluator. Never compute a signal,
  premium or P&L yourself, and never edit the ledger or report by hand.
- The strategy rule is frozen; this skill never changes it.
- Paper monitoring only: no orders, no account APIs, no recommendation.
- Missing data stays missing; on `error`, report `detail` verbatim and stop.
- Never print or request credentials; the deploy key is VM-only.
