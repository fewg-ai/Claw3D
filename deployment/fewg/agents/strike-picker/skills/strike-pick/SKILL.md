---
name: strike-pick
description: Request current NIFTY paper candidates from the read-only service, or evaluate an explicitly labelled replay.
metadata: {"openclaw":{"skillKey":"strike-pick","requires":{"bins":["python3"]}}}
---

# strike-pick

For "pick a strike" or "check Dhan now", run
`python3 skills/strike-pick/scripts/run.py --now`. The server supplies
actual time and market evidence; never ask the user to upload a current
snapshot or supply the decision time.

For an explicit replay request only, use the command below.

Exact command (run from this workspace):

```sh
python3 skills/strike-pick/scripts/run.py --input <snapshot.json> --mode REPLAY --decision-time <ISO-8601 with timezone>
```

Input: one snapshot JSON file. Output: engine JSON with `status`
(CANDIDATES_READY / NO_CANDIDATE / BLOCKED), per-leg candidates or
rejection reasons, `publishable: false`, `modelCalls: 0`.

Rules:
- `/invoke` remains REPLAY-only; `/pick-now` requires the separately
  approved read-only Dhan profile.
- A candidate is diagnostic evidence, never an order or activation.
- Missing or unresolved evidence stays blocked; never invent values.
- Never call Dhan or the recorder directly, and never request credentials.
