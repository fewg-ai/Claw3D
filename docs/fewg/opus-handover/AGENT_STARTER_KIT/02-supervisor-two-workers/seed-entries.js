// FEWG seed-config.mjs style entries. Each worker gets its own
// workspace and agentDir; do not share one workspace between agents
// unless the task explicitly requires shared files.
// Paste the entries below under config.agents.entries.
export const agentEntries = {
"supervisor": {
  name: "supervisor",
  workspace: "/home/node/.openclaw/workspace-supervisor",
  agentDir: "/home/node/.openclaw/agents/supervisor/agent",
  identity: { name: "supervisor", theme: "Fewg Supervisor" },
  model: { primary: "openai/gpt-6-astra" },
  tools: { alsoAllow: ["session_status"] }
},
"worker-a": {
  name: "worker-a",
  workspace: "/home/node/.openclaw/workspace-worker-a",
  agentDir: "/home/node/.openclaw/agents/worker-a/agent",
  identity: { name: "worker-a", theme: "Fewg Source Checker" },
  model: {
    primary: "openai/gpt-6-luna",
    fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"]
  },
  tools: {
    alsoAllow: ["exec", "session_status"],
    exec: { security: "allowlist", ask: "on-miss", host: "gateway" }
  },
  skills: ["source-check"]
},
"worker-b": {
  name: "worker-b",
  workspace: "/home/node/.openclaw/workspace-worker-b",
  agentDir: "/home/node/.openclaw/agents/worker-b/agent",
  identity: { name: "worker-b", theme: "Fewg Summarizer" },
  model: {
    primary: "openai/gpt-6-luna",
    fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"]
  },
  tools: { alsoAllow: ["session_status"] }
}
};
