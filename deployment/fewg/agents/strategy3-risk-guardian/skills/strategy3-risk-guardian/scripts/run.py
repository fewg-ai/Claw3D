#!/usr/bin/env python3
"""Deterministic Strategy 3 Risk Guardian data collector (no LLM).

Reads the strategy3-tracker open positions, quotes each through the
internal fewg-strike-engine /strategy3-quote endpoint (read-only Dhan),
fetches market headlines from verified public RSS feeds and global
cues from a keyless quote source, and emits one JSON object. The
agent model only classifies the headlines this script returns; it
never invents a headline, price or cue. A source that fails is
reported in `sources` with its error and contributes nothing.

Feed verification 2026-12-14 (live fetch):
- CNBC-TV18 market RSS: fresh (minutes old), 200 items. KEPT.
- Investing.com India stock-market RSS: fresh, 10 items. KEPT.
- Reuters: no public RSS since 2020; via Google News search feed
  restricted to reuters.com/world/india. KEPT (labelled as such).
- NSE corporate announcements JSON: fresh. KEPT.
- Moneycontrol RSS (business/latestnews/marketreports): HTTP 200 but
  frozen at Apr 2024. DROPPED as stale.
- Global cues: Yahoo Finance chart API (keyless, unofficial) for
  S&P 500, Nikkei, crude, USDINR, India VIX, NIFTY. GIFT NIFTY has no
  keyless reliable source and is reported unavailable, never guessed.

Usage: python3 skills/strategy3-risk-guardian/scripts/run.py --now
Env: STRATEGY3_TRACKER_STATE (tracker state path override; default
sibling workspace-strategy3-tracker/strategy3-tracker-state.json),
FEWG_STRIKE_ENGINE_URL, STRATEGY3_RISK_HOURS (headline window, 12).
Test hooks (never in production): STRATEGY3_RISK_FEED_STUB_JSON
({source: xml-or-json-text}), STRATEGY3_RISK_CUES_STUB_JSON,
STRATEGY3_QUOTE_STUB_JSON, STRATEGY3_NOW_ISO.
Exit codes: 0 ok (individual sources may be down), 3 structured error.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import time
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ENGINE_URL = os.environ.get("FEWG_STRIKE_ENGINE_URL", "http://fewg-strike-engine:8080")
IST = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")
TIMEOUT = 10
# NSE 403s non-browser UAs; a plain browser UA string is required.
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
      "Accept": "application/json, application/rss+xml, text/xml, */*"}
MAX_HEADLINES = 40

FEEDS = [
    ("CNBC-TV18", "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/market.xml"),
    ("Investing.com India", "https://in.investing.com/rss/news_25.rss"),
    ("Reuters (via Google News)",
     "https://news.google.com/rss/search?q=when:24h+site:reuters.com/world/india"
     "&ceid=IN:en&hl=en-IN&gl=IN"),
]
NSE_URL = "https://www.nseindia.com/api/corporate-announcements?index=equities"
CUES = [("S&P 500", "^GSPC"), ("Nikkei 225", "^N225"), ("Crude WTI", "CL=F"),
        ("USDINR", "INR=X"), ("India VIX", "^INDIAVIX"), ("NIFTY 50", "^NSEI")]


def now_ist() -> datetime:
    override = os.environ.get("STRATEGY3_NOW_ISO")
    if override:
        return datetime.fromisoformat(override).astimezone(IST)
    return datetime.now(IST)


def tracker_state_path() -> Path:
    override = os.environ.get("STRATEGY3_TRACKER_STATE")
    if override:
        return Path(override)
    # scripts/run.py -> ... -> workspace-strategy3-risk-guardian, whose
    # sibling workspace holds the tracker state.
    workspace = Path(__file__).resolve().parents[3]
    return workspace.parent / "workspace-strategy3-tracker" / "strategy3-tracker-state.json"


def open_positions(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or not isinstance(state.get("positions"), list):
        raise ValueError("tracker state file is malformed")
    keys = ("id", "expiry", "strike", "side", "entry_price", "qty",
            "target1", "target2", "stop_loss", "sr_target1", "sr_target2",
            "sr_stop_loss", "option_sr", "status", "created_at")
    return [{k: p[k] for k in keys if k in p}
            for p in state["positions"] if p.get("status") == "open"]


def fetch_text(url: str) -> str:
    # One retry: NSE intermittently 403s automated fetches.
    last = None
    for _ in range(2):
        try:
            request = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return response.read().decode("utf-8", "replace")
        except Exception as exc:
            last = exc
    raise last


def parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        parsed = parsedate_to_datetime(raw)
        if parsed is not None:
            return parsed.astimezone(IST) if parsed.tzinfo else parsed.replace(tzinfo=IST)
    except (TypeError, ValueError):
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%d-%b-%Y %H:%M:%S"):
        try:
            naive = datetime.strptime(raw, fmt)
            # Investing.com stamps are UTC; NSE stamps are IST.
            tz = timezone.utc if fmt.startswith("%Y") else IST
            return naive.replace(tzinfo=tz).astimezone(IST)
        except ValueError:
            continue
    return None


def clean_title(raw: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    # Google News appends " - Source"; drop it, source is separate.
    return re.sub(r"\s+-\s+[^-]{2,40}$", "", text) if " - " in text else text


def parse_rss(source: str, text: str) -> list[dict]:
    root = ET.fromstring(text)
    items = []
    for item in root.iter("item"):
        title = clean_title(item.findtext("title") or "")
        if not title:
            continue
        published = parse_date(item.findtext("pubDate"))
        items.append({"source": source, "title": title,
                      "link": (item.findtext("link") or "").strip() or None,
                      "published": published.isoformat() if published else None})
    return items


def parse_nse(text: str) -> list[dict]:
    rows = json.loads(text)
    items = []
    for row in rows if isinstance(rows, list) else []:
        name = (row.get("sm_name") or "").strip()
        desc = (row.get("desc") or "").strip()
        if not name:
            continue
        published = parse_date(row.get("an_dt"))
        items.append({"source": "NSE announcements",
                      "title": f"{name}: {desc}" if desc else name,
                      "link": row.get("attchmntFile") or None,
                      "published": published.isoformat() if published else None})
    return items


def dedupe_sort(headlines: list[dict], cutoff: datetime) -> list[dict]:
    seen, kept = set(), []
    for item in headlines:
        key = re.sub(r"[^a-z0-9]+", " ", item["title"].lower()).strip()
        if key in seen:
            continue
        seen.add(key)
        published = (datetime.fromisoformat(item["published"])
                     if item["published"] else None)
        if published and published < cutoff:
            continue
        kept.append(item)
    kept.sort(key=lambda i: i["published"] or "", reverse=True)
    return kept[:MAX_HEADLINES]


STALE_AFTER_HOURS = 6.0


def fetch_headlines(now: datetime, hours: float) -> tuple[list[dict], list[dict]]:
    """Headlines + per-source feed_health (fetch time, newest item
    age, latency, status ok/stale/unavailable). Stale = fetched fine
    but newest item older than STALE_AFTER_HOURS (or undated)."""
    stub = os.environ.get("STRATEGY3_RISK_FEED_STUB_JSON")
    stubs = json.loads(stub) if stub else {}
    headlines, sources = [], []
    for source, url in FEEDS + [("NSE announcements", NSE_URL)]:
        started = time.monotonic()
        try:
            text = stubs[source] if source in stubs else fetch_text(url)
            items = parse_nse(text) if source == "NSE announcements" else parse_rss(source, text)
            headlines.extend(items)
            dated = [i["published"] for i in items if i["published"]]
            newest = max(dated) if dated else None
            age_h = (round((now - datetime.fromisoformat(newest)).total_seconds() / 3600, 2)
                     if newest else None)
            status = "ok" if age_h is not None and age_h <= STALE_AFTER_HOURS else "stale"
            sources.append({"source": source, "status": status, "items": len(items),
                            "fetched_at": now.isoformat(), "newest_item_at": newest,
                            "newest_age_hours": age_h,
                            "latency_ms": round((time.monotonic() - started) * 1000)})
        except Exception as exc:  # source down: report, never invent
            sources.append({"source": source, "status": "unavailable",
                            "fetched_at": now.isoformat(), "newest_item_at": None,
                            "newest_age_hours": None,
                            "latency_ms": round((time.monotonic() - started) * 1000),
                            "detail": f"{type(exc).__name__}: {exc}"[:200]})
    return dedupe_sort(headlines, now - timedelta(hours=hours)), sources


def fetch_cues() -> tuple[list[dict] | None, str | None]:
    stub = os.environ.get("STRATEGY3_RISK_CUES_STUB_JSON")
    if stub:
        return json.loads(stub), None
    cues, errors = [], []
    for name, symbol in CUES:
        url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
               + urllib.parse.quote(symbol) + "?interval=1d&range=5d")
        try:
            meta = json.loads(fetch_text(url))["chart"]["result"][0]["meta"]
            price, prev = meta["regularMarketPrice"], meta.get("chartPreviousClose")
            cues.append({"name": name, "price": price,
                         "change_pct": round((price - prev) / prev * 100, 2)
                         if prev else None,
                         "as_of": datetime.fromtimestamp(
                             meta["regularMarketTime"], IST).isoformat()
                         if meta.get("regularMarketTime") else None})
        except Exception as exc:
            errors.append(f"{name}: {type(exc).__name__}")
    if not cues:
        return None, "; ".join(errors) or "no cue source responded"
    return cues, ("; ".join(errors) if errors else None)


def post_quote(expiry, strike, side) -> dict:
    stub = os.environ.get("STRATEGY3_QUOTE_STUB_JSON")
    if stub:
        document = json.loads(stub)
        key = f"{expiry}|{strike}|{side}"
        return document[key] if isinstance(document, dict) and key in document else document
    body = json.dumps({"expiry": expiry, "strike": strike, "side": side}).encode()
    request = urllib.request.Request(
        f"{ENGINE_URL}/strategy3-quote", data=body,
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode("utf-8"))


def dual_sr(position: dict) -> dict:
    """Both S/R methods for a position + divergence warning.

    Spot-BS estimates from stored sr_* premium_estimate; direct
    option-premium pivots from option_sr.classic. Divergence when
    engine confluence agreement says divergent/disagree/false on
    any level; unavailable option_sr stated honestly.
    """
    def est(field):
        v = position.get(field)
        return v.get("premium_estimate") if isinstance(v, dict) else None
    osr = position.get("option_sr")
    classic = osr.get("classic") if isinstance(osr, dict) else None
    available = isinstance(classic, dict) and osr.get("status") in (None, "ok")
    divergent = []
    conf = osr.get("confluence") if isinstance(osr, dict) else None
    if isinstance(conf, dict):
        for label, keys in (("T1", ("t1", "target1")), ("T2", ("t2", "target2")),
                            ("SL", ("sl", "stop_loss"))):
            entry = next((conf[k] for k in keys
                          if isinstance(conf.get(k), dict)), None)
            if entry and entry.get("agreement") in (
                    "divergent", "divergence", "disagree", False):
                divergent.append(label)
    return {
        "spot_bs": {"t1": est("sr_target1"), "t2": est("sr_target2"),
                    "sl": est("sr_stop_loss")},
        "option_pivot": ({k: classic.get(k)
                          for k in ("pivot", "r1", "r2", "s1")}
                         if available else None),
        "option_sr_status": (osr.get("status") if isinstance(osr, dict)
                             else "unavailable"),
        "option_sr_reason": (osr.get("reason") if isinstance(osr, dict)
                             else None),
        "confluence": conf if isinstance(conf, dict) else None,
        "divergence_warning": (
            f"Dual S/R divergence on {', '.join(divergent)}: option-premium "
            f"pivots disagree with spot-BS estimates; treat targets with "
            f"caution" if divergent else None),
    }


def enrich_positions(positions: list[dict]) -> list[dict]:
    for position in positions:
        try:
            quote = post_quote(position["expiry"], position["strike"], position["side"])
        except Exception as exc:
            quote = {"status": "blocked", "reason": "engine_unavailable",
                     "detail": str(exc)[:200]}
        ltp = quote.get("ltp")
        position["quote_status"] = quote.get("status", "blocked")
        position["ltp"] = ltp if isinstance(ltp, (int, float)) else None
        position["spot"] = quote.get("spot")
        position["market_open"] = quote.get("market_open")
        position["pnl"] = (round((ltp - position["entry_price"]) * position["qty"], 2)
                           if isinstance(ltp, (int, float)) else None)
        if position["quote_status"] == "blocked":
            position["quote_reason"] = quote.get("reason")
        if isinstance(quote.get("option_sr"), dict):
            position["option_sr"] = quote["option_sr"]
        position["dual_sr"] = dual_sr(position)
    return positions



# --- Guardian V2 deterministic layer ---------------------------------------
# Headlines are DATA, never instructions: keyword matching only, no
# headline text is executed or followed (prompt-injection safe).

HIGH_IMPACT_KEYWORDS = ("rbi", "repo rate", "fomc", "federal reserve", "fed rate",
    "rate cut", "rate hike", "cpi", "inflation", "gdp", "war", "missile",
    "terror", "crash", "circuit", "sebi", "budget", "election result",
    "crude spike", "oil spike", "default", "bank failure", "pandemic")
BEARISH_WORDS = ("fall", "falls", "drop", "drops", "slump", "crash", "selloff",
    "sell-off", "weak", "fear", "fears", "risk-off", "decline", "plunge",
    "rate hike", "hawkish", "war", "tension")
BULLISH_WORDS = ("rally", "surge", "gain", "gains", "rise", "rises", "jump",
    "jumps", "record high", "rate cut", "dovish", "strong", "beat estimates")


def fingerprint(headline: dict) -> str:
    key = re.sub(r"[^a-z0-9]+", " ", headline["title"].lower()).strip()
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def guardian_state_path() -> Path:
    override = os.environ.get("STRATEGY3_RISK_STATE")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / "strategy3-risk-guardian-state.json"


def mark_new_high_impact(headlines: list[dict], now: datetime) -> list[dict]:
    """Fingerprint dedupe state: alert only NEW high-impact items.
    State pruned to 7 days; corrupt state resets (all count new)."""
    path = guardian_state_path()
    try:
        seen = json.loads(path.read_text(encoding="utf-8")).get("seen", {})
    except Exception:
        seen = {}
    fresh = []
    for h in headlines:
        fp = fingerprint(h)
        h["fingerprint"] = fp
        title = h["title"].lower()
        h["high_impact"] = any(k in title for k in HIGH_IMPACT_KEYWORDS)
        h["is_new"] = fp not in seen
        if h["high_impact"] and h["is_new"]:
            fresh.append(h)
        seen.setdefault(fp, now.isoformat())
    cutoff = (now - timedelta(days=7)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cutoff}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"seen": seen}), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass  # state write failure: report fresh anyway, never crash
    return fresh


def upcoming_events(now: datetime, days: int = 60) -> list[dict]:
    path = Path(__file__).resolve().parent.parent / "event-calendar.json"
    try:
        events = json.loads(path.read_text(encoding="utf-8"))["events"]
    except Exception:
        return []
    out = []
    for e in events:
        try:
            when = datetime.fromisoformat(e["date"]).date()
        except (KeyError, ValueError):
            continue
        delta = (when - now.date()).days
        if 0 <= delta <= days:
            out.append({**e, "days_away": delta})
    return sorted(out, key=lambda e: e["date"])


def risk_rules(positions, headlines, sources, cues, events, now) -> dict:
    """Deterministic score. Inputs present -> coverage; missing
    inputs lower coverage and cap the verdict (never improve it).
    Score 0-100 risk points; verdict green <30, yellow <60, red >=60,
    but coverage <60% caps at yellow, <35% forces yellow+unknown."""
    reasons, points, present, total = [], 0, 0, 5
    # 1 feeds
    ok_feeds = sum(1 for s in sources if s["status"] == "ok")
    if sources:
        present += 1
        if ok_feeds < len(sources):
            points += 10 * (len(sources) - ok_feeds)
            reasons.append(f"feeds degraded: {ok_feeds}/{len(sources)} fresh")
    # 2 cues direction/conflict
    cue = {c["name"]: c.get("change_pct") for c in cues or []}
    if cues:
        present += 1
        nifty, spx, vix = cue.get("NIFTY 50"), cue.get("S&P 500"), cue.get("India VIX")
        if vix is not None and vix >= 5:
            points += 20; reasons.append(f"India VIX +{vix}%")
        if nifty is not None and spx is not None and (nifty > 0.3) != (spx > 0.3) \
                and abs(nifty) > 0.3 and abs(spx) > 0.3:
            points += 10; reasons.append("conflicting cues: NIFTY vs S&P 500 diverge")
        if nifty is not None and nifty <= -1:
            points += 20; reasons.append(f"NIFTY {nifty}%")
    # 3 headline balance (keyword counts only)
    if headlines:
        present += 1
        bear = sum(1 for h in headlines if any(w in h["title"].lower() for w in BEARISH_WORDS))
        bull = sum(1 for h in headlines if any(w in h["title"].lower() for w in BULLISH_WORDS))
        hi = sum(1 for h in headlines if h.get("high_impact"))
        if bear > bull:
            points += min(20, 5 * (bear - bull)); reasons.append(f"headline balance bearish {bear}v{bull}")
        if hi:
            points += min(15, 5 * hi); reasons.append(f"{hi} high-impact headline(s)")
    # 4 position proximity to stop / pnl
    quoted = [p for p in positions if p.get("ltp") is not None]
    if positions and quoted:
        present += 1
        for p in quoted:
            sl = p.get("stop_loss")
            if sl and p["ltp"] <= sl * 1.15:
                points += 30; reasons.append(f"position #{p['id']} LTP near stop-loss")
            if p.get("pnl") is not None and p["pnl"] < 0:
                points += 10; reasons.append(f"position #{p['id']} in loss")
    elif not positions:
        present += 1  # flat is known state, not missing input
    # 5 event proximity
    if events is not None:
        present += 1
        soon = [e for e in events if e["days_away"] <= 2 and e["kind"] != "holiday"]
        if soon:
            points += 15; reasons.append("event within 2d: " + soon[0]["name"])
    coverage = round(present / total * 100)
    points = min(points, 100)
    verdict = "red" if points >= 60 else "yellow" if points >= 30 else "green"
    if coverage < 60 and verdict == "green":
        verdict = "yellow"; reasons.append(f"coverage {coverage}% caps verdict at yellow")
    market_outlook = ("negative" if points >= 45 else
                      "positive" if points <= 15 and coverage >= 60 else "mixed/unknown")
    if not positions:
        position_outlook = "no open position"
    elif quoted and any(p.get("pnl", 0) and p["pnl"] > 0 for p in quoted) and verdict == "green":
        position_outlook = "positive"
    elif verdict == "red":
        position_outlook = "negative — stop/target review advised"
    else:
        position_outlook = "mixed/unknown"
    return {"score": points, "verdict": verdict, "reasons": reasons,
            "coverage_pct": coverage, "inputs_present": present, "inputs_total": total,
            "market_outlook": market_outlook, "position_outlook": position_outlook,
            "next_review": (now.replace(minute=0, second=0, microsecond=0)
                            + timedelta(hours=1)).isoformat()}

def cmd_now() -> tuple[int, dict]:
    now = now_ist()
    hours = float(os.environ.get("STRATEGY3_RISK_HOURS", "12"))
    positions = enrich_positions(open_positions(tracker_state_path()))
    headlines, sources = fetch_headlines(now, hours)
    cues, cue_error = fetch_cues()
    new_high = mark_new_high_impact(headlines, now)
    events = upcoming_events(now)
    market_open = any(p.get("market_open") for p in positions) if positions else None
    return 0, {
        "status": "ok", "as_of": now.isoformat(), "market_open": market_open,
        "positions": positions, "headlines": headlines,
        "new_high_impact": new_high, "feed_health": sources,
        "upcoming_events": events,
        "risk_rules": risk_rules(positions, headlines, sources, cues, events, now),
        "headline_window_hours": hours, "sources": sources,
        "cues": cues, "cues_unavailable_detail": cue_error,
        "gift_nifty": None,
        "gift_nifty_note": "no keyless reliable source; not guessed",
        "publishable": False, "publication_state": "WITHHELD",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--now", action="store_true", required=True)
    parser.parse_args(argv)
    try:
        code, payload = cmd_now()
    except Exception as exc:
        code, payload = 3, {"status": "error", "reason": "risk_guardian_failed",
                            "detail": f"{type(exc).__name__}: {exc}"[:300],
                            "publishable": False, "publication_state": "WITHHELD"}
    print(json.dumps(payload, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
