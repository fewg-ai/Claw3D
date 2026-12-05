# FEWG Claw3D — Rollback

Every production image is versioned by commit SHA
(`ghcr.io/fewg-ai/claw3d:<sha>`), and every deploy appends to
`/opt/fewg/claw3d/history.log` on the VM.

## Roll back the application

1. Find the previous good tag:

```bash
ssh fewg-vm 'tail -n 20 /opt/fewg/claw3d/history.log'
```

2. Run **FEWG Rollback** (Actions → FEWG Rollback) with
   `image_tag` set to that SHA. Approve the `production`
   environment deployment.
3. The job redeploys with the older image (same secrets, volumes
   and config seeding), then runs smoke tests. History records
   `mode=rollback`.

Rollback changes the Claw3D image only. OpenClaw, Caddy and
oauth2-proxy tags are pinned in `compose.yml`; change them by PR.

## Roll back configuration

A pre-deploy backup is taken on every deploy. To restore config
state, follow the restore procedure in operations.md using the
backup stamped just before the bad deploy.

## Roll back a bad merge

Revert the merge commit on `main` by PR; FEWG CI rebuilds, then
deploy the revert SHA (or run FEWG Rollback to the pre-merge SHA
first, revert second — image rollback is the faster mitigation).

## Verify

After any rollback: smoke tests green, https://fewg.publicvm.com
sign-in works for an allowlisted account, office shows the gateway
connected, and `history.log` shows the rollback entry.
