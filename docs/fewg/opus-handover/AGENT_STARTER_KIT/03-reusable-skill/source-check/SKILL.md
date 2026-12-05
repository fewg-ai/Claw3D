---
name: source-check
description: Check one HTTP(S) source and return structured JSON evidence.
metadata: {"openclaw":{"skillKey":"source-check","requires":{"bins":["python3"]}}}
---

# Source Check

Use this skill when the user asks to verify whether a source URL is
reachable or to capture basic HTTP evidence.

## Contract

Input JSON file:

```json
{ "url": "https://example.com", "timeoutSeconds": 10 }
```

Run exactly:

```bash
python3 skills/source-check/scripts/check_source.py --input examples/input.json --output examples/output.json
```

Output JSON must contain:

```json
{
  "status": "ok|warning|error",
  "url": "https://example.com",
  "httpStatus": 200,
  "finalUrl": "https://example.com/",
  "contentType": "text/html",
  "error": null
}
```

## Rules

- Return the script JSON result; do not invent fields.
- If the script fails, report `status: "error"` and include the
  script's error text.
- Do not follow redirects to non-HTTP(S) schemes.
- Do not send credentials or custom auth headers from this skill.
