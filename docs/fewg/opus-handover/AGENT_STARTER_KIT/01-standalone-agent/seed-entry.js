// FEWG seed-config.mjs style. Add under config.agents.entries in the
// openclaw seed mode, then copy workspace files from
// /fewg-agents/researcher to the workspace path below.
// Paste the entries below under config.agents.entries.
export const agentEntries = {
"researcher": {
  name: "researcher",
  workspace: "/home/node/.openclaw/workspace-researcher",
  agentDir: "/home/node/.openclaw/agents/researcher/agent",
  identity: { name: "researcher", theme: "Fewg Researcher" },
  model: {
    primary: "openai/gpt-6-luna",
    fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"]
  },
  tools: {
    alsoAllow: ["exec", "session_status"],
    exec: { security: "allowlist", ask: "on-miss", host: "gateway" }
  },
  skills: ["source-check"]
}
};
