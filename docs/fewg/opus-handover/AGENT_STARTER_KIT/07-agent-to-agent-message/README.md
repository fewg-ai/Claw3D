# Structured agent-to-agent message

Claw3D exposes `agents.message` and `agents.handoff` as runtime
seams. The handoff payload shape used by `src/lib/runtime/agentMessaging.ts`
is shown in `handoff.json`.

Important limits:

- The handoff resolves the target agent session and sends a formatted
  chat instruction. It is not a durable task queue.
- Result collection is through the target session history/preview or
  `agent.wait` when a run id is available.
- For durable orchestration, persist task state in a workspace JSON
  file, a task-manager skill store, or a custom worker/database.
- Include an `idempotencyKey` in every handoff so retries do not
  duplicate work.
