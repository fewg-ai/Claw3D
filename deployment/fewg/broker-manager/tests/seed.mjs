import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";

const root = "/home/node/.openclaw", file = `${root}/openclaw.json`;
const settings = "/data/openclaw/claw3d/settings.json", url = "ws://fewg-openclaw:18789";
const read = path => JSON.parse(fs.readFileSync(path));
const history = `${root}/workspace-broker-manager/previous-session-sentinel`;
let otherAgents;
for (const flag of ["0", "1", "1", "0", "1"]) {
  const on = flag === "1";
  for (const mode of ["openclaw", "claw3d"]) {
    execFileSync(process.execPath, ["/fewg-scripts/seed-config.mjs", mode], {
      env: { ...process.env, FEWG_BROKER_MANAGER: flag }, stdio: "inherit" });
  }
  const c = read(file), { ["broker-manager"]: desk, ...others } = c.agents.entries;
  if (otherAgents) assert.deepEqual(otherAgents, others);
  otherAgents = others;
  assert.equal(Boolean(desk), on);
  assert.equal(Boolean(c.plugins.entries["fewg-broker-market"]), on);
  assert.equal((c.plugins.load?.paths ?? []).filter(p => p === "/opt/fewg/broker-market").length, +on);
  const office = read(settings).office[url];
  assert.equal(JSON.parse(office.companyPlanJson).roles.filter(r => r.id === "broker-manager").length, +on);
  if (on && !fs.existsSync(history)) fs.writeFileSync(history, "keep", { flag: "wx" });
}
assert.equal(fs.readFileSync(history, "utf8"), "keep");
// Retain the desk's actual model ID, runtime, plugin, tools and instructions.
// Replace only external dependencies and the studio proxy address in this isolated fixture.
const c = read(file);
// In a second independent run expose all admitted schemas directly, so no
// forbidden capability can be hidden behind the default discovery controls.
if (process.env.CI_SURFACE === "direct") c.tools.toolSearch = false;
const model = c.agents.entries["broker-manager"].model.primary.split("/")[1];
c.models = { providers: { openai: { baseUrl: "http://fewg-strike-engine:9090/v1", api: "openai-completions",
  apiKey: "isolated-ci-only", models: [{ id: model, name: "Offline tool-calling fixture",
    reasoning: false, input: ["text"], contextWindow: 128000, maxTokens: 4096 }] } } };
c.gateway.customBindHost = Object.values(os.networkInterfaces()).flat().find(ip => ip.family === "IPv4" && !ip.internal).address;
c.gateway.trustedProxies = [process.env.CI_PROXY];
c.gateway.auth.identityScopes = { "ci@example.test": ["operator.read", "operator.write"] };
c.cron = { enabled: false };
fs.writeFileSync(file, JSON.stringify(c));
