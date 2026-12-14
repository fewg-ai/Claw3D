// Mobile gateway route probe: connects to the public /gateway route
// exactly like an unauthenticated internet client and expects the
// gateway to reject the connect (device pairing required). The
// second attempt spoofs the trusted-proxy identity header for an
// allowlisted operator; Caddy must strip it on this route, so the
// connect must still be rejected. If either attempt is accepted,
// the route is leaking operator access and the smoke fails.
// Runs inside the fewg-claw3d container (has `ws`).
import { createRequire } from "node:module";
const WebSocket = createRequire("/app/package.json")("ws");

const url = process.env.PROBE_MOBILE_WS_URL || "wss://fewg.publicvm.com/gateway";
const timeoutMs = 20000;

function probe(label, headers) {
  return new Promise((resolve) => {
    const ws = new WebSocket(url, { headers });
    const timer = setTimeout(() => {
      ws.close();
      resolve({ label, ok: false, detail: "timeout (no connect response)" });
    }, timeoutMs);
    const done = (ok, detail) => {
      clearTimeout(timer);
      try {
        ws.close();
      } catch {}
      resolve({ label, ok, detail });
    };
    ws.on("open", () => {
      ws.send(
        JSON.stringify({
          type: "req",
          id: "fewg-mobile-probe-1",
          method: "connect",
          params: {
            minProtocol: 3,
            maxProtocol: 4,
            client: { id: "openclaw-android", version: "fewg-probe", platform: "android", mode: "ui" },
            role: "operator",
            scopes: ["operator.read"],
            caps: [],
            auth: {},
          },
        }),
      );
    });
    ws.on("message", (raw) => {
      let frame;
      try {
        frame = JSON.parse(String(raw));
      } catch {
        return;
      }
      if (frame.type === "res" && frame.id === "fewg-mobile-probe-1") {
        if (frame.ok) {
          done(false, "connect ACCEPTED without pairing");
        } else {
          done(true, `rejected: ${JSON.stringify(frame.error || {}).slice(0, 160)}`);
        }
      }
    });
    // A handshake-level rejection (403 etc.) is also a pass: the
    // gateway never accepted the client.
    ws.on("error", (err) => done(true, `handshake rejected: ${err.message}`));
  });
}

const results = [
  await probe("unauthenticated", {}),
  await probe("spoofed identity header", {
    "x-auth-request-email": "virtualsanjai@gmail.com",
    "x-auth-request-user": "virtualsanjai@gmail.com",
    "x-forwarded-user": "virtualsanjai@gmail.com",
  }),
];

let failed = false;
for (const r of results) {
  console.log(`mobile gateway probe (${r.label}): ${r.ok ? "OK" : "FAIL"} — ${r.detail}`);
  if (!r.ok) failed = true;
}
process.exit(failed ? 1 : 0);
