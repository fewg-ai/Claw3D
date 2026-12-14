"""Unit tests for the strategy3-tracker runner (scripts/run.py).

Quotes and Telegram sends are injected fixtures; no network, no real
market data, no token. State lives in a temp file per test.
"""

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RUN_PY = Path(__file__).resolve().parent.parent / "scripts" / "run.py"
spec = importlib.util.spec_from_file_location("strategy3_tracker_run", RUN_PY)
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

MARKET_NOW = "2026-12-14T10:00:00+05:30"  # a Monday, in market hours
ADD = ["--add", "2026-12-22", "26100", "CE", "35.50", "65"]


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="strategy3-tracker-test-")
        self.state = str(Path(self.tmp) / "state.json")
        self.env = mock.patch.dict(os.environ, {
            "STRATEGY3_TRACKER_STATE": self.state,
            "STRATEGY3_NOW_ISO": MARKET_NOW,
        })
        self.env.start()
        self.sent = []

    def tearDown(self):
        self.env.stop()

    def invoke(self, argv, quote=None, sender=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = run.main(
                argv,
                quote_fn=quote or (lambda expiry, strike, side: {
                    "status": "ok", "expiry": expiry, "strike": strike,
                    "side": side, "ltp": 35.50, "as_of": MARKET_NOW}),
                sender=sender or self.record_send,
            )
        return code, json.loads(buf.getvalue())

    def record_send(self, text):
        self.sent.append(text)
        return True, "telegram"

    def quote_at(self, ltp):
        return lambda expiry, strike, side: {
            "status": "ok", "expiry": expiry, "strike": strike,
            "side": side, "ltp": ltp, "as_of": MARKET_NOW}

    def test_add_computes_levels(self):
        code, out = self.invoke(ADD)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["status"], "added")
        pos = out["position"]
        self.assertEqual(pos["id"], 1)
        self.assertEqual(pos["strike"], 26100)
        self.assertEqual(pos["target1"], 53.25)   # 35.50 * 1.5
        self.assertEqual(pos["target2"], 71.0)    # 35.50 * 2
        self.assertEqual(pos["stop_loss"], 24.85)  # 35.50 * 0.7
        self.assertFalse(out["publishable"])
        self.assertEqual(out["publication_state"], "WITHHELD")

    def test_add_rejects_bad_expiry_and_side(self):
        code, out = self.invoke(["--add", "2026-02-30", "26100", "CE", "35.50", "65"])
        self.assertEqual(code, 3)
        self.assertEqual(out["reason"], "invalid_expiry")
        code, out = self.invoke(["--add", "2026-12-22", "26100", "XX", "35.50", "65"])
        self.assertEqual(code, 3)
        self.assertEqual(out["status"], "error")

    def test_status_pnl_and_blocked_quote(self):
        self.invoke(ADD)
        code, out = self.invoke(["--status"], quote=self.quote_at(53.25))
        self.assertEqual(code, 0, out)
        row = out["open_positions"][0]
        self.assertEqual(row["ltp"], 53.25)
        self.assertEqual(row["pnl"], 1153.75)  # (53.25-35.50)*65
        self.assertEqual(row["pnl_pct"], 50.0)
        blocked = lambda expiry, strike, side: {
            "status": "blocked", "reason": "market_closed"}
        code, out = self.invoke(["--status"], quote=blocked)
        row = out["open_positions"][0]
        self.assertIsNone(row["ltp"])
        self.assertIsNone(row["pnl"])
        self.assertEqual(row["quote_reason"], "market_closed")

    def test_close_single_ambiguous_and_by_id(self):
        self.invoke(ADD)
        code, out = self.invoke(["--close"])
        self.assertEqual((code, out["status"]), (0, "closed"))
        code, out = self.invoke(["--close"])
        self.assertEqual((code, out["reason"]), (3, "no_open_position"))
        self.invoke(ADD)
        self.invoke(["--add", "2026-12-22", "25900", "PE", "40", "65"])
        code, out = self.invoke(["--close"])
        self.assertEqual((code, out["reason"]), (3, "ambiguous_close"))
        code, out = self.invoke(["--close", "2"])
        self.assertEqual((code, out["position"]["id"]), (0, 2))
        code, out = self.invoke(["--status"])
        self.assertEqual([p["id"] for p in out["open_positions"]], [3])

    def test_alert_target1_once_no_repeat(self):
        self.invoke(ADD)
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(54.0))
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out["alerts"]), 1)
        alert = out["alerts"][0]
        self.assertEqual(alert["kind"], "target1")
        self.assertEqual(alert["pnl"], 1202.5)  # (54-35.50)*65
        self.assertTrue(alert["delivered"])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Target1", self.sent[0])
        # Same crossing again: no repeat alert, no repeat send.
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(55.0))
        self.assertEqual(out["alerts"], [])
        self.assertEqual(len(self.sent), 1)

    def test_alert_target2_jump_marks_target1(self):
        self.invoke(ADD)
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(80.0))
        self.assertEqual([a["kind"] for a in out["alerts"]], ["target2"])
        # Falling back to the Target1 band must not alert Target1 late.
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(54.0))
        self.assertEqual(out["alerts"], [])

    def test_alert_stop_loss(self):
        self.invoke(ADD)
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(24.0))
        self.assertEqual([a["kind"] for a in out["alerts"]], ["stop_loss"])
        self.assertEqual(out["alerts"][0]["pnl"], -747.5)  # (24-35.50)*65

    def test_no_alert_between_levels_or_blocked(self):
        self.invoke(ADD)
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(40.0))
        self.assertEqual(out["alerts"], [])
        blocked = lambda expiry, strike, side: {
            "status": "blocked", "reason": "data_unavailable"}
        code, out = self.invoke(["--check-alerts"], quote=blocked)
        self.assertEqual((code, out["alerts"]), (0, []))
        self.assertEqual(self.sent, [])

    def test_alerts_run_24x7_outside_market_hours(self):
        # Owner directive 2026-12-14: no time/day gate. A crossing at
        # 08:00 IST (pre-market) and on a Sunday night both alert.
        self.invoke(ADD)
        with mock.patch.dict(os.environ,
                             {"STRATEGY3_NOW_ISO": "2026-12-14T08:00:00+05:30"}):
            code, out = self.invoke(["--check-alerts"], quote=self.quote_at(54.0))
        self.assertEqual(code, 0, out)
        self.assertEqual([a["kind"] for a in out["alerts"]], ["target1"])
        self.assertNotIn("market_hours", out)
        with mock.patch.dict(os.environ,
                             {"STRATEGY3_NOW_ISO": "2026-12-20T23:45:00+05:30"}):
            code, out = self.invoke(["--check-alerts"], quote=self.quote_at(80.0))
        self.assertEqual(code, 0, out)
        self.assertEqual([a["kind"] for a in out["alerts"]], ["target2"])

    def test_blocked_quote_outside_hours_record_only_no_crash(self):
        self.invoke(ADD)
        blocked = lambda expiry, strike, side: {
            "status": "blocked", "reason": "data_unavailable",
            "market_open": False}
        with mock.patch.dict(os.environ,
                             {"STRATEGY3_NOW_ISO": "2026-12-20T03:00:00+05:30"}):
            code, out = self.invoke(["--check-alerts"], quote=blocked)
        self.assertEqual((code, out["alerts"]), (0, []))
        self.assertEqual(self.sent, [])
        # Nothing was marked alerted: a later good quote still alerts.
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(54.0))
        self.assertEqual([a["kind"] for a in out["alerts"]], ["target1"])

    def test_status_passes_market_open_through(self):
        self.invoke(ADD)
        closed_quote = lambda expiry, strike, side: {
            "status": "ok", "expiry": expiry, "strike": strike,
            "side": side, "ltp": 40.0, "market_open": False,
            "as_of": "2026-12-14T15:30:00+05:30"}
        code, out = self.invoke(["--status"], quote=closed_quote)
        self.assertEqual(code, 0, out)
        row = out["open_positions"][0]
        self.assertFalse(row["market_open"])
        self.assertEqual(row["as_of"], "2026-12-14T15:30:00+05:30")

    def test_unconfigured_telegram_records_without_send(self):
        self.invoke(ADD)
        code, out = self.invoke(
            ["--check-alerts"], quote=self.quote_at(54.0),
            sender=lambda text: (False, "not_configured"))
        alert = out["alerts"][0]
        self.assertFalse(alert["delivered"])
        self.assertEqual(alert["delivery"], "not_configured")
        code, out = self.invoke(
            ["--check-alerts"], quote=self.quote_at(54.0),
            sender=lambda text: (False, "not_configured"))
        self.assertEqual(out["alerts"], [])  # recorded once, no repeat

    def test_failed_send_retries_then_succeeds(self):
        self.invoke(ADD)
        attempts = []

        def flaky(text):
            attempts.append(text)
            return (len(attempts) > 1), ("telegram" if len(attempts) > 1
                                          else "send_failed")
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(54.0),
                                sender=flaky)
        self.assertFalse(out["alerts"][0]["delivered"])
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(54.0),
                                sender=flaky)
        self.assertTrue(out["alerts"][0]["delivered"])
        code, out = self.invoke(["--check-alerts"], quote=self.quote_at(54.0),
                                sender=flaky)
        self.assertEqual(out["alerts"], [])
        self.assertEqual(len(attempts), 2)

    def test_state_survives_and_is_atomic_json(self):
        self.invoke(ADD)
        state = json.loads(Path(self.state).read_text())
        self.assertEqual(len(state["positions"]), 1)
        self.assertFalse(Path(self.state + ".tmp").exists())


if __name__ == "__main__":
    unittest.main()
