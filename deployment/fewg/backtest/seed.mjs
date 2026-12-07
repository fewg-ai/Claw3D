import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

export const gatewayUrl = "ws://fewg-openclaw-backtest:18789";
export const root = "/home/node/.openclaw";
export const argPattern = "^--session-id [A-Za-z0-9][A-Za-z0-9_.-]{0,95} --decision-time [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])$";
export const roles = {
  picker: "Report CE and PE separately, with their evidence and reason codes. Never invent a missing side.",
  checker: "Independently report PASS, FAIL or UNKNOWN. Publication is WITHHELD even on PASS.",
  improver: "Report the evidence tier, recorded outcomes and draft proposal. Missing outcomes are not proof; never promote a strategy.",
};

export function seedStudio(dir) {
  mkdirSync(dir, { recursive: true });
  const file = join(dir, "settings.backtest.json");
  const old = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : {};
  const id = "fewg-backtest";
  writeFileSync(file, JSON.stringify({
    avatars: old.avatars, focused: old.focused, deskAssignments: old.deskAssignments,
    activeFloorId: id,
    officeFloors: { [id]: { floorId: id, provider: "openclaw", runtimeProfileId: id, gatewayUrl, status: "idle" } },
    gateway: { url: gatewayUrl, adapterType: "openclaw", token: "", profiles: { openclaw: { url: gatewayUrl, token: "" } } },
    office: { [gatewayUrl]: { title: "Fewg Backtest", companyName: "Fewg Backtest",
      companySummary: "Isolated recorded-session replay. Diagnostic only; publication always withheld.",
      companyRoleTitles: ["Backtest Strike Picker", "Backtest Strike Checker", "Backtest Strike Improver"] } },
  }, null, 2) + "\n", { mode: 0o600 });
}

// All files below are authoritative; never merge production agents/approvals.
// No gateway password/token, provider secret, cron or broker state is copied.
export function seedGateway(dir, emailText) {
  const users = [...new Set(emailText.trim().toLowerCase().split(/\s+/))];
  if (!users.every(email => /^[^\s@*]+@[^\s@*]+\.[^\s@*]+$/.test(email))) {
    throw new Error("explicit Google gate account list required");
  }
  const json = (file, obj) => writeFileSync(join(dir, file), JSON.stringify(obj, null, 2) + "\n", { mode: 0o600 });
  const agents = {};
  const approvals = {};
  for (const [role, instruction] of Object.entries(roles)) {
    const id = `backtest-strike-${role}`;
    const name = `Backtest Strike ${role[0].toUpperCase()}${role.slice(1)}`;
    const skill = `backtest-${role}`;
    const workspace = `workspace-${id}`;
    const agentDir = `agents/${id}/agent`;
    const executable = `/opt/fewg/replay/${role}`;
    const command = `${executable} --session-id ID --decision-time ISO8601_WITH_OFFSET`;
    const policy = `Recorded replay only. In Studio use /replay SESSION_ID DECISION_TIME. Ask for an explicit session ID and timezone-aware decision time. Run exactly \`${command}\`, substituting only those two values. Do not use --now, files, URLs, shell expressions or user-supplied market evidence. No orders, publication, broker access or promotion. If a result has market_status CLOSED, open the reply with its message sentence verbatim, then its reason code; offer no candidate or substitute decision time. ${instruction}`;
    mkdirSync(join(dir, workspace, "skills", skill), { recursive: true, mode: 0o700 });
    mkdirSync(join(dir, agentDir), { recursive: true, mode: 0o700 });
    for (const [file, text] of Object.entries({
      "IDENTITY.md": `# ${name}\nEmployee of Fewg Backtest; not the Headquarters Strike desk.`,
      "AGENTS.md": `# ${name}\n${policy}`,
      "SOUL.md": `# ${name}\nBe precise about the as-of time and uncertainty. ${instruction}`,
      [`skills/${skill}/SKILL.md`]: `---\nname: ${skill}\ndescription: Run the ${role} against an explicitly named recorded session as of a decision time.\n---\n${policy}`,
    })) writeFileSync(join(dir, workspace, file), text + "\n", { mode: 0o600 });
    agents[id] = {
      name: id, workspace: `${root}/${workspace}`, agentDir: `${root}/${agentDir}`,
      identity: { name, theme: "Fewg Backtest — recorded replay only" },
      skills: [skill],
      // Codex app-server refuses local execution under exec modes
      // allowlist/deny (observed 2026-12-06 in both offices), and its
      // guardian review denied the allowlisted replay command on HQ.
      // Full mode under the Codex workspace-write sandbox is the working
      // configuration; the replay bin + department gates stay authoritative
      // (recorded data only, WITHHELD, no publication route).
      tools: { alsoAllow: ["exec", "process", "session_status"], exec: { mode: "full", host: "gateway", timeoutSeconds: 120 } },
    };
    approvals[id] = {
      security: "full", ask: "off", askFallback: "deny", autoAllowSkills: false,
      allowlist: [{ pattern: executable, argPattern }],
    };
  }
  json("openclaw.json", {
    gateway: {
      mode: "local", bind: "custom", customBindHost: "172.30.254.3", port: 18789,
      trustedProxies: ["172.30.254.2"],
      auth: {
        mode: "trusted-proxy",
        trustedProxy: { userHeader: "x-auth-request-email", allowUsers: users, requiredHeaders: ["x-forwarded-proto"] },
        // Same operator scopes as HQ: Codex harness client-requests
        // (workspace routing discovery, exec.approvals.get) require
        // operator.admin; read/write-only scopes fail chat turns with
        // "workspace routing discovery failed" (observed 2026-12-06).
        // Office isolation is enforced by networks/data, not identity.
        identityScopes: Object.fromEntries(users.map(user => [user, ["operator.admin", "operator.approvals", "operator.pairing", "operator.read", "operator.write"]])),
      },
      controlUi: { allowedOrigins: ["http://fewg-openclaw-backtest:18789", "https://fewg.publicvm.com"] },
    },
    agents: { ownership: "explicit", defaults: { systemAgent: { agentId: "backtest-strike-picker" },
      model: { primary: "openai/gpt-6-luna" } }, entries: agents },
    // codex + openai plugins own the gpt-6-luna runtime; without
    // them chat turns fail "runtime is not available" (observed
    // 2026-12-06). Auth profile is operator-provisioned separately.
    plugins: { allow: ["fewg-recorded-replay", "codex", "openai"], load: { paths: ["/opt/fewg/replay/plugin"] },
      entries: { "fewg-recorded-replay": { enabled: true },
        codex: { enabled: true, config: { appServer: { requestTimeoutMs: 900000 } } },
        openai: { enabled: true } } },
    tools: { profile: "minimal", elevated: { enabled: false }, exec: { safeBins: [] } },
    cron: { enabled: false },
  });
  // Input to `approvals set`: don't race startup migration of the legacy
  // exec-approvals.json file and don't assume it is the effective policy.
  json("backtest-exec-policy.json", {
    version: 1, defaults: { security: "deny", ask: "off", askFallback: "deny", autoAllowSkills: false }, agents: approvals,
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (process.argv[2] === "gateway") seedGateway(root, readFileSync("/fewg-allowed-emails", "utf8"));
  else if (process.argv[2] === "studio") seedStudio("/data/openclaw/claw3d");
  else throw new Error("expected gateway or studio");
}
