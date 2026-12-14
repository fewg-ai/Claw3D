#!/usr/bin/env python3
"""Fixture tests for the Risk Guardian collector (no network)."""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run.py"
spec = importlib.util.spec_from_file_location("risk_run", SCRIPT)
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 14, 18, 0, tzinfo=IST)

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Nifty ends flat &amp; cautious</title><link>https://example.com/a</link>
<pubDate>Mon, 14 Dec 2026 17:30:00 +0530</pubDate></item>
<item><title>Old story</title><link>https://example.com/old</link>
<pubDate>Sun, 13 Dec 2026 10:00:00 +0530</pubDate></item>
</channel></rss>"""

RSS_DUP = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Nifty ends flat &amp; cautious - Reuters</title><link>https://example.com/b</link>
<pubDate>Mon, 14 Dec 2026 17:35:00 +0530</pubDate></item>
<item><title>Crude jumps on supply fears</title><link>https://example.com/c</link>
<pubDate>2026-12-14 11:00:00</pubDate></item>
</channel></rss>"""

NSE = json.dumps([{"an_dt": "14-Dec-2026 17:55:50",
                   "sm_name": "Acme Ltd", "desc": "Board Meeting",
                   "attchmntFile": "https://example.com/f.pdf"}])


class ParseTests(unittest.TestCase):
    def test_rss_parse_and_dates(self):
        items = run.parse_rss("CNBC-TV18", RSS)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["title"], "Nifty ends flat & cautious")
        self.assertEqual(items[0]["published"], "2026-12-14T17:30:00+05:30")

    def test_naive_investing_date_is_utc(self):
        items = run.parse_rss("Investing.com India", RSS_DUP)
        crude = [i for i in items if "Crude" in i["title"]][0]
        self.assertEqual(crude["published"], "2026-12-14T16:30:00+05:30")

    def test_nse_parse(self):
        items = run.parse_nse(NSE)
        self.assertEqual(items[0]["title"], "Acme Ltd: Board Meeting")
        self.assertEqual(items[0]["published"], "2026-12-14T17:55:50+05:30")

    def test_dedupe_and_window(self):
        headlines = run.parse_rss("CNBC-TV18", RSS) + run.parse_rss("Reuters", RSS_DUP)
        kept = run.dedupe_sort(headlines, NOW - timedelta(hours=12))
        titles = [h["title"] for h in kept]
        self.assertEqual(titles.count("Nifty ends flat & cautious"), 1)
        self.assertNotIn("Old story", titles)
        self.assertEqual(kept[0]["published"], max(h["published"] for h in kept))


class StateTests(unittest.TestCase):
    def test_open_positions_only(self):
        state = {"positions": [
            {"id": 1, "expiry": "2026-12-22", "strike": 26500, "side": "CE",
             "entry_price": 38.6, "qty": 65, "status": "open"},
            {"id": 2, "expiry": "2026-12-22", "strike": 25200, "side": "PE",
             "entry_price": 31.7, "qty": 65, "status": "closed"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text(json.dumps(state))
            positions = run.open_positions(path)
            self.assertEqual([p["id"] for p in positions], [1])
            self.assertEqual(run.open_positions(Path(tmp) / "missing.json"), [])

    def test_malformed_state_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text('{"positions": {}}')
            with self.assertRaises(ValueError):
                run.open_positions(path)


class EndToEndStubTests(unittest.TestCase):
    def test_cmd_now_with_stubs(self):
        state = {"positions": [
            {"id": 1, "expiry": "2026-12-22", "strike": 26500, "side": "CE",
             "entry_price": 38.6, "qty": 65, "target1": 57.9, "target2": 77.2,
             "stop_loss": 27.02, "status": "open"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text(json.dumps(state))
            env = {
                "STRATEGY3_TRACKER_STATE": str(path),
                "STRATEGY3_NOW_ISO": NOW.isoformat(),
                "STRATEGY3_RISK_FEED_STUB_JSON": json.dumps({
                    "CNBC-TV18": RSS, "Investing.com India": RSS_DUP,
                    "Reuters (via Google News)": RSS_DUP,
                    "NSE announcements": NSE}),
                "STRATEGY3_RISK_CUES_STUB_JSON": json.dumps(
                    [{"name": "Crude WTI", "price": 78.02, "change_pct": -4.86}]),
                "STRATEGY3_QUOTE_STUB_JSON": json.dumps(
                    {"status": "ok", "ltp": 41.0, "spot": 25931.5,
                     "market_open": False}),
            }
            old = {k: os.environ.get(k) for k in env}
            os.environ.update(env)
            try:
                code, payload = run.cmd_now()
            finally:
                for key, value in old.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
        self.assertEqual(code, 0)
        self.assertFalse(payload["publishable"])
        self.assertEqual(payload["positions"][0]["pnl"], 156.0)
        self.assertEqual(payload["positions"][0]["ltp"], 41.0)
        self.assertTrue(all(s["status"] == "ok" for s in payload["sources"]))
        self.assertIsNone(payload["gift_nifty"])
        titles = [h["title"] for h in payload["headlines"]]
        self.assertEqual(len(titles), len(set(titles)))


if __name__ == "__main__":
    sys.exit(unittest.main())
