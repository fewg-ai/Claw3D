---
name: technical-evaluate
description: Rule-based technical evaluation of a recent live paper pick - verdict, uncalibrated confidence grade, entry cap, stop-loss, target and justification.
metadata: {"openclaw":{"skillKey":"technical-evaluate","requires":{"bins":["python3"]}}}
---

# technical-evaluate

When the Strike Picker hands over a pick, or the user asks to evaluate
the latest pick, run exactly one of (from this workspace):

```sh
python3 skills/technical-evaluate/scripts/run.py --snapshot-id <64-hex snapshot_id>
python3 skills/technical-evaluate/scripts/run.py --latest
```

The engine looks up its own Checker-PASS pick (at most 15 minutes old,
same IST day), reads NIFTY 5-minute and picked-option 1-minute bars from
Dhan through the read-only bridge, and applies fixed rules. Only the
`snapshot_id` crosses from you; strikes, prices and times are never accepted.

Output per leg: `verdict` (FAVOURABLE / NEUTRAL / UNFAVOURABLE / UNKNOWN),
`confidence` (`grade` HIGH / MEDIUM / LOW / UNKNOWN plus agree / oppose /
unknown family counts), `levels` (entry cap, stop-loss, +5% target, +3%
partial, structural target, time stop, reward:risk), `justification`
lines citing factor IDs, and `reason_codes`.

Rules:
- The grade is an uncalibrated rule count, never a probability of profit.
- `levels: null` means no stop-loss or target may be stated.
- Paper evidence only: `publishable: false`, publication WITHHELD, no orders.
- `/technical-evaluate` requires the separately approved read-only Dhan
  profile; otherwise it is blocked. The Backtest floor reports `bars_unavailable`.
- Never call Dhan directly, never compute indicators yourself, never request credentials.
