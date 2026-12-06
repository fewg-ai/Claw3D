---
name: strike-check
description: Independently validate Strike Picker output against the same snapshot and report PASS, FAIL, or UNKNOWN with publication withheld.
metadata: {"openclaw":{"skillKey":"strike-check","requires":{"bins":["python3"]}}}
---

# strike-check

Use when asked to independently check strike candidates for one
explicitly labelled local snapshot.

Exact command (run from this workspace):

```sh
python3 skills/strike-check/scripts/run.py --input <snapshot.json> --mode REPLAY --decision-time <ISO-8601 with timezone>
```

Input: one snapshot JSON file. Output: engine JSON with `status`
(PASS / FAIL / UNKNOWN), per-leg verdicts and reason codes,
`publication_state: WITHHELD`, `publishable: false`, `modelCalls: 0`.

Rules:
- The Checker recomputes independently; never reuse Picker internals.
- PASS is not publication approval; publication is always withheld.
- Unresolved feed health returns UNKNOWN; never mark unknown as passed.
- Do not call any other tool, network endpoint, or model for this task.
