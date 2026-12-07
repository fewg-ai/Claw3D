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
const SATURDAY = "2026-12-05T10:00:01+05:30";
const CLOSED_MESSAGE = "Market closed: Saturday 5 December 2026 is a weekend, not an NSE trading day. " +
  "Strikes are evaluated only 09:00-16:00 IST, Monday to Friday.";

async function main() {
  const invocations = [];
  const engine = createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    assert.equal(req.method, "POST"); assert.equal(req.url, "/invoke");
    const input = JSON.parse(Buffer.concat(chunks));
    invocations.push(input);
    res.writeHead(200, { "content-type": "application/json" });
    const safe = { mode: "REPLAY", deployment_scope: "backtest", publishable: false,
      publication_state: "WITHHELD", test_marker: input.skill };
    // Same shape as the department's calendar block (development #31).
    res.end(JSON.stringify(input.decision_time === SATURDAY
      ? { ...safe, status: "blocked", reason: "non_trading_day", market_status: "CLOSED", message: CLOSED_MESSAGE }
      : { ...safe, status: "TEST_ONLY" }));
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
      async function replay(role, skill, decisionTime) {
        const agentId = `backtest-strike-${role}`;
        const sessionKey = `agent:${agentId}:main`;
        const runId = randomUUID();
        await rpc("chat.send", { sessionKey, message: `/replay ci-session ${decisionTime}`, idempotencyKey: runId });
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
            if (lastHistory) reply = JSON.stringify(lastHistory.messages.filter(m => m.role === "assistant").slice(-1));
            if (reply.includes(skill)) break;
          }
          await wait(1000);
        }
        assert.ok(reply.includes(skill), `${role}: no recorded reply; requests=${invocations.length}; history=${JSON.stringify(lastHistory?.messages ?? []).slice(-1200)}`);
        assert.deepEqual(invocations.at(-1), { skill, mode: "REPLAY", session_id: "ci-session",
          decision_time: decisionTime });
        return reply;
      }
      for (const [role, skill] of Object.entries(keys)) {
        assert.equal((await rpc("agent.identity.get", { agentId: `backtest-strike-${role}` })).agentId,
          `backtest-strike-${role}`);
        await replay(role, skill, "2026-12-07T10:00:01+05:30");
      }
      // Claw3D #33 item 7: a calendar refusal opens with the plain sentence.
      const closed = await replay("picker", keys.picker, SATURDAY);
      assert.ok(closed.includes(CLOSED_MESSAGE), `closed reply lacks the calendar sentence: ${closed.slice(0, 400)}`);
      assert.ok(closed.indexOf(CLOSED_MESSAGE) < closed.indexOf("non_trading_day"),
        "calendar sentence must precede the JSON evidence");
      assert.equal(invocations.length, 4);
      console.log("Three real gateway chat replies, a plain market-closed reply and bounded REPLAY POSTs verified");
    } finally { ws.terminate(); }
  } finally { engine.close(); }
}
main().catch(err => { console.error(err); process.exitCode = 1; });
