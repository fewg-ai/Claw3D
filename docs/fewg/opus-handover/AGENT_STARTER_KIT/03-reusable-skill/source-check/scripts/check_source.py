#!/usr/bin/env python3
"""Check one HTTP(S) source and write structured JSON evidence.

This script is intentionally dependency-free. It reads a JSON input
file with {"url": "...", "timeoutSeconds": 10} and writes a JSON
result file. It exits 0 for a completed check (including HTTP error
statuses) and 2 for invalid input or an unexpected local failure.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def load_input(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("input must be a JSON object")
    url = data.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ValueError("input.url must be a non-empty string")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("input.url must be an absolute http(s) URL")
    timeout = data.get("timeoutSeconds", 10)
    if not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 60:
        raise ValueError("input.timeoutSeconds must be > 0 and <= 60")
    return {"url": url, "timeoutSeconds": float(timeout)}


def check_source(url: str, timeout: float) -> dict:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "FewgSourceCheck/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(response.status)
            return {
                "status": "ok" if 200 <= status < 400 else "warning",
                "url": url,
                "httpStatus": status,
                "finalUrl": response.geturl(),
                "contentType": response.headers.get_content_type(),
                "error": None,
            }
    except urllib.error.HTTPError as exc:
        return {
            "status": "warning",
            "url": url,
            "httpStatus": int(exc.code),
            "finalUrl": exc.geturl(),
            "contentType": exc.headers.get_content_type() if exc.headers else None,
            "error": f"HTTP {exc.code}: {exc.reason}",
        }
    except Exception as exc:  # network, TLS, timeout, DNS, etc.
        return {
            "status": "error",
            "url": url,
            "httpStatus": None,
            "finalUrl": None,
            "contentType": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    try:
        payload = load_input(input_path)
        result = check_source(payload["url"], payload["timeoutSeconds"])
    except Exception as exc:
        result = {
            "status": "error",
            "url": None,
            "httpStatus": None,
            "finalUrl": None,
            "contentType": None,
            "error": f"{type(exc).__name__}: {exc}",
        }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2))
        return 2

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
