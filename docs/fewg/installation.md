# FEWG Claw3D — Installation

Production installation is performed only through GitHub Actions.
Manual `docker compose up` on the VM is for emergency diagnosis, not
the deployment path.

## Prerequisites (already in place)

- VM `fewgvm` (`fewg.publicvm.com` → 109.122.43.137), Ubuntu 26.04,
  Docker Engine + Compose (installed by the fewg-ai/infra GitOps repo).
- Org self-hosted runner `fewg-vm-1` in runner group `fewg-prod`,
  authorized for `fewg-ai/infra` and `fewg-ai/Claw3D`.
  Verified labels: `[self-hosted, linux, x64, fewg-prod]`.
- DNS A record for `fewg.publicvm.com`; ports 80/443 reach the VM.

## First deployment

1. Merge the FEWG deployment change to `main`. FEWG CI validates
   config, runs upstream tests, builds and scans the image, and on
   `main` pushes `ghcr.io/fewg-ai/claw3d:<sha>` + `:main`.
2. Create the Google OAuth client and place
   `/opt/fewg/claw3d/secrets/google-oauth.env` on the VM
   (see authentication.md).
3. Run **FEWG Deploy** (Actions → FEWG Deploy → Run workflow), or
   merge a `deployment/fewg/**` change. Approve the `production`
   environment deployment when prompted.
4. The deploy job syncs files to `/opt/fewg/claw3d/`, generates
   VM-only tokens on first run, seeds gateway + Studio config,
   starts containers, waits for health, installs monitor/backup
   timers, and runs smoke tests.
5. Open https://fewg.publicvm.com and sign in with an allowlisted
   Google account. The Claw3D office should load and show the
   gateway connected.

## Upstream synchronization

This repository is a genuine fork of `iamlukethedev/Claw3D`
(MIT license and history preserved). To sync:

1. Fetch upstream (`git remote add upstream https://github.com/iamlukethedev/Claw3D.git`
   once; the fork's upstream remote is configured by GitHub).
2. Open a PR from a `sync/upstream-<date>` branch merging
   `upstream/main` into `main`. FEWG files live under
   `deployment/fewg/`, `docs/fewg/` and `fewg-*.yml` workflows, so
   conflicts should be rare.
3. Let FEWG CI build/scan the merged tree, review, merge, then
   deploy the new SHA. Roll back with FEWG Rollback if needed.

The upstream `Docker Publish` workflow is disabled in this fork;
FEWG CI publishes the production image instead.
