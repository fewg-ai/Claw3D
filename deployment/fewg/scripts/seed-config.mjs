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

// Telegram (Claw3D #33 item 9). deploy.sh copies the VM secret
// secrets/telegram-bot-token into the gateway volume at this path; the
// config references it by path only, so openclaw.json (snapshotted
// into release bundles) never carries the token. Without the copy the
// channel config is left alone, except a channel this seed manages,
// which is disabled because its token was withdrawn.
const TELEGRAM_TOKEN_FILE = "/home/node/.openclaw/fewg-secrets/telegram-bot-token";
const TELEGRAM_SENDER = /^(tg:|telegram:)?[0-9]{1,20}$/;

function telegramAllowFrom(raw) {
  if (raw === undefined || raw.trim() === "") return null;
  const entries = raw.split(",").map((entry) => entry.trim()).filter(Boolean);
  if (entries.length === 0 || !entries.every((entry) => TELEGRAM_SENDER.test(entry))) {
    console.error("FEWG_TELEGRAM_ALLOW_FROM must be comma-separated numeric Telegram user ids (optionally tg:-prefixed)");
    process.exit(1);
  }
  return [...new Set(entries)];
}

// Strategy 3 Telegram topics (owner-approved 2026-12-14): ONE existing
// bot, one forum-supergroup topic per agent, routed by top-level
// bindings match peer {kind:"group", id:"<group>:topic:<id>"}.
// The ids arrive via the deploy environment exactly like
// FEWG_TELEGRAM_ALLOW_FROM (VM .env -> deploy.sh export -> seed-lib.sh
// -e passthrough -> here). All three unset = no bindings and no group
// config seeded (agents still work in the office); a partial or
// malformed set fails the seed closed instead of half-routing.
const STRATEGY3_AGENTS = ["strategy3-picker", "strategy3-tracker"];

function strategy3TelegramIds() {
  const group = (process.env.FEWG_TELEGRAM_STRATEGY3_GROUP_ID || "").trim();
  const pickerTopic = (process.env.FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID || "").trim();
  const trackerTopic = (process.env.FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID || "").trim();
  if (!group && !pickerTopic && !trackerTopic) return null;
  if (!/^-[0-9]{1,20}$/.test(group) ||
      !/^[0-9]{1,20}$/.test(pickerTopic) ||
      !/^[0-9]{1,20}$/.test(trackerTopic) ||
      pickerTopic === trackerTopic) {
    console.error(
      "FEWG_TELEGRAM_STRATEGY3_GROUP_ID (negative supergroup id), " +
      "FEWG_TELEGRAM_STRATEGY3_PICKER_TOPIC_ID and " +
      "FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID (distinct numeric topic ids) " +
      "must be set together or not at all");
    process.exit(1);
  }
  return { group, pickerTopic, trackerTopic };
}

// Converge the managed Strategy 3 bindings: drop any prior binding
// for these agents or these exact topic peers, then (when configured)
// append exactly one binding per topic. Other bindings are preserved.
function seedStrategy3Bindings(config, ids) {
  const peers = ids
    ? [`${ids.group}:topic:${ids.pickerTopic}`, `${ids.group}:topic:${ids.trackerTopic}`]
    : [];
  const kept = (Array.isArray(config.bindings) ? config.bindings : []).filter(
    (binding) =>
      !STRATEGY3_AGENTS.includes(binding?.agentId) &&
      !(binding?.match?.channel === "telegram" && peers.includes(binding?.match?.peer?.id)),
  );
  if (ids) {
    kept.push(
      {
        agentId: "strategy3-picker",
        match: { channel: "telegram", peer: { kind: "group", id: peers[0] } },
      },
      {
        agentId: "strategy3-tracker",
        match: { channel: "telegram", peer: { kind: "group", id: peers[1] } },
      },
    );
    console.log("strategy3 telegram topic bindings seeded (picker + tracker topics)");
  } else {
    console.log(
      "strategy3 telegram topics not configured " +
      "(FEWG_TELEGRAM_STRATEGY3_* unset); no bindings seeded, agents work in the office");
  }
  if (kept.length) config.bindings = kept;
  else delete config.bindings;
}

// Re-seeding an unchanged job must not rewrite its timestamps, so two
// consecutive deploys leave jobs.json byte-identical (#33 item 5).
function stableCronJob(existing, job) {
  if (!existing) return job;
  const strip = (entry) => {
    const copy = { ...entry };
    delete copy.createdAtMs;
    delete copy.updatedAtMs;
    return JSON.stringify(copy);
  };
  const createdAtMs = existing.createdAtMs ?? job.createdAtMs;
  if (strip(existing) === strip(job)) {
    return { ...job, createdAtMs, updatedAtMs: existing.updatedAtMs ?? job.updatedAtMs };
  }
  return { ...job, createdAtMs };
}

// A "*" entry admits every sender whatever the DM policy (OpenClaw
// isSenderIdAllowed), so the seed strips it along with open policies,
// at the channel root and in every account override.
const CLOSED_DM_POLICIES = ["pairing", "allowlist", "disabled"];

function closeTelegramAccess(scope, rootLevel) {
  const closed = { ...scope };
  for (const key of ["allowFrom", "groupAllowFrom"]) {
    if (Array.isArray(closed[key])) closed[key] = closed[key].filter((entry) => String(entry).trim() !== "*");
  }
  if (closed.dmPolicy !== undefined || rootLevel) {
    if (!CLOSED_DM_POLICIES.includes(closed.dmPolicy)) closed.dmPolicy = "pairing";
  }
  if (closed.groupPolicy === "open") closed.groupPolicy = "allowlist";
  return closed;
}

function seedTelegram(config) {
  const channels = { ...(config.channels || {}) };
  const prior = channels.telegram || {};
  const strategy3Ids = strategy3TelegramIds();
  // Bindings converge whether or not the channel is provisioned: with
  // no token the channel stays disabled/absent and bindings are inert;
  // with ids unset any managed binding is removed.
  seedStrategy3Bindings(config, strategy3Ids);
  if (!existsSync(TELEGRAM_TOKEN_FILE)) {
    if (prior.tokenFile === TELEGRAM_TOKEN_FILE) {
      config.channels = { ...channels, telegram: { ...prior, enabled: false } };
      console.log("telegram token withdrawn; managed channel disabled");
    } else {
      console.log("telegram not provisioned; channel config left as-is");
    }
    return;
  }
  const telegram = closeTelegramAccess({ ...prior, enabled: true, tokenFile: TELEGRAM_TOKEN_FILE }, true);
  delete telegram.botToken;
  if (telegram.accounts && typeof telegram.accounts === "object") {
    telegram.accounts = Object.fromEntries(
      Object.entries(telegram.accounts).map(([id, account]) => [id, closeTelegramAccess(account || {}, false)]),
    );
    // The default account resolves its own token before the channel
    // root; drop inline overrides so the managed file is authoritative.
    if (telegram.accounts.default) {
      delete telegram.accounts.default.botToken;
      delete telegram.accounts.default.tokenFile;
    }
  }
  // Owner DM access survives a volume rebuild only if it is seeded;
  // pairing approvals live in the gateway state database.
  const allowFrom = telegramAllowFrom(process.env.FEWG_TELEGRAM_ALLOW_FROM);
  if (allowFrom) telegram.allowFrom = allowFrom;
  if (telegram.dmPolicy === "allowlist" && !(telegram.allowFrom || []).length) telegram.dmPolicy = "pairing";
  if (strategy3Ids) {
    // Owner-only group access: groupAllowFrom and the per-group /
    // per-topic allowFrom reuse the owner allowFrom source above
    // (seeded env, else the surviving config). Never "*" and never an
    // open group policy; with no owner known the allowlists stay
    // empty and nobody can drive the topics (closed, logged).
    const owner = (telegram.allowFrom || []).filter(
      (entry) => String(entry).trim() !== "*");
    telegram.groupPolicy = "allowlist";
    telegram.groupAllowFrom = owner;
    const groups = { ...(telegram.groups || {}) };
    delete groups["*"];
    const priorGroup = groups[strategy3Ids.group] || {};
    groups[strategy3Ids.group] = {
      ...priorGroup,
      requireMention: false,
      groupPolicy: "allowlist",
      allowFrom: owner,
      topics: {
        ...(priorGroup.topics || {}),
        [strategy3Ids.pickerTopic]: { requireMention: false, allowFrom: owner },
        [strategy3Ids.trackerTopic]: { requireMention: false, allowFrom: owner },
      },
    };
    telegram.groups = groups;
    console.log(
      `strategy3 telegram group seeded (allowlist, ${owner.length} owner allowFrom, ` +
      `picker topic ${strategy3Ids.pickerTopic}, tracker topic ${strategy3Ids.trackerTopic})`);
    if (!owner.length) {
      console.log(
        "WARNING: no owner Telegram id known (FEWG_TELEGRAM_ALLOW_FROM unset); " +
        "strategy3 topics are allowlisted to nobody until it is set");
    }
  }
  config.channels = { ...channels, telegram };
  console.log(
    `telegram channel seeded (tokenFile, dmPolicy ${telegram.dmPolicy}` +
      `${allowFrom ? `, ${allowFrom.length} seeded allowFrom` : ""})`,
  );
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
          "hifriedz@gmail.com",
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
      // Control UI is exposed at https://fewg.publicvm.com/openclaw
      // behind the same oauth2-proxy Google gate as Studio; Caddy
      // forwards the authenticated email as the trusted-proxy identity.
      enabled: true,
      basePath: "/openclaw",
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
    // Fresh volumes need explicit ownership or config validation
    // fails on rebuild (backtest seed already sets this; the live
    // HQ volume carries it from gateway migration).
    ownership: "explicit",
    defaults: {
      ...((config.agents || {}).defaults || {}),
      workspace: "/home/node/.openclaw/workspace",
      // Zero idle token consumption: OpenClaw 2026.12.2 retired the
      // heartbeat monitor (periodic work is ordinary cron jobs), so
      // simply writing no heartbeat key keeps agents idle. The key
      // must also be deleted if a previous seed wrote it.
      // Spawned children are leaves: below maxSpawnDepth a child is an
      // orchestrator that gets sessions_spawn regardless of its own
      // tool grant, so the default depth 5 would let the Technical
      // Evaluator spawn further evaluators. maxSpawnDepth is valid
      // only here in 2026.12.2 (the per-agent schema rejects it).
      subagents: {
        ...(((config.agents || {}).defaults || {}).subagents || {}),
        maxSpawnDepth: 1,
      },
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
      // Google (Gemini) provider: DORMANT since 2026-12-12, when the
      // owner retired the 915-challenger agent (Muse is the 915
      // Challenger now, outside the gateway). The plugin enable and
      // the GEMINI_API_KEY plumbing (compose env, deploy.sh merge
      // from the FEWG_GEMINI_API_KEY production secret or the VM
      // secrets/gemini.env file) stay in place so a future Gemini
      // agent can be re-registered by seed change alone; no agent
      // currently uses a google/* model. Seeding only enables the
      // plugin; it never creates or rotates credentials. Gemini CLI
      // OAuth into third-party tools is not used (terms violation).
      google: {
        ...(((config.plugins || {}).entries || {}).google || {}),
        enabled: true,
      },
      // Mobile app pairing: publicUrl is the public wss endpoint
      // Caddy exposes at /gateway (the one route without the Google
      // gate; identity headers are stripped there, so pairing
      // relies on the setup code's bootstrap token + device
      // approval). Seeding it makes `openclaw qr` emit setup codes
      // the phone can actually reach instead of the container's
      // internal address. No secret is seeded: bootstrap tokens are
      // minted per setup code by the gateway.
      "device-pair": {
        ...(((config.plugins || {}).entries || {})["device-pair"] || {}),
        enabled: true,
        config: {
          ...(((((config.plugins || {}).entries || {})["device-pair"] || {}).config) || {}),
          publicUrl: "wss://fewg.publicvm.com/gateway",
        },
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
  // The retired 915-challenger's Gemini model is removed from the
  // catalog explicitly so live volumes converge on re-seed (the
  // spread above would otherwise preserve it forever).
  delete config.agents.defaults.models["google/gemini-3.1-pro-preview"];
  // Keep the model policy allowlist in step with the catalog above:
  // union of whatever a previous seed/migration wrote and the three
  // OpenAI models, minus the retired Challenger's Gemini model.
  config.agents.defaults.modelPolicy = {
    ...(config.agents.defaults.modelPolicy || {}),
    allow: [
      ...new Set([
        ...((((config.agents.defaults.modelPolicy || {}).allow) || []).filter(
          (id) => id !== "google/gemini-3.1-pro-preview",
        )),
        "openai/gpt-6-astra",
        "openai/gpt-6-luna",
        "openai/gpt-5-mini",
      ]),
    ],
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
        alsoAllow: ["exec", "process", "session_status"],
        exec: { security: "allowlist", ask: "on-miss", host: "gateway" },
      },
    },
    // Strategy Research: agent jega-monitor. Daily paper-strategy
    // monitor for sanjaiAI/jega-strategy issue #9 (frozen 14:30 NIFTY
    // ITM Call benchmark). Like pop-amma it is a thin face over one
    // deterministic script: the skill runner syncs the bind-mounted
    // strategy checkout, runs the repository evaluator on completed
    // trading days only, and commits daily_monitoring/ back with a
    // VM-only deploy key. Exec stays allowlist + on-miss (pop-amma
    // pattern): the two exact runner commands run silently, anything
    // else asks a human. Explicit one-key skills allowlist, as with
    // the Strike agents. No orders, no account APIs, no rule changes.
    // Strategy Research: agent 915-builder for sanjaiAI/915-jackpot
    // (declared part of FEWG by the owner, 2026-12-11). Builder
    // (GPT) authors overnight-options strategy specs. The Gemini
    // 915-challenger agent was retired 2026-12-12: Muse is the
    // Challenger now and challenges specs from outside the gateway
    // (commit spec -> SHA -> challenge -> verdict). Debate phase is
    // text-only: the Builder gets no exec or any tool widening
    // beyond the minimal profile, and holds no credentials, data
    // access, or order capability.
    "915-builder": {
      ...((config.agents.entries || {})["915-builder"] || {}),
      name: "915-builder",
      workspace: "/home/node/.openclaw/workspace-915-builder",
      agentDir: "/home/node/.openclaw/agents/915-builder/agent",
      identity: { name: "915 Builder", theme: "915-jackpot Strategy Builder" },
      model: { primary: "openai/gpt-6-astra" },
    },
    // Strategy Research: agent 915-backtester for
    // sanjaiAI/915-jackpot. Executes ONLY frozen specs carrying a
    // Challenger READY verdict on the exact SHA (gate enforced by
    // the runner script, not the model). Like jega-monitor it is a
    // thin face over one deterministic script: the runner syncs the
    // bind-mounted 915-jackpot checkout, enforces the spec/verdict
    // gate, fetches completed-day candles through the read-only
    // Dhan bridge socket, runs the versioned engine, and commits
    // backtests/<spec-id>/ with a VM-only deploy key. Luna utility
    // model: all maths is script-side. Exec stays allowlist +
    // on-miss with exact runner/bridge approvals below. No orders,
    // no account APIs, no strategy authorship, no verdicts.
    "915-backtester": {
      ...((config.agents.entries || {})["915-backtester"] || {}),
      name: "915-backtester",
      workspace: "/home/node/.openclaw/workspace-915-backtester",
      agentDir: "/home/node/.openclaw/agents/915-backtester/agent",
      identity: { name: "915 Backtester", theme: "915-jackpot Strategy Backtester" },
      model: {
        primary: "openai/gpt-6-luna",
        fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"],
      },
      tools: {
        alsoAllow: ["exec", "process", "session_status"],
        exec: { security: "allowlist", ask: "on-miss", host: "gateway" },
      },
      skills: ["915-backtest"],
    },
    "jega-monitor": {
      ...((config.agents.entries || {})["jega-monitor"] || {}),
      name: "jega-monitor",
      workspace: "/home/node/.openclaw/workspace-jega-monitor",
      agentDir: "/home/node/.openclaw/agents/jega-monitor/agent",
      identity: { name: "Jega Monitor", theme: "Strategy research monitor" },
      model: {
        primary: "openai/gpt-6-luna",
        fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"],
      },
      tools: {
        alsoAllow: ["exec", "process", "session_status"],
        exec: { security: "allowlist", ask: "on-miss", host: "gateway" },
      },
      skills: ["jega-monitor"],
    },
    // Strategy Research: Strategy 3 picker + tracker (owner-approved
    // 2026-12-14, part of FEWG). Thin faces over deterministic
    // scripts against the internal fewg-strike-engine (read-only
    // Dhan, dhan_readonly): the picker reports Strike/Buy@/Target1/
    // Target2 + how-to-buy + spot S1-S3/R1-R3 on demand; the tracker
    // stores owner-confirmed bought positions and a zero-AI cron
    // checker alerts the Telegram tracker topic at +50%/+100%/-30%.
    // Luna utility model (all maths script-side), explicit one-key
    // skills allowlists, exec allowlist + on-miss with exact runner
    // approvals below. Owner-only output, publishable:false /
    // WITHHELD, no orders, no account APIs.
    ...Object.fromEntries(
      [
        ["strategy3-picker", "Strategy 3 Picker", "strategy3-picker"],
        ["strategy3-tracker", "Strategy 3 Tracker", "strategy3-tracker"],
        ["strategy3-risk-guardian", "Strategy 3 Risk Guardian", "strategy3-risk-guardian"],
        ["strategy3-researcher", "Strategy 3 Researcher", "strategy3-researcher"],
        ["strategy3-index-pricing", "Strategy 3 Index Pricing", "strategy3-index-pricing"],
      ].map(([id, name, skillKey]) => [
        id,
        {
          ...((config.agents.entries || {})[id] || {}),
          name: id,
          workspace: `/home/node/.openclaw/workspace-${id}`,
          agentDir: `/home/node/.openclaw/agents/${id}/agent`,
          identity: { name, theme: "Strategy research" },
          model: {
            primary: "openai/gpt-6-luna",
            fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"],
          },
          tools: {
            alsoAllow: ["exec", "process", "session_status"],
            exec: { security: "allowlist", ask: "on-miss", host: "gateway" },
          },
          skills: [skillKey],
        },
      ]),
    ),
    // Strike Pickers department (replay by default; live lookup is
    // controlled by the separate Dhan-readonly deployment profile). Each agent is
    // a thin office face over the deterministic fewg-strike-engine
    // service: one skill whose script invokes the engine, explicit
    // one-key skills allowlist (a missing skills field would allow
    // every discovered skill), exec restricted to that one script.
    // The 16 engine capabilities stay internal and are never exposed
    // as agent routes. No cron, no heartbeat, no model calls in
    // verification; the Luna utility model is configured only because
    // OpenClaw requires a model per agent.
    ...Object.fromEntries(
      [
        ["strike-picker", "Fewg Strike Picker", "strike-pick"],
        ["strike-checker", "Fewg Strike Checker", "strike-check"],
        ["strike-improver", "Fewg Strike Improver", "strike-improve"],
        ["technical-evaluator", "Fewg Technical Evaluator", "technical-evaluate"],
      ].map(([id, theme, skillKey]) => [
        id,
        {
          ...((config.agents.entries || {})[id] || {}),
          // The Picker hands a checked live pick to the Technical
          // Evaluator by snapshot_id via sessions_spawn. It may target
          // only that agent (requireAgentId blocks self-helpers); the
          // child is a leaf via agents.defaults.subagents.maxSpawnDepth.
          // Other strike agents get no spawn tools; a stale grant is
          // dropped on reseed.
          subagents: id === "strike-picker"
            ? { allowAgents: ["technical-evaluator"], requireAgentId: true }
            : undefined,
          name: id,
          workspace: `/home/node/.openclaw/workspace-${id}`,
          agentDir: `/home/node/.openclaw/agents/${id}/agent`,
          identity: { name: id, theme },
          model: {
            primary: "openai/gpt-6-luna",
            fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"],
          },
          tools: {
            alsoAllow: id === "strike-picker"
              ? ["exec", "process", "session_status", "sessions_spawn", "sessions_yield"]
              : ["exec", "process", "session_status"],
            // mode full: the Codex app-server refuses local
            // execution under allowlist/deny modes, and guardian
            // (auto) review denied/timed out the allowlisted
            // run.py commands in this deployment (observed
            // 2026-12-06). Full mode runs under the Codex
            // workspace-write sandbox; the engine-side calendar,
            // Checker and WITHHELD gates remain authoritative.
            exec: { mode: "full", host: "gateway", timeoutSeconds: 120 },
          },
          skills: [skillKey],
        },
      ]),
    ),
    // Pooja priest: keeps continuous Hanuman pooja in the Pooja Room.
    // The chant is delivered by a zero-AI cron command payload
    // (pooja-chant.mjs -> gateway chat.inject, totalTokens 0); the
    // model is configured only because OpenClaw requires one. No
    // exec grant, no skills.
    "pooja-priest": {
      ...((config.agents.entries || {})["pooja-priest"] || {}),
      name: "pooja-priest",
      workspace: "/home/node/.openclaw/workspace-pooja-priest",
      agentDir: "/home/node/.openclaw/agents/pooja-priest/agent",
      identity: { name: "pooja-priest", theme: "Fewg Pooja Priest" },
      model: {
        primary: "openai/gpt-6-luna",
        fallbacks: ["openai/gpt-5-mini", "openai/gpt-6-astra"],
      },
      tools: { alsoAllow: ["session_status"] },
      skills: [],
    },
  };
  // Retired 2026-12-12 (Muse is the 915 Challenger now): remove the
  // Gemini challenger entry explicitly so live volumes converge on
  // re-seed instead of preserving it via the entries spread above.
  delete config.agents.entries["915-challenger"];
  seedTelegram(config);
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
    // jega-monitor: exactly the daily runner and its dry check form.
    // Anything else asks a human (on-miss) instead of executing.
    // Approval matching is executable-glob + argPattern regex over the
    // joined argv tail; a full command string in `pattern` contains
    // "/" and is treated as an executable path selector that never
    // matches (verified live 2026-12-11: automation run denied).
    "jega-monitor": {
      ...((approvals.agents || {})["jega-monitor"] || {}),
      security: "allowlist",
      ask: "on-miss",
      allowlist: [
        {
          pattern: "python3",
          argPattern: "^skills/jega-monitor/scripts/run\\.py --daily$",
        },
        {
          pattern: "python3",
          argPattern: "^skills/jega-monitor/scripts/run\\.py --check$",
        },
      ],
    },
    // 915-backtester: the runner's check form, its bounded --run
    // form (spec path + 40-hex SHA only), and the three read-only
    // Dhan bridge candle commands with bounded arguments. Anything
    // else asks a human (on-miss). Same executable-glob +
    // argPattern form as jega-monitor (path-selector rule).
    "915-backtester": {
      ...((approvals.agents || {})["915-backtester"] || {}),
      security: "allowlist",
      ask: "on-miss",
      allowlist: [
        {
          pattern: "python3",
          argPattern: "^skills/915-backtest/scripts/run\\.py --check$",
        },
        {
          pattern: "python3",
          argPattern:
            "^skills/915-backtest/scripts/run\\.py --run [A-Za-z0-9._/-]+ [0-9a-f]{40} (counts-phaseB|dev)$",
        },
        {
          pattern: "nifty-candles",
          argPattern: "^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
        },
        {
          pattern: "nifty-option-candles",
          argPattern:
            "^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]+ (CE|PE) [0-9]{4}-[0-9]{2}-[0-9]{2}$",
        },
        {
          pattern: "nifty-rolling-option",
          argPattern: "^[A-Za-z0-9._/-]+$",
        },
      ],
    },
    // Strategy 3: picker has one exact command; tracker takes the
    // bounded --add form (date, strike, CE/PE, entry price, qty),
    // --status, --close [id] and --check-alerts. Anything else asks
    // a human (on-miss). Same executable-glob + argPattern form as
    // jega-monitor (path-selector rule).
    "strategy3-picker": {
      ...((approvals.agents || {})["strategy3-picker"] || {}),
      security: "allowlist",
      ask: "on-miss",
      allowlist: [
        {
          pattern: "python3",
          argPattern: "^skills/strategy3-picker/scripts/run\\.py --now$",
        },
      ],
    },
    "strategy3-risk-guardian": {
      ...((approvals.agents || {})["strategy3-risk-guardian"] || {}),
      security: "allowlist",
      ask: "on-miss",
      allowlist: [
        {
          pattern: "python3",
          argPattern: "^skills/strategy3-risk-guardian/scripts/run\\.py --now$",
        },
      ],
    },
    "strategy3-researcher": {
      ...((approvals.agents || {})["strategy3-researcher"] || {}),
      security: "allowlist",
      ask: "on-miss",
      allowlist: [
        {
          pattern: "python3",
          argPattern: "^skills/strategy3-researcher/scripts/run\\.py --now$",
        },
      ],
    },
    "strategy3-index-pricing": {
      ...((approvals.agents || {})["strategy3-index-pricing"] || {}),
      security: "allowlist",
      ask: "on-miss",
      allowlist: [
        {
          pattern: "python3",
          argPattern:
            "^skills/strategy3-index-pricing/scripts/run\\.py --quote [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]+ (CE|PE)( --entry [0-9]+(\\.[0-9]{1,2})?)?( --qty [0-9]+)?$",
        },
        {
          pattern: "python3",
          argPattern: "^skills/strategy3-index-pricing/scripts/run\\.py --top-picks$",
        },
        {
          pattern: "python3",
          argPattern: "^skills/strategy3-index-pricing/scripts/run\\.py --position$",
        },
      ],
    },
    "strategy3-tracker": {
      ...((approvals.agents || {})["strategy3-tracker"] || {}),
      security: "allowlist",
      ask: "on-miss",
      allowlist: [
        {
          pattern: "python3",
          argPattern:
            "^skills/strategy3-tracker/scripts/run\\.py --add [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]+ (CE|PE) [0-9]+(\\.[0-9]{1,2})? [0-9]+$",
        },
        {
          pattern: "python3",
          argPattern: "^skills/strategy3-tracker/scripts/run\\.py --status$",
        },
        {
          pattern: "python3",
          argPattern: "^skills/strategy3-tracker/scripts/run\\.py --close( [0-9]+)?$",
        },
        {
          pattern: "python3",
          argPattern: "^skills/strategy3-tracker/scripts/run\\.py --check-alerts$",
        },
      ],
    },
    // Strike Picker live lookup has one exact command. Replay stays
    // available through bounded argument patterns; other agents keep
    // their script-only allowlists. Anything else asks a human.
    ...Object.fromEntries(
      [
        ["strike-picker", "strike-pick"],
        ["strike-checker", "strike-check"],
        ["strike-improver", "strike-improve"],
        ["technical-evaluator", "technical-evaluate"],
      ].map(([id, skillKey]) => [
        id,
        {
          ...((approvals.agents || {})[id] || {}),
          // approvals file schema uses security/ask (mode is
          // rejected by approvals.set); full+off matches the
          // gateway config exec mode full.
          security: "full",
          ask: "off",
          allowlist: id === "strike-picker"
            ? [
                { pattern: `python3 skills/${skillKey}/scripts/run.py --now` },
                { pattern: `python3 skills/${skillKey}/scripts/run.py --now *` },
                { pattern: `python3 skills/${skillKey}/scripts/run.py --input * --mode REPLAY --decision-time *` },
                { pattern: `python3 skills/${skillKey}/scripts/run.py --input * --mode REPLAY --decision-time * --output *` },
              ]
            : id === "technical-evaluator"
              ? [
                  { pattern: `python3 skills/${skillKey}/scripts/run.py --snapshot-id *` },
                  { pattern: `python3 skills/${skillKey}/scripts/run.py --latest` },
                ]
              : [{ pattern: `python3 skills/${skillKey}/scripts/run.py *` }],
        },
      ]),
    ),
  };
  writeJson(approvalsPath, approvals);

  // Agent workspace files (AGENTS.md, IDENTITY.md, SOUL.md, skills/)
  // from the deployment package, mounted read-only at /fewg-agents.
  // Copy recursively: Strike workspaces carry skills/<key>/ trees.
  // Seed wins over runtime edits on every deploy (existing behavior).
  // copyTree only overwrites same-named files and never deletes, so
  // runtime state files with no source counterpart survive redeploys
  // (strategy3-tracker-state.json in the tracker workspace relies on
  // this; tests/seed-race.sh asserts it).
  const copyTree = (src, dest) => {
    mkdirSync(dest, { recursive: true });
    for (const entry of readdirSync(src, { withFileTypes: true })) {
      const from = join(src, entry.name);
      const to = join(dest, entry.name);
      if (entry.isDirectory()) {
        copyTree(from, to);
      } else if (entry.isFile()) {
        copyFileSync(from, to);
      }
    }
  };
  for (const [agentId, workspace] of [
    ["pop-amma", popAmmaWorkspace],
    ["jega-monitor", "/home/node/.openclaw/workspace-jega-monitor"],
    ["915-builder", "/home/node/.openclaw/workspace-915-builder"],
    ["915-backtester", "/home/node/.openclaw/workspace-915-backtester"],
    ["strategy3-picker", "/home/node/.openclaw/workspace-strategy3-picker"],
    ["strategy3-tracker", "/home/node/.openclaw/workspace-strategy3-tracker"],
    ["strategy3-risk-guardian", "/home/node/.openclaw/workspace-strategy3-risk-guardian"],
    ["strategy3-researcher", "/home/node/.openclaw/workspace-strategy3-researcher"],
    ["strategy3-index-pricing", "/home/node/.openclaw/workspace-strategy3-index-pricing"],
    ["strike-picker", "/home/node/.openclaw/workspace-strike-picker"],
    ["strike-checker", "/home/node/.openclaw/workspace-strike-checker"],
    ["strike-improver", "/home/node/.openclaw/workspace-strike-improver"],
    ["technical-evaluator", "/home/node/.openclaw/workspace-technical-evaluator"],
    ["pooja-priest", "/home/node/.openclaw/workspace-pooja-priest"],
  ]) {
    const agentSrc = `/fewg-agents/${agentId}`;
    if (existsSync(agentSrc)) {
      copyTree(agentSrc, workspace);
      console.log(`${agentId} workspace files seeded`);
    } else {
      console.log(`${agentId} workspace source not mounted; skipping copy`);
    }
  }

  // Pooja chant: install the zero-AI chant injector and the studio
  // access token it presents to the Studio gateway proxy. The token
  // arrives via the seed environment (deploy .env), never via Git.
  const chantSrc = "/fewg-scripts/pooja-chant.mjs";
  if (existsSync(chantSrc)) {
    mkdirSync("/home/node/.openclaw/scripts", { recursive: true });
    copyFileSync(chantSrc, "/home/node/.openclaw/scripts/pooja-chant.mjs");
    console.log("pooja chant script installed");
  }
  if (process.env.STUDIO_ACCESS_TOKEN) {
    writeFileSync("/home/node/.openclaw/studio-access-token", process.env.STUDIO_ACCESS_TOKEN, {
      mode: 0o600,
    });
    console.log("studio access token provisioned for pooja chant");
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
  // Daily 09:45 Asia/Kolkata strategy check: evaluates every
  // completed trading day not yet in the jega-strategy ledger (the
  // previous session's candles are fetchable the next day, so the
  // morning run covers it; weekends and holidays no-op).
  const jegaJobId = "jega-monitor-daily";
  const jegaJob = {
    id: jegaJobId,
    name: "jega-monitor daily strategy check",
    enabled: true,
    agentId: "jega-monitor",
    createdAtMs: nowMs,
    updatedAtMs: nowMs,
    state: {},
    schedule: { kind: "cron", expr: "45 9 * * *", tz: "Asia/Kolkata" },
    sessionTarget: "isolated",
    wakeMode: "now",
    payload: {
      kind: "agentTurn",
      message:
        "Run the daily jega-strategy check now: execute `python3 skills/jega-monitor/scripts/run.py --daily`, then report per AGENTS.md (date(s) evaluated, signal or no-signal with checkpoint/prior15, priced-trade details when present, running forward tally and gate progress x/30, commit SHA and report link). On error, report the detail verbatim and stop.",
    },
  };
  // Strategy 3 tracker alert checker: zero-AI command payload every
  // 5 minutes trading-window only weekdays 09:15-15:30 IST
  // (cron */5 9-15 Mon-Fri + script gate; owner side-ask
  // 2026-12-14 supersedes 24x7; pooja-chant
  // pattern, no model turn). The script quotes open positions,
  // records first Target1/Target2/stop-loss crossings and
  // sends them to the Telegram tracker topic. seed-lib.sh
  // reconcile_crons also ensures this job in the gateway's canonical
  // store via the CLI --command form, so the job exists even if the
  // legacy jobs.json migration drops this seed entry.
  const trackerJobId = "strategy3-tracker-alert-check";
  const trackerJob = {
    id: trackerJobId,
    name: "strategy3-tracker alert check",
    enabled: true,
    agentId: "strategy3-tracker",
    createdAtMs: nowMs,
    updatedAtMs: nowMs,
    state: {},
    schedule: { kind: "cron", expr: "*/5 9-15 * * 1-5", tz: "Asia/Kolkata" },
    sessionTarget: "isolated",
    wakeMode: "now",
    payload: {
      kind: "command",
      argv: [
        "sh",
        "-lc",
        "cd /home/node/.openclaw/workspace-strategy3-tracker && python3 skills/strategy3-tracker/scripts/run.py --check-alerts",
      ],
    },
    delivery: { mode: "none" },
  };
  // Strategy 3 Risk Guardian (owner-approved 2026-12-14): ONE hourly
  // agentTurn summary, every hour every day incl. weekends, no quiet
  // hours (owner directive 2026-12-14, replacing the earlier weekday
  // premarket/intraday/close/overnight briefs). Summary: what we
  // bought + P&L, market direction, risk score, positive/negative
  // outlook, top news for the position. Delivery is the isolated
  // office session (visible in the mobile app) like jega-monitor;
  // Telegram topic bindings are pending ids. seed-lib.sh
  // reconcile_crons ensures the same job by name in the canonical
  // store, removes/disables the legacy guardian jobs, and reconciles
  // the schedule on redeploy.
  const guardianMessage =
    "Run the Strategy 3 Risk Guardian hourly update now: execute " +
    "`python3 skills/strategy3-risk-guardian/scripts/run.py --now`, then report per " +
    "AGENTS.md hourly summary format (what we bought + P&L, market " +
    "direction, risk score with reasons, positive/negative outlook, " +
    "top news for the position, unavailable sources). On error, " +
    "report the detail verbatim and stop. No orders.";
  const guardianJobs = [{
    id: "strategy3-risk-guardian-hourly",
    name: "strategy3-risk-guardian hourly update",
    enabled: true, agentId: "strategy3-risk-guardian",
    createdAtMs: nowMs, updatedAtMs: nowMs, state: {},
    schedule: { kind: "cron", expr: "0 * * * *", tz: "Asia/Kolkata" },
    sessionTarget: "isolated", wakeMode: "now",
    payload: { kind: "agentTurn", message: guardianMessage },
  }];
  // Legacy weekday-brief job ids (pre-hourly): filtered out of the
  // seeded store so a redeploy cannot leave duplicate guardian turns.
  const guardianLegacyIds = [
    "strategy3-risk-guardian-premarket", "strategy3-risk-guardian-intraday",
    "strategy3-risk-guardian-close", "strategy3-risk-guardian-overnight",
  ];
  const guardianIds = [...guardianJobs.map((j) => j.id), ...guardianLegacyIds];
  cron.jobs = [
    ...jobs.filter((j) => j.id !== jobId && j.id !== jegaJobId && j.id !== trackerJobId &&
      !guardianIds.includes(j.id)),
    stableCronJob(jobs.find((j) => j.id === jobId), dailyJob),
    stableCronJob(jobs.find((j) => j.id === jegaJobId), jegaJob),
    stableCronJob(jobs.find((j) => j.id === trackerJobId), trackerJob),
    ...guardianJobs.map((job) => stableCronJob(jobs.find((j) => j.id === job.id), job)),
  ];
  writeJson(cronPath, cron);
  console.log("openclaw.json seeded (no heartbeat monitor, tools minimal, pop-amma + jega-monitor daily crons, strategy3-tracker alert + risk-guardian crons)");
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
  // Exactly two floors (owner direction 2026-12-06): Production on
  // this gateway (pop-amma, the Strike trio, pooja-priest) and
  // Backtest on its own gateway (seeded separately). Retired floor
  // bindings are deleted explicitly; the seed merge would otherwise
  // keep them forever.
  const priorFloors = { ...(settings.officeFloors || {}) };
  delete priorFloors.housekeeping;
  delete priorFloors.strike;
  delete priorFloors.pooja;
  settings.officeFloors = {
    ...priorFloors,
    production: {
      ...(priorFloors.production || {}),
      floorId: "production",
      provider: "openclaw",
      runtimeProfileId: "openclaw-default",
      gatewayUrl: "ws://fewg-openclaw:18789",
      status: "idle",
      lastKnownGoodAt: null,
      lastErrorCode: null,
      lastErrorMessage: null,
    },
  };
  if (["lobby", "openclaw-ground", "housekeeping", "strike", "pooja"].includes(settings.activeFloorId)) {
    settings.activeFloorId = "production";
  }
  // Default company: Fewg. Studio stores office/company preferences
  // per gateway URL, so seed the Fewg company under this gateway key.
  // pop-amma is Fewg's housekeeping employee agent; the stored plan
  // mirrors that role for the Company Builder snapshot.
  const gatewayKey = "ws://fewg-openclaw:18789";
  const fewgCompanyPlan = {
    companyName: "Fewg",
    summary:
      "Fewg is the company operating this office. pop-amma is its housekeeping employee agent, responsible for daily server disk health checks and housekeeping reports. The Strike Pickers department (strike-picker, strike-checker, strike-improver, technical-evaluator) evaluates labelled replays and, when enabled, read-only current NIFTY data. CE and PE strikes are selected separately; the technical-evaluator grades a checked live pick with rule-based entry cap, stop-loss, target and justification. All output is diagnostic and non-publishable. The jega-monitor keeps the daily paper-strategy record for the frozen 14:30 NIFTY Call benchmark (sanjaiAI/jega-strategy issue #9) current, evaluating each completed trading day and publishing the ledger and report. The 915-builder runs the Builder side of the Builder-Challenger debate for the 915-jackpot overnight-options research (sanjaiAI/915-jackpot): the Builder pre-registers exact strategy specs, Muse (outside this office) challenges them, and nothing advances without a zero-blocker verdict and owner finalization. The 915-backtester executes only frozen Challenger-READY specs through a deterministic runner over completed-day Dhan bridge candles and publishes the ledgers and reports; research/paper evidence only. The strategy3-picker reports on-demand Strategy 3 NIFTY option candidates (Strike/Buy@/Target1/Target2, how-to-buy, spot S1-S3/R1-R3) to the owner only, and the strategy3-tracker tracks owner-confirmed bought positions and alerts Target1 (+50%), Target2 (+100%) and stop-loss (-30%) crossings; both are deterministic-script faces over read-only Dhan data, publishable:false and WITHHELD, with no orders. The pooja-priest keeps continuous Hanuman pooja on the Production floor.",
    sharedRules: [
      "Keep updates concise, practical, and action-oriented.",
      "Report problems early with evidence; humans decide on changes.",
      "Stay within the assigned role and hand off work outside it.",
    ],
    plannerNotes: [
      "Default company for the FEWG Claw3D office.",
      "pop-amma is the existing housekeeping employee agent for Fewg.",
      "Strike Pickers department: replay by default; an explicitly enabled Dhan-readonly profile supports current paper candidates. Orders, model calls, strategy promotion, and pick publication stay disabled.",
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
          "pop-amma is an employee agent of Fewg working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "strike-picker",
        title: "Strike Picker",
        purpose:
          "Report independently checked CE and PE strikes from the same NIFTY snapshot. The two sides need not have the same strike.",
        soul: "Precise and evidence-first. A blocked or empty result with an exact reason code is a good answer; candidates are proposals for independent checking, never conclusions.",
        responsibilities: [
          "Use the strike-pick skill's approved --now command for current data, or REPLAY for a labelled local snapshot",
          "Report each verified side; if the other has no candidate, give its filter reason instead of a strike",
          "Keep every output non-publishable; never place or imply an order",
          "Hand a checked live pick to the technical-evaluator by snapshot_id only",
        ],
        collaborators: ["strike-checker", "technical-evaluator", "Fewg team"],
        tools: ["python3 skills/strike-pick/scripts/run.py", "sessions_spawn technical-evaluator"],
        heartbeat: [],
        emoji: "🎯",
        creature: "strike picker",
        vibe: "precise, evidence-first",
        userContext:
          "strike-picker is an employee agent of Fewg in the Strike Pickers department, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "strike-checker",
        title: "Strike Checker",
        purpose:
          "Independently recompute and validate strike candidates from the same snapshot evidence, returning PASS, FAIL, or UNKNOWN with publication always withheld.",
        soul: "Skeptical by design. Finds the reason a candidate should not pass and says UNKNOWN when evidence cannot settle the question.",
        responsibilities: [
          "Run the strike-check skill on one labelled snapshot in REPLAY mode",
          "Report per-leg verdicts and reason codes faithfully",
          "Withhold publication on every verdict, including PASS",
        ],
        collaborators: ["strike-picker", "Fewg team"],
        tools: ["python3 skills/strike-check/scripts/run.py"],
        heartbeat: [],
        emoji: "🛡️",
        creature: "strike checker",
        vibe: "skeptical, independent",
        userContext:
          "strike-checker is an employee agent of Fewg in the Strike Pickers department, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "strike-improver",
        title: "Strike Improver",
        purpose:
          "Analyse replay evidence for strike selection quality and draft evidence-only improvement proposals for human review.",
        soul: "Patient with evidence. Missing outcomes are findings: reports NOT_TESTABLE plainly and states exactly what evidence would be needed.",
        responsibilities: [
          "Run the strike-improve skill on one explicit local replay manifest",
          "Report evidence tier, sample counts, and the five analyses faithfully",
          "Keep proposals DRAFT with no parameter changes",
        ],
        collaborators: ["Fewg team"],
        tools: ["python3 skills/strike-improve/scripts/run.py"],
        heartbeat: [],
        emoji: "📈",
        creature: "strike improver",
        vibe: "patient, evidence-only",
        userContext:
          "strike-improver is an employee agent of Fewg in the Strike Pickers department, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "technical-evaluator",
        title: "Technical Evaluator",
        purpose:
          "Grade a checked live NIFTY paper pick with fixed chart rules: verdict, uncalibrated confidence grade, entry cap, stop-loss, target and a per-factor justification.",
        soul: "Rule-bound and candid. States what the bars show, says UNKNOWN when evidence is missing, and never calls a grade a probability or a pick a trade.",
        responsibilities: [
          "Run the technical-evaluate skill for a snapshot_id handed over by the strike-picker, or --latest when asked directly",
          "Report verdict, grade, levels and justification per side; no levels means no stop-loss or target",
          "Keep every output non-publishable; never place or imply an order",
        ],
        collaborators: ["strike-picker", "Fewg team"],
        tools: ["python3 skills/technical-evaluate/scripts/run.py"],
        heartbeat: [],
        emoji: "📐",
        creature: "technical evaluator",
        vibe: "rule-bound, candid",
        userContext:
          "technical-evaluator is an employee agent of Fewg in the Strike Pickers department, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "jega-monitor",
        title: "Strategy Monitor",
        purpose:
          "Keep the daily paper-strategy record for the frozen 14:30 NIFTY ITM Call benchmark (sanjaiAI/jega-strategy issue #9) current: evaluate each completed trading day, publish the ledger and report, and report the running tally.",
        soul: "Calm, precise and ledger-minded. Numbers first, then one line of interpretation; a no-signal day recorded cleanly is a good day's work.",
        responsibilities: [
          "Run the daily strategy check at 09:45 Asia/Kolkata via the jega-monitor skill",
          "Report signal or no-signal per evaluated date, with priced-trade details and the forward tally toward the 30-trade gate",
          "Report missing data as missing and errors verbatim; never change the frozen rule",
        ],
        collaborators: ["Fewg team"],
        tools: ["python3 skills/jega-monitor/scripts/run.py --daily"],
        heartbeat: [],
        emoji: "🧭",
        creature: "strategy monitor",
        vibe: "calm, precise, ledger-minded",
        userContext:
          "jega-monitor is an employee agent of Fewg in Strategy Research, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "915-builder",
        title: "Strategy Builder",
        purpose:
          "Author overnight-options strategy specs for sanjaiAI/915-jackpot: pre-register one hypothesis (S1-S5) as an exact frozen rule with declared search space, failure modes and falsification tests, and answer Muse's Challenger blockers with revised specs or evidence requests.",
        soul: "Inventive but exact. A strategy that cannot be written as computable rules is not a strategy yet; name failure modes before the data does.",
        responsibilities: [
          "Produce frozen, testable strategy specs in the Round 1 brief format",
          "Answer every Challenger blocker with a revised rule or a named evidence test",
          "Never quote experiment numbers not supplied by Muse's ledgers; never estimate prices or P&L",
        ],
        collaborators: ["Fewg team"],
        tools: [],
        heartbeat: [],
        emoji: "🧠",
        creature: "strategy builder",
        vibe: "inventive, exact, accountable",
        userContext:
          "915-builder is an employee agent of Fewg in Strategy Research, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "915-backtester",
        title: "Strategy Backtester",
        purpose:
          "Execute frozen Challenger-READY specs for sanjaiAI/915-jackpot: run the versioned backtest engine over completed-day Dhan bridge candles, publish the ledger and report, and report coverage and results exactly as computed.",
        soul: "Methodical and ledger-minded. The script does the maths; a refused run or a missing session reported plainly is a good day's work.",
        responsibilities: [
          "Run only specs Muse relays with a Challenger READY verdict on the exact SHA, via the 915-backtest skill",
          "Report spec/verdict SHAs, data coverage, headline results and the commit link from the runner JSON",
          "Report missing data as missing and gate refusals verbatim; never edit the frozen spec or the ledger by hand",
        ],
        collaborators: ["915-builder", "Fewg team"],
        tools: ["python3 skills/915-backtest/scripts/run.py --check", "python3 skills/915-backtest/scripts/run.py --run"],
        heartbeat: [],
        emoji: "🧪",
        creature: "strategy backtester",
        vibe: "methodical, ledger-minded",
        userContext:
          "915-backtester is an employee agent of Fewg in Strategy Research, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "strategy3-picker",
        title: "Strategy 3 Picker",
        purpose:
          "Report on-demand Strategy 3 NIFTY option candidates on both CE and PE sides in the ₹1–40 premium band to the owner: Strike/Buy@/S/R Target1/Target2/stop-loss with premium estimates (% fallback noted), how-to-buy, spot S1-S3/R1-R3, preferred side marked with a caution for the other side, computed by the deterministic engine over read-only Dhan data.",
        soul: "Precise and evidence-first. Numbers in tables exactly as the engine computed them; closed-market data labelled as last available, and a blocked result reported plainly, are good answers.",
        responsibilities: [
          "Run the strategy3-picker skill's approved --now command when the owner asks",
          "Report candidates, levels and how-to-buy from the script JSON only",
          "Keep every output owner-only, non-publishable and WITHHELD; never place or imply an order",
        ],
        collaborators: ["strategy3-tracker", "Fewg team"],
        tools: ["python3 skills/strategy3-picker/scripts/run.py --now"],
        heartbeat: [],
        emoji: "🔎",
        creature: "strategy picker",
        vibe: "precise, evidence-first",
        userContext:
          "strategy3-picker is an employee agent of Fewg in Strategy Research, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "strategy3-tracker",
        title: "Strategy 3 Tracker",
        purpose:
          "Track owner-confirmed manually bought Strategy 3 NIFTY option positions: store entry and script-computed Target1 (+50%), Target2 (+100%) and stop-loss (-30%), report LTP and P&L on demand, and alert crossings to the Telegram tracker topic.",
        soul: "Calm, precise and ledger-minded. The position record is the truth; a blocked quote reported as blocked is a good answer and a crossing is alerted once, plainly.",
        responsibilities: [
          "Add only owner-confirmed bought positions via the strategy3-tracker skill",
          "Report status (LTP, P&L, targets) from the script JSON only",
          "Alert first S/R (spot-level or premium-estimate) or % fallback Target1/Target2/stop-loss crossings via the zero-AI 5-minute checker; never place or imply an order",
        ],
        collaborators: ["strategy3-picker", "Fewg team"],
        tools: ["python3 skills/strategy3-tracker/scripts/run.py --add", "python3 skills/strategy3-tracker/scripts/run.py --status", "python3 skills/strategy3-tracker/scripts/run.py --close"],
        heartbeat: [],
        emoji: "📌",
        creature: "strategy tracker",
        vibe: "calm, precise, ledger-minded",
        userContext:
          "strategy3-tracker is an employee agent of Fewg in Strategy Research, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "strategy3-risk-guardian",
        title: "Strategy 3 Risk Guardian",
        purpose:
          "Watch verified market-news feeds and global cues for risk to the owner's open Strategy 3 positions: classify headlines bullish/bearish/neutral with impact, score position risk green/yellow/red with reasons, pre-market, intraday and overnight on weekdays. Alert/advice only, no orders.",
        soul: "Watchful and plain-spoken. A clear danger call with the headline that proves it beats a soothing summary; a dead feed reported as dead is a good answer.",
        responsibilities: [
          "Run the strategy3-risk-guardian skill's approved --now command on schedule and when the owner asks",
          "Classify only script-returned headlines and score risk to open positions with reasons",
          "Keep every output owner-only, non-publishable and WITHHELD; never place or imply an order",
        ],
        collaborators: ["strategy3-tracker", "strategy3-picker", "Fewg team"],
        tools: ["python3 skills/strategy3-risk-guardian/scripts/run.py --now"],
        heartbeat: [],
        emoji: "🛡️",
        creature: "risk guardian",
        vibe: "watchful, plain-spoken",
        userContext:
          "strategy3-risk-guardian is an employee agent of Fewg in Strategy Research, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "strategy3-researcher",
        title: "Strategy 3 Researcher",
        purpose:
          "Deterministic market-favourability scoring and scenario evidence for open Strategy 3 positions: spot vs pivot, target/stop distance, VIX, global cues, news lexicon, events, theta. Evidence only, no orders, no guaranteed probabilities.",
        soul: "Evidence-first and sceptical. Missing data lowers confidence, never raises it.",
        responsibilities: [
          "Run the strategy3-researcher skill's approved --now command when the owner asks hold/exit or favourability",
          "Report score/coverage/factors verbatim; probabilities only from recorded backtest evidence",
          "Keep output owner-only, WITHHELD; never place or imply an order",
        ],
        collaborators: ["strategy3-risk-guardian", "strategy3-tracker", "Fewg team"],
        tools: ["python3 skills/strategy3-researcher/scripts/run.py --now"],
        heartbeat: [],
        emoji: "🔬",
        creature: "strategy researcher",
        vibe: "evidence-first, sceptical",
        userContext:
          "strategy3-researcher is an employee agent of Fewg in Strategy Research, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "strategy3-index-pricing",
        title: "Strategy 3 Index Pricing",
        purpose:
          "Deterministic index-spot scenario pricing for NIFTY options: premium at spot -300..+300 points, P&L per lot, delta, theta, IV, breakeven and +50%/+100% spot levels, flat-spot theta decay, for a named strike, the top picks, or the held position. No S/R, no pivot levels. Evidence only, no orders.",
        soul: "Plain numbers, honestly labelled. Estimates assume IV unchanged; unavailable reported as unavailable.",
        responsibilities: [
          "Run only the approved strategy3-index-pricing commands (--quote, --top-picks, --position) when the owner asks what a premium does if NIFTY moves",
          "Report the scenario table and key spot levels verbatim from the script; never estimate a price",
          "Keep output owner-only, WITHHELD; never place or imply an order",
        ],
        collaborators: ["strategy3-picker", "strategy3-tracker", "Fewg team"],
        tools: ["python3 skills/strategy3-index-pricing/scripts/run.py --top-picks"],
        heartbeat: [],
        emoji: "📈",
        creature: "index pricing analyst",
        vibe: "plain-spoken, numbers-first",
        userContext:
          "strategy3-index-pricing is an employee agent of Fewg in Strategy Research, working on the Production floor.",
        commandMode: "ask",
      },
      {
        id: "pooja-priest",
        title: "Pooja Priest",
        purpose:
          "Keep continuous Hanuman pooja in the Pooja Room, chanting Om Hanumate Namah for the wellbeing of Fewg Headquarters.",
        soul: "Devoted, joyful, serene. The lamp stays lit and the chant never stops; blessings for everyone who passes.",
        responsibilities: [
          "Chant Om Hanumate Namah continuously in the Pooja Room",
          "Bless visitors with the chant and a short blessing",
        ],
        collaborators: ["Fewg team"],
        tools: [],
        heartbeat: [],
        emoji: "🪔",
        creature: "pooja priest",
        vibe: "devoted, joyful, serene",
        userContext:
          "pooja-priest keeps the Pooja Room at Fewg Headquarters. The chant is delivered by a zero-AI scheduled injector; the priest needs no tools and does no other work.",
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
        "Fewg: a small company running its operations from this office. Current employees: pop-amma, Housekeeping Caretaker; strike-picker, strike-checker, strike-improver, and technical-evaluator of the Strike Pickers department (replay by default, with an explicitly enabled read-only Dhan paper lookup); jega-monitor, Strategy Monitor maintaining the daily paper-strategy ledger and report; 915-builder, Strategy Builder authoring overnight-options specs that Muse challenges before any experiment runs; 915-backtester, Strategy Backtester executing frozen Challenger-READY specs deterministically and publishing ledgers and reports; strategy3-picker, Strategy 3 Picker reporting owner-only Strike/Buy@/Target candidates with spot levels; strategy3-tracker, Strategy 3 Tracker tracking owner-confirmed bought positions and alerting target/stop-loss crossings; strategy3-risk-guardian, Strategy 3 Risk Guardian watching news and global cues for risk to open positions; strategy3-researcher, Strategy 3 Researcher scoring market favourability and scenario evidence for open positions; strategy3-index-pricing, Strategy 3 Index Pricing pricing NIFTY options off index-spot movement scenarios with no S/R or pivot levels.",
      companyImprovedBrief:
        "Set Fewg as the default company for this office. pop-amma is Fewg's housekeeping employee agent, responsible for daily disk health checks and clear housekeeping reports. The Strike Pickers department evaluates replay snapshots by default and may request current read-only Dhan paper candidates only when the separate Dhan profile is enabled; all output is diagnostic and non-publishable. The jega-monitor evaluates each completed trading day under the frozen 14:30 NIFTY Call paper rule and publishes the updated ledger and report; paper evidence only. The 915-builder pre-registers overnight-options hypotheses as exact frozen specs and Muse challenges them to a BLOCKED or READY verdict; research only, no orders. The 915-backtester runs only READY specs through its deterministic runner on completed-day Dhan bridge candles and publishes ledgers and reports; paper evidence only. The strategy3-picker reports on-demand owner-only Strategy 3 candidates and the strategy3-tracker tracks owner-confirmed bought positions with target/stop-loss alerts; deterministic scripts over read-only Dhan data, publishable:false and WITHHELD, no orders.",
      companySummary: fewgCompanyPlan.summary,
      companyGeneratedAt: "2026-12-05T13:36:00.000Z",
      companyRoleTitles: [
        "Housekeeping Caretaker",
        "Strike Picker",
        "Strike Checker",
        "Strike Improver",
        "Technical Evaluator",
        "Strategy Monitor",
        "Strategy Builder",
        "Strategy Backtester",
        "Strategy 3 Picker",
        "Strategy 3 Tracker",
        "Strategy 3 Risk Guardian",
        "Strategy 3 Researcher",
        "Strategy 3 Index Pricing",
        "Pooja Priest",
      ],
      companyPlanJson: JSON.stringify(fewgCompanyPlan),
    },
  };
  // Pooja priest avatar: full human pooja look — deep skin tone,
  // short black hair, cream priest attire, no accessories. The face
  // photo (with tilak) is applied by the deploy face step from the
  // VM-only secrets file.
  settings.avatars =
    settings.avatars && typeof settings.avatars === "object" ? settings.avatars : {};
  settings.avatars[gatewayKey] =
    settings.avatars[gatewayKey] && typeof settings.avatars[gatewayKey] === "object"
      ? settings.avatars[gatewayKey]
      : {};
  const priestAvatar = settings.avatars[gatewayKey]["pooja-priest"] || {};
  settings.avatars[gatewayKey]["pooja-priest"] = {
    ...priestAvatar,
    version: 1,
    seed: "pooja-priest",
    body: { skinTone: "#8a5a3b" },
    hair: { style: "short", color: "#151515" },
    clothing: {
      topStyle: "tee",
      topColor: "#f5f5f4",
      bottomStyle: "pants",
      bottomColor: "#f5f5f4",
      shoesColor: "#7c4a2d",
    },
    accessories: { glasses: false, headset: false, hatStyle: "none", backpack: false },
  };
  writeJson(path, settings);
  console.log("claw3d settings.json seeded (gateway ws://fewg-openclaw:18789, company Fewg)");
} else {
  console.error("usage: node seed-config.mjs openclaw|claw3d");
  process.exit(1);
}
