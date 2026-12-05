# FEWG Claw3D Infrastructure Handover for Opus

Generated: 2026-12-05 (Asia/Kolkata). Scope: read-only infrastructure
discovery of the live FEWG Claw3D/OpenClaw platform. No production
service was modified, restarted, upgraded, or redeployed for this
handover. No secret values are included.

Opus: start with `PROMPT_FOR_OPUS.md`, then use this document as the
self-contained platform contract. Machine-readable truth is in
`CLAW3D_PLATFORM_CONTRACT.json` and `PLATFORM_CAPABILITIES.json`.
Run `verify_platform.sh` on the FEWG VM before building against the
platform.

## Classification legend

Every capability is classified as one of:

- `VERIFIED`: observed on the live FEWG platform or proven by a
  read-only command/test in this discovery.
- `DOCUMENTED_BUT_NOT_TESTED`: present in installed OpenClaw/Claw3D
  docs or code, but not executed on production during discovery.
- `UNSUPPORTED`: not available in the installed platform as
  configured.
- `REQUIRES_CUSTOM_IMPLEMENTATION`: possible only with new FEWG
  code/service/integration work.
- `BLOCKED_BY_OWNER_APPROVAL`: requires an owner decision, credential,
  install, restart, or production mutation before it can be tested or
  enabled.

## Executive summary

FEWG runs a self-hosted Claw3D office at
`https://fewg.publicvm.com`. Claw3D is the UI/proxy layer. OpenClaw
is the agent runtime and system of record for agents, sessions,
cron, skills, approvals, and model routing. The default company is
**Fewg** (`Fewg Headquarters` in Studio settings), and `pop-amma` is
Fewg's housekeeping employee agent.

Build future departments as deterministic-first GitOps units:
agents + skills + optional worker services + volumes + secrets +
smoke tests + deploy concurrency. Do not put market-data polling,
task state, caches, or large datasets into LLM context. Use OpenClaw
command/script automations or department workers for deterministic
work; invoke agents only for judgment, synthesis, exception
handling, or human-facing explanation.

Critical constraints:

- Lobster is **not installed** on FEWG (`plugins inspect lobster` →
  plugin not found). Treat Lobster as
  `BLOCKED_BY_OWNER_APPROVAL`.
- A2A plugin is bundled but disabled. A2A/subagent/Claw3D handoff
  paths are model-backed collaboration, not zero-token transport.
- MCP is supported by OpenClaw but **no MCP servers are configured**
  on FEWG (`mcp list --json` → `{}`).
- Hard per-agent/per-department token budgets are **not native**;
  usage reporting exists, enforcement requires custom metering/gating
  or provider-side limits.
- `TOOLS.md` and `HEARTBEAT.md` must not carry required behavior:
  OpenClaw 2026.12.2 rejects them through `agents.files`, and the
  FEWG Studio proxy no-ops writes for those names.
- No Dhan footprint exists on the FEWG VM. Future Dhan access must
  go through one credential-owning market-data service.

## Deployment status at evidence time

| Item | State |
| --- | --- |
| Deployed Claw3D image during inventory | `ghcr.io/fewg-ai/claw3d:e833f53d5606a8f55ed643230c8fd0af74bc515e` |
| FEWG main at 19:30 IST check | `e9eae47c5132f1830ce22668f75e2875e5a454b1` (PR #14 company seed merged; deploy chain in progress) |
| Live Studio company settings | Verified server-side: title `Fewg Headquarters`, company `Fewg`, role `Housekeeping Caretaker` |
| Company seed permanence | PR #14 branch `87426a4` merged to main; confirm deployed image equals merge SHA before treating seed themes as deployed |
| Platform verification | `verify_platform.sh` on FEWG VM: 34 PASS, 1 WARNING (Lobster optional plugin absent), 0 FAIL |

## Infrastructure inventory

### VM and host runtimes

| Item | Verified value |
| --- | --- |
| Hostname / FQDN | `fewg.publicvm.com` |
| Public IP | `109.122.43.137` (Google/Cloudflare DoH) |
| OS | Ubuntu 26.04 LTS (`resolute`) |
| Kernel | `Linux 7.0.0-14-generic` |
| CPU | 6 vCPU, Intel Xeon Platinum 8269CY @ 2.50GHz |
| RAM | 15 GiB total; 2.5 GiB used; 13 GiB available; swap 0 B |
| Disk | `/dev/vda2` 146 GiB total; 28 GiB used; 111 GiB available; 21% |
| Docker | `29.10.1` |
| Docker Compose | `v5.8.1` |
| Host Python | `3.14.4` at `/usr/bin/python3` |
| Host Node | not installed on host |
| Git | `2.53.0` |
| OpenSSL | `3.5.5` |

Local VM resolver returns `127.0.0.1` for `fewg.publicvm.com`
because `/etc/hosts` contains that entry. Public DNS resolves to
`109.122.43.137`.

### Containers

| Container | Image | Digest / ID | State | Limits |
| --- | --- | --- | --- | --- |
| `fewg-claw3d` | `ghcr.io/fewg-ai/claw3d:e833f53d5606a8f55ed643230c8fd0af74bc515e` at inventory | `sha256:1808cf58b7a0d03c3d89aa80f9bc674345ccf7de978190ac3eddf016f6a15a74` | running / healthy | 1 GiB RAM, 1.0 CPU |
| `fewg-openclaw` | `ghcr.io/openclaw/openclaw:2026.12.2` | `sha256:f9b7242693175e4f78ebc2e2a8d531ab774b8e1ec8acdd0859c4c9b166ff90f4` | running / healthy | 2 GiB RAM, 1.5 CPU |
| `fewg-reverse-proxy` | `caddy:2.11.2-alpine` | `sha256:834468128c7696cec0ceea6172f7d692daf645ae51983ca76e39da54a97c570d` | running / healthy | 256 MiB RAM, 0.5 CPU |
| `fewg-oauth2-proxy` | `quay.io/oauth2-proxy/oauth2-proxy:v7.13.0` | `sha256:56e3daedf765c7a1eea6e366fbe684be7d3084830ade14b6174570d3c7960954` | running / healthy | 128 MiB RAM, 0.25 CPU |

All services use `restart: unless-stopped`, `cap_drop: ["ALL"]`,
`no-new-privileges:true`, and JSON log rotation `10m x 3`. Caddy
additionally has `CAP_NET_BIND_SERVICE`. No container is privileged
and no Docker socket is mounted into app containers.

Container runtimes: Claw3D Node `v20.20.2`; OpenClaw Node
`v24.22.1`, Python `3.13.5`, CLI `OpenClaw 2026.12.2 (8c9b2cb)`.

### Compose, network, ports

| Item | Value |
| --- | --- |
| Deploy dir | `/opt/fewg/claw3d` |
| Compose file | `/opt/fewg/claw3d/compose.yml` |
| Caddyfile | `/opt/fewg/claw3d/reverse-proxy/Caddyfile` |
| Network | `fewg-claw3d-network`, bridge, subnet `172.18.0.0/16`, gateway `172.18.0.1` |
| Container IPs at inventory | openclaw `172.18.0.2`, claw3d `172.18.0.3`, oauth2-proxy `172.18.0.4`, reverse-proxy `172.18.0.5` |
| Public ports | Caddy only: 80 TCP, 443 TCP, 443 UDP |
| Internal ports | Claw3D `3000`, oauth2-proxy `4180`, OpenClaw gateway `18789` |
| Gateway URL | `ws://fewg-openclaw:18789` |

Internal DNS by service name is verified. Department services that
must talk to OpenClaw/Claw3D join `fewg-claw3d-network`; department
backend traffic should use department-private networks where
isolation matters.

### Volumes and workspaces

All FEWG volumes are Docker local volumes marked `external: true`
in Compose.

| Volume | Host path | Container path | Purpose |
| --- | --- | --- | --- |
| `fewg-claw3d-claw3d-data` | `/var/lib/docker/volumes/fewg-claw3d-claw3d-data/_data` | `fewg-claw3d:/data` | Studio settings at `/data/openclaw/claw3d/settings.json` |
| `fewg-claw3d-openclaw-config` | `/var/lib/docker/volumes/fewg-claw3d-openclaw-config/_data` | `fewg-openclaw:/home/node/.openclaw` | OpenClaw config/state/workspaces |
| `fewg-claw3d-openclaw-workspace` | `/var/lib/docker/volumes/fewg-claw3d-openclaw-workspace/_data` | `fewg-openclaw:/home/node/.openclaw/workspace` | main agent workspace |
| `fewg-claw3d-caddy-data` | Docker volume | `fewg-reverse-proxy:/data` | TLS/ACME state |
| `fewg-claw3d-caddy-config` | Docker volume | `fewg-reverse-proxy:/config` | Caddy config state |

OpenClaw state paths:

- Config: `/home/node/.openclaw/openclaw.json`
- Shared state DB: `/home/node/.openclaw/state/openclaw.sqlite`
- Per-agent DB: `/home/node/.openclaw/agents/<agentId>/agent/openclaw-agent.sqlite`
- Managed skills: `/home/node/.openclaw/skills`
- Main workspace: `/home/node/.openclaw/workspace`
- pop-amma workspace: `/home/node/.openclaw/workspace-pop-amma`
- Studio settings: `/data/openclaw/claw3d/settings.json` in
  `fewg-claw3d`

### Reverse proxy, TLS, authentication

Browser → Caddy → oauth2-proxy Google gate → Claw3D Studio →
OpenClaw gateway.

| Control | Verified shape |
| --- | --- |
| TLS | Let's Encrypt, SAN `fewg.publicvm.com`, valid 2026-12-05 to 2027-03-05 |
| HTTP | 308 redirect to HTTPS |
| Unauthenticated HTTPS | 302 to `/oauth2/sign_in?rd=/` |
| Caddy auth | `forward_auth`; copies `X-Auth-Request-User`, `X-Auth-Request-Email` |
| oauth2-proxy | Google provider, PKCE S256, Secure/HttpOnly/SameSite=Lax, 8h expire / 1h refresh, authenticated-emails file |
| Studio proxy | Forwards `x-auth-request-email`, forwarded client address, `x-forwarded-proto: https`, `x-forwarded-host: fewg.publicvm.com` |
| Gateway auth | `trusted-proxy`, `trustedProxies: ["172.18.0.0/16"]`, user header `x-auth-request-email` |
| Local fallback | Gateway password fallback only; never set `OPENCLAW_GATEWAY_TOKEN` on the gateway service with password fallback |

Allowlisted Google accounts: `virtualsanjai@gmail.com`,
`nvksathriyan@gmail.com`, `prabhus.8990@gmail.com`,
`gopimuthukumar@gmail.com`. Sign-ins are proven for the first two;
Prabhu/Gopi sign-ins and non-allowlisted rejection remain
`DOCUMENTED_BUT_NOT_TESTED`.

### GitHub and deployed versions

| Item | Value |
| --- | --- |
| Repo | `https://github.com/fewg-ai/Claw3D` |
| Upstream | `iamlukethedev/Claw3D` at `51337f7f250459af61a7cf92b7b0015d59faed5c` |
| Claw3D version | `0.1.4`, Next.js `16.1.7`, React `19.2.3` |
| OpenClaw image | `ghcr.io/openclaw/openclaw:2026.12.2` |
| FEWG image pattern | `ghcr.io/fewg-ai/claw3d:<commit-sha>` |
| Runner labels | `[self-hosted, linux, x64, fewg-prod]` |
| Production environment | `production`, reviewer `sanjaiAI`, main-only deploys |
| Required Claw3D checks | `Validate deployment config`, `Build and scan image` |

FEWG Dockerfile fixes upstream production crash without modifying
upstream app source in Git: it copies TypeScript into the runner,
prepares `/data`, sets the gateway URL at build time, and applies
FEWG patches for the Housekeeping floor and gateway trusted-proxy
behavior.

## Architecture diagrams

### Infrastructure architecture

```mermaid
flowchart LR
  Browser[Browser] -->|HTTPS 443| Caddy[fewg-reverse-proxy<br/>Caddy 2.11.2]
  Caddy -->|forward_auth| OAuth[fewg-oauth2-proxy<br/>Google OIDC]
  Caddy -->|authenticated| Studio[fewg-claw3d<br/>Claw3D Studio :3000]
  Studio -->|/api/gateway/ws proxy| Gateway[fewg-openclaw<br/>OpenClaw 2026.12.2 :18789]
  Gateway --> Agents[Agents and sessions]
  Gateway --> Cron[Cron automations]
  Gateway --> Skills[Skills and tools]
  Gateway --> Models[Model providers]
  Studio --> Settings[(claw3d-data volume<br/>settings.json)]
  Gateway --> State[(openclaw-config volume<br/>SQLite + workspaces)]
  Dept[Department worker] -. internal only .-> Gateway
  Market[future fewg-market-data] -. internal API .-> Dept
```

### Agent execution lifecycle

```mermaid
sequenceDiagram
  participant UI as Claw3D UI / cron
  participant GW as OpenClaw gateway
  participant Agent as Agent session
  participant Tools as Tools / scripts
  participant Model as Model provider
  UI->>GW: chat.send or cron payload
  GW->>Agent: admit run with session/tool policy
  Agent->>Model: model call for agentTurn only
  Agent->>Tools: exec/read/message/etc when granted
  Tools-->>Agent: tool result
  Agent-->>GW: delta/final/error events
  GW-->>UI: status, preview, history, usage
```

### Agent-to-agent communication

```mermaid
flowchart TD
  Supervisor[supervisor agent] -->|sessions_send / Claw3D handoff<br/>model-backed| WorkerA[worker-a session]
  Supervisor -->|sessions_send / Claw3D handoff<br/>model-backed| WorkerB[worker-b session]
  WorkerA -->|announce / history| Supervisor
  WorkerB -->|announce / history| Supervisor
  Router[deterministic router] -->|JSON task rows| Store[(SQLite / JSON task store)]
  Store -->|schema-validated messages| WorkerService[department worker]
  WorkerService -. invoke only when judgment needed .-> Supervisor
```

### Skill and script execution

```mermaid
flowchart LR
  Turn[Agent turn] --> Snapshot[skills snapshot]
  Snapshot --> Skill[SKILL.md instructions]
  Skill --> Exec[exec/process tool]
  Exec --> Script[Python/Bash/Node script]
  Script --> JSON[JSON output file]
  JSON --> Turn
  CronCmd[Cron command payload] --> Script
  CronCmd -. no model call .-> JSON
```

### External service integration

```mermaid
flowchart LR
  DeptA[Department A worker] -->|internal REST + token| Market[fewg-market-data]
  DeptB[Department B worker] -->|internal REST + token| Market
  Market -->|single upstream WebSocket| Dhan[Dhan]
  Market --> Cache[(SQLite / Parquet cache)]
  Agent[OpenClaw agent] -->|narrow tool or MCP| Market
  Market --> Health[heartbeat + last-tick age]
```

### Agent scheduling and deployment

```mermaid
flowchart TD
  PR[Pull request] --> HostedCI[Hosted CI validate/build/scan]
  HostedCI --> Merge[Merge to main]
  Merge --> Approval[production environment approval]
  Approval --> Runner[fewg-prod self-hosted runner]
  Runner --> Deploy[deploy.sh + seed]
  Deploy --> Smoke[smoke tests + verify_platform.sh]
  Smoke --> Office[office verification]
  Cron[Cron command/script/agentTurn] --> Gateway[OpenClaw gateway]
  Trigger[trigger script fire:false] -. skip payload/model .-> Cron
```

## Platform boundary

| Capability | Owner |
| --- | --- |
| 3D office, floors, desks, avatars, chat panels, settings UI, Company Builder UI | Claw3D Studio |
| Agent records, sessions, chat runs, cron, exec approvals, skills status/install/update, model catalog, config | OpenClaw gateway |
| Google gate, trusted-proxy identity forwarding, Housekeeping floor, pop-amma seed, GitOps deploy/smoke/monitor | FEWG deployment package |
| Generic webhooks, task queues, MCP registry content, business workers, databases/caches | Custom implementation unless OpenClaw docs prove a native surface |

Floors are presentation/runtime bindings. A floor does not create
an agent, workspace, permissions, or schedule. Agents appear
because OpenClaw reports them through gateway state.

Company Builder can create/replace agents and is destructive by
design when existing agents are present. For FEWG production, use
GitOps seeding as the durable provisioning path; use Company
Builder mainly as a planning/snapshot surface.

## Multi-department scalability

Strike Pickers is department #1. Future departments may include
Market Intelligence, Trading Experts, Risk Management, Order
Management, Backtesting and Research, and Portfolio Management.
Do not implement those departments in the base platform; provide
the reusable platform seams below.

| Area | Convention |
| --- | --- |
| Agent IDs | `<dept>-<role>` lowercase kebab-case, e.g. `strike-picker-supervisor`, `risk-checker`. Keep IDs stable; display names live in identity/theme. |
| Department unit | Agents + skills + optional services + env/secrets + smoke tests + deploy concurrency. |
| Workspaces | `/home/node/.openclaw/workspace-<agent-id>`; agent dir `/home/node/.openclaw/agents/<agent-id>/agent`. One workspace per agent by default. |
| Skills | Workspace skills at `<workspace>/skills/<skillKey>`; department skill keys `<dept>-<skill>`; shared skills `shared-<skill>` only when promoted. |
| Shared services | One OpenClaw model gateway; one future Dhan market-data service; shared observability/backup/CI patterns. |
| Docker networks | `fewg-claw3d-network` for platform-facing services; department backend networks such as `fewg-strike-net` with `internal: true` where isolation matters. |
| Service discovery | Docker DNS service names, e.g. `fewg-market-data`; no host ports for internal services. |
| Internal communication | Structured JSON over internal REST, queue, files, or SQLite rows. Chat handoffs are model-backed and not a durable queue. |
| Configuration | GitOps per department: `deployment/fewg/departments/<dept>/` or department repo; secret names prefixed `FEWG_<DEPT>_*`. |
| Storage | External volumes `fewg-<dept>-<purpose>`; datasets in SQLite/Parquet volumes; agents read summaries/windows. |
| Permissions | Google allowlist for humans; per-agent tool/skill allowlists; per-service tokens for internal APIs; default deny. |
| Deployment isolation | Separate compose project, env dir, volumes, workflow, and concurrency group per department. Department deploys must not restart the base Claw3D stack. |

Reusable platform services to share: OpenClaw gateway/model
routing, Google auth gate, Caddy TLS, GitHub runner/GHCR pattern,
backup/monitor timers, `verify_platform.sh`, and the future
market-data service. Do not duplicate Dhan connections, model auth,
or public ingress per department.

## Native agent registration

### Classification

| Capability | Classification | Evidence |
| --- | --- | --- |
| Existing agents `main`, `pop-amma`, `skill-installer-1796475360899` | `VERIFIED` | `agents list --json` |
| Dynamic `agents.create/update/delete` without gateway restart in hybrid reload | `DOCUMENTED_BUT_NOT_TESTED` | OpenClaw hot-reload + RPC docs; no create performed in read-only discovery |
| Creating a business agent during discovery | `BLOCKED_BY_OWNER_APPROVAL` | Read-only scope |
| FEWG durable registration through GitOps seed | `VERIFIED` pattern | `deployment/fewg/scripts/seed-config.mjs`, pop-amma/main seed |
| Agent config backup/restore | `VERIFIED` mechanism | FEWG backups include OpenClaw volumes; restore rehearsal not repeated in discovery |

OpenClaw CLI surfaces include `agents add`, `agents bind`,
`agents bindings`, `agents delete`, `agents list`,
`agents set-identity`, `agents team create`, and `agents unbind`.
Gateway RPC includes `agents.create`, `agents.update`,
`agents.delete`, and `agents.list`.

Dynamic registration: in default `gateway.reload.mode: hybrid`,
`agents.create/update/delete` wait for runtime application before
reporting success; a successful response lets clients immediately
create sessions or read the updated roster. FEWG `gateway.reload`
is unset, so the documented hybrid default applies. If reload is
`off` or config cannot be applied, agent methods return
`UNAVAILABLE` with recovery guidance. Workspace relocation and
retired-setup repair are not zero-risk hot operations.

FEWG durable path:

1. Add workspace files under `deployment/fewg/agents/<agent-id>/`.
2. Extend `deployment/fewg/scripts/seed-config.mjs` with the agent
   entry, identity, model, tools, skills, exec approvals, and cron.
3. Extend `deploy.sh` volume prep if new directories are needed.
4. Add smoke assertions.
5. PR → CI → merge → production deploy → office/CLI verification.

Use `AGENT_STARTER_KIT/09-registration-deployment/register_agent.py`
for idempotent dry-run planning. It validates the spec, prints
GitOps files and gateway payloads, writes GitOps files only with
`--write-gitops`, and refuses blind gateway apply.

Gateway payload sequence for a reviewed runtime experiment:

1. `config.get` → read config path/hash and existing `agents.list`.
2. `agents.create {name, workspace}` if the id does not exist.
3. `agents.files.set` for supported files: `AGENTS.md`, `SOUL.md`,
   `IDENTITY.md`, `USER.md`, `MEMORY.md`.
4. `config.set` or `config.patch` with `baseHash` to upsert
   `agents.list[]` model/tools/skills overrides; retry once after
   `config.get` on hash mismatch.
5. `exec.approvals.set` only with narrow patterns and verified
   payload shape.
6. Verify `agents.list`, `skills check`, cron list, office
   visibility, and one real chat/test run.

Compatibility caution: FEWG seed writes `agents.entries` map;
Claw3D config helpers read/write `agents.list[]`. Verify gateway
normalization before writing new config tooling that mixes both.

### Agent files and identity

Supported workspace files for FEWG behavior: `AGENTS.md`,
`SOUL.md`, `IDENTITY.md`, `USER.md`, `MEMORY.md`, plus
`memory/YYYY-MM-DD.md` daily logs and `skills/` directories.
`TOOLS.md` and `HEARTBEAT.md` are visible in Claw3D editor types
but unsupported by FEWG/OpenClaw 2026.12.2; proxy writes are no-ops.

Identity examples:

- `main`: workspace `/home/node/.openclaw/workspace`, model
  `openai/gpt-6-astra`.
- `pop-amma`: workspace `/home/node/.openclaw/workspace-pop-amma`,
  model `openai/gpt-6-luna`, fallbacks `openai/gpt-5-mini`,
  `openai/gpt-6-astra`; identity records Company Fewg, Employee
  agent of Fewg, Housekeeping Caretaker.
- `skill-installer-1796475360899`: operator-created, workspace
  pop-amma, model astra; origin/purpose not verified. Do not rely
  on it as a department agent.

### Visibility in Claw3D

Claw3D hydrates agents from `config.get`, `exec.approvals.get`,
`agents.list`, `sessions.list`, and `sessions.preview`. Agent UI
state is `idle`, `running`, or `error`, with transcript/preview
derived from gateway events. Avatars are Studio settings:
`settings.avatars["ws://fewg-openclaw:18789"][agentId]` with
skin/hair/clothing/accessories. There is no native photo-face
upload in the inspected Claw3D version; a human photo face requires
a Claw3D patch to store a face image and use it in the 2D portrait
and 3D head texture.

## Agent runtime capabilities

### Subagents and delegation

| Capability | Classification | Evidence |
| --- | --- | --- |
| `sessions_spawn`, `sessions_yield`, `subagents` | `DOCUMENTED_BUT_NOT_TESTED` | OpenClaw subagent docs; FEWG profile is `minimal` |
| pop-amma subagent delegation | `UNSUPPORTED` as currently granted | pop-amma alsoAllow is `exec`, `session_status`; `minimal` does not include spawn tools |
| Supervisor + workers as separate agents | `VERIFIED` pattern | Multiple agents/workspaces/models verified; coordination via sessions/handoffs |
| Strict DAG/BPMN orchestration | `REQUIRES_CUSTOM_IMPLEMENTATION` | Native cron/subagents are not a strict workflow engine |

`sessions_spawn` returns acceptance with child session/run IDs
rather than waiting. Context modes: `isolated` default for
non-thread spawns; `fork` branches the requester transcript.
Result collection: ordinary subagents announce back;
`sessions_yield` ends the current turn so the next message can be
child completion; swarm collectors require explicit collection.

Concurrency evidence: `agents.defaults.maxConcurrent = 8`;
`agents.defaults.subagents.maxConcurrent = 8`;
`maxChildrenPerAgent` schema default 5; `maxSpawnDepth` default 5;
`archiveAfterMinutes = 60`. Model inheritance: same-agent native
subagents inherit caller model unless overridden; cross-agent
spawns use target agent model; explicit `sessions_spawn.model`
wins.

Timeouts: `sessions_spawn.runTimeoutSeconds`, fallback
`agents.defaults.subagents.runTimeoutSeconds`, otherwise 0 means
no timeout. Parent timeout default is documented as 48 hours when
unset. Recovery: graceful shutdown cancels children and retains
error outcomes; children are not independently resumed after
restart.

### Agent-to-agent communication

| Capability | Classification | Evidence |
| --- | --- | --- |
| `sessions_send` internal messaging | `DOCUMENTED_BUT_NOT_TESTED` | Requires `message` text; modes notify/steer/followup |
| Claw3D `agents.message` / `agents.handoff` | `VERIFIED` code seam | Resolves target session and sends formatted `chat.send`; not a durable queue |
| External A2A plugin | `DOCUMENTED_BUT_NOT_TESTED` + `BLOCKED_BY_OWNER_APPROVAL` | Plugin disabled; config/secrets/restart required |
| Strict schema-enforced zero-token A2A | `REQUIRES_CUSTOM_IMPLEMENTATION` | JSON in chat text is not schema-validated transport |

`sessions_send` selects by `sessionKey`, `label`, or `agentId`.
`mode: "notify"` queues context without starting a turn;
`steer` guides an active run; `followup` starts a separately
admitted turn. Cross-agent access is governed by
`tools.agentToAgent` and per-agent send exceptions.

A2A docs describe JSON-RPC `SendMessage`/`GetTask`, Agent Card at
`/.well-known/agent-card.json`, endpoint `/a2a/v1`, rate limit
default 30/min, task states working/completed/failed/rejected.
Unsupported: streaming/SSE, push notifications, cancellation,
listing, extended cards, multi-tenant routing, continuation via
`message.taskId`. A2A tasks are agent runs and consume model
tokens; `GetTask` polling is deterministic.

For zero-token structured A2A, implement deterministic message
exchange: internal HTTP, queue, files, or SQLite rows with JSON
schema validation, idempotency keys, and explicit result records.

### Sessions, memory, context

Session persistence is per-agent SQLite. Session keys look like
`agent:pop-amma:main`. Sessions expose token usage, model,
runtime, kind, and status. `sessions_history` provides bounded
cross-session recall with stripping/truncation.

Memory model:

- `USER.md`: stable user directives/preferences.
- `MEMORY.md`: curated long-term memory.
- `memory/YYYY-MM-DD.md`: daily notes indexed for search, not
  injected every turn.
- `DREAMS.md`: optional dreaming summaries.
- Transcripts persist in per-agent SQLite and remain source of
  truth for evidence.

FEWG memory config: `memory.search.*` unset; runtime defaults
apply. `memory-core` enabled; `active-memory` and `memory-wiki`
disabled. Live memory-index status was not fully verified because
`memory status --json` requires exclusive offline state ownership
while the gateway is running.

Compaction: FEWG `agents.defaults.compaction.mode = "safeguard"`.
Compaction changes what the model sees next turn; full history
stays on disk. Built-in compaction can invoke provider APIs and
cost tokens. Prompt caching is provider/OpenClaw-owned; usage
output showed cache reads. Context controls include isolated
sessions/subagents, cron `--light-context`, skill
`disable-model-invocation`, and explicit session keys.

Shared governed knowledge across departments is
`REQUIRES_CUSTOM_IMPLEMENTATION`. Use shared workspace paths,
`memory.search.extraPaths`, Memory Wiki, or a custom service with
explicit permissions. Do not load large historical datasets into
LLM context; store data in SQLite/Parquet and pass summaries,
windows, and evidence pointers.

Parquet: native OpenClaw Parquet store/export is `UNSUPPORTED`.
Parquet coexistence requires custom ETL/export from
SQLite/transcripts/usage JSON with schema/versioning and privacy
controls. Do not write Parquet back as runtime state.

## Skills and scripts

### Skill discovery and format

Live evidence: `skills check --agent pop-amma --json` returned 54
total skills, 18 eligible, 18 model-visible, 17 command-visible,
36 missing requirements. Missing examples prove gating by
binaries/env/OS/config.

Skill directory contains `SKILL.md` with YAML frontmatter +
Markdown body. Required: `name`, `description`. Optional:
`user-invocable`, `disable-model-invocation`,
`command-dispatch: tool`, `command-tool`, `command-arg-mode`,
`homepage`, and `metadata.openclaw` gating fields
(`requires.bins`, `requires.anyBins`, `requires.env`,
`requires.config`, `os`, `always`, `primaryEnv`, `skillKey`,
`install[]`).

Discovery precedence, highest first: `<workspace>/skills`,
`<workspace>/.agents/skills`, `~/.agents/skills`,
`<state-dir>/skills`, agent workshop skills, bundled/custodian,
`skills.load.extraDirs` + plugin skills. Per-agent allowlists:
missing `agents.list[].skills` = all allowed; `[]` = none; array
= allowlist. `agents.entries.*.skills` replaces, not merges.

Sharing: workspace skills are per-agent; project skills live in
`<workspace>/.agents/skills`; shared managed skills live in
`<state-dir>/skills`; extra dirs use `skills.load.extraDirs`.
FEWG has no seeded shared-skills directory yet.

### Script execution

There is no Claw3D script registry. Scripts run through OpenClaw
tools (`exec`/`process`) when tool policy permits, or through cron
command/script payloads. FEWG global profile is `minimal`;
pop-amma can run only allowlisted `df`. A script-capable agent
needs explicit `tools.alsoAllow: ["exec", ...]` plus narrow exec
approvals, or a deterministic worker/command payload.

Structured JSON I/O is a contract enforced by skill instructions
and script code; Claw3D does not validate arbitrary script JSON
schemas. Use JSON stdin/stdout or input/output files with explicit
schemas, timeouts, exit codes, and failure JSON.

Dependency installation: `skills.install` supports install kinds
such as `brew`, `node`, `go`, `uv`, `download` in Claw3D types,
but FEWG gateway binaries for those installers were not verified.
Prefer deterministic image/compose changes or vendored
dependency-free scripts for production.

Starter examples: `AGENT_STARTER_KIT/03-reusable-skill/source-check/`
and `04-python-skill-script/` were validated locally: JSON parses,
Python source-check returns HTTP 200 for `https://example.com`,
REST example returns structured JSON.

## Zero-token execution

Zero-token means no model call and no token usage for that
operation. Agent-invoked skills are not automatically zero-token:
the agent reads instructions, chooses tools, and consumes tokens.
pop-amma's current cron job is `agentTurn`; one successful run
recorded input 17,673, output 125, cache read 8,320, total 26,118
tokens.

| Requirement | Classification | Evidence |
| --- | --- | --- |
| Deterministic Python without LLM | `DOCUMENTED_BUT_NOT_TESTED` native FEWG; `VERIFIED` local pattern | Cron command payload docs say no model call; local Python proof output `modelCalls: 0`, `tokenUsage: 0` |
| Schedule scripts without model | `DOCUMENTED_BUT_NOT_TESTED` native; `VERIFIED` local gate pattern | `--command`, `--command-argv`, `--script`, `--trigger-script` in CLI help |
| Lobster workflows without model | `BLOCKED_BY_OWNER_APPROVAL` | Lobster plugin not found; install/allowlist required |
| Publish activity without model | `DOCUMENTED_BUT_NOT_TESTED` native delivery; `REQUIRES_CUSTOM_IMPLEMENTATION` rich office activity | Command/script delivery + run history exist; arbitrary Claw3D office publishing not verified |
| Update task status without model | `REQUIRES_CUSTOM_IMPLEMENTATION` generic task system | Cron run history exists; no generic zero-token task bus evidenced |
| A2A without natural-language chat | `REQUIRES_CUSTOM_IMPLEMENTATION` | A2A disabled/model-backed; Claw3D handoff is chat-based |
| Optional AI only when necessary | `DOCUMENTED_BUT_NOT_TESTED` native trigger flow; `VERIFIED` local rule pattern | Trigger `fire: false` skips payload/model; `fire: true` can run agentTurn |

Native zero-token paths:

- Cron command payload: `--command <shell>` or
  `--command-argv <json>` runs shell/process on gateway host, no
  model call.
- Cron script payload: `--script <file|->` runs headless code-mode
  script without a conversational agent turn. It is deterministic
  only if script/tool calls avoid LLM-backed tools.
- Condition triggers: `--trigger-script` returns
  `{ fire, message?, state? }`. `fire: false` skips payload and
  model call. State is capped at 16 KB; evaluation budget is 30s
  and up to 5 tool calls.
- Skill `command-dispatch: tool`: documented to bypass model for
  slash commands on channel messages. Claw3D/generic gateway turns
  may expand leading skill commands as model instructions, so do
  not rely on this inside FEWG office chat without a live test.
- `sessions_send mode: "notify"`: queues context without starting
  a turn; zero-token until target next turn adopts it.

Not zero-token: cron `--message` agentTurn, `--system-event`
(ordinary main-session turn), A2A `SendMessage`, subagent runs,
activity summary generation, and normal agent skill use.

Governance: command payloads are operator-admin automations and
bypass agent `tools.exec` policy. Script payloads/triggers run
unattended with the owning agent's full tool policy including
`exec` by default. Use narrow agent tool policies, dedicated
agents, `--tools` caps, and `cron.triggers.enabled: false` as a
hard stop if needed. Do not use forced runs for zero-token proof.

Local isolated proofs run during discovery:

| Proof | Output evidence |
| --- | --- |
| Deterministic Python task | `status ok`, count 4, sum 100, average 25.0, `modelCalls: 0`, `tokenUsage: 0` |
| Scheduler gate | unchanged `fire: false`, changed `fire: true`, both `modelCalls: 0`, `tokenUsage: 0` |
| Activity log | JSONL `task.started/progress/done`, each `modelCalls: 0`, `tokenUsage: 0` |
| Task status | `pending -> running -> done`, history with `modelCalls: 0`, `tokenUsage: 0` |
| Structured A2A validation | valid JSON, `naturalLanguageConversation: false`, `modelCalls: 0`, `tokenUsage: 0` |
| Optional AI trigger | disk 21% record only; 85% warning; 91% enqueue agent turn; decisions local with zero model calls |

To upgrade native command/script payloads to `VERIFIED`, run an
isolated OpenClaw dev gateway/profile, create a command job, run it
due, and verify run history has no model/provider/usage fields and
no new token-bearing session. That test requires owner approval
because it mutates automation state.

## Shared model gateway and budgets

The shared model gateway is the OpenClaw Gateway process. Agents,
sessions, cron, subagents, and Control UI resolve models/auth
through it. There is no separate LiteLLM-style gateway configured.

| Item | Verified / documented state |
| --- | --- |
| Provider plugins enabled | `codex`, `openai` |
| Models | `openai/gpt-6-astra` default; `openai/gpt-6-luna`; `openai/gpt-5-mini` configured |
| Context | astra/luna contextWindow 1,050,000; contextTokens 272,000 in models list |
| Per-agent selection | `agents.entries.<id>.model.primary/fallbacks`; cron `--model`, `--fallbacks`, optional `@<profileId>` |
| Auth | ChatGPT Plus OAuth profile ready; parent context recorded expiry 2026-12-14; re-login is owner-approved device-code action |
| Usage | `gateway usage-cost --all-agents --days 7 --json`; 2026-12-05 totalTokens 112,586, cacheRead 52,224 |
| Rate limits | Provider cooldown/failover supported; A2A `rateLimitPerMinute`; cron provider backoff; no generic model RPM/TPM limiter found |
| Concurrency | Agent/session/subagent/cron lanes bound model calls indirectly; no per-provider max concurrent model-call config verified |
| Hard budgets | `UNSUPPORTED` natively; `REQUIRES_CUSTOM_IMPLEMENTATION` |

Do not depend on automatic account rotation, quota bypass, or
unauthorized authentication mechanisms. Do not introduce paid API
dependencies without explicit approval. Budget enforcement design:
meter from `gateway usage-cost`/session logs, enforce in a
deterministic router/worker before enqueueing agent turns, and use
provider-side limits where available. Studio analytics budgets are
alerts, not hard provider caps.

Model failover reasons include `rate_limit`, `overloaded`,
`billing`, `auth`, `model_not_found`. Structured
`model_fallback_decision` logs include fallback step fields.

## External integrations

| Pattern | Classification | FEWG status |
| --- | --- | --- |
| OpenClaw gateway WebSocket | `VERIFIED` | Browser → Studio proxy → `ws://fewg-openclaw:18789` |
| REST via scripts/exec | `DOCUMENTED_BUT_NOT_TESTED` | Python/Node/curl possible when tools granted; outbound not tested in discovery |
| MCP stdio/HTTP | `DOCUMENTED_BUT_NOT_TESTED` | Platform supports add/probe/tool filters; FEWG `mcp list` is `{}` |
| Custom HTTP runtime | `DOCUMENTED_BUT_NOT_TESTED` | Claw3D seam: `GET /health`, `/state`, `/registry`, `POST /v1/chat/completions`; config RPC unsupported |
| Remote office presence | `DOCUMENTED_BUT_NOT_TESTED` | Beta read-only presence + plain-text message/handoff |
| Generic inbound webhooks | `REQUIRES_CUSTOM_IMPLEMENTATION` | Cron outbound `--webhook` exists; generic inbound receiver not verified |
| Databases/caches/queues | `REQUIRES_CUSTOM_IMPLEMENTATION` | Native store is SQLite; no DB/cache/queue service in FEWG compose |
| Persistent workers | `REQUIRES_CUSTOM_IMPLEMENTATION` | Use compose service/systemd timer/durable process with supervision |

MCP CLI: `mcp add/list/show/set/unset/tools/probe/doctor/login/logout/reload/serve/status/configure`.
Config root `mcp.servers`. Stdio supports command/arg/cwd/env;
HTTP supports URL, streamable-http/SSE, headers, OAuth, mTLS.
Tool filtering uses include/exclude. Script payloads can call MCP
only when `toolsAllow` names the server with exact tool or
server-scoped glob.

Secret handling: provider auth profiles, env vars,
`models.providers.*.apiKey`, plugin config,
`skills.entries.<name>.apiKey/env`, MCP env/header, cron
`--command-env`. Values stay in VM/env/secret files. Token
rotation surfaces: `models auth login/logout/order`, MCP
login/logout/reload, A2A rotate env + restart.

### Dhan market-data design

No Dhan footprint was found on the FEWG VM: no process, container,
systemd unit, env key name, or filename matched in searched FEWG
paths. Account-wide Dhan limits remain
`BLOCKED_BY_OWNER_APPROVAL` because credentials/account terms were
not inspected.

Recommended topology: one `fewg-market-data` container owns Dhan
credentials and the upstream WebSocket. Departments consume
normalized internal REST/SSE endpoints with scoped read-only
tokens. Agents never receive Dhan credentials and never open their
own Dhan sockets.

| Requirement | Classification | Design |
| --- | --- | --- |
| Persistent WebSocket | `REQUIRES_CUSTOM_IMPLEMENTATION` | Long-lived market-data service with `restart: unless-stopped` |
| Internal REST | `VERIFIED` pattern | Docker DNS internal services without host ports |
| Event subscriptions | `REQUIRES_CUSTOM_IMPLEMENTATION` | Service fan-out via REST polling, SSE/WebSocket, or queue if measured |
| Connection limits | `BLOCKED_BY_OWNER_APPROVAL` | Assume one upstream connection per credential/account until owner confirms |
| Credential isolation | `VERIFIED` pattern | Secret readable only by market-data service |
| Shared cache | `REQUIRES_CUSTOM_IMPLEMENTATION` | In-process cache + SQLite/Parquet snapshots first |
| Internal auth | `REQUIRES_CUSTOM_IMPLEMENTATION` | Per-department bearer tokens or mTLS after review |
| Persistence | `REQUIRES_CUSTOM_IMPLEMENTATION` | `fewg-market-data-data` volume, retention by date |
| Reconnect/health | `REQUIRES_CUSTOM_IMPLEMENTATION` | Healthcheck, heartbeat file, last-tick age, backoff |

## Scheduling and orchestration

Live cron: enabled true, triggersEnabled true, SQLite store
`/home/node/.openclaw/state/openclaw.sqlite`, jobs 4. Enabled job:
`pop-amma daily disk check`, id
`b2cb7b60-56c1-43fd-b4e6-51ed902463db`, `0 9 * * * @ Asia/Kolkata`,
isolated, model Luna, last status `ok (not delivered)`. Delivery
shows announce -> last with no route; reports land in
session/office, no external channel.

Payload kinds: system event, agent message, command, script.
Scheduling options include `--at`, `--every`, `--cron`, `--tz`,
`--stagger`, `--exact`, active hours, `--idle-only`, session
targets, `--model`, `--fallbacks`, `--thinking`, `--tools`,
`--light-context`, timeouts, output caps, `--webhook`,
`--announce`, stream/trigger/pacing options.

Scheduler behavior: definitions/state/history persist in SQLite;
overdue agent jobs are rescheduled on startup rather than replayed
immediately; up to 8 jobs run at once, extra slots to 16 if at
least 1 GiB memory free; provider rate limit/overload can pause
extra runs. Timeouts: per-job `--timeout-seconds`; isolated agent
jobs bounded by 60-minute scheduler watchdog; command jobs default
10 minutes; script payloads default 5 minutes.

Orchestration verdict: OpenClaw natively supports supervisor-worker
via configured agents + `sessions_spawn`/`sessions_yield`/
`subagents`, cross-session messaging, cron, queues,
retries/cooldowns, and result announce. It does not provide a
strict BPMN/DAG engine with typed state transitions. Use Lobster
after approval for typed pipelines/approvals or a custom
deterministic service for strict workflows.

## Resource capacity

See `INFRA_RESOURCE_REPORT.md` for full measurements. Summary:
Strike Pickers proposed 512 MiB/0.5 CPU market-data + 1 GiB/1 CPU
strike-engine fits by configured limits. New totals would be
4.875 GiB RAM and 4.75 CPU on a 15 GiB / 6 vCPU VM. RAM headroom
is comfortable; CPU is the constraint because OpenClaw already
bursts near its 1.5 CPU cap and one snapshot showed 1.679 GiB
(83.94% of its memory limit). Add per-department admission control
before adding several departments.

## CI/CD readiness

See `CICD_INTEGRATION_GUIDE.md`. Summary: PR CI runs on hosted
runners; self-hosted `fewg-prod` runs only trusted main/dispatch
deploys. Images are tagged by commit SHA and deployed by SHA.
Production environment approval remains required; Muse has
standing approval to approve FEWG production deployments. Rollback
by previous SHA is verified as a workflow and was drilled.
Department deploys need separate compose projects, env dirs,
volumes, workflows, and concurrency groups.

## Observability

Existing lightweight observability: Docker healthchecks, `docker
ps/stats/logs`, FEWG monitor timer every 5 minutes, backup timer,
smoke tests, `verify_platform.sh`, OpenClaw `agents list`, `cron
status/list/runs`, `sessions`, `gateway usage-cost`, Claw3D agent
status and usage analytics.

Gaps requiring custom implementation: script duration metrics,
central API rate-limit metrics, department data freshness,
durable task history, hard budget enforcement, and rich zero-token
office activity publishing. Recommendation: extend the monitor to
append JSON lines with container health, restart counts,
per-container CPU/mem, disk%, backup age, gateway settings
validity, cron next/last status, token usage, and department
heartbeat ages. Do not add Prometheus/Grafana/Elasticsearch unless
a measured alerting gap remains.

## Failure recovery

See `FAILURE_RECOVERY_RUNBOOK.md`. Backups: daily timer 02:30 IST,
pre-deploy backups, keep newest 7, backup dir mode 700, tarballs
chmod 600. Contents include OpenClaw/Claw3D/Caddy volumes plus env
tarball. Off-VM backup copy is currently `UNSUPPORTED`; VM loss
would lose local backups unless the owner adds encrypted offsite
copy. Department services must recover independently by restarting
only their compose project/service.

## Capability classification matrix

| Capability | Classification | Evidence |
| --- | --- | --- |
| Multi-agent roster | `VERIFIED` | `agents list --json` |
| Dynamic agent registration | `DOCUMENTED_BUT_NOT_TESTED` | Hot-reload docs; no create in read-only discovery |
| GitOps agent registration | `VERIFIED` | FEWG seed/deploy pattern |
| Per-agent model selection | `VERIFIED` | agents/models list |
| Per-agent skill allowlist | `VERIFIED` | skills check + config keys |
| Skills discovery/gating | `VERIFIED` | 54 total, 18 eligible for pop-amma |
| Script execution via agent | `DOCUMENTED_BUT_NOT_TESTED` for new scripts | exec/tool policy + starter validation |
| Cron agentTurn | `VERIFIED` | pop-amma daily disk check |
| Cron command payload | `DOCUMENTED_BUT_NOT_TESTED` | Payload docs + CLI help |
| Cron script payload | `DOCUMENTED_BUT_NOT_TESTED` | Payload docs + CLI help |
| Cron systemEvent zero-token | `UNSUPPORTED` as zero-token | Ordinary main-session turn |
| Subagents | `DOCUMENTED_BUT_NOT_TESTED` | Docs; not granted to pop-amma |
| Internal A2A sessions_send | `DOCUMENTED_BUT_NOT_TESTED` | Session tool docs |
| External A2A | `BLOCKED_BY_OWNER_APPROVAL` | Plugin disabled; secrets/restart required |
| MCP platform | `DOCUMENTED_BUT_NOT_TESTED` | CLI/docs; FEWG list `{}` |
| Lobster | `BLOCKED_BY_OWNER_APPROVAL` | Plugin not found |
| Hard token budgets | `UNSUPPORTED` natively | No enforceable budget key found |
| Token usage reporting | `VERIFIED` | sessions + `gateway usage-cost` |
| Sandbox | `DOCUMENTED_BUT_NOT_TESTED`; currently off | `sandbox explain` mode off |
| Exec approvals | `VERIFIED` | pop-amma df allowlist |
| Generic webhooks inbound | `REQUIRES_CUSTOM_IMPLEMENTATION` | No generic receiver verified |
| Databases/caches/queues | `REQUIRES_CUSTOM_IMPLEMENTATION` | SQLite native; no external service |
| Parquet native | `UNSUPPORTED` | Only file-type detection found |
| Shared governed knowledge | `REQUIRES_CUSTOM_IMPLEMENTATION` | Workspaces isolated; Memory Wiki disabled |
| Dhan existing connections on FEWG VM | `VERIFIED` none found | Process/container/unit/env/file searches |
| Central Dhan service | `REQUIRES_CUSTOM_IMPLEMENTATION` | Dedicated service required |
| Dhan account limits | `BLOCKED_BY_OWNER_APPROVAL` | Credentials/terms not inspected |
| Strike Pickers resource fit by limits | `VERIFIED` arithmetic | 4.875 GiB / 4.75 CPU projected limits |
| Strike Pickers workload fit | `DOCUMENTED_BUT_NOT_TESTED` | Actual service CPU/RAM not measured |
| Off-VM DR | `UNSUPPORTED` currently | Backups local to VM |
| Human photo avatar | `REQUIRES_CUSTOM_IMPLEMENTATION` | Avatar profile has no face image field; 3D uses generated texture |

## Unresolved constraints and owner decisions

| Item | Status |
| --- | --- |
| PR #14 company deploy final smoke/office verification | In progress at handover generation; recheck deployed image = merge SHA |
| `skill-installer-1796475360899` origin/purpose | Not verified; do not rely on it |
| Prabhu/Gopi Google sign-ins | Not yet proven |
| Non-allowlisted Google rejection | Not yet tested |
| Old Google secret `****Z9Iy` deletion | Pending owner/console action |
| SSH hardening | Pending owner decision; password SSH + root password login still enabled at last check |
| VisiHost password rotation | Owner action; never paste passwords in chat |
| Second fewg-ai org owner | Owner decision pending |
| Muse GitHub App on fewg-ai | Not installed; SSH route works |
| Lobster install/enable | Owner approval required |
| A2A enablement | Owner approval + secrets + restart required |
| Isolated zero-token gateway proof | Owner approval required to mutate automation state |
| Memory index live status | Requires approved maintenance/offline check |
| Boot persistence by actual VM reboot | Not tested; do not reboot prod without approval |
| Off-VM encrypted backups | Owner decision required |

## Commands Opus should use first

```bash
ssh fewg-vm
docker ps --format '{{.Names}} | {{.Image}} | {{.Status}}'
docker compose --project-name fewg-claw3d -f /opt/fewg/claw3d/compose.yml ps
/opt/fewg/claw3d/scripts/smoke-test.sh
./verify_platform.sh
docker exec fewg-openclaw node openclaw.mjs agents list --json
docker exec fewg-openclaw node openclaw.mjs cron status
docker exec fewg-openclaw node openclaw.mjs cron list --all --json
docker exec fewg-openclaw node openclaw.mjs skills check --agent pop-amma --json
docker exec fewg-openclaw node openclaw.mjs mcp list --json
docker exec fewg-openclaw node openclaw.mjs plugins inspect lobster
docker exec fewg-openclaw node openclaw.mjs gateway usage-cost --all-agents --days 7 --json
```

Do not run `doctor --fix`, create agents, create cron jobs, install
plugins, enable A2A/Lobster, or change config on production without
owner approval and a reviewed PR/deploy path.
