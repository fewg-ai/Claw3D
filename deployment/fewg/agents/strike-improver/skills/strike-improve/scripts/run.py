#!/usr/bin/env python3
"""Deterministic Strike Improver invocation (zero model tokens).

Reads one explicit local replay manifest plus the snapshot files it
references (same directory), sends the bundle to the internal
fewg-strike-engine service, and prints the engine's JSON result.
Without outcome records every analysis reports NOT_TESTABLE; reports
are test-only evidence and can never modify or promote SP-9.5.

Usage:
  python3 skills/strike-improve/scripts/run.py --input <replay.json> [--output <file>]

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

ENGINE_SKILL = "fewg-strike-improvement"
ENGINE_URL = os.environ.get("FEWG_STRIKE_ENGINE_URL", "http://fewg-strike-engine:8080")
_MAX_BYTES = 2 * 1024 * 1024


def load_local_json(path: Path) -> dict:
    if not path.is_file() or path.stat().st_size > _MAX_BYTES:
        raise ValueError(f"missing or oversized local JSON file: {path.name}")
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
    parser = argparse.ArgumentParser(prog="strike-improve")
    parser.add_argument("--input", required=True, help="explicit local replay manifest JSON")
    parser.add_argument("--output", help="optional path to also write the JSON result")
    args = parser.parse_args(argv)
    try:
        if "://" in args.input:
            raise ValueError("remote URI inputs are not accepted")
        replay_path = Path(args.input)
        replay = load_local_json(replay_path)
        snapshots = {}
        for event in replay.get("events") or []:
            name = Path(str(event.get("snapshot_path", ""))).name
            if not name or name in snapshots:
                continue
            snapshots[name] = load_local_json(replay_path.parent / name)
        if not snapshots:
            raise ValueError("replay manifest references no readable snapshots")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "blocked", "reason": "invalid_input", "detail": str(exc), "publishable": False, "modelCalls": 0, "tokenUsage": 0}, sort_keys=True))
        return 3
    payload = {"skill": ENGINE_SKILL, "replay": replay, "snapshots": snapshots}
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
