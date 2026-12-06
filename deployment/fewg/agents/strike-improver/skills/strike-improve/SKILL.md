---
name: strike-improve
description: Run evidence-only Strike Improver analyses on one explicit local replay manifest.
metadata: {"openclaw":{"skillKey":"strike-improve","requires":{"bins":["python3"]}}}
---

# strike-improve

Use when asked to analyse replay evidence for strike selection quality.

Exact command (run from this workspace):

```sh
python3 skills/strike-improve/scripts/run.py --input <replay.json>
```

Input: one replay manifest JSON plus the snapshot files it references
in the same directory. Output: engine JSON with replay status,
evidence tier, sample counts, five analyses (7.1-7.5),
`publishable: false`, `modelCalls: 0`.

Rules:
- Without outcome records every analysis is NOT_TESTABLE; T0 evidence
  is test-only and never a performance claim.
- Proposals are DRAFT with no parameter changes; never promote or
  activate a strategy change.
- Do not call any other tool, network endpoint, or model for this task.
