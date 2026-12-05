#!/usr/bin/env python3
"""Deterministic zero-token task proof.

This script uses only the Python standard library. It does not call
OpenClaw, an agent, or a model provider, so modelCalls/tokenUsage
are zero by construction.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    values = data.get("values")
    if not isinstance(values, list) or not all(isinstance(v, (int, float)) for v in values):
        raise ValueError("input.values must be a list of numbers")
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    result = {
        "status": "ok",
        "count": len(values),
        "sum": sum(values),
        "average": (sum(values) / len(values)) if values else None,
        "sha256": hashlib.sha256(canonical).hexdigest(),
        "modelCalls": 0,
        "tokenUsage": 0,
    }
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
