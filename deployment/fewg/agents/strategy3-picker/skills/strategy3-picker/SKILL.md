---
name: strategy3-picker
description: Strategy 3 NIFTY option picker for the owner - on-demand Strike/Buy@/Target1/Target2 candidates on both CE and PE sides in the ₹1–40 premium band (preferred side from the day move - negative day CE, positive day PE - with a caution for the other side), how-to-buy and spot S1-S3/R1-R3 from the deterministic fewg-strike-engine (read-only Dhan). Owner-only, publishable:false, WITHHELD, no orders.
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
prints one JSON object: `status`, `market_open`, `as_of`, `spot`, `prev_close`,
`day_change_pct`, `direction`, `side`, `preferred_side`, `caution`,
`expiry`, `current_expiry`,
`pivots` (pivot, s1-s3, r1-r3), `candidates`, `ce_candidates` and
`pe_candidates` (each: rank, strike, side,
expiry, ltp, bid, ask, volume, oi, buy_at, buy_at_source, target1,
target2, stop_loss (% fallback), `sr_target1` / `sr_target2` /
`sr_stop_loss` (each `{spot_level, level_name, premium_estimate}`
or null), lot_size, plus a script-built `how_to_buy`
line), `publishable:false`, `publication_state:"WITHHELD"`. Present
both the CE and PE tables (preferred side first, clearly marked)
with SR Target1/Target2/Stop-loss cells as `~<premium_estimate>
(spot <level_name> <spot_level>)` (null SR shown honestly as
unavailable, never invented) and the % fallback targets in a note
under each table,
plus per-candidate `option_sr` (direct option-premium pivots
classic/traditional + confluence vs spot-BS, or unavailable
reason) and script-built `option_sr_summary` shown verbatim,
then the `caution` line verbatim; fewer/no qualifiers on a side are
stated honestly, never padded. It runs
24x7: outside market hours the engine returns the last available
data with `market_open:false` — label the report's first line
`Market closed — last available data as of <as_of>` and never
present closed-market figures as live. When data is unavailable
it returns `blocked` with a reason; when no candidate qualifies,
say so honestly and never pad.

Rules:
- Every figure comes from the engine JSON. Never compute or estimate
  a price, level or target yourself.
- Owner-only output; keep publishable:false / WITHHELD on every
  report. Never place or imply an order.
- On `blocked` or `error`, report the detail verbatim and stop.
- Never print or request credentials.
