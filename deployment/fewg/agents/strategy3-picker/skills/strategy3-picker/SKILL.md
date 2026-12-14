---
name: strategy3-picker
description: Strategy 3 NIFTY option picker for the owner - on-demand Strike/Buy@/Target1/Target2 candidates with how-to-buy and spot S1-S3/R1-R3 from the deterministic fewg-strike-engine (read-only Dhan). Owner-only, publishable:false, WITHHELD, no orders.
metadata: {"openclaw":{"skillKey":"strategy3-picker","requires":{"bins":["python3"]}}}
---

# strategy3-picker

On the owner's demand, run exactly one command (from this workspace):

```sh
python3 skills/strategy3-picker/scripts/run.py --now
```

The script POSTs `{}` to the internal fewg-strike-engine
`/strategy3-pick` endpoint (read-only Dhan data behind the engine;
the gateway reaches it on the internal department network) and
prints one JSON object: `status`, `as_of`, `spot`, `prev_close`,
`day_change_pct`, `direction`, `side`, `expiry`, `current_expiry`,
`pivots` (pivot, s1-s3, r1-r3), `candidates` (rank, strike, side,
expiry, ltp, bid, ask, volume, oi, buy_at, buy_at_source, target1,
target2, stop_loss, lot_size, plus a script-built `how_to_buy`
line), `publishable:false`, `publication_state:"WITHHELD"`. Outside
market hours or when data is unavailable it returns `blocked` with
a reason.

Rules:
- Every figure comes from the engine JSON. Never compute or estimate
  a price, level or target yourself.
- Owner-only output; keep publishable:false / WITHHELD on every
  report. Never place or imply an order.
- On `blocked` or `error`, report the detail verbatim and stop.
- Never print or request credentials.
