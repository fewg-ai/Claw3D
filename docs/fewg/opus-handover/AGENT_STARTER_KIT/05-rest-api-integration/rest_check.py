#!/usr/bin/env python3
"""Read-only REST GET example with structured JSON output."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()

    parsed = urllib.parse.urlparse(args.url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        result = {"status": "error", "error": "url must be absolute http(s)"}
        Path(args.output).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2))
        return 2

    headers = {"Accept": "application/json", "User-Agent": "FewgRestCheck/1.0"}
    token = os.environ.get("EXAMPLE_API_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(args.url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            body = response.read(65536)
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception:
                payload = {"rawBytes": len(body)}
            result = {
                "status": "ok" if 200 <= response.status < 400 else "warning",
                "httpStatus": int(response.status),
                "finalUrl": response.geturl(),
                "payload": payload,
                "error": None,
            }
    except urllib.error.HTTPError as exc:
        result = {
            "status": "warning",
            "httpStatus": int(exc.code),
            "finalUrl": exc.geturl(),
            "payload": None,
            "error": f"HTTP {exc.code}: {exc.reason}",
        }
    except Exception as exc:
        result = {
            "status": "error",
            "httpStatus": None,
            "finalUrl": None,
            "payload": None,
            "error": f"{type(exc).__name__}: {exc}",
        }

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["status"] != "error" else 1


if __name__ == "__main__":
    sys.exit(main())
