#!/usr/bin/env python3
"""Deterministic Strategy 3 index-based option pricing (no model maths).

Prices a NIFTY option off INDEX (spot) movement only -- no support/
resistance, no pivot levels anywhere in the output. Quotes come from
the internal fewg-strike-engine (/strategy3-quote, /strategy3-pick;
read-only Dhan, dhan_readonly). Scenario premiums are Black-Scholes
with IV backed out by bisection (1%-300%) from mid when bid+ask > 0,
else LTP; risk-free 6.5%, expiry 15:30 IST on the expiry date, no
dividends -- the same approach the engine uses for its S/R premium
estimates. Engine greeks (iv/delta/theta) are preferred when the
quote/candidate carries them; the scenario table is always computed
here so every row is consistent. IV/time failure is reported as
unavailable with a reason, never estimated around.

Usage (from the agent workspace, on-demand only, no cron):
  python3 skills/strategy3-index-pricing/scripts/run.py --quote <expiry> <strike> <CE|PE> [--entry <price>] [--qty <qty>]
  python3 skills/strategy3-index-pricing/scripts/run.py --top-picks
  python3 skills/strategy3-index-pricing/scripts/run.py --position

--position reads open positions from the tracker workspace state
(sibling workspace-strategy3-tracker/strategy3-tracker-state.json,
override STRATEGY3_TRACKER_STATE) and quotes each one.
Exit codes: 0 ok, 3 blocked/structured error, 5 transport failure
(engine unreachable). Output is one JSON object, owner-only,
publishable:false, publication WITHHELD. No order is ever placed.
Test hooks (never set in production): STRATEGY3_QUOTE_STUB_JSON,
STRATEGY3_PICK_STUB_JSON, STRATEGY3_NOW_ISO.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

ENGINE_URL = os.environ.get("FEWG_STRIKE_ENGINE_URL", "http://fewg-strike-engine:8080")
IST = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")
RISK_FREE = 0.065
SCENARIO_OFFSETS = (-300, -200, -100, -50, 0, 50, 100, 200, 300)
_TIMEOUT_SECONDS = 15


def now_ist() -> datetime:
    override = os.environ.get("STRATEGY3_NOW_ISO")
    if override:
        return datetime.fromisoformat(override).astimezone(IST)
    return datetime.now(IST)


def _num(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def money(value):
    return round(float(value), 2) if value is not None else None


# --- engine access ---------------------------------------------------------

def _post(path: str, body: dict) -> dict:
    request = urllib.request.Request(
        f"{ENGINE_URL}{path}", data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode("utf-8"))


def post_quote(expiry: str, strike, side: str) -> dict:
    stub = os.environ.get("STRATEGY3_QUOTE_STUB_JSON")
    if stub:
        document = json.loads(stub)
        key = f"{expiry}|{strike}|{side}"
        if isinstance(document, dict) and key in document:
            return document[key]
        return document
    return _post("/strategy3-quote", {"expiry": expiry, "strike": strike, "side": side})


def post_pick() -> dict:
    stub = os.environ.get("STRATEGY3_PICK_STUB_JSON")
    if stub:
        return json.loads(stub)
    return _post("/strategy3-pick", {})


def tracker_state_path() -> Path:
    override = os.environ.get("STRATEGY3_TRACKER_STATE")
    if override:
        return Path(override)
    # scripts/run.py -> ... -> workspace-strategy3-index-pricing, whose
    # sibling workspace holds the tracker state.
    workspace = Path(__file__).resolve().parents[3]
    return workspace.parent / "workspace-strategy3-tracker" / "strategy3-tracker-state.json"


def open_positions(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or not isinstance(state.get("positions"), list):
        raise ValueError("tracker state file is malformed")
    keys = ("id", "expiry", "strike", "side", "entry_price", "qty", "status")
    return [{k: p[k] for k in keys if k in p}
            for p in state["positions"] if p.get("status") == "open"]


# --- Black-Scholes -----------------------------------------------------------

def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_price(spot, strike, years, iv, side, rate=RISK_FREE):
    if spot <= 0 or strike <= 0 or years <= 0 or iv <= 0:
        return None
    d1 = (math.log(spot / strike) + (rate + 0.5 * iv * iv) * years) / (iv * math.sqrt(years))
    d2 = d1 - iv * math.sqrt(years)
    discount = math.exp(-rate * years)
    if side == "CE":
        return spot * _norm_cdf(d1) - strike * discount * _norm_cdf(d2)
    return strike * discount * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def bs_greeks(spot, strike, years, iv, side, rate=RISK_FREE):
    """Delta and theta per calendar day (premium points)."""
    if spot <= 0 or strike <= 0 or years <= 0 or iv <= 0:
        return None, None
    sqrt_t = math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * iv * iv) * years) / (iv * sqrt_t)
    d2 = d1 - iv * sqrt_t
    delta = _norm_cdf(d1) if side == "CE" else _norm_cdf(d1) - 1.0
    theta_year = (-(spot * _norm_pdf(d1) * iv) / (2.0 * sqrt_t)
                  - (rate * strike * math.exp(-rate * years)
                     * (_norm_cdf(d2) if side == "CE" else -_norm_cdf(-d2))))
    return delta, theta_year / 365.0


def solve_iv(premium, spot, strike, years, side):
    """Bisection IV in [1%, 300%]; None when premium is out of range."""
    lo, hi = 0.01, 3.0
    price_lo = bs_price(spot, strike, years, lo, side)
    price_hi = bs_price(spot, strike, years, hi, side)
    if price_lo is None or price_hi is None:
        return None
    if premium < price_lo - 1e-9 or premium > price_hi + 1e-9:
        return None
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if bs_price(spot, strike, years, mid, side) < premium:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def solve_spot_for_premium(target, strike, years, iv, side):
    """Spot at which BS premium equals target; None if unreachable."""
    lo, hi = strike * 0.5, strike * 1.5
    f_lo = bs_price(lo, strike, years, iv, side) - target
    f_hi = bs_price(hi, strike, years, iv, side) - target
    if f_lo == 0:
        return lo
    if f_lo * f_hi > 0:
        return None
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        f_mid = bs_price(mid, strike, years, iv, side) - target
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return 0.5 * (lo + hi)


def years_to_expiry(expiry: str, as_of: datetime):
    try:
        day = datetime.strptime(expiry, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
    expiry_dt = datetime.combine(day, time(15, 30), tzinfo=IST)
    years = (expiry_dt - as_of).total_seconds() / (365.0 * 86400.0)
    return years if years > 0 else None


# --- pricing one contract ----------------------------------------------------

def price_contract(contract: dict, quote: dict, entry=None, qty=None) -> dict:
    """Scenario table for one contract from an engine quote/candidate.

    contract: expiry/strike/side (+ optional id). quote: engine quote
    or pick-candidate dict (spot may be at top level of the pick, so
    callers merge it in). entry defaults to buy_at/ask/ltp and is
    labelled assumed when not owner-supplied.
    """
    side = contract.get("side")
    strike = _num(contract.get("strike"))
    expiry = contract.get("expiry")
    spot = _num(quote.get("spot"))
    bid, ask, ltp = _num(quote.get("bid")), _num(quote.get("ask")), _num(quote.get("ltp"))
    lot_size = _num(quote.get("lot_size"))
    lot_size = int(lot_size) if lot_size else None
    buy_at = _num(quote.get("buy_at"))
    if buy_at is None:
        buy_at = ask if ask and ask > 0 else ltp
    entry_source = "owner" if entry is not None else "assumed_buy_at"
    if entry is None:
        entry = buy_at
    out = {
        "position_id": contract.get("id"),
        "expiry": expiry, "strike": contract.get("strike"), "side": side,
        "spot": money(spot), "bid": money(bid), "ask": money(ask),
        "ltp": money(ltp), "buy_at": money(buy_at),
        "entry_price": money(entry), "entry_source": entry_source,
        "qty": qty, "lot_size": lot_size,
        "market_open": quote.get("market_open"),
        "as_of": quote.get("as_of"),
    }
    as_of = now_ist()
    if isinstance(quote.get("as_of"), str):
        try:
            as_of = datetime.fromisoformat(quote["as_of"]).astimezone(IST)
        except ValueError:
            pass
    years = years_to_expiry(expiry, as_of) if expiry else None
    if spot is None or strike is None or side not in ("CE", "PE"):
        out.update({"status": "unavailable", "reason": "quote_fields_missing",
                    "scenarios": None})
        return out
    if years is None:
        out.update({"status": "unavailable", "reason": "expiry_time_unavailable",
                    "scenarios": None})
        return out
    # Premium source for IV: mid when bid+ask > 0, else LTP.
    if bid is not None and ask is not None and bid + ask > 0:
        premium, premium_source = 0.5 * (bid + ask), "mid"
    elif ltp is not None and ltp > 0:
        premium, premium_source = ltp, "ltp"
    else:
        out.update({"status": "unavailable", "reason": "premium_unavailable",
                    "scenarios": None})
        return out
    engine_greeks = quote.get("greeks") if isinstance(quote.get("greeks"), dict) else {}
    iv = _num(engine_greeks.get("iv"))
    iv_source = "engine" if iv else None
    if iv is not None and iv > 3.0:  # engine may report IV in percent
        iv = iv / 100.0
    if not iv:
        iv = solve_iv(premium, spot, strike, years, side)
        iv_source = "script_bisection" if iv else None
    if not iv:
        out.update({"status": "unavailable", "reason": "iv_solve_failed",
                    "premium_source": premium_source, "scenarios": None})
        return out
    delta, theta = bs_greeks(spot, strike, years, iv, side)
    engine_delta = _num(engine_greeks.get("delta"))
    engine_theta = _num(engine_greeks.get("theta_per_day"))
    scenarios = []
    for offset in SCENARIO_OFFSETS:
        scenario_spot = spot + offset
        price = bs_price(scenario_spot, strike, years, iv, side)
        scenarios.append({
            "spot_offset": offset,
            "spot": money(scenario_spot),
            "premium_estimate": money(price),
            "pnl_per_lot": (money((price - entry) * lot_size)
                            if price is not None and entry is not None and lot_size
                            else None),
            "pnl": (money((price - entry) * qty)
                    if price is not None and entry is not None and qty else None),
        })
    tomorrow_years = years - 1.0 / 365.0
    tomorrow = (bs_price(spot, strike, tomorrow_years, iv, side)
                if tomorrow_years > 0 else None)
    out.update({
        "status": "ok",
        "premium_source": premium_source,
        "iv": round(iv, 4), "iv_pct": money(iv * 100), "iv_source": iv_source,
        "delta": round(engine_delta if engine_delta is not None else delta, 4),
        "theta_per_day": money(engine_theta if engine_theta is not None else theta),
        "greeks_source": "engine" if engine_delta is not None else "script",
        "days_to_expiry": round(years * 365.0, 2),
        "scenarios": scenarios,
        "pnl_per_lot_note": None if lot_size else "lot_size unavailable from engine; pnl_per_lot omitted",
        "breakeven_spot": (money(solve_spot_for_premium(entry, strike, years, iv, side))
                           if entry is not None else None),
        "spot_for_plus_50pct": (money(solve_spot_for_premium(entry * 1.5, strike, years, iv, side))
                                if entry is not None else None),
        "spot_for_plus_100pct": (money(solve_spot_for_premium(entry * 2.0, strike, years, iv, side))
                                 if entry is not None else None),
        "tomorrow_flat_spot_premium": money(tomorrow),
        "tomorrow_flat_note": None if tomorrow is not None else "expiry within a day; tomorrow premium unavailable",
        "method": "Black-Scholes, IV from " + premium_source +
                  ", risk-free 6.5%, expiry 15:30 IST, no dividends; "
                  "index-spot scenarios only, no S/R or pivot levels",
    })
    return out


def _blocked_payload(source: dict) -> dict:
    return {"status": "blocked", "reason": source.get("reason"),
            "detail": source.get("detail"),
            "publishable": False, "publication_state": "WITHHELD",
            "modelCalls": 0, "tokenUsage": 0}


def _envelope(mode: str, contracts: list) -> dict:
    return {"status": "ok", "mode": mode, "as_of": now_ist().isoformat(),
            "contracts": contracts,
            "publishable": False, "publication_state": "WITHHELD",
            "modelCalls": 0, "tokenUsage": 0}


def cmd_quote(args, quote_fn=post_quote) -> tuple[int, dict]:
    try:
        expiry = datetime.strptime(args.quote[0], "%Y-%m-%d").date().isoformat()
    except ValueError:
        return 3, {"status": "error", "reason": "invalid_expiry",
                   "detail": f"expiry must be a real YYYY-MM-DD date, got {args.quote[0]}",
                   "publishable": False, "publication_state": "WITHHELD"}
    strike = int(args.quote[1]) if float(args.quote[1]).is_integer() else float(args.quote[1])
    side = args.quote[2]
    quote = quote_fn(expiry, strike, side)
    if not isinstance(quote, dict):
        return 5, _blocked_payload({"reason": "engine_unavailable",
                                    "detail": "engine returned a non-object JSON result"})
    if quote.get("status") == "blocked":
        return 3, _blocked_payload(quote)
    contract = {"expiry": expiry, "strike": strike, "side": side}
    return 0, _envelope("quote", [price_contract(contract, quote,
                                                 entry=args.entry, qty=args.qty)])


def cmd_top_picks(pick_fn=post_pick) -> tuple[int, dict]:
    pick = pick_fn()
    if not isinstance(pick, dict):
        return 5, _blocked_payload({"reason": "engine_unavailable",
                                    "detail": "engine returned a non-object JSON result"})
    if pick.get("status") == "blocked":
        return 3, _blocked_payload(pick)
    contracts = []
    for key in ("ce_candidates", "pe_candidates"):
        for candidate in pick.get(key) or []:
            if not isinstance(candidate, dict):
                continue
            quote = dict(candidate)
            quote.setdefault("spot", pick.get("spot"))
            quote.setdefault("market_open", pick.get("market_open"))
            quote.setdefault("as_of", pick.get("as_of"))
            contract = {"expiry": candidate.get("expiry") or pick.get("expiry"),
                        "strike": candidate.get("strike"),
                        "side": candidate.get("side")}
            priced = price_contract(contract, quote)
            priced["rank"] = candidate.get("rank")
            contracts.append(priced)
    payload = _envelope("top_picks", contracts)
    payload.update({"spot": pick.get("spot"), "expiry": pick.get("expiry"),
                    "direction": pick.get("direction"),
                    "preferred_side": pick.get("preferred_side"),
                    "market_open": pick.get("market_open")})
    return 0, payload


def cmd_position(quote_fn=post_quote, state_path=None) -> tuple[int, dict]:
    positions = open_positions(state_path or tracker_state_path())
    if not positions:
        payload = _envelope("position", [])
        payload["no_open_position"] = True
        return 0, payload
    contracts = []
    for position in positions:
        quote = quote_fn(position["expiry"], position["strike"], position["side"])
        if not isinstance(quote, dict) or quote.get("status") == "blocked":
            contracts.append({
                "position_id": position.get("id"), "expiry": position.get("expiry"),
                "strike": position.get("strike"), "side": position.get("side"),
                "status": "blocked",
                "reason": quote.get("reason") if isinstance(quote, dict) else "engine_unavailable",
                "detail": quote.get("detail") if isinstance(quote, dict) else None,
                "scenarios": None})
            continue
        contracts.append(price_contract(position, quote,
                                        entry=_num(position.get("entry_price")),
                                        qty=position.get("qty")))
    payload = _envelope("position", contracts)
    payload["no_open_position"] = False
    return 0, payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="strategy3-index-pricing")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--quote", nargs=3, metavar=("EXPIRY", "STRIKE", "SIDE"),
                       help="price one contract, e.g. --quote 2026-12-22 26500 CE")
    group.add_argument("--top-picks", action="store_true",
                       help="price the engine top CE/PE candidates")
    group.add_argument("--position", action="store_true",
                       help="price open tracker position(s)")
    parser.add_argument("--entry", type=float, default=None,
                        help="owner entry premium for breakeven/P&L (--quote only)")
    parser.add_argument("--qty", type=int, default=None,
                        help="quantity for total P&L (--quote only)")
    args = parser.parse_args(argv)
    if args.quote and args.quote[2] not in ("CE", "PE"):
        parser.error("side must be CE or PE")
    try:
        if args.quote:
            code, payload = cmd_quote(args)
        elif args.top_picks:
            code, payload = cmd_top_picks()
        else:
            code, payload = cmd_position()
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        code, payload = 5, _blocked_payload(
            {"reason": "engine_unavailable", "detail": str(exc)[:300]})
    except Exception as exc:
        code, payload = 3, {"status": "error", "reason": "index_pricing_failed",
                            "detail": f"{type(exc).__name__}: {exc}"[:300],
                            "publishable": False, "publication_state": "WITHHELD",
                            "modelCalls": 0, "tokenUsage": 0}
    print(json.dumps(payload, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
