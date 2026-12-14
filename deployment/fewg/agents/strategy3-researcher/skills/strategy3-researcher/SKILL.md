---
name: strategy3-researcher
description: Strategy 3 Researcher - deterministic market favourability score per open position (spot vs pivot, target/stop distance, day direction, VIX, global cues, crude news lexicon, event proximity, theta) reusing Risk Guardian collector + engine pick; scenario premiums when greeks present. Owner-only, WITHHELD, no orders.
metadata: {"openclaw":{"skillKey":"strategy3-researcher","requires":{"bins":["python3"]}}}
---

# strategy3-researcher

```sh
python3 skills/strategy3-researcher/scripts/run.py --now
```

Missing factors contribute 0 and lower coverage; coverage <60%
caps score at 55 — missing data never improves the verdict.
