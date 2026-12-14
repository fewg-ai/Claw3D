---
name: strategy3-risk-guardian
description: Strategy 3 Risk Guardian for the owner - deterministic collector over verified public news feeds (CNBC-TV18, Investing.com India, Reuters via Google News, NSE announcements) and keyless global cues, joined with the tracker open positions quoted read-only via the fewg-strike-engine; the agent classifies headlines and scores position risk green/yellow/red. Owner-only, publishable:false, WITHHELD, no orders.
metadata: {"openclaw":{"skillKey":"strategy3-risk-guardian","requires":{"bins":["python3"]}}}
---

# strategy3-risk-guardian

Run exactly this (from this workspace):

```sh
python3 skills/strategy3-risk-guardian/scripts/run.py --now
```

The script reads open positions from the sibling tracker workspace
state (`workspace-strategy3-tracker/strategy3-tracker-state.json`,
override `STRATEGY3_TRACKER_STATE`), quotes each through the internal
fewg-strike-engine `/strategy3-quote` endpoint (LTP/P&L computed in
the script; blocked quotes stay blocked), fetches headlines from the
verified feeds below (deduplicated, newest first, 12-hour window by
default) and global cues (S&P 500, Nikkei, crude, USDINR, India VIX,
NIFTY) from a keyless quote source. Output is one JSON object with
`positions` (each with `dual_sr`: spot-BS estimates vs
option-premium pivots, confluence, divergence_warning),
`headlines`, `sources`, `cues`, `as_of`,
`publishable:false`, `publication_state:"WITHHELD"`.

Feed verification 2026-12-14: CNBC-TV18 market RSS, Investing.com
India RSS, Reuters via Google News (Reuters has no public RSS), and
NSE corporate announcements all returned fresh items. Moneycontrol
RSS returned HTTP 200 but was frozen at Apr 2024, so it is not used.
GIFT NIFTY has no keyless reliable source and is reported
unavailable, never guessed. A failing source appears in `sources`
as `unavailable` with its error and contributes no headlines.

Rules:
- Classify only headlines the script returned; never invent or
  recall news, prices or cues. Every figure comes from the JSON.
- Alert/advice only: never place orders or call account/order APIs.
- On `error`, report the detail verbatim and stop. Never print or
  request credentials.
