// Actual gateway with a synthetic trusted Studio peer and a recording HTTP
// double. No model, public route, live provider or market data are available.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { join } from "node:path";
import { setTimeout as wait } from "node:timers/promises";
const { WebSocket } = createRequire(join(process.cwd(), "package.json"))("ws");
const host = "fewg-openclaw-backtest:18789";

async function main() {
  const invocations = [];
  const engine = createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    assert.equal(req.method, "POST"); assert.equal(req.url, "/invoke");
    const input = JSON.parse(Buffer.concat(chunks));
    invocations.push(input);
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ mode: "REPLAY", deployment_scope: "backtest", status: "TEST_ONLY",
      publishable: false, publication_state: "WITHHELD", test_marker: input.skill }));
  }).listen(8080);
  try {
    for (let n = 0; n < 180; n++) {
      if ((await fetch(`http://${host}/readyz`).catch(() => null))?.ok) break;
      if (n === 179) throw new Error("Real gateway readiness timeout");
      await wait(500);
    }
    const ws = new WebSocket(`ws://${host}`, { origin: `http://${host}`, headers: {
      "x-auth-request-email": "ci@example.test", "x-forwarded-proto": "https",
      "x-forwarded-host": "fewg.publicvm.com", "x-forwarded-for": "198.51.100.8" } });
    const responses = new Map();
    const events = [];
    ws.on("message", buf => {
      const frame = JSON.parse(buf);
      if (frame.type === "res") responses.get(frame.id)?.(frame);
      else if (frame.event === "chat") events.push(frame.payload);
    });
    async function rpc(method, params) {
      const id = randomUUID();
      let timer;
      try {
        const r = await new Promise((resolve, reject) => {
          responses.set(id, resolve);
          timer = setTimeout(() => reject(new Error(`${method} timed out`)), 15000);
          ws.send(JSON.stringify({ type: "req", id, method, params }));
        });
        if (!r.ok) throw Object.assign(new Error(`${method}: ${JSON.stringify(r.error)}`), { code: r.error?.code });
        return r.payload;
      } finally { clearTimeout(timer); responses.delete(id); }
    }
    try {
      await once(ws, "open");
      const hello = await rpc("connect", { minProtocol: 3, maxProtocol: 4, role: "operator",
        client: { id: "webchat-ui", version: "ci", platform: "web", mode: "webchat" },
        scopes: ["operator.read", "operator.write"], caps: [] });
      assert.equal(hello.type, "hello-ok");
      const keys = { picker: "fewg-strike-picker", checker: "fewg-strike-checker", improver: "fewg-strike-improvement" };
      assert.deepEqual((await rpc("agents.list", {})).agents.map(a => a.id).sort(),
        Object.keys(keys).map(role => `backtest-strike-${role}`).sort());
      for (const [role, skill] of Object.entries(keys)) {
        const agentId = `backtest-strike-${role}`;
        const sessionKey = `agent:${agentId}:main`;
        assert.equal((await rpc("agent.identity.get", { agentId })).agentId, agentId);
        const runId = randomUUID();
        await rpc("chat.send", { sessionKey, message: "/replay ci-session 2026-12-07T10:00:01+05:30", idempotencyKey: runId });
        let reply = "", lastHistory;
        for (let n = 0; n < 45; n++) {
          const terminal = events.find(e => e.runId === runId && ["error", "final", "aborted"].includes(e.state));
          if (terminal) {
            assert.equal(terminal.state, "final", `${role}: ${JSON.stringify(terminal)}`);
            reply = JSON.stringify(terminal.message ?? "");
            if (reply.includes(skill)) break;
          }
          if (n >= 3 && n % 3 === 0) {
            // First chat admission can briefly lock the newly created
            // session's read snapshot. Never resend the command.
            try { lastHistory = await rpc("chat.history", { sessionKey, limit: 5 }); }
            catch (e) { if (e.code !== "UNAVAILABLE") throw e; }
            if (lastHistory) reply = JSON.stringify(lastHistory.messages.filter(m => m.role === "assistant"));
            if (reply.includes(skill)) break;
          }
          await wait(1000);
        }
        assert.ok(reply.includes(skill), `${role}: no recorded reply; requests=${invocations.length}; history=${JSON.stringify(lastHistory?.messages ?? []).slice(-1200)}`);
        assert.deepEqual(invocations.at(-1), { skill, mode: "REPLAY", session_id: "ci-session",
          decision_time: "2026-12-07T10:00:01+05:30" });
      }
      assert.equal(invocations.length, 3);
      console.log("Three real gateway chat replies and bounded REPLAY POSTs verified");
    } finally { ws.terminate(); }
  } finally { engine.close(); }
}
main().catch(err => { console.error(err); process.exitCode = 1; });
