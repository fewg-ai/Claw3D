// Seeds FEWG runtime configuration into persistent volumes.
// Runs inside the service containers during deployment (see deploy.sh).
// Merges into existing JSON so operator changes survive redeploys, while
// the security-critical fields below always converge to FEWG policy.
//
// Usage: node seed-config.mjs openclaw | claw3d
import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { dirname } from "node:path";

const mode = process.argv[2];
const gatewayToken = process.env.OPENCLAW_GATEWAY_TOKEN || "";
if (!gatewayToken) {
  console.error("OPENCLAW_GATEWAY_TOKEN is required");
  process.exit(1);
}

function readJson(path) {
  if (!existsSync(path)) return {};
  try {
    return JSON.parse(readFileSync(path, "utf8"));
  } catch {
    return {};
  }
}

function writeJson(path, value) {
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, JSON.stringify(value, null, 2) + "\n", { mode: 0o600 });
}

if (mode === "openclaw") {
  const path = "/home/node/.openclaw/openclaw.json";
  const config = readJson(path);
  config.gateway = {
    ...(config.gateway || {}),
    mode: "local",
    bind: "lan",
    port: 18789,
    auth: { mode: "token", token: gatewayToken },
    controlUi: {
      ...((config.gateway || {}).controlUi || {}),
      allowedOrigins: [
        "http://fewg-openclaw:18789",
        "http://localhost:18789",
        "http://127.0.0.1:18789",
        "https://fewg.publicvm.com",
      ],
      // The Studio proxy reaches the gateway over plain HTTP on the
      // internal Docker network; token auth still applies.
      allowInsecureAuth: true,
    },
  };
  config.agents = {
    ...(config.agents || {}),
    defaults: {
      ...((config.agents || {}).defaults || {}),
      workspace: "/home/node/.openclaw/workspace",
      // Zero idle token consumption: no periodic agent turns.
      heartbeat: { every: "0m" },
    },
  };
  // Least-privilege tools for the base platform: session status only.
  // No shell, filesystem, browser or messaging tools until a later
  // phase explicitly grants them per agent.
  config.tools = { ...(config.tools || {}), profile: "minimal" };
  writeJson(path, config);
  console.log("openclaw.json seeded (heartbeat off, tools minimal)");
} else if (mode === "claw3d") {
  const path = "/data/openclaw/claw3d/settings.json";
  const settings = readJson(path);
  settings.gateway = {
    ...(settings.gateway || {}),
    url: "ws://fewg-openclaw:18789",
    token: gatewayToken,
    adapterType: "openclaw",
  };
  writeJson(path, settings);
  console.log("claw3d settings.json seeded (gateway ws://fewg-openclaw:18789)");
} else {
  console.error("usage: node seed-config.mjs openclaw|claw3d");
  process.exit(1);
}
