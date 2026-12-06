import assert from "node:assert/strict";
import test from "node:test";
import plugin from "../index.js";

let factory;
plugin.register({ registerTool(create) { factory = create; } });
const run = async q => JSON.parse((await factory({ agentId: "broker-manager" }).execute("fixture", q)).content[0].text);
const now = Date.parse("2026-12-07T04:30:00Z");
const ts = delta => new Date(now + delta).toISOString();
const base = { status: "ok", source_id: "dhan-rest-v2", deployment_scope: "dhan_readonly",
  chain_requested_at: ts(-1000), chain_received_at: ts(-700), spot_received_at: ts(-500),
  quote_received_at: ts(-400), as_of: ts(-200), publishable: false, publication_state: "WITHHELD", model_calls: 0 };
function department(t, get) {
  t.mock.method(Date, "now", () => now);
  return t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(url, "http://fewg-strike-engine:8080/broker-query");
    assert.equal(options.redirect, "error");
    const body = JSON.stringify(get(JSON.parse(options.body)));
    return new Response(body, { headers: { "content-type": "application/json", "content-length": String(Buffer.byteLength(body)) } });
  });
}

test("no Backtest or other desk receives the tool; invalid input never makes a request", async t => {
  for (const agentId of [undefined, "backtest-strike-picker", "strike-picker", "main"]) {
    assert.equal(factory({ agentId }), null);
  }
  const requests = department(t, () => ({}));
  for (const q of [{ intent: "orders" }, { intent: "spot", url: "not-accepted" }, { intent: "contract", right: "CE" }]) {
    assert.equal((await run(q)).reason, "invalid_broker_query");
  }
  assert.equal(requests.mock.callCount(), 0);
});

test("contract replies retain exact identity and units, and discard unsolicited or stale data", async t => {
  const q = { intent: "contract", expiry: "2026-12-08", right: "PE", strike: 25500 };
  const data = { expiry: q.expiry, right: q.right, strike: q.strike, security_id: "101",
    bid_paise: 1250, ask_paise: 1275, open_interest_units: 300, delta: -0.37 };
  const reply = { ...base, intent: q.intent, data: { ...data, unrelated: "not returned" } };
  department(t, () => reply);
  assert.deepEqual((await run(q)).data, data);
  reply.data.right = "CE";
  assert.equal((await run(q)).reason, "invalid_department_reply");
  reply.data.right = "PE";
  reply.chain_requested_at = ts(-6501);
  assert.equal((await run(q)).reason, "stale_dhan_response");
  reply.chain_requested_at = ts(-1000);
  reply.source_id = "replay";
  assert.equal((await run(q)).status, "blocked");
});

test("checked sides can differ or have no candidate; failed verdicts and expired picks have no values", async t => {
  const winner = (right, strike, security_id) => ({ checker: "PASS", status: "CANDIDATE", reason_codes: [],
    candidate: { right, strike, security_id, expiry: "2026-12-08" } });
  const data = { picker_status: "CANDIDATES_READY", checker: "PASS", expires_at: ts(3000),
    legs: { CE: winner("CE", "25550", "102"), PE: winner("PE", "25500", "101") } };
  const q = { intent: "pick" };
  department(t, () => ({ ...base, intent: "pick", data }));
  const both = await run(q);
  assert.equal(both.data.legs.CE.strike, "25550");
  assert.equal(both.data.legs.PE.strike, "25500");
  assert.equal(both.publishable, false);
  data.picker_status = "PARTIAL_NO_CANDIDATE";
  data.legs.PE = { checker: "PASS", status: "NO_CANDIDATE", candidate: null, reason_codes: ["SPREAD_TOO_WIDE"] };
  assert.deepEqual((await run(q)).data.legs.PE.reason_codes, ["SPREAD_TOO_WIDE"]);
  data.legs.PE.checker = "UNKNOWN";
  assert.equal((await run(q)).data, undefined);
  data.legs.PE.checker = "PASS";
  data.expires_at = ts(0);
  assert.equal((await run(q)).reason, "candidate_expired");
});
