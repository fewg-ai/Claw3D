# External REST API integration example

This example shows the approved shape for a read-only REST call from
an agent skill script. It does not create a real integration.

Rules for FEWG:

- Keep API keys out of Git, prompts, workspace files, and chat.
- Pass secrets through a reviewed secret path: VM `.env`/`secrets/`
  for compose services, OpenClaw skill env/API-key setup where the
  installed gateway supports it, or a dedicated worker service.
- Prefer a deterministic script or worker for repeated API calls;
  do not spend an LLM turn for polling that a script can do.
- Set timeouts, handle HTTP errors as structured JSON, and avoid
  logging response bodies that may contain personal data.
- For write APIs, require explicit approval design and idempotency
  keys before enabling the agent.

`rest_check.py` is a dependency-free read-only GET example. It reads
an optional bearer token from `EXAMPLE_API_TOKEN` if present, but the
example endpoint does not require one.
