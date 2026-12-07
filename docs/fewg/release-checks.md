# FEWG release checks: required vs advisory (issue #19)

FEWG CI (`.github/workflows/fewg-ci.yml`) classifies every job as
**required** (gates the release) or **advisory** (visible, never
blocking). The `release-gate` job enforces this classification and
fails closed when a required check is missing, skipped, cancelled,
or failed. FEWG Deploy only runs after FEWG CI completes
successfully on `main`, so a blocked gate blocks the release.

| Job | Class | Why |
| --- | --- | --- |
| `validate` — Validate deployment config (YAML lint, shellcheck, compose validation, replay/gateway checks, deploy seed-race regression, secret scan) | **Required** | Deployment correctness and secret hygiene for the exact revision. |
| `build` — Build and scan image (build, Trivy scan, SBOM, push versioned image on main) | **Required** | The released artifact itself; a missing or unscanned image must never deploy. |
| `test` — Upstream tests (unit tests, typecheck, lint) | Advisory | Upstream carries pre-existing lint/type/test findings (see `AGENTS.md`) and two known transient flakes; results are reported on every run and reviewed, but they do not block a FEWG release. Promoting any upstream check to required needs its pre-existing failures fixed first. |
| `release-gate` — Release gate | **Required** | Fails the workflow when any required job did not succeed, including skipped/cancelled. |

Rules:

- A required check that is skipped or cancelled is a release
  failure, not a pass. `if: always()` on the gate ensures it runs
  and reports even when a required job was cancelled.
- Advisory results are printed by the gate on every run so they
  stay visible in the release record.
- Changing a job's class is a deliberate edit to both this table
  and the `release-gate` job in the same PR.
