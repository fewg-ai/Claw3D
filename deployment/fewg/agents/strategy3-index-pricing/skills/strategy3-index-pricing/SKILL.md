---
name: strategy3-index-pricing
description: Strategy 3 Index Pricing - deterministic Black-Scholes premium scenarios off NIFTY spot movement (-300..+300 pts) for a named strike, the top picks, or the held position; P&L per lot, delta, theta, IV, breakeven and +50%/+100% spot levels, flat-spot decay. No S/R, no pivot. Owner-only, WITHHELD, no orders.
metadata: {"openclaw":{"skillKey":"strategy3-index-pricing","requires":{"bins":["python3"]}}}
---

# strategy3-index-pricing

```sh
python3 skills/strategy3-index-pricing/scripts/run.py --quote <YYYY-MM-DD> <strike> <CE|PE> [--entry <price>] [--qty <qty>]
python3 skills/strategy3-index-pricing/scripts/run.py --top-picks
python3 skills/strategy3-index-pricing/scripts/run.py --position
```

IV backed out by bisection (1%-300%) from mid, else LTP; engine
greeks preferred when present. IV/time failure = unavailable with
reason, never estimated around.
