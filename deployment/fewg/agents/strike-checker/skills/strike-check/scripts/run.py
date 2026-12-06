#!/usr/bin/env python3
"""Deterministic Strike Checker invocation (zero model tokens).

Reads one explicitly labelled local snapshot JSON, sends it to the
internal fewg-strike-engine service, and prints the engine's JSON
result. The engine validates the snapshot through the market-data
service first. Output is diagnostic and always non-publishable; a
candidate is never an order.

Usage:
  python3 skills/strike-check/scripts/run.py --input <snapshot.json> \
      --mode REPLAY --decision-time <ISO-8601 with timezone> [--output <file>]

Exit codes: 0 structured verdict returned, 3 blocked, 5 transport
failure. No credentials are accepted or needed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ENGINE_SKILL = "fewg-strike-checker"
ENGINE_URL = os.environ.get("FEWG_STRIKE_ENGINE_URL", "http://fewg-strike-engine:8080")
_MAX_BYTES = 2 * 1024 * 1024


def load_local_json(path_value: str) -> dict:
    if "://" in path_value:
        raise ValueError("remote URI inputs are not accepted")
    path = Path(path_value)
    if not path.is_file() or path.stat().st_size > _MAX_BYTES:
        raise ValueError("input must be an existing local JSON file within size limits")
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("input document must be a JSON object")
    return document


def invoke(payload: dict) -> tuple[int, dict]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{ENGINE_URL}/invoke",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="strike-check")
    parser.add_argument("--input", required=True, help="explicit local snapshot JSON")
    parser.add_argument("--mode", default="REPLAY", help="offline evaluation mode")
    parser.add_argument("--decision-time", required=True, help="timezone-aware ISO-8601")
    parser.add_argument("--output", help="optional path to also write the JSON result")
    args = parser.parse_args(argv)
    try:
        document = load_local_json(args.input)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "blocked", "reason": "invalid_input", "detail": str(exc), "publishable": False, "modelCalls": 0, "tokenUsage": 0}, sort_keys=True))
        return 3
    payload = {
        "skill": ENGINE_SKILL,
        "mode": args.mode,
        "decision_time": args.decision_time,
        "input_document": document,
    }
    try:
        status, result = invoke(payload)
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "blocked", "reason": "engine_unavailable", "detail": str(exc), "publishable": False, "modelCalls": 0, "tokenUsage": 0}, sort_keys=True))
        return 5
    result["modelCalls"] = 0
    result["tokenUsage"] = 0
    text = json.dumps(result, sort_keys=True)
    print(text)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    if status >= 400 or result.get("status") == "blocked":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
