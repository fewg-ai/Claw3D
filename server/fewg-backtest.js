// Loaded by the FEWG build-time office patch only.
const dns = require("node:dns/promises");
const fs = require("node:fs");
const path = require("node:path");
const { createGatewayProxy } = require("./gateway-proxy");
const { resolveStudioSettingsPath } = require("./studio-settings");

const ROUTE = "/api/gateway/backtest/ws";
const UPSTREAM = "ws://fewg-openclaw-backtest:18789";
const normalizeIp = (ip) => (ip || "").replace(/^::ffff:/, "");
const fromBacktestInterface = (socket) => normalizeIp(socket.localAddress) === "172.30.254.2";

function createBacktestProxy(accessGate, env = process.env) {
  return createGatewayProxy({
    allowWs: (req) => env.FEWG_BACKTEST_OFFICE === "1" && req.url === ROUTE,
    // This is intentionally NOT part of Studio's global UPSTREAM_ALLOWLIST.
    allowUpstream: (url) => url === UPSTREAM,
    loadUpstreamSettings: () => {
      const dir = path.dirname(resolveStudioSettingsPath(env));
      const settings = JSON.parse(fs.readFileSync(path.join(dir, "settings.backtest.json"), "utf8"));
      const url = settings.officeFloors?.["fewg-backtest"]?.gatewayUrl;
      if (url !== UPSTREAM) throw new Error("Backtest floor has no approved gateway binding");
      return { url, adapterType: "openclaw", token: "" };
    },
    verifyClient: ({ req, origin }, done) => {
      if (!accessGate.enabled || !accessGate.allowUpgrade(req) || origin !== "https://fewg.publicvm.com" ||
          !req.headers["x-auth-request-email"] || !req.headers["x-forwarded-for"]) {
        done(false, 403); return;
      }
      // Header contents alone are not identity. Only the existing Google-
      // gated Caddy peer on the frontend network may assert an email.
      dns.lookup("fewg-reverse-proxy", { all: true }).then(
        (peers) => done(peers.some(({ address }) => address === normalizeIp(req.socket.remoteAddress)), 403),
        () => done(false, 403),
      );
    },
  });
}

module.exports = { ROUTE, createBacktestProxy, fromBacktestInterface };
