// Seeds FEWG runtime configuration into persistent volumes.
// Runs inside the service containers during deployment (see deploy.sh).
// Merges into existing JSON so operator changes survive redeploys, while
// the security-critical fields below always converge to FEWG policy.
//
// Usage: node seed-config.mjs openclaw | claw3d
import {
  readFileSync,
  writeFileSync,
  mkdirSync,
  existsSync,
  readdirSync,
  copyFileSync,
} from "node:fs";
import { dirname, join } from "node:path";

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
    // Trusted-proxy auth: the Google gate (oauth2-proxy via Caddy
    // forward_auth) authenticates every browser user; Studio's
    // gateway proxy forwards the verified email + client address,
    // and the gateway grants operator scopes per identity. Token
    // auth cannot do this: token-only connections get no bound
    // scopes, and browser device signatures break when a token is
    // injected server-side. The shared secret survives as the
    // local password fallback for same-host CLI callers (cron
    // ensure, diagnostics); token mode is mutually exclusive with
    // trusted-proxy and must not be configured.
    trustedProxies: ["172.18.0.0/16"],
    auth: {
      mode: "trusted-proxy",
      password: gatewayToken,
      trustedProxy: { userHeader: "x-auth-request-email" },
      identityScopes: Object.fromEntries(
        [
          "virtualsanjai@gmail.com",
          "nvksathriyan@gmail.com",
          "prabhus.8990@gmail.com",
          "gopimuthukumar@gmail.com",
        ].map((email) => [
          email,
          [
            "operator.admin",
            "operator.approvals",
            "operator.pairing",
            "operator.read",
            "operator.write",
          ],
        ]),
      ),
    },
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
      // (allowInsecureAuth is a retired key in 2026.12.2 and must not
      // be written; the CLI rejects the whole config if present.)
    },
  };
  config.agents = {
    ...(config.agents || {}),
    defaults: {
      ...((config.agents || {}).defaults || {}),
      workspace: "/home/node/.openclaw/workspace",
      // Zero idle token consumption: OpenClaw 2026.12.2 retired the
      // heartbeat monitor (periodic work is ordinary cron jobs), so
      // simply writing no heartbeat key keeps agents idle. The key
      // must also be deleted if a previous seed wrote it.
    },
  };
  delete config.agents.defaults.heartbeat;
  if (config.gateway && config.gateway.controlUi) {
    delete config.gateway.controlUi.allowInsecureAuth;
  }
  // Least-privilege tools for the base platform: session status only.
  // No shell, filesystem, browser or messaging tools until a later
  // phase explicitly grants them per agent.
  config.tools = { ...(config.tools || {}), profile: "minimal" };

  // --- Housekeeping: agent pop-amma -------------------------------------
  // Brain: ChatGPT Plus via the Codex subscription sign-in (device-code
  // login is a one-time operator step; the OAuth profile persists in the
  // config volume). Seeding only declares model + plugins; it never
  // creates or rotates credentials.
  config.plugins = {
    ...(config.plugins || {}),
    entries: {
      ...((config.plugins || {}).entries || {}),
      codex: {
        ...(((config.plugins || {}).entries || {}).codex || {}),
        enabled: true,
        config: {
          ...((((config.plugins || {}).entries || {}).codex || {}).config || {}),
          appServer: { requestTimeoutMs: 900000 },
        },
      },
      openai: {
        ...(((config.plugins || {}).entries || {}).openai || {}),
        enabled: true,
      },
    },
  };
  config.agents.defaults.model = {
    ...(config.agents.defaults.model || {}),
    primary: "openai/gpt-6-astra",
  };
  config.agents.defaults.models = {
    ...(config.agents.defaults.models || {}),
    "openai/gpt-6-astra": {},
    "openai/gpt-6-luna": {},
    "openai/gpt-5-mini": {},
  };
  const popAmmaWorkspace = "/home/node/.openclaw/workspace-pop-amma";
  config.agents.entries = {
    ...(config.agents.entries || {}),
    // Default office agent on the flagship model; pop-amma is the
    // housekeeping specialist on the low-cost utility model.
    main: {
      ...((config.agents.entries || {}).main || {}),
      name: "main",
      workspace: "/home/node/.openclaw/workspace",
      agentDir: "/home/node/.openclaw/agents/main/agent",
      identity: { name: "main", theme: "Fewg assistant" },
      model: { primary: "openai/gpt-6-astra" },
    },
    "pop-amma": {
      ...((config.agents.entries || {})["pop-amma"] || {}),
      name: "pop-amma",
      workspace: popAmmaWorkspace,
      agentDir: "/home/node/.openclaw/agents/pop-amma/agent",
      identity: { name: "pop-amma", theme: "Fewg Housekeeping Caretaker" },
      // Low-cost utility model for a simple daily check (gpt-6-luna is
      // the OpenAI provider's designated utility model); cheaper mini
      // and flagship astra stay as fallbacks so the report still runs
      // if a model is unavailable on the subscription route.
      model: {
        primary: "openai/gpt-6-luna",
        fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"],
      },
      // pop-amma may run shell checks, restricted by the exec allowlist
      // below to disk-reporting commands only. Profile "minimal" does
      // not widen via tools.allow; alsoAllow is required. ask
      // "on-miss": allowlisted df runs silently, anything else asks a
      // human instead of executing (mode "allowlist" would block the
      // Codex app-server's local execution entirely).
      tools: {
        alsoAllow: ["exec", "session_status"],
        exec: { security: "allowlist", ask: "on-miss", host: "gateway" },
      },
    },
  };
  writeJson(path, config);

  // Exec approvals: pop-amma runs df (and only df) without prompts;
  // any other command asks a human (on-miss) instead of executing.
  const approvalsPath = "/home/node/.openclaw/exec-approvals.json";
  const approvals = readJson(approvalsPath);
  // OpenClaw 2026.12.2 requires version: 1 in the legacy approvals
  // file (ExecApprovalsFileSchema); without it the gateway's state
  // migration refuses to start.
  approvals.version = 1;
  approvals.agents = {
    ...(approvals.agents || {}),
    "pop-amma": {
      ...((approvals.agents || {})["pop-amma"] || {}),
      security: "allowlist",
      ask: "on-miss",
      allowlist: [{ pattern: "df *" }, { pattern: "df" }],
    },
  };
  writeJson(approvalsPath, approvals);

  // Agent workspace files (AGENTS.md, IDENTITY.md, SOUL.md) from the
  // deployment package, mounted read-only at /fewg-agents.
  const agentSrc = "/fewg-agents/pop-amma";
  if (existsSync(agentSrc)) {
    mkdirSync(popAmmaWorkspace, { recursive: true });
    for (const file of readdirSync(agentSrc)) {
      copyFileSync(join(agentSrc, file), join(popAmmaWorkspace, file));
    }
    console.log("pop-amma workspace files seeded");
  } else {
    console.log("pop-amma workspace source not mounted; skipping copy");
  }

  // Daily 09:00 Asia/Kolkata disk check via gateway cron.
  const cronPath = "/home/node/.openclaw/cron/jobs.json";
  const cron = readJson(cronPath);
  const jobs = Array.isArray(cron.jobs) ? cron.jobs : [];
  const jobId = "pop-amma-daily-disk-check";
  const nowMs = Date.now();
  const dailyJob = {
    id: jobId,
    name: "pop-amma daily disk check",
    enabled: true,
    agentId: "pop-amma",
    // CronJobSchema requires these; without them the gateway's
    // legacy cron migration silently drops the job.
    createdAtMs: nowMs,
    updatedAtMs: nowMs,
    state: {},
    schedule: { kind: "cron", expr: "0 9 * * *", tz: "Asia/Kolkata" },
    sessionTarget: "isolated",
    wakeMode: "now",
    payload: {
      kind: "agentTurn",
      message:
        "Run the daily housekeeping disk check now: execute `df -h /` and `df -h`, then report in the format from AGENTS.md (root used/size/percent/available, status OK/WARNING/CRITICAL).",
    },
  };
  cron.jobs = [...jobs.filter((j) => j.id !== jobId), dailyJob];
  writeJson(cronPath, cron);
  console.log("openclaw.json seeded (no heartbeat monitor, tools minimal, pop-amma + daily disk cron)");
} else if (mode === "claw3d") {
  const path = "/data/openclaw/claw3d/settings.json";
  const settings = readJson(path);
  settings.gateway = {
    ...(settings.gateway || {}),
    url: "ws://fewg-openclaw:18789",
    token: gatewayToken,
    adapterType: "openclaw",
    // The office runtime resolves its upstream token from the
    // openclaw profile; an empty profile token leaves the office
    // disconnected even when gateway.token is set.
    profiles: {
      ...((settings.gateway || {}).profiles || {}),
      openclaw: {
        ...(((settings.gateway || {}).profiles || {}).openclaw || {}),
        token: gatewayToken,
      },
    },
  };
  // Bind the Housekeeping floor to the same gateway (floor definition is
  // added at image build time by the FEWG floor patch).
  settings.officeFloors = {
    ...(settings.officeFloors || {}),
    "openclaw-ground": {
      ...((settings.officeFloors || {})["openclaw-ground"] || {}),
      gatewayUrl: "ws://fewg-openclaw:18789",
    },
    housekeeping: {
      ...((settings.officeFloors || {}).housekeeping || {}),
      floorId: "housekeeping",
      provider: "openclaw",
      runtimeProfileId: "openclaw-default",
      gatewayUrl: "ws://fewg-openclaw:18789",
      status: "idle",
      lastKnownGoodAt: null,
      lastErrorCode: null,
      lastErrorMessage: null,
    },
  };
  // Default company: Fewg. Studio stores office/company preferences
  // per gateway URL, so seed the Fewg company under this gateway key.
  // pop-amma is Fewg's housekeeping employee agent; the stored plan
  // mirrors that role for the Company Builder snapshot.
  const gatewayKey = "ws://fewg-openclaw:18789";
  const fewgCompanyPlan = {
    companyName: "Fewg",
    summary:
      "Fewg is the company operating this office. pop-amma is its housekeeping employee agent, responsible for daily server disk health checks and housekeeping reports.",
    sharedRules: [
      "Keep updates concise, practical, and action-oriented.",
      "Report problems early with evidence; humans decide on changes.",
      "Stay within the assigned role and hand off work outside it.",
    ],
    plannerNotes: [
      "Default company for the FEWG Claw3D office.",
      "pop-amma is the existing housekeeping employee agent for Fewg.",
    ],
    roles: [
      {
        id: "pop-amma",
        title: "Housekeeping Caretaker",
        purpose:
          "Keep Fewg's server house in order by checking disk health daily and reporting clearly.",
        soul: "Warm, tidy, dependable. Reports plainly, flags problems early, and never makes a fuss over nothing.",
        responsibilities: [
          "Run the daily disk check at 09:00 Asia/Kolkata",
          "Report root filesystem usage and status",
          "Flag WARNING or CRITICAL disk usage early",
        ],
        collaborators: ["Fewg team"],
        tools: ["df -h /", "df -h"],
        heartbeat: ["Check disk health and report blockers"],
        emoji: "🧹",
        creature: "housekeeping caretaker",
        vibe: "warm, tidy, dependable",
        userContext:
          "pop-amma is an employee agent of Fewg working on the Housekeeping floor.",
        commandMode: "ask",
      },
    ],
  };
  const existingOffice =
    settings.office && typeof settings.office === "object" ? settings.office : {};
  const officeByGateway = Object.fromEntries(
    Object.entries(existingOffice).filter(
      ([key]) => key.startsWith("ws://") || key.startsWith("wss://"),
    ),
  );
  settings.office = {
    ...officeByGateway,
    [gatewayKey]: {
      ...(officeByGateway[gatewayKey] || {}),
      title: "Fewg Headquarters",
      companyName: "Fewg",
      companyPrompt:
        "Fewg: a small company running its operations from this office. Current employee: pop-amma, Housekeeping Caretaker.",
      companyImprovedBrief:
        "Set Fewg as the default company for this office. pop-amma is Fewg's housekeeping employee agent, responsible for daily disk health checks and clear housekeeping reports.",
      companySummary: fewgCompanyPlan.summary,
      companyGeneratedAt: "2026-12-05T13:36:00.000Z",
      companyRoleTitles: ["Housekeeping Caretaker"],
      companyPlanJson: JSON.stringify(fewgCompanyPlan),
    },
  };
  writeJson(path, settings);
  console.log("claw3d settings.json seeded (gateway ws://fewg-openclaw:18789, company Fewg)");
} else {
  console.error("usage: node seed-config.mjs openclaw|claw3d");
  process.exit(1);
}
