# FEWG CI/CD Integration Guide

Evidence date: 2026-12-05. This guide describes the actual FEWG
deployment infrastructure Opus must target.

## Current repositories and runner

| Item | Value |
| --- | --- |
| Platform repo | `fewg-ai/Claw3D` |
| Infra repo | `fewg-ai/infra` |
| Upstream | `iamlukethedev/Claw3D` at `51337f7f250459af61a7cf92b7b0015d59faed5c` |
| Runner | `fewg-vm-1` on `fewg.publicvm.com` |
| Runner labels | `[self-hosted, linux, x64, fewg-prod]` |
| Runner group | `fewg-prod`, selected repos `fewg-ai/infra` + `fewg-ai/Claw3D` |
| Production environment | `production`, reviewer `sanjaiAI`, deployment branches `main` only |
| Standing approval | Muse approves FEWG production deployments; gate remains and approval is revocable |
| GHCR | `ghcr.io/fewg-ai/claw3d:<commit-sha>` and `:main`; package private |

## Claw3D pipeline

1. PR to `main` runs FEWG CI on hosted runners.
   - `Validate deployment config`: yamllint, shellcheck, compose
     config, no-secrets checks.
   - `Build and scan image`: Docker build with
     `deployment/fewg/Dockerfile.fewg`, Trivy scan, GHCR push on
     main.
   - Upstream tests/typecheck/lint may run, but required production
     checks are Validate + Build/scan.
2. Merge to `main` triggers FEWG Deploy by `workflow_run` after CI
   success, or manual dispatch.
3. Deploy job runs on `[self-hosted, linux, x64, fewg-prod]`,
   environment `production`, concurrency `fewg-prod-deploy`,
   hostname guard `fewg.publicvm.com`.
4. `deployment/fewg/scripts/deploy.sh` syncs the package to
   `/opt/fewg/claw3d`, preserves secrets/backups/history, seeds
   OpenClaw and Claw3D, starts Compose, ensures cron, records
   `history.log`.
5. `deployment/fewg/scripts/smoke-test.sh` verifies containers,
   Studio health, gateway WebSocket, HTTPS, unauthenticated blocks,
   internal ports, heartbeat/tools profile, trusted-proxy, and the
   Fewg company check after PR #14.
6. Rollback uses `fewg-rollback` dispatch with a previous SHA and
   `DEPLOY_MODE=rollback`; rollback drill completed successfully.

## Department deployment isolation

Recommended pattern for Strike Pickers and future departments:

| Concern | Recommendation |
| --- | --- |
| Repo | Department service repo or `fewg-ai/<dept>-services`; platform changes stay in `fewg-ai/Claw3D` |
| CI | Hosted runners for PR build/test/scan; no untrusted PR on `fewg-prod` |
| Image | `ghcr.io/fewg-ai/<dept>-<service>:<commit-sha>`; deploy by SHA, not floating tag |
| Deploy job | Self-hosted `fewg-prod`, separate concurrency group per department, production environment approval |
| Compose | Separate compose project `fewg-<dept>` or platform compose profile after review; internal-only services |
| Network | Join `fewg-claw3d-network` only when the service must talk to platform/shared services; otherwise department-private network |
| Secrets | GitHub environment secrets or VM secret files by name; never in image layers |
| Health | Container healthcheck + department smoke script + `verify_platform.sh` |
| Rollback | Previous SHA image + volume snapshot/backup reference; department rollback must not restart the whole platform |
| Agent registration | GitOps seed in platform repo for durable agents; department repo supplies service images and agent specs |

## Reusable workflow template

This template is compatible with the FEWG runner and approval model.
Replace `<dept>`, `<service>`, and paths. Keep PR jobs on hosted
runners; only the deploy job uses `fewg-prod`.

```yaml
name: FEWG <dept> service

on:
  pull_request:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read
  packages: write

concurrency:
  group: fewg-<dept>-<service>-${{ github.ref }}
  cancel-in-progress: false

jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - name: Validate compose
        run: docker compose -f deploy/compose.yml config --quiet
      - name: Shellcheck
        run: shellcheck deploy/*.sh

  build:
    needs: validate
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - uses: docker/build-push-action@v6
        with:
          context: .
          push: ${{ github.event_name != 'pull_request' }}
          tags: ghcr.io/fewg-ai/<dept>-<service>:${{ github.sha }}

  deploy:
    needs: build
    if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main'
    runs-on: [self-hosted, linux, x64, fewg-prod]
    environment: production
    concurrency:
      group: fewg-<dept>-prod-deploy
      cancel-in-progress: false
    steps:
      - uses: actions/checkout@v7
      - name: Hostname guard
        run: test "$(hostname -f)" = "fewg.publicvm.com"
      - name: Deploy by SHA
        env:
          IMAGE_TAG: ${{ github.sha }}
        run: ./deploy/deploy.sh
      - name: Smoke test
        run: ./deploy/smoke-test.sh
```

## Secret provisioning

| Secret name | Location | Purpose |
| --- | --- | --- |
| `FEWG_ALLOWED_EMAILS` | GitHub `production` environment | Google allowlist for oauth2-proxy |
| `OAUTH2_PROXY_CLIENT_ID` | VM `/opt/fewg/claw3d/secrets/google-oauth.env` merged into `.env` | Google OAuth client ID |
| `OAUTH2_PROXY_CLIENT_SECRET` | VM secret file only | Google OAuth client secret |
| `OAUTH2_PROXY_COOKIE_SECRET` | VM `.env` generated once | oauth2-proxy cookie encryption |
| `STUDIO_ACCESS_TOKEN` | VM `.env` generated once | Studio access cookie after Google auth |
| `OPENCLAW_GATEWAY_PASSWORD` | VM `.env` / gateway fallback | Local gateway fallback; do not combine with gateway token env |
| Department service tokens | GitHub environment or VM `secrets/<dept>/` | Internal API auth; one token per department/service |

Never commit secret values. CI must fail on secret-looking literals
in tracked files.
