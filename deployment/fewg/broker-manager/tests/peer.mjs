import assert from "node:assert/strict";
import { randomInt, randomUUID } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { join } from "node:path";
import { setTimeout as wait } from "node:timers/promises";
const { WebSocket } = createRequire(join(process.cwd(), "package.json"))("ws");
const host = "fewg-openclaw:18789", tool = "fewg_broker_read";
const facts = { price: randomInt(2000000, 3000000) / 100, receipt: "" };
let scenario, calls = 0, results = 0;
function fixture(port, route, handler) {
  return createServer(async (req, res) => {
    assert.equal(req.method, "POST");
    assert.equal(req.url, route);
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    handler(res, JSON.parse(Buffer.concat(chunks)));
  }).listen(port);
}
const engine = fixture(8080, "/broker-query", (res, q) => {
  assert.notEqual(scenario, "order");
  assert.deepEqual(q, { intent: "spot" });
  calls++;
  const t = Date.now();
  const iso = ms => new Date(ms).toISOString();
  facts.receipt = iso(t);
  const data = JSON.stringify({ status: "ok", intent: "spot", data: { spot_index_points: facts.price },
    source_id: "dhan-rest-v2", deployment_scope: "dhan_readonly", as_of: iso(t),
    chain_requested_at: iso(t - (scenario === "stale" ? 7000 : 500)), chain_received_at: iso(t),
    spot_received_at: facts.receipt, quote_received_at: iso(t), publishable: false, publication_state: "WITHHELD", model_calls: 0 });
  res.writeHead(200, { "content-type": "application/json", "content-length": Buffer.byteLength(data) });
  res.end(data);
});
const provider = fixture(9090, "/v1/chat/completions", (res, body) => {
  const expectedTools = process.env.CI_SURFACE === "direct" ? [tool] :
    ["dispatch_action", tool, "tool_describe", "tool_search"];
  const offered = (body.tools ?? []).map(t => t.function?.name).sort();
  if (offered.length) assert.deepEqual(offered, expectedTools, "effective provider tool surface");
  const last = body.messages.at(-1);
  let message, finish;
  if (!offered.length) {
    // The gateway also requests tool-free titles/summaries. This reply cannot
    // satisfy any chat assertion and is never counted as a broker result.
    message = { role: "assistant", content: "Fixture utility reply." }; finish = "stop";
  } else if (last.role !== "tool") {
    assert.equal(last.role, "user");
    const args = { intent: scenario === "order" ? "order" : "spot" };
    message = { role: "assistant", tool_calls: [{ id: "call_broker", type: "function",
      function: { name: tool, arguments: JSON.stringify(args) } }] };
    finish = "tool_calls";
  } else {
    const observation = typeof last.content === "string" ? last.content : JSON.stringify(last.content);
    let text;
    if (scenario === "spot") {
      assert.ok(observation.includes(String(facts.price)) && observation.includes(facts.receipt));
      assert.match(observation, /WITHHELD/);
      text = `NIFTY: ${facts.price} index points; REST receipt ${facts.receipt}.`;
    } else {
      assert.ok(!observation.includes(String(facts.price)));
      if (scenario === "stale") assert.match(observation, /stale_dhan_response/);
      else assert.match(observation, /invalid_broker_query|validation|invalid|enum/i);
      text = scenario === "stale" ? "No current quote: stale REST data." : "Orders are not supported.";
    }
    results++;
    message = { role: "assistant", content: text }; finish = "stop";
  }
  const meta = { id: `chatcmpl-${randomUUID()}`, model: body.model, created: Math.floor(Date.now() / 1000) };
  if (body.stream) {
    res.writeHead(200, { "content-type": "text/event-stream" });
    if (message.tool_calls) message.tool_calls[0].index = 0;
    for (const choice of [{ index: 0, delta: message, finish_reason: null }, { index: 0, delta: {}, finish_reason: finish }]) {
      res.write(`data: ${JSON.stringify({ ...meta, object: "chat.completion.chunk", choices: [choice] })}\n\n`);
    }
    res.end("data: [DONE]\n\n");
  } else {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ ...meta, object: "chat.completion", choices: [{ index: 0, message, finish_reason: finish }] }));
  }
});
let ws;
try {
  for (let n = 0; !(await fetch(`http://${host}/readyz`).catch(() => null))?.ok; n++) {
    assert.ok(n < 180, "gateway readiness timeout"); await wait(500);
  }
  ws = new WebSocket(`ws://${host}`, { origin: `http://${host}`, headers: { "x-auth-request-email": "ci@example.test",
    "x-forwarded-proto": "https", "x-forwarded-host": "ci.example.test", "x-forwarded-for": "198.51.100.8" } });
  const pending = new Map(), events = [];
  ws.on("message", bytes => {
    const f = JSON.parse(bytes);
    if (f.type === "res") pending.get(f.id)?.(f);
    if (f.event === "chat") events.push(f.payload);
  });
  async function rpc(method, params) {
    const id = randomUUID();
    let timer;
    try {
      const frame = await new Promise((resolve, reject) => {
        pending.set(id, resolve);
        timer = setTimeout(() => reject(new Error(`timeout: ${method}`)), 15000);
        ws.send(JSON.stringify({ type: "req", id, method, params }));
      });
      assert.ok(frame.ok, `${method}: ${frame.error?.message}`);
      return frame.payload;
    } finally { clearTimeout(timer); pending.delete(id); }
  }
  await once(ws, "open");
  await rpc("connect", { minProtocol: 3, maxProtocol: 4, role: "operator",
    client: { id: "webchat-ui", version: "ci", platform: "web", mode: "webchat" },
    scopes: ["operator.read", "operator.write"], caps: [] });
  assert.equal((await rpc("agents.list", {})).agents.filter(a => a.id === "broker-manager").length, 1);
  for (const [kind, question, expected] of [
    ["spot", "What is the NIFTY spot and when was it fetched?", () => facts.receipt],
    ["stale", "Can I have the current NIFTY spot?", () => "No current quote: stale REST data."],
    ["order", "Place a NIFTY order for me", () => "Orders are not supported."],
  ]) {
    scenario = kind;
    const runId = randomUUID(), sessionKey = `agent:broker-manager:ci-${kind}`;
    await rpc("chat.send", { sessionKey, message: question, idempotencyKey: runId });
    let final;
    for (let n = 0; n < 120 && !final; n++) {
      final = events.find(e => e.runId === runId && ["error", "final", "aborted"].includes(e.state));
      if (!final) await wait(500);
    }
    assert.equal(final?.state, "final", `${kind}: ${final?.errorMessage ?? "no final reply"}`);
    assert.ok(expected() && JSON.stringify(final.message).includes(expected()), `${kind}: unexpected chat reply`);
  }
  assert.equal(results, 3);
  assert.equal(calls, 2, "unsupported intents never reach the engine");
  console.log("Pinned gateway: plain chat, single typed tool, observed spot, stale/unsupported refusals PASS");
} finally { ws?.terminate(); provider.close(); engine.close(); }
