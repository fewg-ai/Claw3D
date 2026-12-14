---
name: strategy3-tracker
description: Strategy 3 position tracker for the owner - store a confirmed bought NIFTY option position, report LTP/P&L status, close tracking, and check Target1 (+50%)/Target2 (+100%)/stop-loss (-30%) alerts via the deterministic fewg-strike-engine quote (read-only Dhan). Owner-only, publishable:false, WITHHELD, no orders.
metadata: {"openclaw":{"skillKey":"strategy3-tracker","requires":{"bins":["python3"]}}}
---

# strategy3-tracker

Run exactly one of (from this workspace):

```sh
python3 skills/strategy3-tracker/scripts/run.py --add <expiry> <strike> <side> <entry_price> <qty>
python3 skills/strategy3-tracker/scripts/run.py --status
python3 skills/strategy3-tracker/scripts/run.py --close [id]
python3 skills/strategy3-tracker/scripts/run.py --check-alerts
```

`--add` stores an owner-confirmed bought position, computes the %
fallback Target1 (+50%), Target2 (+100%) and stop-loss (-30%) in
the script, and captures S/R levels for the strike from the engine
pick (matching candidate's `sr_target1`/`sr_target2`/`sr_stop_loss`
with premium estimates), falling back to quote pivots (spot levels,
premium estimate null); unavailable S/R is stored as null and the
position keeps % fallback alerts only. `option_sr` captured
alongside (sanitized classic/traditional/confluence or unavailable
reason), shown in add/status; status refreshes it from quote when
present. Positions stored before S/R
fields existed keep working unchanged.
`--status` quotes each open position through the internal
fewg-strike-engine `/strategy3-quote` endpoint and reports LTP and
P&L = (ltp - entry) * qty. `--close [id]` stops tracking (no id:
only when exactly one position is open). `--check-alerts` is the
zero-AI cron form, running every 5 minutes ONLY in the trading
window (weekdays 09:15-15:30 IST; cron */5 9-15 Mon-Fri, script
gates exact window + engine market_open for holidays, quiet
market_closed outside): it detects the
first Target1/Target2/stop-loss crossing per position — spot
crossing the stored S/R level, LTP hitting the S/R premium
estimate, or LTP hitting the % fallback, whichever first; the
alert names which trigger fired — records it
in state (no repeat spam) and sends it to the Telegram tracker
topic when the topic ids are configured; on a blocked or
unavailable quote it alerts nothing, does not crash, and returns
clean JSON (the next check retries). `--status` rows carry the
quote's `market_open`; when false, label the row `Market closed —
last available data as of <as_of>`, never as live.

State lives in `strategy3-tracker-state.json` in this workspace and
survives redeploys (the seed copy never deletes extra workspace
files). Writes are atomic. Output is one JSON object with
`publishable:false` and `publication_state:"WITHHELD"`.

Rules:
- Every figure comes from the script. Never compute a target, price
  or P&L yourself, and never edit the state file by hand.
- Only add a position the owner confirms as bought, with all fields.
- Never place orders or call account/order APIs; closing here only
  stops tracking.
- On `error`, report the detail verbatim and stop. Never print or
  request credentials.
