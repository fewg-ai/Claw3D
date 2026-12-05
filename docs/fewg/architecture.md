# FEWG Claw3D — Architecture

Base platform only: no department agents or business logic.

## Components

| Container | Image | Role |
| --- | --- | --- |
| `fewg-reverse-proxy` | `caddy:2.11.2-alpine` | TLS (Let's Encrypt), HTTP→HTTPS, Google-auth gate, routing |
| `fewg-oauth2-proxy` | `quay.io/oauth2-proxy/oauth2-proxy:v7.13.0` | Google OIDC, exact email allowlist, session cookies |
| `fewg-claw3d` | `ghcr.io/fewg-ai/claw3d:<commit-sha>` | Claw3D Studio (Next.js + gateway WebSocket proxy) |
| `fewg-openclaw` | `ghcr.io/openclaw/openclaw:2026.12.2` | OpenClaw gateway runtime |

All four run on the dedicated Docker network `fewg-claw3d-network`.
Only the reverse proxy publishes host ports (80, 443). Claw3D (3000),
OpenClaw (18789) and oauth2-proxy (4180) are internal-only.

## Request flow

```text
Browser ──HTTPS──> Caddy ──forward_auth──> oauth2-proxy ──> Google OIDC
                     │  (authenticated + allowlisted only)
                     └──> Claw3D Studio ──ws://fewg-openclaw:18789──> OpenClaw
```

- Caddy terminates TLS and asks oauth2-proxy to authenticate every
  application request, including WebSocket upgrades.
- After authentication, Caddy injects the `studio_access` cookie
  upstream so Claw3D's own `STUDIO_ACCESS_TOKEN` gate passes. The
  token never reaches the browser.
- Claw3D's server-side gateway proxy injects the OpenClaw gateway
  token into connect frames. Gateway tokens never cross the browser
  API boundary (upstream `/api/studio` omits them by design).
- The gateway host allowlists (`UPSTREAM_ALLOWLIST`,
  `CUSTOM_RUNTIME_ALLOWLIST`) contain only `fewg-openclaw`.

## Persistence

| Volume | Contents |
| --- | --- |
| `fewg-claw3d-claw3d-data` | Studio settings (`/data/openclaw/claw3d/settings.json`) |
| `fewg-claw3d-openclaw-config` | OpenClaw config + state (`/home/node/.openclaw`) |
| `fewg-claw3d-openclaw-workspace` | Agent workspace |
| `fewg-claw3d-caddy-data` | TLS certificates and ACME state |
| `fewg-claw3d-caddy-config` | Caddy runtime config |

Deployment files and VM-only secrets live in `/opt/fewg/claw3d/`
(`.env` and `secrets/` are mode 600, never committed).

## Idle token policy

Target idle LLM consumption is zero:

- No model provider is configured in this phase.
- `agents.defaults.heartbeat.every` is `0m` (no periodic agent turns).
- `tools.profile` is `minimal` (session status only; no shell,
  filesystem, browser or messaging tools).
- Health checks, monitoring and backups are deterministic scripts.

## Repository layout

Upstream application code is untouched. FEWG additions:

```text
deployment/fewg/          Compose, Caddyfile, scripts, FEWG Dockerfile
docs/fewg/                this documentation set
.github/workflows/        fewg-ci.yml, fewg-deploy.yml, fewg-rollback.yml
```

The FEWG Dockerfile mirrors upstream with two runtime fixes (TypeScript
available to load `next.config.ts`; non-root `/data`). See the file
header for details.
