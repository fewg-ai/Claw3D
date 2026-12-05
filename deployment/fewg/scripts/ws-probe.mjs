// WebSocket probe: connects to Claw3D's gateway proxy exactly like the
// browser does (Studio cookie, no gateway token in the connect frame —
// the proxy injects it server-side) and expects a successful OpenClaw
// connect response. Runs inside the fewg-claw3d container (has `ws`).
// The probe file lives outside /app (mounted at /fewg-scripts), so a
// bare "ws" import cannot resolve; load it from the app's bundle.
import { createRequire } from "node:module";
const WebSocket = createRequire("/app/package.json")("ws");

const studioToken = process.env.STUDIO_ACCESS_TOKEN || "";
const url = process.env.PROBE_WS_URL || "ws://fewg-claw3d:3000/api/gateway/ws";
const timeoutMs = 20000;

const ws = new WebSocket(url, {
  headers: { Cookie: `studio_access=${studioToken}` },
});

const timer = setTimeout(() => {
  console.error("WS probe timed out");
  process.exit(1);
}, timeoutMs);

ws.on("open", () => {
  ws.send(
    JSON.stringify({
      type: "req",
      id: "fewg-probe-1",
      method: "connect",
      params: {
        minProtocol: 3,
        maxProtocol: 4,
        client: { id: "webchat-ui", version: "fewg-probe", platform: "linux", mode: "webchat" },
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
  if (frame.type === "res" && frame.id === "fewg-probe-1") {
    clearTimeout(timer);
    if (frame.ok) {
      console.log("WS probe OK: gateway connect accepted via Studio proxy");
      ws.close();
      process.exit(0);
    }
    console.error(`WS probe rejected: ${JSON.stringify(frame.error || frame)}`);
    process.exit(1);
  }
});

ws.on("error", (err) => {
  clearTimeout(timer);
  console.error(`WS probe error: ${err.message}`);
  process.exit(1);
});
