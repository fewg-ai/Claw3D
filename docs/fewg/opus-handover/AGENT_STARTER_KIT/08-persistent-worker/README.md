# Persistent worker service example

Claw3D itself does not provide a general persistent worker runtime.
For long-running deterministic work, add a reviewed Docker Compose
service on the FEWG network or a systemd timer/service on the VM.

Use a worker when:

- polling must happen without an LLM turn;
- a WebSocket/stream must stay connected;
- tasks need durable queue/state semantics;
- external API calls need connection pooling or token refresh;
- work must survive agent session resets.

`compose-worker.yml` is an internal-only pattern. Do not publish
worker ports. If a public webhook is required, add a reviewed Caddy
route and document the auth exception.
