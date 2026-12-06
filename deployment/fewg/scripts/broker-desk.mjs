export const deskId = "broker-manager";
export const pluginId = "fewg-broker-market";
export const pluginPath = "/opt/fewg/broker-market";
export const toolName = "fewg_broker_read";
export const brokerWorkspace = "/home/node/.openclaw/workspace-broker-manager";

export function configureBroker(config, enabled) {
  const plugins = config.plugins;
  const paths = (plugins.load?.paths ?? []).filter(p => p !== pluginPath);
  if (enabled) paths.push(pluginPath);
  if (enabled || plugins.load) plugins.load = { ...plugins.load, paths };
  if (Array.isArray(plugins.allow) && plugins.allow.length) {
    const other = plugins.allow.filter(id => id !== pluginId);
    if (enabled) plugins.allow = [...other, pluginId];
    // Never replace a restrictive one-plugin allowlist with an open empty list.
    else if (other.length) plugins.allow = other;
  }
  if (!enabled) {
    delete plugins.entries[pluginId];
    delete config.agents.entries[deskId];
    return;
  }
  plugins.entries[pluginId] = { enabled: true };
  const model = "openai/gpt-6-luna";
  config.agents.entries[deskId] = {
    name: deskId, identity: { name: "Broker Manager", theme: "Production read-only NIFTY market data" },
    workspace: brokerWorkspace, agentDir: "/home/node/.openclaw/agents/broker-manager/agent",
    model: { primary: model, fallbacks: [] },
    models: { [model]: { agentRuntime: { id: "openclaw" }, codeMode: false } },
    skills: [], tools: { profile: "minimal", alsoAllow: [toolName],
      deny: ["session_status", "exec", "process", "group:fs", "group:web", "group:sessions", "browser", "gateway", "message", "nodes", "cron"] },
  };
}

export const studioRole = {
  id: deskId, title: "Broker Manager", purpose: "Answer read-only NIFTY market-data questions on Production.",
  soul: "Report observed data, its time and its limits. Do not trade.",
  responsibilities: ["Look up spot, eligible expiry and exact option quotes", "Relay only independently checked paper picks"],
  collaborators: ["Strike Picker", "Strike Checker"], tools: [toolName], heartbeat: [],
  emoji: "📊", creature: "market-data specialist", vibe: "precise", commandMode: "ask",
  userContext: "Production only. No orders, account data or historical replay.",
};
