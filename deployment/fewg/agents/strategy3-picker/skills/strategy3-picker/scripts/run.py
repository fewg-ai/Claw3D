#!/usr/bin/env python3
"""Deterministic Strategy 3 picker invocation (zero model tokens).

POSTs {} to the internal fewg-strike-engine /strategy3-pick endpoint
(read-only Dhan data behind the engine; dhan_readonly profile) and
prints the engine's JSON result as one JSON object, with a
script-built how_to_buy line per candidate in each of the CE and PE
candidate lists (preferred_side and the caution line pass through
unchanged). Every price, level and
target comes from the engine; this script computes no market maths
and places no order. Output is owner-only, publishable:false and
publication WITHHELD.

Usage:
  python3 skills/strategy3-picker/scripts/run.py --now

Runs 24x7 (owner directive 2026-12-14): outside market hours the
engine returns the last available data with market_open:false, which
passes through unchanged for the agent to label. Exit codes: 0
candidates returned, 3 blocked (data unavailable), 5 transport
failure. No credentials are accepted or needed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

ENGINE_URL = os.environ.get("FEWG_STRIKE_ENGINE_URL", "http://fewg-strike-engine:8080")
_TIMEOUT_SECONDS = 15


def post_pick(engine_url: str = ENGINE_URL) -> tuple[int, dict]:
    """POST /strategy3-pick {} and return (http_status, json_object)."""
    request = urllib.request.Request(
        f"{engine_url}/strategy3-pick",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def how_to_buy(candidate: dict) -> str | None:
    """One manual-order instruction line, built only from candidate fields.

    Returns None when a field the line needs is absent; never invents
    a price, quantity or level.
    """
    needed = ("strike", "side", "expiry", "ask", "buy_at",
              "target1", "target2", "stop_loss", "lot_size")
    if any(candidate.get(field) is None for field in needed):
        return None
    def sr(field, label):
        value = candidate.get(field)
        if isinstance(value, dict) and value.get("premium_estimate") is not None \
                and value.get("level_name") and value.get("spot_level") is not None:
            return (f"{label} ~{value['premium_estimate']} "
                    f"(spot {value['level_name']} {value['spot_level']})")
        return f"{label} S/R unavailable"
    return (
        f"Buy {candidate['lot_size']} qty (1 lot) NIFTY {candidate['strike']} "
        f"{candidate['side']} expiry {candidate['expiry']}: place a limit order "
        f"near the ask {candidate['ask']} (Buy@ {candidate['buy_at']}); "
        f"{sr('sr_target1', 'SR Target1')}, {sr('sr_target2', 'SR Target2')}, "
        f"{sr('sr_stop_loss', 'SR stop-loss')}; % fallback Target1 "
        f"{candidate['target1']}, Target2 {candidate['target2']}, "
        f"stop-loss {candidate['stop_loss']}. Place it manually in your broker "
        f"app; this agent places no order."
    )


def enrich(result: dict) -> dict:
    """Pass the engine result through, enforcing the withheld boundary."""
    result = dict(result)
    # Hard boundary (owner-approved scope): never publishable, whatever
    # the engine returns. The engine contract already sends false /
    # WITHHELD; this keeps a future engine change from widening it.
    result["publishable"] = False
    result.setdefault("publication_state", "WITHHELD")
    # Both sides are shown (owner directive 2026-12-14): enrich the
    # legacy/preferred `candidates` list and the per-side
    # `ce_candidates` / `pe_candidates` lists alike. preferred_side
    # and caution pass through untouched.
    for key in ("candidates", "ce_candidates", "pe_candidates"):
        candidates = result.get(key)
        if isinstance(candidates, list):
            enriched = []
            for candidate in candidates:
                if isinstance(candidate, dict):
                    candidate = dict(candidate)
                    candidate["how_to_buy"] = how_to_buy(candidate)
                enriched.append(candidate)
            result[key] = enriched
    result["modelCalls"] = 0
    result["tokenUsage"] = 0
    return result


def main(argv: list[str] | None = None, *, post=post_pick) -> int:
    parser = argparse.ArgumentParser(prog="strategy3-picker")
    parser.add_argument("--now", action="store_true", required=True,
                        help="read-only Strategy 3 pick using server time")
    parser.parse_args(argv)
    try:
        status, result = post()
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        print(json.dumps({
            "status": "blocked", "reason": "engine_unavailable",
            "detail": str(exc), "publishable": False,
            "publication_state": "WITHHELD",
            "modelCalls": 0, "tokenUsage": 0,
        }, sort_keys=True))
        return 5
    if not isinstance(result, dict):
        print(json.dumps({
            "status": "blocked", "reason": "engine_unavailable",
            "detail": "engine returned a non-object JSON result",
            "publishable": False, "publication_state": "WITHHELD",
            "modelCalls": 0, "tokenUsage": 0,
        }, sort_keys=True))
        return 5
    result = enrich(result)
    print(json.dumps(result, sort_keys=True))
    if status >= 400 or result.get("status") == "blocked":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
