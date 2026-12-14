#!/usr/bin/env python3
"""Deterministic Strategy 3 position tracker (zero model tokens).

The owner confirms a manually bought NIFTY option position; this
script stores it, quotes it through the internal fewg-strike-engine
/strategy3-quote endpoint (read-only Dhan data, dhan_readonly), and
detects S/R-based target/stop-loss crossings (spot level or premium
estimate, captured from the engine pick/quote at --add time) plus
the % fallback Target1 (+50%), Target2 (+100%) and stop-loss (-30%). All maths (targets, stop-loss, P&L) is computed here;
the model never estimates a price. No order is ever placed.

Usage (from the agent workspace):
  python3 skills/strategy3-tracker/scripts/run.py --add <expiry> <strike> <side> <entry_price> <qty>
  python3 skills/strategy3-tracker/scripts/run.py --status
  python3 skills/strategy3-tracker/scripts/run.py --close [id]
  python3 skills/strategy3-tracker/scripts/run.py --check-alerts

State: one JSON file in the agent workspace
(strategy3-tracker-state.json, override STRATEGY3_TRACKER_STATE).
The deploy seed copies agent files over the workspace without
deleting extra files, so the state file survives redeploys. Writes
are atomic (temp file + os.replace) under an advisory file lock.

Alerts: --check-alerts runs from a zero-AI gateway command cron
every 5 minutes ONLY in the trading window
weekdays 09:15-15:30 IST (owner side-ask 2026-12-14, supersedes
24x7). Cron fires */5 9-15 Mon-Fri; this script additionally
gates on clock window and engine quote market_open (holidays),
exiting quietly with status market_closed outside it. A first crossing is recorded in
state and, when the Telegram group/topic ids are configured in the
environment, sent to the tracker topic via the Telegram Bot API
(token read from the managed token file, never printed or logged).
With ids unset the alert is recorded in state and returned in JSON
only. A failed send is retried on later checks (max 3 attempts);
a delivered or unconfigured alert never repeats.

Exit codes: 0 ok, 3 structured error/blocked. Output is always one
JSON object. Test hooks (never set in production):
STRATEGY3_QUOTE_STUB_JSON, STRATEGY3_PICK_STUB_JSON,
STRATEGY3_NOW_ISO.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

ENGINE_URL = os.environ.get("FEWG_STRIKE_ENGINE_URL", "http://fewg-strike-engine:8080")
IST = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")
MAX_SEND_ATTEMPTS = 3
DEFAULT_TOKEN_FILE = "/home/node/.openclaw/fewg-secrets/telegram-bot-token"
_TIMEOUT_SECONDS = 15


def state_path() -> Path:
    override = os.environ.get("STRATEGY3_TRACKER_STATE")
    if override:
        return Path(override)
    # scripts/run.py -> skill dir -> skills/ -> agent workspace root.
    return Path(__file__).resolve().parents[3] / "strategy3-tracker-state.json"


def now_ist() -> datetime:
    override = os.environ.get("STRATEGY3_NOW_ISO")
    if override:
        return datetime.fromisoformat(override).astimezone(IST)
    return datetime.now(IST)


def money(value: float) -> float:
    return round(float(value), 2)


def levels(entry_price: float) -> dict:
    return {
        "target1": money(entry_price * 1.5),
        "target2": money(entry_price * 2.0),
        "stop_loss": money(entry_price * 0.7),
    }


# --- state ---------------------------------------------------------------

def load_state(path: Path) -> dict:
    if not path.is_file():
        return {"version": 1, "next_id": 1, "positions": []}
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or not isinstance(state.get("positions"), list):
        raise ValueError("tracker state file is malformed")
    state.setdefault("version", 1)
    state.setdefault("next_id", len(state["positions"]) + 1)
    return state


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(state, indent=2, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


@contextmanager
def locked_state(path: Path):
    """Yield (state, save) under an advisory lock; save is atomic."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_handle = open(path.with_name(path.name + ".lock"), "a+")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX)
        state = load_state(path)
        yield state, lambda: save_state(path, state)
    finally:
        fcntl.flock(lock_handle, fcntl.LOCK_UN)
        lock_handle.close()


# --- engine quote ----------------------------------------------------------

def post_quote(expiry: str, strike, side: str, engine_url: str = ENGINE_URL) -> dict:
    stub = os.environ.get("STRATEGY3_QUOTE_STUB_JSON")
    if stub:
        document = json.loads(stub)
        key = f"{expiry}|{strike}|{side}"
        if isinstance(document, dict) and key in document:
            return document[key]
        return document
    body = json.dumps({"expiry": expiry, "strike": strike, "side": side}).encode("utf-8")
    request = urllib.request.Request(
        f"{engine_url}/strategy3-quote",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode("utf-8"))


def post_pick(engine_url: str = ENGINE_URL) -> dict:
    stub = os.environ.get("STRATEGY3_PICK_STUB_JSON")
    if stub:
        return json.loads(stub)
    request = urllib.request.Request(
        f"{engine_url}/strategy3-pick", data=b"{}",
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode("utf-8"))


SR_FIELDS = ("sr_target1", "sr_target2", "sr_stop_loss")
# Spot level names per side: CE targets resistance, stops at support;
# PE targets support, stops at resistance.
SR_LEVEL_NAMES = {"CE": ("r1", "r2", "s1"), "PE": ("s1", "s2", "r1")}


def _sr_value(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    spot_level, level_name = value.get("spot_level"), value.get("level_name")
    if not isinstance(spot_level, (int, float)) or not level_name:
        return None
    estimate = value.get("premium_estimate")
    return {"spot_level": float(spot_level), "level_name": str(level_name),
            "premium_estimate": float(estimate)
            if isinstance(estimate, (int, float)) else None}


def fetch_sr_levels(expiry, strike, side, pick_fn, quote_fn) -> dict:
    """Capture S/R levels for a position; never fatal, nulls if absent.

    Preferred: the matching candidate in the engine pick (carries
    premium estimates). Fallback: quote pivots give the spot levels
    with premium_estimate null. Any failure yields all-null levels
    and the position keeps % fallback alerts only.
    """
    empty = {field: None for field in SR_FIELDS}
    empty["option_sr"] = None
    try:
        pick = pick_fn()
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        pick = None
    if isinstance(pick, dict):
        for key in ("ce_candidates", "pe_candidates", "candidates"):
            for candidate in pick.get(key) or []:
                if not isinstance(candidate, dict):
                    continue
                if (candidate.get("expiry") == expiry
                        and candidate.get("side") == side
                        and float(candidate.get("strike", -1)) == float(strike)):
                    levels = {f: _sr_value(candidate.get(f)) for f in SR_FIELDS}
                    levels["option_sr"] = _option_sr_value(
                        candidate.get("option_sr"))
                    if any(levels.values()):
                        return levels
    try:
        quote = quote_fn(expiry, strike, side)
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return empty
    if isinstance(quote, dict) and isinstance(quote.get("pivots"), dict):
        pivots = quote["pivots"]
        levels = {}
        for field, name in zip(SR_FIELDS, SR_LEVEL_NAMES[side]):
            value = pivots.get(name)
            levels[field] = ({"spot_level": float(value),
                              "level_name": name.upper(),
                              "premium_estimate": None}
                             if isinstance(value, (int, float)) else None)
        levels["option_sr"] = _option_sr_value(quote.get("option_sr"))
        if any(levels.values()):
            return levels
    return empty


def _option_sr_value(value) -> dict | None:
    """Sanitize engine option_sr for storage; None if absent/malformed.

    Keeps status/prev_date/prev_ohlc/classic/traditional/confluence
    numeric leaves only; unavailable status kept with reason so the
    display can say so honestly instead of inventing levels.
    """
    if not isinstance(value, dict):
        return None
    if value.get("status") not in (None, "ok"):
        return {"status": str(value.get("status")),
                "reason": value.get("reason")}
    out = {"status": "ok", "prev_date": value.get("prev_date")}
    for section in ("prev_ohlc", "classic", "traditional"):
        raw = value.get(section)
        out[section] = ({k: float(v) for k, v in raw.items()
                         if isinstance(v, (int, float))
                         and not isinstance(v, bool)}
                        if isinstance(raw, dict) else None)
    conf = value.get("confluence")
    out["confluence"] = conf if isinstance(conf, dict) else None
    return out


def quote_ltp(position: dict, quote_fn) -> tuple[float | None, dict]:
    """Return (ltp, quote) or (None, quote) when blocked/unavailable."""
    try:
        quote = quote_fn(position["expiry"], position["strike"], position["side"])
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        return None, {"status": "blocked", "reason": "engine_unavailable", "detail": str(exc)}
    if not isinstance(quote, dict):
        return None, {"status": "blocked", "reason": "engine_unavailable",
                      "detail": "engine returned a non-object JSON result"}
    ltp = quote.get("ltp")
    if quote.get("status") == "blocked" or not isinstance(ltp, (int, float)):
        return None, quote
    return float(ltp), quote


# --- Telegram alert delivery ----------------------------------------------
# Announce-to-topic delivery for command cron payloads is not verified
# in-tree for OpenClaw 2026.12.2 (only the pooja --command payload is),
# so alerts go through the Bot API directly. The token is read from
# the managed token file and never printed, logged or put in output.

def telegram_target() -> tuple[int, int] | None:
    group = os.environ.get("FEWG_TELEGRAM_STRATEGY3_GROUP_ID", "").strip()
    topic = os.environ.get("FEWG_TELEGRAM_STRATEGY3_TRACKER_TOPIC_ID", "").strip()
    if not group or not topic:
        return None
    try:
        return int(group), int(topic)
    except ValueError:
        return None


def send_telegram(text: str) -> tuple[bool, str]:
    """Send one message to the tracker topic. Returns (ok, note)."""
    target = telegram_target()
    if target is None:
        return False, "not_configured"
    token_file = os.environ.get("STRATEGY3_TELEGRAM_TOKEN_FILE", DEFAULT_TOKEN_FILE)
    try:
        token = Path(token_file).read_text(encoding="utf-8").strip()
    except OSError:
        return False, "token_file_unavailable"
    if not token:
        return False, "token_file_unavailable"
    group_id, topic_id = target
    body = json.dumps({
        "chat_id": group_id,
        "message_thread_id": topic_id,
        "text": text,
    }).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            document = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return False, f"send_failed_http_{exc.code}"
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return False, "send_failed"
    if isinstance(document, dict) and document.get("ok") is True:
        return True, "telegram"
    return False, "send_failed"


def alert_text(position: dict, kind: str, ltp: float,
               trigger: str = "premium_pct", spot=None) -> str:
    label = {"target1": "Target1", "target2": "Target2",
             "stop_loss": "Stop-loss"}[kind]
    sr = position.get("sr_" + kind)
    if trigger == "spot_level" and sr:
        why = (f"spot {spot} crossed S/R level {sr['level_name']} "
               f"{sr['spot_level']}")
    elif trigger == "sr_premium_estimate" and sr:
        why = (f"LTP {ltp} hit S/R premium estimate "
               f"{sr['premium_estimate']} (spot {sr['level_name']} "
               f"{sr['spot_level']})")
    else:
        pct = {"target1": "+50%", "target2": "+100%",
               "stop_loss": "-30%"}[kind]
        why = f"LTP {ltp} hit % fallback level {position[kind]} ({pct})"
    pnl = money((ltp - position["entry_price"]) * position["qty"])
    return (
        f"Strategy 3 tracker alert: {label} hit for NIFTY {position['strike']} "
        f"{position['side']} expiry {position['expiry']} (position #{position['id']}) "
        f"— trigger: {why}.\n"
        f"Entry {position['entry_price']} x {position['qty']} qty, LTP {ltp}, "
        f"P&L {pnl}. % fallback Target1 {position['target1']}, Target2 "
        f"{position['target2']}, stop-loss {position['stop_loss']}.\n"
        f"No order has been placed; act manually in your broker app if you choose."
    )


# --- commands --------------------------------------------------------------

def public_position(position: dict) -> dict:
    return {key: position[key] for key in (
        "id", "expiry", "strike", "side", "entry_price", "qty",
        "target1", "target2", "stop_loss", "sr_target1", "sr_target2",
        "sr_stop_loss", "option_sr", "status", "created_at",
        "closed_at", "alerted") if key in position}


def cmd_add(args, path: Path, pick_fn=post_pick, quote_fn=post_quote) -> tuple[int, dict]:
    try:
        expiry = datetime.strptime(args.expiry, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return 3, {"status": "error", "reason": "invalid_expiry",
                   "detail": f"expiry must be a real YYYY-MM-DD date, got {args.expiry}"}
    strike = int(args.strike) if float(args.strike).is_integer() else float(args.strike)
    if strike <= 0 or args.entry_price <= 0 or args.qty <= 0:
        return 3, {"status": "error", "reason": "invalid_position",
                   "detail": "strike, entry_price and qty must be positive"}
    sr_levels = fetch_sr_levels(expiry, strike, args.side, pick_fn, quote_fn)
    with locked_state(path) as (state, save):
        position = {
            "id": state["next_id"],
            "expiry": expiry,
            "strike": strike,
            "side": args.side,
            "entry_price": money(args.entry_price),
            "qty": args.qty,
            **levels(args.entry_price),
            **sr_levels,
            "status": "open",
            "created_at": now_ist().isoformat(),
            "closed_at": None,
            "alerted": {"target1": False, "target2": False, "stop_loss": False},
            "alert_attempts": {"target1": 0, "target2": 0, "stop_loss": 0},
            "alerts": [],
        }
        state["next_id"] += 1
        state["positions"].append(position)
        save()
    return 0, {"status": "added", "position": public_position(position),
               "publishable": False, "publication_state": "WITHHELD"}


def cmd_status(path: Path, quote_fn) -> tuple[int, dict]:
    state = load_state(path)
    rows = []
    for position in state["positions"]:
        if position["status"] != "open":
            continue
        row = public_position(position)
        ltp, quote = quote_ltp(position, quote_fn)
        if ltp is None:
            row.update({"ltp": None, "pnl": None, "pnl_pct": None,
                        "quote_status": quote.get("status", "blocked"),
                        "quote_reason": quote.get("reason"),
                        "market_open": quote.get("market_open")})
        else:
            row.update({
                "ltp": ltp,
                "pnl": money((ltp - position["entry_price"]) * position["qty"]),
                "pnl_pct": money((ltp / position["entry_price"] - 1) * 100),
                "quote_status": quote.get("status", "ok"),
                "market_open": quote.get("market_open"),
                "as_of": quote.get("as_of"),
                "spot": quote.get("spot"),
                "pivots": quote.get("pivots"),
                "option_sr": (_option_sr_value(quote.get("option_sr"))
                              or row.get("option_sr")),
            })
        rows.append(row)
    return 0, {"status": "ok", "open_positions": rows,
               "publishable": False, "publication_state": "WITHHELD"}


def cmd_close(args, path: Path) -> tuple[int, dict]:
    with locked_state(path) as (state, save):
        open_positions = [p for p in state["positions"] if p["status"] == "open"]
        if args.close is None:
            if not open_positions:
                return 3, {"status": "error", "reason": "no_open_position",
                           "detail": "no open position to close"}
            if len(open_positions) > 1:
                ids = ", ".join(str(p["id"]) for p in open_positions)
                return 3, {"status": "error", "reason": "ambiguous_close",
                           "detail": f"multiple open positions ({ids}); close by id"}
            target = open_positions[0]
        else:
            target = next((p for p in open_positions if p["id"] == args.close), None)
            if target is None:
                return 3, {"status": "error", "reason": "position_not_found",
                           "detail": f"no open position with id {args.close}"}
        target["status"] = "closed"
        target["closed_at"] = now_ist().isoformat()
        save()
    return 0, {"status": "closed", "position": public_position(target),
               "publishable": False, "publication_state": "WITHHELD"}


def crossed(position: dict, ltp: float, spot=None) -> tuple[str, str] | None:
    """First un-alerted crossing as (kind, trigger), or None.

    Triggers: spot_level (spot crossed the stored S/R level),
    sr_premium_estimate (LTP hit the S/R premium estimate),
    premium_pct (LTP hit the % fallback). Positions stored before
    S/R fields existed simply have no S/R triggers.
    """
    alerted = position.get("alerted") or {}
    for kind in ("target2", "target1", "stop_loss"):
        if alerted.get(kind):
            continue
        sr = position.get("sr_" + kind)
        if sr and isinstance(spot, (int, float)):
            level = sr["spot_level"]
            # CE: targets above, stop below. PE: targets below, stop above.
            up = (position["side"] == "CE") == (kind != "stop_loss")
            if (up and spot >= level) or (not up and spot <= level):
                return kind, "spot_level"
        if sr and sr.get("premium_estimate") is not None:
            estimate = sr["premium_estimate"]
            if (kind != "stop_loss" and ltp >= estimate) or \
                    (kind == "stop_loss" and ltp <= estimate):
                return kind, "sr_premium_estimate"
        if (kind != "stop_loss" and ltp >= position[kind]) or \
                (kind == "stop_loss" and ltp <= position[kind]):
            return kind, "premium_pct"
    return None


def in_trading_window(moment: datetime) -> bool:
    return (moment.weekday() < 5
            and (9, 15) <= (moment.hour, moment.minute) <= (15, 30))


def cmd_check_alerts(path: Path, quote_fn, sender) -> tuple[int, dict]:
    # Trading window only (owner side-ask 2026-12-14): weekdays
    # 09:15-15:30 IST. Outside it, exit quietly without quoting.
    # Inside it, a quote with market_open false (holiday) is also
    # quiet; blocked quotes remain record-only, retry next check.
    moment = now_ist()
    if not in_trading_window(moment):
        return 0, {"status": "market_closed", "alerts": [],
                   "reason": "outside_trading_window",
                   "publishable": False, "publication_state": "WITHHELD"}
    alerts = []
    with locked_state(path) as (state, save):
        for position in state["positions"]:
            if position["status"] != "open":
                continue
            ltp, quote = quote_ltp(position, quote_fn)
            if quote.get("market_open") is False:
                continue  # holiday/closed per engine: quiet
            if ltp is None:
                continue  # blocked quote: no alert, retry next check
            position.setdefault("alerted", {"target1": False,
                                            "target2": False,
                                            "stop_loss": False})
            position.setdefault("alert_attempts", {"target1": 0,
                                                   "target2": 0,
                                                   "stop_loss": 0})
            position.setdefault("alerts", [])
            spot = quote.get("spot")
            hit = crossed(position, ltp, spot)
            if hit is None:
                continue
            kind, trigger = hit
            delivered, note = sender(alert_text(position, kind, ltp,
                                                trigger, spot))
            position["alert_attempts"][kind] += 1
            # No repeat spam: a delivered or unconfigured alert is final.
            # A failed send retries on later checks, capped, then final.
            final = delivered or note == "not_configured" or \
                position["alert_attempts"][kind] >= MAX_SEND_ATTEMPTS
            if final:
                position["alerted"][kind] = True
                if kind == "target2":
                    position["alerted"]["target1"] = True
            record = {
                "position_id": position["id"], "kind": kind,
                "trigger": trigger, "spot": spot, "ltp": ltp,
                "pnl": money((ltp - position["entry_price"]) * position["qty"]),
                "at": moment.isoformat(), "delivered": delivered,
                "delivery": note, "attempt": position["alert_attempts"][kind],
            }
            position["alerts"].append(record)
            alerts.append(record)
        save()
    return 0, {"status": "ok", "alerts": alerts,
               "publishable": False, "publication_state": "WITHHELD"}


def main(argv: list[str] | None = None, *, quote_fn=post_quote,
         pick_fn=post_pick, sender=send_telegram) -> int:
    parser = argparse.ArgumentParser(prog="strategy3-tracker")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--add", nargs=5,
                       metavar=("EXPIRY", "STRIKE", "SIDE", "ENTRY_PRICE", "QTY"))
    group.add_argument("--status", action="store_true")
    group.add_argument("--close", nargs="?", const=None, type=int, metavar="ID",
                       default=argparse.SUPPRESS)
    group.add_argument("--check-alerts", action="store_true")
    args = parser.parse_args(argv)
    path = state_path()
    try:
        if args.add:
            expiry, strike, side, entry_price, qty = args.add
            if side not in ("CE", "PE"):
                raise ValueError(f"side must be CE or PE, got {side}")
            add_args = argparse.Namespace(
                expiry=expiry, strike=float(strike), side=side,
                entry_price=float(entry_price), qty=int(qty))
            code, result = cmd_add(add_args, path, pick_fn, quote_fn)
        elif args.status:
            code, result = cmd_status(path, quote_fn)
        elif hasattr(args, "close"):
            code, result = cmd_close(args, path)
        else:
            code, result = cmd_check_alerts(path, quote_fn, sender)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        code, result = 3, {"status": "error", "reason": "tracker_error",
                           "detail": str(exc), "publishable": False,
                           "publication_state": "WITHHELD"}
    result.setdefault("modelCalls", 0)
    result.setdefault("tokenUsage", 0)
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
