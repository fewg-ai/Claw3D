#!/usr/bin/env python3
"""Deterministic Technical Evaluator invocation (zero model tokens).

Asks the internal fewg-strike-engine to evaluate one of its own recent,
Checker-PASS live paper picks against Dhan intraday bars: per leg a
verdict, an uncalibrated confidence grade, entry cap, stop-loss, target,
time stop and a factor-by-factor justification. The pick is named only
by its snapshot_id (or "latest"); strikes, prices and times are never
accepted from the caller. Output is paper evidence, never an order.

Usage:
  python3 skills/technical-evaluate/scripts/run.py --snapshot-id <64 hex>
  python3 skills/technical-evaluate/scripts/run.py --latest

Exit codes: 0 evaluated, 3 blocked, 5 transport failure. No credentials
are accepted or needed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

ENGINE_URL = os.environ.get("FEWG_STRIKE_ENGINE_URL", "http://fewg-strike-engine:8080")
_SNAPSHOT_ID = re.compile(r"[0-9a-f]{64}")
_MAX_BYTES = 2 * 1024 * 1024


def invoke(payload: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        f"{ENGINE_URL}/technical-evaluate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            return response.status, json.loads(response.read(_MAX_BYTES).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read(_MAX_BYTES).decode("utf-8"))


def _blocked(reason: str, detail: str | None = None) -> dict:
    out = {"status": "blocked", "reason": reason, "publishable": False, "modelCalls": 0, "tokenUsage": 0}
    if detail:
        out["detail"] = detail
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="technical-evaluate")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot-id", help="snapshot_id of a recent live pick (64 lowercase hex)")
    source.add_argument("--latest", action="store_true", help="the engine's most recent live pick")
    args = parser.parse_args(argv)
    if args.snapshot_id is not None and not _SNAPSHOT_ID.fullmatch(args.snapshot_id):
        print(json.dumps(_blocked("invalid_snapshot_id"), sort_keys=True))
        return 3
    payload = {} if args.latest else {"snapshot_id": args.snapshot_id}
    try:
        status, result = invoke(payload)
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        print(json.dumps(_blocked("engine_unavailable", str(exc)), sort_keys=True))
        return 5
    result["modelCalls"] = 0
    result["tokenUsage"] = 0
    print(json.dumps(result, sort_keys=True))
    if status >= 400 or result.get("status") != "EVALUATED":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
