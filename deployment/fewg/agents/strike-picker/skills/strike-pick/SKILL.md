---
name: strike-pick
description: Run the deterministic Strike Picker on one labelled local snapshot and return candidate evidence.
metadata: {"openclaw":{"skillKey":"strike-pick","requires":{"bins":["python3"]}}}
---

# strike-pick

Use when asked to evaluate strike candidates for one explicitly
labelled local snapshot (recorded_local or deterministic_test).

Exact command (run from this workspace):

```sh
python3 skills/strike-pick/scripts/run.py --input <snapshot.json> --mode REPLAY --decision-time <ISO-8601 with timezone>
```

Input: one snapshot JSON file. Output: engine JSON with `status`
(CANDIDATES_READY / NO_CANDIDATE / BLOCKED), per-leg candidates or
rejection reasons, `publishable: false`, `modelCalls: 0`.

Rules:
- REPLAY mode only; PAPER and live modes are rejected by the engine.
- A candidate is diagnostic evidence, never an order or activation.
- Missing or unresolved evidence stays blocked; never invent values.
- Do not call any other tool, network endpoint, or model for this task.
