const toolName = "fewg_broker_read";
const endpoint = "http://fewg-strike-engine:8080/broker-query";
const parameters = {
  type: "object", additionalProperties: false, required: ["intent"],
  properties: {
    intent: { type: "string", enum: ["spot", "expiry", "contract", "pick"] },
    expiry: { type: "string", description: "Contract only: explicit ISO expiry YYYY-MM-DD." },
    strike: { type: "integer", minimum: 1, maximum: 10000000, description: "Contract only: exact NIFTY strike." },
    right: { type: "string", enum: ["CE", "PE"], description: "Contract only: option side." },
  },
};

function validQuery(q) {
  if (!q || typeof q !== "object" || Array.isArray(q)) return false;
  const keys = Object.keys(q).sort().join(",");
  if (keys === "intent") return ["spot", "expiry", "pick"].includes(q.intent);
  if (q.intent !== "contract" || keys !== "expiry,intent,right,strike") return false;
  return typeof q.expiry === "string" && /^\d{4}-\d{2}-\d{2}$/.test(q.expiry)
    && ["CE", "PE"].includes(q.right) && Number.isSafeInteger(q.strike) && q.strike > 0 && q.strike <= 10000000;
}

const reasons = new Set(`non_trading_day trading_holiday outside_trading_hours
  dhan_auth_or_data_entitlement dhan_rate_limit dhan_data_unavailable dhan_reader_busy
  dhan_bridge_unavailable dhan_bridge_timeout dhan_lookup_timeout dhan_lookup_budget_exceeded
  dhan_endpoint_unavailable dhan_transport_unavailable dhan_login_failed dhan_login_throttled
  dhan_credential_unavailable stale_dhan_chain stale_dhan_spot stale_dhan_quote stale_rest_receipts
  candidate_expired observed_dhan_greeks_required not_current_dhan_nifty_evidence invalid_dhan_receipt_clock
  expiry_cutoff_reached no_eligible_expiry contract_not_in_current_window market_data_unavailable_or_invalid
  dhan_master_warming dhan_master_unavailable live_lookup_not_enabled invalid_broker_query`.split(/\s+/));
const iso = t => typeof t === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/.test(t)
  && Number.isFinite(Date.parse(t));
const day = d => typeof d === "string" && /^\d{4}-\d\d-\d\d$/.test(d);
const id = s => typeof s === "string" && /^[1-9]\d{0,9}$/.test(s);
const amount = n => Number.isSafeInteger(n) && n >= 0;
const refusal = reason => ({ status: "blocked", reason, publishable: false, publication_state: "WITHHELD" });

function checkedPick(v) {
  if (v.checker !== "PASS" || !["CANDIDATES_READY", "PARTIAL_NO_CANDIDATE", "NO_CANDIDATES"].includes(v.picker_status)) return null;
  const legs = {};
  let winners = 0;
  for (const side of ["CE", "PE"]) {
    const leg = v.legs?.[side];
    if (leg?.checker !== "PASS" || !Array.isArray(leg.reason_codes) || !leg.reason_codes.every(s => typeof s === "string" && /^[A-Z0-9_]{1,64}$/.test(s))) return null;
    const c = leg.candidate;
    if (leg.status === "NO_CANDIDATE" && c === null) {
      legs[side] = { status: leg.status, reason_codes: leg.reason_codes };
    } else if (leg.status === "CANDIDATE" && c?.right === side && id(c.security_id) && day(c.expiry)
      && typeof c.strike === "string" && /^[0-9]{1,8}(?:\.[0-9]{1,6})?$/.test(c.strike)) {
      winners++;
      legs[side] = { status: leg.status, security_id: c.security_id, strike: c.strike, expiry: c.expiry };
    } else return null;
  }
  if (winners !== { CANDIDATES_READY: 2, PARTIAL_NO_CANDIDATE: 1, NO_CANDIDATES: 0 }[v.picker_status]
    || (winners ? !iso(v.expires_at) : v.expires_at !== null)) return null;
  return { picker_status: v.picker_status, checker: "PASS", legs, expires_at: v.expires_at };
}

// Reconstruct the allowlisted reply rather than forwarding peer text or raw JSON to the model.
function project(q, r, now) {
  if (r?.status === "blocked" && r.publishable === false) return refusal(reasons.has(r.reason) ? r.reason : "department_unavailable");
  if (r?.status !== "ok" || r.intent !== q.intent || r.source_id !== "dhan-rest-v2"
    || r.deployment_scope !== "dhan_readonly" || r.model_calls !== 0 || r.publishable !== false
    || r.publication_state !== "WITHHELD" || !r.data) return refusal("invalid_department_reply");
  const clocks = [r.chain_requested_at, r.chain_received_at, r.spot_received_at, r.quote_received_at, r.as_of];
  if (!clocks.every(iso)) return refusal("invalid_department_reply");
  const [start, chain, spot, quote, asOf] = clocks.map(Date.parse);
  if (!(start <= chain && chain <= spot && spot <= quote && quote <= asOf && asOf <= now && now - start <= 6500
    && now - spot <= 5000 && now - quote <= 5000)) return refusal("stale_dhan_response");
  const v = r.data;
  let data;
  if (q.intent === "spot" && Number.isFinite(v.spot_index_points) && v.spot_index_points > 0)
    data = { spot_index_points: v.spot_index_points };
  if (q.intent === "expiry" && day(v.expiry)) data = { expiry: v.expiry };
  if (q.intent === "contract" && v.expiry === q.expiry && v.right === q.right && v.strike === q.strike
    && id(v.security_id) && amount(v.bid_paise) && amount(v.ask_paise) && v.ask_paise > 0 && v.bid_paise <= v.ask_paise
    && amount(v.open_interest_units) && Number.isFinite(v.delta)
    && (v.right === "CE" ? v.delta >= 0 && v.delta <= 1 : v.delta >= -1 && v.delta <= 0)) {
    data = { expiry: v.expiry, strike: v.strike, right: v.right, security_id: v.security_id,
      bid_paise: v.bid_paise, ask_paise: v.ask_paise, open_interest_units: v.open_interest_units, delta: v.delta };
  }
  if (q.intent === "pick") {
    data = checkedPick(v);
    if (data?.expires_at && Date.parse(data.expires_at) <= now) return refusal("candidate_expired");
  }
  return data ? { status: "ok", source_id: r.source_id, intent: q.intent, as_of: r.as_of,
    chain_requested_at: r.chain_requested_at, chain_received_at: r.chain_received_at,
    spot_received_at: r.spot_received_at, quote_received_at: r.quote_received_at,
    data, publishable: false, publication_state: "WITHHELD" } : refusal("invalid_department_reply");
}

async function query(q) {
  if (!validQuery(q)) return refusal("invalid_broker_query");
  try {
    const r = await fetch(endpoint, { method: "POST", redirect: "error", signal: AbortSignal.timeout(15000),
      headers: { "content-type": "application/json" }, body: JSON.stringify(q) });
    const len = r.headers.get("content-length");
    if (![200, 400, 403].includes(r.status) || !/^[1-9]\d{0,4}$/.test(len || "") || +len > 16384
      || r.headers.get("content-encoding") || !(r.headers.get("content-type") || "").startsWith("application/json")) {
      await r.body?.cancel();
      return refusal("department_unavailable");
    }
    const bytes = await r.arrayBuffer();
    if (bytes.byteLength !== Number(len)) return refusal("invalid_department_reply");
    const result = JSON.parse(new TextDecoder().decode(bytes));
    if (!r.ok && result?.status !== "blocked") return refusal("department_unavailable");
    return project(q, result, Date.now());
  } catch {
    return refusal("department_unavailable");
  }
}

export default {
  id: "fewg-broker-market",
  register(api) {
    api.registerTool(ctx => ctx.agentId !== "broker-manager" ? null : ({
      name: toolName, label: "Read current NIFTY market data", catalogMode: "direct-only",
      description: "Retrieve one read-only NIFTY spot, eligible expiry, exact option quote or independently verified paper pick. Current session only; no accounts or orders.",
      parameters,
      async execute(_callId, args) {
        const result = await query(args);
        return { content: [{ type: "text", text: JSON.stringify(result) }], details: {} };
      },
    }), { name: toolName, optional: true });
  },
};
