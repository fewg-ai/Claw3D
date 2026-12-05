# FEWG Security and Permissions

Evidence date: 2026-12-05. This document records security controls
and permission boundaries for Opus. It contains credential names and
locations only, never credential values.

## Authentication and access

| Control | Status | Evidence |
| --- | --- | --- |
| Public entry | VERIFIED | Only Caddy publishes 80/443 TCP and 443 UDP; Claw3D 3000, oauth2-proxy 4180, OpenClaw 18789 are internal |
| TLS | VERIFIED | Let's Encrypt cert for `fewg.publicvm.com`, valid 2026-12-05 to 2027-03-05; HTTP 308 to HTTPS |
| Google gate | VERIFIED for 2 accounts | Unauthenticated `/` 302 to Google sign-in; `virtualsanjai@gmail.com` and `nvksathriyan@gmail.com` sign-ins proven |
| Google gate remaining proof | DOCUMENTED_BUT_NOT_TESTED | `prabhus.8990@gmail.com`, `gopimuthukumar@gmail.com`, and non-allowlisted rejection not yet proven |
| Allowlist storage | VERIFIED | GitHub production secret `FEWG_ALLOWED_EMAILS`; VM file `/opt/fewg/claw3d/secrets/authenticated-emails.txt` mode 644; emails are not in Git |
| OAuth secret storage | VERIFIED | VM files `/opt/fewg/claw3d/.env` and `/opt/fewg/claw3d/secrets/google-oauth.env`; deploy merges as data and validates the Google client-secret shape after PR #12 |
| Old Google secret cleanup | BLOCKED_BY_OWNER_APPROVAL | Old secret `****Z9Iy` should be disabled/deleted now that `****DjUW` is verified; console action pending |

Google auth is a hard gate. Do not add a bypass route, basic-auth
fallback, public tunnel, or direct Claw3D/OpenClaw port exposure.

## Trusted-proxy identity

| Setting | Value |
| --- | --- |
| Caddy auth | `forward_auth` to oauth2-proxy; copies `X-Auth-Request-User` and `X-Auth-Request-Email` |
| Studio proxy | Forwards `x-auth-request-email`, forwarded client address, `x-forwarded-proto: https`, `x-forwarded-host: fewg.publicvm.com` |
| OpenClaw auth mode | `trusted-proxy` |
| Trusted proxies | `172.18.0.0/16` |
| User header | `x-auth-request-email` |
| Identity scopes | Operator scopes granted per allowlisted email in gateway config |
| Local fallback | `OPENCLAW_GATEWAY_PASSWORD` / gateway password fallback only |
| Forbidden env | Do not set `OPENCLAW_GATEWAY_TOKEN` on the gateway service with password fallback; token/password are mutually exclusive |

## Container hardening

| Control | Status |
| --- | --- |
| Privileged containers | None; `privileged=false` verified |
| Capabilities | `cap_drop: ["ALL"]`; Caddy additionally `CAP_NET_BIND_SERVICE` |
| No new privileges | `no-new-privileges:true` on FEWG services |
| Docker socket | Not mounted into FEWG app containers |
| Resource limits | Claw3D 1 GiB/1 CPU; OpenClaw 2 GiB/1.5 CPU; Caddy 256 MiB/0.5 CPU; oauth2-proxy 128 MiB/0.25 CPU |
| Log rotation | `json-file`, `max-size: 10m`, `max-file: 3` |
| Restart policy | `unless-stopped` |

Department services must follow the same pattern: internal-only by
default, no Docker socket, no privileged mode, explicit resource
limits, log rotation, healthcheck, and a named volume for state.

## Agent permissions

FEWG base tool profile is `minimal`. Per-agent access is widened
only with explicit `tools.alsoAllow`, `tools.allow`, `tools.deny`,
sandbox settings, and exec approvals.

| Agent | Current permission shape |
| --- | --- |
| `main` | Default office agent; model `openai/gpt-6-astra`; no broad shell grant in FEWG seed |
| `pop-amma` | `alsoAllow: ["exec", "session_status"]`; exec `{host: gateway, security: allowlist, ask: on-miss}`; approvals allow `df *` / `df` only |

Rules for new agents:

- Start with no shell access.
- Add `exec` only for a named script or command family.
- Prefer exact script patterns over broad `group:runtime`.
- Keep `ask: "on-miss"` for shell-capable agents unless a reviewed
  deterministic worker replaces the agent turn.
- Do not put required behavior in `TOOLS.md` or `HEARTBEAT.md`.
- Treat Company Builder bootstrap as destructive; FEWG GitOps seed
  is the production provisioning path.

## Department isolation conventions

| Area | Convention |
| --- | --- |
| Agent ID | `<dept>-<role>` lowercase slug, e.g. `strike-picker`, `risk-monitor`; platform agents keep short names (`main`, `pop-amma`) |
| Workspace | `/home/node/.openclaw/workspace-<agent-id>` |
| Agent dir | `/home/node/.openclaw/agents/<agent-id>/agent` |
| Skills | Workspace skills under `<workspace>/skills/<skillKey>`; shared skills use a reviewed shared directory with department prefix in `skillKey`, e.g. `market-data-read` |
| Services | `fewg-<dept>-<service>` container names; one compose project per department or one platform compose with department profiles after review |
| Network | Shared `fewg-claw3d-network` for platform-adjacent services; department-private network when a service must not reach other departments |
| Service discovery | Docker DNS service names on the shared network; no host port publishing for internal services |
| Storage | Named external volumes `fewg-<dept>-<purpose>`; datasets in department volumes, not agent prompts |
| Config | Department config in its repo/package; platform config in `fewg-ai/Claw3D` deployment package |
| Secrets | VM `.env`/`secrets/` or GitHub environment secrets by name; never in Git, prompts, workspace files, or chat |
| Permissions | Google allowlist for humans; per-agent tool/skill allowlists; per-service tokens for internal APIs |

## Dhan credential isolation

No Dhan footprint was found on the FEWG VM during discovery: no
Dhan process, container/image, systemd unit, env key name, or
filename matched in the searched FEWG paths, and the only established
outbound 443 at check time was the GitHub runner connection. That
verifies the FEWG VM only; account-wide Dhan connection limits on
other machines remain owner-confirmation items.

Future Dhan access should be centralized in one market-data service:

- Dhan credentials live only in that service's secret path.
- Departments call the market-data service over internal REST or
  subscriptions; they do not receive Dhan credentials.
- Internal API requires a service token per department or mTLS after
  review; tokens are named per department for revocation.
- The market-data service owns reconnect/backoff, rate-limit
  handling, tick freshness, cache, and audit logs.
- Outbound network access is limited to the market-data service;
  department workers should not open independent Dhan WebSockets.

## CI/CD security

- Production runner labels: `[self-hosted, linux, x64, fewg-prod]`.
- Runner group `fewg-prod` is restricted to selected FEWG repos.
- Untrusted PRs must not run on the production runner; use hosted
  runners for PR validation and reserve self-hosted for trusted
  deploy jobs.
- `main` requires PR and required checks `Validate deployment config`
  and `Build and scan image` for Claw3D.
- Production environment requires reviewer `sanjaiAI`; Muse has
  standing approval to approve FEWG production deployments.
- GHCR package `fewg-ai/claw3d` is private; Actions pulls with
  `GITHUB_TOKEN`.
- Runner user has passwordless sudo for Ansible/deploy work, so
  merge access to deployable `main` is effectively VM-root
  equivalent. Protect `main` accordingly.

## Open security actions

| Action | Owner | Status |
| --- | --- | --- |
| Disable/delete old Google OAuth secret `****Z9Iy` | Owner/Muse with console access | Pending |
| Prove Prabhu/Gopi sign-ins and non-allowlisted rejection | Owner + account holders | Pending |
| SSH hardening: key-only auth, root key-only | Owner decision | Pending since 2026-12-05 |
| Rotate VisiHost panel/root passwords from provisioning email | Owner | Pending; never paste passwords in chat |
| Add second fewg-ai org owner | Owner decision | Pending |
| Install Muse GitHub App on fewg-ai | Owner decision | Pending; SSH route works without it |
