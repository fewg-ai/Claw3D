// Run from a *built, FEWG patched* app (also exercised inside the image in CI).
import test from "node:test";
import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdirSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { join } from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { spawn } from "node:child_process";
import { createServer } from "node:net";
import { seedStudio, gatewayUrl } from "../seed.mjs";

const { WebSocket, WebSocketServer } = createRequire(join(process.cwd(), "package.json"))("ws");
const cookie = "studio_access=loopback-test";
const origin = "https://fewg.publicvm.com";
const hdrs = { Cookie: cookie, "x-forwarded-for": "198.51.100.8", "x-auth-request-email": "reader@example.test" };
const hq = "ws://fewg-openclaw:18789";

async function studio(t, state, enabled) {
  const probe = createServer().listen(0, "127.0.0.1");
  await once(probe, "listening");
  const { port } = probe.address();
  await new Promise(r => probe.close(r));
  const child = spawn(process.execPath, ["--require", fileURLToPath(new URL("loopback-hosts.cjs", import.meta.url)), "server/index.js"], {
    env: {
      PATH: process.env.PATH, HOME: state, NODE_ENV: "production", PORT: String(port), HOST: "127.0.0.1",
      NEXT_TELEMETRY_DISABLED: "1", OPENCLAW_STATE_DIR: state, STUDIO_ACCESS_TOKEN: "loopback-test",
      UPSTREAM_ALLOWLIST: "fewg-openclaw", FEWG_BACKTEST_OFFICE: enabled ? "1" : "0",
    }, stdio: ["ignore", "ignore", "ignore"],
  });
  t.after(async () => {
    if (child.exitCode === null && child.signalCode === null) { const exit = once(child, "exit"); child.kill(); await exit; }
  });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 150; i++) {
    if (child.exitCode !== null) throw new Error("Studio exited before becoming ready");
    const ready = await fetch(base + "/api/health", { headers: hdrs }).catch(() => null);
    if (ready?.ok) return base;
    await new Promise(r => setTimeout(r, 100));
  }
  throw new Error("Studio readiness timeout");
}

async function fake(t, host, agent) {
  const calls = [];
  const wss = new WebSocketServer({ port: 18789, host });
  await once(wss, "listening");
  t.after(() => { for (const client of wss.clients) client.terminate(); wss.close(); });
  wss.on("connection", (ws, req) => ws.on("message", buf => {
    const frame = JSON.parse(buf);
    calls.push({ frame, headers: req.headers });
    const payload = frame.method === "connect" ? { type: "hello-ok", protocol: 3, snapshot: {}, policy: { tickIntervalMs: 30000 } }
      : frame.method === "agents.list" ? { agents: [{ id: agent }] }
      : frame.method === "agent.identity.get" ? { agentId: agent, name: agent }
      : frame.method === "sessions.list" ? { sessions: [] }
      : frame.method === "models.list" ? { models: [] }
      : frame.method === "tasks.list" ? { tasks: [] }
      : frame.method === "cron.list" ? { jobs: [] }
      : frame.method === "config.get" ? { config: {}, valid: true }
      : frame.method === "exec.approvals.get" ? { file: { version: 1, agents: {} } }
      : frame.method === "agents.files.get" ? { file: { missing: true } }
      : frame.method === "chat.send" ? { agent, sessionKey: frame.params.sessionKey }
      : undefined;
    ws.send(JSON.stringify(payload === undefined ? { type: "res", id: frame.id, ok: false,
      error: { code: "UNAVAILABLE", message: "Method unavailable on test gateway" } }
      : { type: "res", id: frame.id, ok: true, payload }));
  }));
  return calls;
}

function open(base, path, headers = hdrs, localAddress = "127.0.0.1") {
  return new WebSocket(base.replace("http:", "ws:") + path, { origin, headers, localAddress, handshakeTimeout: 2000 });
}

async function rpc(ws, method, params = {}) {
  const response = once(ws, "message");
  ws.send(JSON.stringify({ type: "req", id: method, method, params }));
  const frame = JSON.parse(String((await response)[0]));
  assert.equal(frame.ok, true);
  return frame.payload;
}

test("opt-in: two simultaneous Studio tabs, independent settings, verified identities, no cross-route fallback", { timeout: 90000 }, async t => {
  const state = join(process.cwd(), `.test-office-${randomUUID()}`);
  mkdirSync(state);
  t.after(() => rmSync(state, { recursive: true, force: true }));
  const dir = join(state, "claw3d");
  seedStudio(dir);
  const hqFile = join(dir, "settings.json");
  const hqSettings = JSON.stringify({ gateway: { url: hq, token: "dummy-hq" }, office: { [hq]: { title: "Fewg Headquarters" } } });
  writeFileSync(hqFile, hqSettings);
  const prodCalls = await fake(t, "127.0.0.2", "strike-picker");
  const btCalls = await fake(t, "127.0.0.3", "backtest-strike-picker");
  const base = await studio(t, state, true);
  const btPath = "/api/gateway/backtest/ws";
  assert.equal((await fetch(base + "/api/backtest/studio")).status, 401);
  const page = await fetch(base + "/office/backtest", { headers: hdrs });
  assert.equal(page.status, 200);
  assert.match(page.headers.get("content-security-policy"), /connect-src [^;]*https:\/\/fewg\.publicvm\.com\/api\/backtest\/studio wss:\/\/fewg\.publicvm\.com\/api\/gateway\/backtest\/ws;/);
  const update = await fetch(base + "/api/backtest/studio", { method: "PUT", headers: hdrs,
    body: JSON.stringify({ gateway: { url: hq, token: "bad" }, activeFloorId: "strike", officeFloors: { "fewg-backtest": { gatewayUrl: hq } } }) });
  assert.equal(update.status, 200);
  const { settings } = await update.json();
  assert.equal(settings.gateway.url, gatewayUrl);
  assert.equal(settings.activeFloorId, "fewg-backtest");
  assert.equal(settings.office[gatewayUrl].title, "Fewg Backtest");
  assert.equal(settings.officeFloors["fewg-backtest"].gatewayUrl, gatewayUrl);
  assert.equal(readFileSync(hqFile, "utf8"), hqSettings);
  for (const [headers, ip] of [[{ ...hdrs, Cookie: "" }], [{ ...hdrs, "x-auth-request-email": "" }], [hdrs, "127.0.0.4"]]) {
    await assert.rejects(once(open(base, btPath, headers, ip), "open"), /403/);
  }
  const prod = open(base, "/api/gateway/ws", { ...hdrs, "x-auth-request-email": "hq@example.test" });
  const bt = open(base, btPath);
  t.after(() => { prod.terminate(); bt.terminate(); });
  await Promise.all([once(prod, "open"), once(bt, "open")]);
  for (const [ws, agent] of [[bt, "backtest-strike-picker"], [prod, "strike-picker"]]) {
    await rpc(ws, "connect", { client: { id: "webchat-ui" }, device: { id: "untrusted" }, auth: { token: "sent-by-browser" } });
    assert.deepEqual((await rpc(ws, "agents.list")).agents, [{ id: agent }]);
    assert.equal((await rpc(ws, "agent.identity.get", { agentId: agent })).agentId, agent);
    const sessionKey = `agent:${agent}:main`;
    assert.deepEqual(await rpc(ws, "chat.send", { sessionKey, message: "test" }), { agent, sessionKey });
  }
  for (const [calls, email] of [[btCalls, "reader@example.test"], [prodCalls, "hq@example.test"]]) {
    assert.deepEqual(calls.map(c => c.frame.method), ["connect", "agents.list", "agent.identity.get", "chat.send"]);
    assert.equal(calls[0].headers["x-auth-request-email"], email);
    assert.equal(calls[0].frame.params.device, undefined);
    assert.equal(calls[0].frame.params.auth.token, undefined);
  }
  if (process.env.BACKTEST_BROWSER === "1") {
    const { chromium } = createRequire(join(process.cwd(), "package.json"))("playwright");
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
      args: ["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND", "--enable-unsafe-swiftshader"] });
    const page = await browser.newPage({ serviceWorkers: "block" });
    try {
      await page.addInitScript(() => localStorage.setItem("claw3d:onboarding:completed", "true"));
      const diagnostic = [];
      let backtestFontLoaded = false;
      page.on("pageerror", e => diagnostic.push(String(e.stack ?? e.message).slice(0, 400)));
      page.on("requestfailed", req => diagnostic.push("failed " + new URL(req.url()).pathname));
      page.on("response", res => {
        const path = new URL(res.url()).pathname;
        if (res.status() >= 400) diagnostic.push(res.status() + " " + path);
        if (res.ok() && path === "/office-assets/backtest-fonts/kenpixel.ttf") backtestFontLoaded = true;
      });
      // Synthetic Google gate: ALL HTTPS requests are intercepted before DNS;
      // only the loopback Studio server handles them. Real page/CSP/socket code.
      await page.route("**/*", async route => {
        const url = new URL(route.request().url());
        // HQ's existing city lighting is normally loaded from a CDN. Use
        // a generated RGBE texel, not the CDN or a test change to the HQ UI.
        if (url.origin !== origin && url.pathname.endsWith("/potsdamer_platz_1k.hdr"))
          return route.fulfill({ contentType: "application/octet-stream", headers: { "access-control-allow-origin": "*" },
            body: Buffer.concat([Buffer.from("#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 1 +X 1\n"), Buffer.from([128, 128, 128, 128])]) });
        if (url.origin === "https://cdn.jsdelivr.net" && url.pathname.includes("/unicode-font-resolver@")) {
          const headers = { "access-control-allow-origin": "*" };
          if (url.pathname.includes("/codepoint-index/")) return route.fulfill({ headers, json: [1, {}] });
          if (url.pathname.endsWith("/font-meta/latin.json")) return route.fulfill({ headers, json: [1,
            { id: "latin", ranges: "0-FF", typeforms: { "sans-serif": { normal: [400] } } }] });
          if (url.pathname.endsWith("/sans-serif.normal.400.woff")) {
            const req = createRequire(join(process.cwd(), "package.json"));
            return route.fulfill({ headers, body: readFileSync(req.resolve("three/examples/fonts/ttf/kenpixel.ttf")) });
          }
        }
        if (url.origin !== origin) return route.abort();
        const res = await route.fetch({ url: base + url.pathname + url.search, headers: { ...route.request().headers(), ...hdrs } });
        await route.fulfill({ response: res });
      });
      await page.routeWebSocket("**/*", socket => {
        const url = new URL(socket.url());
        diagnostic.push("socket " + url.pathname);
        if (url.host !== "fewg.publicvm.com") return socket.close();
        const peer = open(base, url.pathname);
        const queued = [];
        socket.onMessage(msg => peer.readyState === WebSocket.OPEN ? peer.send(msg) : queued.push(msg));
        peer.on("open", () => queued.forEach(msg => peer.send(msg)));
        peer.on("message", data => socket.send(String(data)));
        peer.on("error", () => socket.close());
        peer.on("close", () => socket.close());
        socket.onClose(() => peer.close());
      });
      await page.goto(origin + "/office", { waitUntil: "domcontentloaded" });
      // A visible server-rendered button need not have its click handler yet.
      for (let i = 0; i < 300 && prodCalls.filter(c => c.frame.method === "agents.list").length < 2; i++)
        await new Promise(r => setTimeout(r, 50));
      assert.ok(prodCalls.filter(c => c.frame.method === "agents.list").length >= 2,
        `browser did not connect to HQ: ${JSON.stringify(diagnostic.slice(-25))}`);
      await page.getByRole("button", { name: "Select Fewg Backtest", exact: true }).click().catch(err => {
        throw new Error(`HQ selector: ${err.message}; browser diagnostics: ${JSON.stringify(diagnostic.slice(-25))}`);
      });
      await page.waitForURL("**/office/backtest", { waitUntil: "domcontentloaded" });
      await page.getByRole("link", { name: "Return to Fewg Headquarters" }).waitFor();
      for (let i = 0; i < 250 && btCalls.filter(c => c.frame.method === "agents.list").length < 2; i++)
        await new Promise(r => setTimeout(r, 50));
      assert.ok(btCalls.filter(c => c.frame.method === "agents.list").length >= 2,
        `browser did not hydrate backtest roster: ${JSON.stringify(diagnostic.slice(-25))}; calls ${btCalls.map(c => c.frame.method)}`);
      const connect = btCalls.filter(c => c.frame.method === "connect").at(-1);
      assert.deepEqual(connect.frame.params.scopes, ["operator.read", "operator.write"]);
      assert.equal(connect.frame.params.client.id, "webchat-ui");
      assert.equal(connect.headers["x-auth-request-email"], hdrs["x-auth-request-email"]);
      await page.getByRole("button", { name: "Select Fewg Backtest", exact: true })
        .getByText(/^roster 1 \| loaded$/i).waitFor({ timeout: 10000 });
      for (let i = 0; i < 200 && !backtestFontLoaded; i++) await new Promise(r => setTimeout(r, 50));
      assert.ok(backtestFontLoaded, "backtest renderer did not load its local font");
      await page.getByRole("link", { name: "Return to Fewg Headquarters" }).click();
      await page.waitForURL("**/office", { waitUntil: "domcontentloaded" });
      for (let i = 0; i < 300 && prodCalls.filter(c => c.frame.method === "agents.list").length < 3; i++)
        await new Promise(r => setTimeout(r, 50));
      assert.ok(prodCalls.filter(c => c.frame.method === "agents.list").length >= 3, "return did not reconnect the HQ roster");
      console.log("Chromium selected Fewg Backtest, hydrated its roster and returned to HQ");
    } finally {
      // Closing the renderer cancels any outstanding (nonessential) asset
      // fetches; don't surface those teardown cancellations as test failures.
      await page.unrouteAll({ behavior: "ignoreErrors" });
      await browser.close();
    }
  }
  // A corrupted/missing backtest seed must not borrow the HQ global gateway.
  writeFileSync(join(dir, "settings.backtest.json"), JSON.stringify({ officeFloors: { "fewg-backtest": { gatewayUrl: hq } } }));
  assert.equal((await fetch(base + "/api/backtest/studio", { headers: hdrs })).status, 503);
  const bad = open(base, btPath);
  await once(bad, "open");
  await assert.rejects(rpc(bad, "connect"), /false !== true/);
  assert.ok(!prodCalls.some(c => c.frame.params.sessionKey?.includes("backtest")));
  prod.close(); bt.close(); bad.close();
  const off = await studio(t, state, false);
  assert.equal((await fetch(off + "/api/backtest/studio", { headers: hdrs })).status, 404);
  assert.equal((await fetch(off + "/office/backtest", { headers: hdrs })).status, 404);
  await assert.rejects(once(open(off, btPath), "open"));
});
