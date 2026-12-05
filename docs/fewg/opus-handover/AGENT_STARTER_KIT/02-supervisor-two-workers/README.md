# Supervisor + two workers

FEWG/OpenClaw evidence does not show a first-class subagent registry
in Claw3D. Model this pattern as three OpenClaw agents:

- `supervisor`: decomposes work, sends handoffs, collects results.
- `worker-a`: source checker.
- `worker-b`: summarizer.

Coordination uses Claw3D's agent message/handoff seam, which resolves
the target agent session and sends a formatted `chat.send`. It is not
a durable queue. For durable task state, write JSON task files in the
supervisor workspace or add a custom worker/database service.

See `../07-agent-to-agent-message/handoff.json` for the structured
handoff payload and `seed-entries.js` for FEWG seed entries.
