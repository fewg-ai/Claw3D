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
import html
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
            "sr_stop_loss", "status", "created_at")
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


def fetch_headlines(now: datetime, hours: float) -> tuple[list[dict], list[dict]]:
    stub = os.environ.get("STRATEGY3_RISK_FEED_STUB_JSON")
    stubs = json.loads(stub) if stub else {}
    headlines, sources = [], []
    for source, url in FEEDS + [("NSE announcements", NSE_URL)]:
        try:
            text = stubs[source] if source in stubs else fetch_text(url)
            items = parse_nse(text) if source == "NSE announcements" else parse_rss(source, text)
            headlines.extend(items)
            sources.append({"source": source, "status": "ok", "items": len(items)})
        except Exception as exc:  # source down: report, never invent
            sources.append({"source": source, "status": "unavailable",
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
    return positions


def cmd_now() -> tuple[int, dict]:
    now = now_ist()
    hours = float(os.environ.get("STRATEGY3_RISK_HOURS", "12"))
    positions = enrich_positions(open_positions(tracker_state_path()))
    headlines, sources = fetch_headlines(now, hours)
    cues, cue_error = fetch_cues()
    return 0, {
        "status": "ok", "as_of": now.isoformat(),
        "positions": positions, "headlines": headlines,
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
