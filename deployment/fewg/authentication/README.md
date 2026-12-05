# Authentication (FEWG)

Google OIDC via oauth2-proxy in front of Claw3D. Full procedure:
`docs/fewg/authentication.md`.

Nothing sensitive lives in this directory:

- The email allowlist is generated on the VM from the
  `FEWG_ALLOWED_EMAILS` production-environment secret into
  `/opt/fewg/claw3d/secrets/authenticated-emails.txt`.
- The Google client ID/secret live in
  `/opt/fewg/claw3d/secrets/google-oauth.env` (mode 600).
- oauth2-proxy flags are in `../compose.yml`; the Caddy
  `forward_auth` wiring is in `../reverse-proxy/Caddyfile`.

Callback URL: `https://fewg.publicvm.com/oauth2/callback`
Logout: `https://fewg.publicvm.com/oauth2/sign_out`
