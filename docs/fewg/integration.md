# FEWG Claw3D — Integration

How future FEWG phases connect to this base platform without
weakening it.

## Adding a model provider (later phase)

Model onboarding is intentionally out of scope for the base
deployment. When approved:

1. Store provider credentials only on the VM (OpenClaw auth profiles
   in the `openclaw-config` volume, or env refs in `.env`).
2. Set `agents.defaults.model.primary` via `openclaw config set`
   inside the gateway container, or extend `seed-config.mjs` in a PR.
3. Keep heartbeat at `0m` unless a phase explicitly budgets tokens.
4. Grant tools per agent (`agents.list[].tools`), never by widening
   the global `tools.profile` from `minimal` without review.

The platform stays reachable with no provider configured; chat
simply has no model to answer with.

## Adding agents (later phases)

- Register agents through OpenClaw's supported mechanisms
  (`openclaw agents add`, config `agents.list[]`), one trust
  boundary per agent.
- Agent source and instructions belong in version control; runtime
  state stays in the workspace volume.
- Claw3D visualizes whatever the gateway reports — no Claw3D code
  changes are needed for new agents.

## Office / organization naming

The office name shown by Claw3D comes from gateway/agent identity
data, not from a build-time brand. Set the default agent identity
name to `FEWG` during agent onboarding. Do not fork upstream UI
code for branding.

## Network rules for new services

- Join `fewg-claw3d-network` only if the service must talk to
  Claw3D/OpenClaw; otherwise use its own network.
- Never publish OpenClaw (18789), Claw3D (3000) or oauth2-proxy
  (4180) host ports. Public entry stays Caddy 80/443.
- New public routes go through Caddy `forward_auth` unless a
  reviewed exception is documented here.
- Gateway host allowlists (`UPSTREAM_ALLOWLIST`,
  `CUSTOM_RUNTIME_ALLOWLIST`) change only by PR with justification.

## CI/CD contract

- `main` is protected: changes land by PR with FEWG CI green.
- Production deploys run only from `main` through the `production`
  environment (reviewer approval) on runner group `fewg-prod`.
- Untrusted fork PRs never run on the self-hosted runner: FEWG CI
  uses hosted runners; deploy/rollback are `main`-only and
  manually dispatched.
