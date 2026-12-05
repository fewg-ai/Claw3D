# Housekeeping floor & pop-amma

The default company for this office is **Fewg** (`Fewg Headquarters`).
**pop-amma** is Fewg's housekeeping employee agent: every day at
**09:00 Asia/Kolkata** she runs `df -h /` (plus `df -h` for context)
and reports root usage with an OK / WARNING (≥80%) / CRITICAL (≥90%)
status in her Claw3D session.

## How it is wired

| Piece | Implementation |
| --- | --- |
| Floor | `housekeeping` floor added at image build time by `deployment/fewg/patches/housekeeping-floor.patch` (upstream source in Git stays untouched; build fails if the patch stops applying). Bound to the OpenClaw gateway in Studio settings by `seed-config.mjs`. |
| Company | Studio office preference seeded per gateway URL in `settings.json`: title `Fewg Headquarters`, company `Fewg`, role `Housekeeping Caretaker`, with a stored Company Builder plan naming pop-amma as the housekeeping employee agent. The smoke test asserts this identity after every deploy. |
| Agent | `agents.entries["pop-amma"]` seeded in `openclaw.json`; workspace files in `deployment/fewg/agents/pop-amma/` (AGENTS.md, IDENTITY.md, SOUL.md), copied into the config volume at deploy time. IDENTITY.md records `Company: Fewg` and `Employment: Employee agent of Fewg`. |
| Brain | ChatGPT Plus via Codex subscription sign-in. pop-amma uses the low-cost utility model `openai/gpt-6-luna` (plenty for a `df` report, minimal Plus usage), with `openai/gpt-5-mini` and `openai/gpt-6-astra` as fallbacks; astra remains the gateway default for future agents. One-time device-code login by the operator inside the `fewg-openclaw` container; the OAuth profile persists in the `openclaw-config` volume. |
| Schedule | Gateway cron job `pop-amma-daily-disk-check` (`0 9 * * *`, Asia/Kolkata, isolated session), seeded into `cron/jobs.json`. |
| Permissions | pop-amma's tools: `exec` + `session_status` only. Exec security is `allowlist`; `exec-approvals.json` allows `df` and nothing else. She observes and reports — no deletes, restarts, or config changes. |
| Idle cost | Heartbeat stays off (`0m`); tokens are spent only on the daily check and on-demand chats. |

## One-time operator step (after first deploy with this change)

Sign the gateway in to ChatGPT Plus (device-code flow):

```bash
docker exec -it fewg-openclaw openclaw models auth login --provider openai
```

Approve the code at the URL shown, then verify:

```bash
docker exec fewg-openclaw openclaw models status
docker exec fewg-openclaw openclaw cron list
```

## Changing the schedule or thresholds

Edit `deployment/fewg/scripts/seed-config.mjs` (cron expression) or
`deployment/fewg/agents/pop-amma/AGENTS.md` (report format/thresholds),
merge to `main`, and redeploy. Seeding converges the cron job and
workspace files on every deploy.

## pop-amma's human face photo

pop-amma's avatar can carry a human face photo. The rendering support
ships in the image via `deployment/fewg/patches/human-face-avatar.patch`
(2D portrait + 3D head-front texture; hair/hat/glasses/eye/mouth
overlays hide while a photo is set). The photo itself is **VM-only and
never committed to Git** (the fork is public): a square face crop lives
at `/opt/fewg/claw3d/secrets/pop-amma-face.jpg`, and every deploy runs
`scripts/set-agent-face.mjs` to store it as her avatar `faceImage` in
Studio settings. To change the photo, replace that VM file and
redeploy; to remove it, delete the VM file and use "Remove face photo"
in her avatar editor.
