# FEWG Claw3D — Authentication

Access to https://fewg.publicvm.com requires a verified Google
account on the FEWG allowlist. Everyone else is denied.

## Layers

1. **Google OAuth consent screen** in Testing mode with only the
   allowlisted accounts as test users. Other Google accounts cannot
   complete sign-in.
2. **oauth2-proxy** exact email allowlist
   (`authenticated-emails.txt`, generated on the VM from the
   `FEWG_ALLOWED_EMAILS` production-environment secret; never in Git).
   Unverified Google emails are rejected.
3. **Claw3D `STUDIO_ACCESS_TOKEN`** gate. Caddy injects the cookie
   only after layer 2 passes; direct container access without the
   cookie returns 401, including `/api/*` and WebSocket upgrades.

Sessions use Secure, HttpOnly, SameSite=Lax cookies with an 8-hour
expiry and 1-hour refresh. PKCE (S256) protects the OAuth flow.
Logout: https://fewg.publicvm.com/oauth2/sign_out

Google sign-in grants application access only. It does not grant
host, shell or gateway-administrative access: the OpenClaw gateway
port is unpublished, its token stays server-side, and its tool
profile is `minimal`.

## Create the Google OAuth client (one-time, owner)

1. Open Google Cloud Console → APIs & Services → Credentials in the
   FEWG Google project (create one if needed; enable no APIs beyond
   the default — OIDC sign-in needs none).
2. Configure the OAuth consent screen: External, app name
   `FEWG Claw3D`, support email = owner. Keep publishing status
   **Testing** and add exactly the allowlisted accounts as test users.
3. Create credentials → OAuth client ID → Web application
   `FEWG Claw3D`:
   - Authorized JavaScript origin: `https://fewg.publicvm.com`
   - Authorized redirect URI: `https://fewg.publicvm.com/oauth2/callback`
4. Place the credentials on the VM (never in Git or chat):

```bash
sudo mkdir -p /opt/fewg/claw3d/secrets
sudo tee /opt/fewg/claw3d/secrets/google-oauth.env >/dev/null <<'EOF'
OAUTH2_PROXY_CLIENT_ID=<client-id>
OAUTH2_PROXY_CLIENT_SECRET=<client-secret>
EOF
sudo chmod 600 /opt/fewg/claw3d/secrets/google-oauth.env
```

5. Re-run the FEWG Deploy workflow. `deploy.sh` merges the values
   into `/opt/fewg/claw3d/.env` without logging them.

## Change the allowlist

Update the `FEWG_ALLOWED_EMAILS` secret in the GitHub `production`
environment (comma-separated) and the consent-screen test users,
then re-run FEWG Deploy. The VM allowlist file is regenerated.

## Rotate secrets

- Google client secret: create a new secret in Google Cloud Console,
  replace `secrets/google-oauth.env`, re-run deploy, delete the old
  secret in the console.
- `STUDIO_ACCESS_TOKEN` / gateway token / cookie secret: edit
  `/opt/fewg/claw3d/.env`, delete the corresponding line to regenerate
  on next deploy, then re-run deploy (gateway token rotation also
  reseeds Studio settings automatically).

## Gateway auth (Studio to OpenClaw)

The OpenClaw gateway runs in **trusted-proxy** auth mode. Caddy's
`forward_auth` copies oauth2-proxy's `X-Auth-Request-Email` into the
Studio request; Studio's gateway proxy forwards that email plus the
forwarded client address to the gateway, which trusts only the
pinned Docker subnet (`gateway.trustedProxies`) and grants operator
scopes per identity (`gateway.auth.identityScopes`, seeded for the
four allowlisted accounts).

Why not token auth: token-only connections receive no bound
operator scopes, and browser device signatures break when a token
is injected server-side — the office connects but every request is
FORBIDDEN. The shared secret remains only as the local password
fallback (`OPENCLAW_GATEWAY_PASSWORD`) for same-host CLI callers.
`OPENCLAW_GATEWAY_TOKEN` must never be set on the gateway service:
token auth is mutually exclusive with trusted-proxy and the
gateway refuses to start.

Secret placement gotcha: oauth2-proxy reads
`OAUTH2_PROXY_CLIENT_SECRET` from `/opt/fewg/claw3d/.env` (Compose
interpolation). `secrets/google-oauth.env` is only the deploy-time
source that `deploy.sh` merges into `.env` — editing it alone does
not change the running proxy until a deploy or a manual `.env`
update + container recreate.
