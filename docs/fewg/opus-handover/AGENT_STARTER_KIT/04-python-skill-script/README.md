# Python script invoked through a skill

The reusable skill in `../03-reusable-skill/source-check/` is the
Python example. The agent does not embed Python code in the prompt;
the skill instructs the agent to run:

```bash
python3 skills/source-check/scripts/check_source.py --input examples/input.json --output examples/output.json
```

FEWG requirements for this to work:

- The agent workspace must contain `skills/source-check/SKILL.md` and
  `skills/source-check/scripts/check_source.py`.
- The agent must have `exec` available (`tools.alsoAllow` includes
  `exec`) because the FEWG global tool profile is `minimal`.
- Exec approvals must allow the exact script pattern, for example
  `python3 skills/source-check/scripts/check_source.py *`.
- The script must be dependency-free or its dependencies must be
  installed deterministically in the OpenClaw image/compose design.
  Do not rely on ad-hoc runtime installs for production agents.
