# Fewg Backtest: recorded replay office

**Default: off.** The normal deployment is still Fewg Headquarters. Lobby,
OpenClaw, Housekeeping and Strike retain their existing settings and roster.
The department in `fewg-ai/development` owns both backtest services and
the read-only recording; this repository does not deploy them.

| | Headquarters | Fewg Backtest |
|---|---|---|
| Page / Studio socket | `/office`, `/api/gateway/ws` | `/office/backtest`, `/api/gateway/backtest/ws` |
| Gateway | `fewg-openclaw:18789` | `fewg-openclaw-backtest:18789` |
| Studio settings file | `settings.json` | `settings.backtest.json` |
| Department | `fewg-strike-network`, `172.19.0.0/16` | `fewg-strike-backtest-network`, `172.29.0.0/24` |
| Employees | Existing Headquarters roster | `backtest-strike-picker`, `backtest-strike-checker`, `backtest-strike-improver` |

A floor is a label, **not** a roster filter. The FEWG image patch adds the
directory entry; crossing offices performs a full page navigation, discarding
the old socket, agent store, chat selection and reconnect timers. A Backtest
tab has a separate settings API and socket. Studio validates the seeded
`officeFloors["fewg-backtest"].gatewayUrl` against the one approved upstream;
it never consults HQ's token, gateway or last-known-good settings on that
route. Missing registration or an offline gateway is an error, not failover.
Two tabs can remain connected to different offices. Return to HQ using the
directory link. Generic HQ management/integration HTTP actions are not
supported on the scoped page; its browser connection policy excludes them.
Backtest uses a bundled CC0 pixel font for 3D labels rather than contacting
a font or lighting CDN. The 3D font's glyph coverage is limited; the chat
and roster use the browser's normal text rendering.

## Identity and reachability

Same public origin, Caddy, oauth2-proxy Google allowlist and Studio access
cookie as HQ. No new published ports. Caddy strips inbound identity headers
before `forward_auth`; the backtest upgrade requires the Studio cookie,
expected Origin, forwarded client address, email **and** a socket peer
resolving to `fewg-reverse-proxy`. Only Studio `.2` can assert the Google
email to the backtest gateway `.3` on internal `fewg-backtest-control`
(`172.30.254.0/29`). The gateway binds its listener to `.3` only.
Each listed Google identity gets read/write, not admin/approvals/pairing.
Backtest has no gateway token/password or production service identity.
Never trust a department CIDR, add the backtest gateway to the HQ frontend
bridge, widen global upstream allowlists, or publish port 18789. Studio
rejects inbound connections on its backtest control NIC and joins neither
department. The new gateway has only the two internal bridges, no provider
egress, no host socket, broker credential, operator DB or production volume.

## Admission and activation (three independent owners)

1. **Preflight:** reserve the two non-overlapping backtest subnets; check VM,
   VPN and Docker routes, firewall/bridge isolation and free resources.
   Backtest gateway caps: 2 GiB / 1 CPU / 256 PIDs; all capabilities
   dropped, non-root, read-only root, 640 MiB capped tmpfs (OpenClaw requires
   at least 512 MiB free for plugin loading; usage counts against RAM). Add the
   department's separate 1.5 GiB / 1.5 CPU to existing HQ usage. Budget disk
   for images, sealed DB, separate config/agent histories, logs and backups.
   Reject concurrent heavy replays if measured headroom is insufficient.
2. **Department:** its maintainer provisions the `development` backtest
   engine/market-data release, pins both images by reviewed digest and seals
   the recording. No department dispatch starts, stops or seeds any Studio
   or gateway. An operator may dispatch **FEWG Backtest Office →
   prepare-networks** first; this only creates/verifies the two internal
   bridges. Existing subnet, driver, membership or isolation mismatches fail.
3. **Gateway:** on protected `main`, approved production environment,
   explicitly dispatch **FEWG Backtest Office → start** with the reviewed
   public OpenClaw digest. CI tests 2026.12.2 index
   `sha256:f9b7242693175e4f78ebc2e2a8d531ab774b8e1ec8acdd0859c4c9b166ff90f4`.
   Workflow pins scripts by checkout SHA in a root-owned release directory
   outside the replaceable platform tree. The project `fewg-backtest-office`
   seeds only `fewg-backtest-office-openclaw-config`. It reads the existing
   **email list only** during isolated seed, writes authoritative per-role
   workspaces, `agentDir`s and canonical approvals, and starts only
   `fewg-openclaw-backtest`. No key files or complete `.env` are mounted.
   `start` waits for `/readyz`: the gateway may already answer `/healthz`
   while it still rejects chat during startup.
   Never restore an HQ volume into this project. Stop this gateway before
   reseeding or refreshing the email list. OAuth revocation still takes
   effect at the Google gate.
4. **Platform enrollment:** during an approved **platform** window, set
   `FEWG_BACKTEST_OFFICE=1` and `BACKTEST_STUDIO_DIGEST=sha256:…` in the
   platform environment. Match the patched FEWG Studio image digest to the
   specific release SHA (requires Docker Buildx); repeat the digest review
   for subsequent platform upgrades/rollbacks. The platform workflow
   applies `backtest/studio.overlay.yml`, seeds the scoped Studio file and
   recreates Studio as needed. It never starts the optional gateway. A
   default platform release does not activate this office.
   **Keep the enrollment while the gateway runs.** A platform deploy with
   `FEWG_BACKTEST_OFFICE` unset or `0` fails closed while
   `fewg-openclaw-backtest` is running: without the overlay Studio would
   lose the control network and silently drop the Backtest floor. To
   un-enroll, stop the Backtest office first, then deploy with `0`. Smoke
   check 19 asserts that Studio is on `fewg-backtest-control` at
   `172.30.254.2` whenever the Backtest gateway is running.
5. **Verify:** dispatch **FEWG Backtest Office → probe** with both offices
   and departments running. Checks registration, network membership, own
   reachability and cross-denial for both engine and market-data (service
   names **and direct container IPs**). An absent peer is not a passing
   isolation test. In a signed-in browser switch floors and back; compare
   both rosters, select a backtest employee and use `/replay` below. In a
   signed-out browser both routes must require Google authentication.

## Using the desks

In the selected backtest agent's Studio chat send
`/replay SESSION_ID DECISION_TIME`, with explicit offset or `Z`. The local
gateway command dispatches by the **host-resolved session agent** to one
immutable executable, never to a user-supplied program or URL. This path
requires no LLM. Free-form model chat is not provisioned in this isolated
office. Each skill has the same bounded CLI:

```
/opt/fewg/replay/picker --session-id SESSION_ID --decision-time TIME_WITH_TZ
```

Checker and Improver use their respective `checker` / `improver` executable.
Canonical policy matches only that absolute role path and anchored argv
shape; `ask=off` with `security=allowlist` denies misses. Scripts validate
again and POST only `{skill, mode:"REPLAY", session_id, decision_time}` to
`http://fewg-strike-engine-backtest:8080/invoke`. Skills are respectively
`fewg-strike-picker`, `fewg-strike-checker`, `fewg-strike-improvement`.
No `--now`, path, URL, environment override, arbitrary evidence or fallback.
PASS does not authorize publication; an UNKNOWN result is not a candidate.

**No technical evaluation.** The HQ Technical Evaluator needs live Dhan
intraday bars, which a sealed recording does not hold. Backtest has no
evaluator agent; each recorded Picker leg instead carries
`technical_evaluation: {"verdict": "UNKNOWN", "confidence": "UNKNOWN",
"reason": "bars_unavailable"}`, so a missing target or stop-loss is
explicit rather than silent.

**Market closed.** A decision time outside 09:00–16:00 IST on an NSE
trading day is refused by the engine's trading calendar with
`market_status: "CLOSED"` and a plain `message`, for example *"Market
closed: Saturday 5 December 2026 is a weekend, not an NSE trading day.
Strikes are evaluated only 09:00-16:00 IST, Monday to Friday."* The
`/replay` reply opens with that sentence, followed by the unchanged JSON
evidence (reason code included). No substitute decision time is chosen.

**Switching the sealed DB.** Which sealed recording the Backtest engine
reads is owned by the department release, not by this platform. Follow
*Switch the sealed Backtest DB* in the department's
`docs/strike-pickers/TWO_OFFICES.md`. The deploy force-recreates the
market-data container and asserts the mounted DB SHA-256; `backtest.sh
verify` repeats that check read-only. The hash must match the reviewed
export.

**Disposable fixture only:** in an isolated test installation with the
department's separately generated sealed smoke export, run
`python3 -B deployment/fewg/backtest/probe.py --test-only-fixture`. Session
`smoke-2026-12-07` at `2026-12-07T10:00:01+05:30` returns Picker candidates,
Checker PASS/WITHHELD and Improver REPLAYED_LIMITED/T2 with recorded outcomes
and a DRAFT proposal. At `10:01:01+05:30` Checker is UNKNOWN/WITHHELD.
Never import the fixture into the operator DB, require those rows during
rollout, or equate this test-only outcome with market evidence.

**What CI checks:** Chromium selects the floor, sees its hydrated roster
and returns to HQ against two distinguishable gateway doubles. A separate
test authenticates to the pinned real OpenClaw gateway on a disposable
internal bridge and checks each desk's chat response and fixed HTTP POST
against a recording double, including a Saturday `/replay` whose reply must
open with the plain market-closed sentence. Neither test contacts Google or
uses an operator dataset; the cross-network and Google checks above are
still required.

**Stop/rollback:** `stop` in the manual gateway workflow stops only this
gateway (volume and department remain). Use a previously reviewed gateway
release/digest after backing up its **own** state and checking format
compatibility. Disable the platform flag and perform a separate planned
platform rollout to remove the entry/control attachment. Do not run
`compose down -v`, delete the operator DB, or restart HQ to roll back a
department release.
