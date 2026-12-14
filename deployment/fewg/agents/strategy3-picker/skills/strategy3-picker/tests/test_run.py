"""Unit tests for the strategy3-picker runner (scripts/run.py).

The engine POST is an injected fixture; no network, no real data.
"""

import contextlib
import importlib.util
import io
import json
import unittest
from pathlib import Path

RUN_PY = Path(__file__).resolve().parent.parent / "scripts" / "run.py"
spec = importlib.util.spec_from_file_location("strategy3_picker_run", RUN_PY)
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

ENGINE_OK = {
    "status": "ok",
    "as_of": "2026-12-14T10:00:00+05:30",
    "spot": 26050.0,
    "prev_close": 26120.0,
    "day_change_pct": -0.27,
    "direction": "negative",
    "side": "CE",
    "expiry": "2026-12-22",
    "current_expiry": "2026-12-15",
    "pivots": {"pivot": 26080.0, "s1": 26010.0, "s2": 25940.0,
               "s3": 25870.0, "r1": 26150.0, "r2": 26220.0, "r3": 26290.0},
    "candidates": [{
        "rank": 1, "strike": 26100, "side": "CE", "expiry": "2026-12-22",
        "ltp": 35.0, "bid": 34.5, "ask": 35.5, "volume": 123456,
        "oi": 7890, "buy_at": 35.5, "buy_at_source": "ask",
        "target1": 53.25, "target2": 71.0, "stop_loss": 24.85,
        "sr_target1": {"spot_level": 26150.0, "level_name": "R1",
                       "premium_estimate": 48.0},
        "sr_target2": {"spot_level": 26220.0, "level_name": "R2",
                       "premium_estimate": 60.0},
        "sr_stop_loss": {"spot_level": 26010.0, "level_name": "S1",
                         "premium_estimate": 22.0},
        "lot_size": 65,
    }],
    "publishable": False,
    "publication_state": "WITHHELD",
}


class PickerTest(unittest.TestCase):
    def invoke(self, post):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = run.main(["--now"], post=post)
        return code, json.loads(buf.getvalue())

    def test_ok_passthrough_with_how_to_buy(self):
        code, out = self.invoke(lambda: (200, json.loads(json.dumps(ENGINE_OK))))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["spot"], 26050.0)
        self.assertEqual(out["pivots"]["s1"], 26010.0)
        candidate = out["candidates"][0]
        self.assertEqual(candidate["buy_at"], 35.5)
        self.assertIn("65 qty (1 lot)", candidate["how_to_buy"])
        self.assertIn("limit order near the ask 35.5", candidate["how_to_buy"])
        self.assertIn("SR Target1 ~48.0 (spot R1 26150.0)",
                      candidate["how_to_buy"])
        self.assertIn("% fallback Target1 53.25", candidate["how_to_buy"])
        self.assertEqual(candidate["sr_target2"]["level_name"], "R2")
        self.assertFalse(out["publishable"])
        self.assertEqual(out["publication_state"], "WITHHELD")
        self.assertEqual(out["modelCalls"], 0)

    def test_market_closed_last_data_passthrough(self):
        # 24x7: closed market returns last available data with
        # market_open false; the script passes it through unchanged
        # (agent labels it) and how_to_buy is built as usual.
        payload = json.loads(json.dumps(ENGINE_OK))
        payload["market_open"] = False
        payload["as_of"] = "2026-12-14T15:30:00+05:30"
        code, out = self.invoke(lambda: (200, payload))
        self.assertEqual(code, 0, out)
        self.assertFalse(out["market_open"])
        self.assertEqual(out["as_of"], "2026-12-14T15:30:00+05:30")
        self.assertIn("65 qty (1 lot)", out["candidates"][0]["how_to_buy"])
        self.assertFalse(out["publishable"])

    def test_both_sides_with_caution_passthrough(self):
        # Both CE and PE shown (owner directive 2026-12-14):
        # preferred_side + caution pass through verbatim and
        # how_to_buy is built for candidates in both lists.
        payload = json.loads(json.dumps(ENGINE_OK))
        payload["preferred_side"] = "CE"
        payload["caution"] = ("Market is negative, so be cautious "
                              "with PE candidates.")
        payload["ce_candidates"] = json.loads(
            json.dumps(payload["candidates"]))
        payload["pe_candidates"] = [{
            "rank": 1, "strike": 25400, "side": "PE",
            "expiry": "2026-12-22", "ltp": 12.0, "bid": 11.8,
            "ask": 12.2, "volume": 654321, "oi": 4567,
            "buy_at": 12.2, "buy_at_source": "ask", "target1": 18.3,
            "target2": 24.4, "stop_loss": 8.54, "lot_size": 65,
        }]
        code, out = self.invoke(lambda: (200, payload))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["preferred_side"], "CE")
        self.assertEqual(out["caution"], payload["caution"])
        self.assertIn("26100 CE", out["ce_candidates"][0]["how_to_buy"])
        self.assertIn("25400 PE", out["pe_candidates"][0]["how_to_buy"])
        self.assertIn("% fallback Target1 18.3",
                      out["pe_candidates"][0]["how_to_buy"])
        # No SR fields on this candidate: shown honestly, not invented.
        self.assertIn("SR Target1 S/R unavailable",
                      out["pe_candidates"][0]["how_to_buy"])
        self.assertFalse(out["publishable"])

    def test_empty_side_list_passthrough(self):
        payload = json.loads(json.dumps(ENGINE_OK))
        payload["preferred_side"] = "PE"
        payload["caution"] = ("Market is positive, so be cautious "
                              "with CE candidates.")
        payload["ce_candidates"] = []
        payload["pe_candidates"] = []
        code, out = self.invoke(lambda: (200, payload))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["ce_candidates"], [])
        self.assertEqual(out["pe_candidates"], [])
        self.assertEqual(out["caution"], payload["caution"])

    def test_blocked_exit_3(self):
        code, out = self.invoke(lambda: (200, {
            "status": "blocked", "reason": "data_unavailable",
            "detail": "no chain data",
            "publishable": False, "publication_state": "WITHHELD"}))
        self.assertEqual(code, 3)
        self.assertEqual(out["reason"], "data_unavailable")

    def test_transport_failure_exit_5(self):
        def boom():
            raise OSError("connection refused")
        code, out = self.invoke(boom)
        self.assertEqual(code, 5)
        self.assertEqual(out["reason"], "engine_unavailable")
        self.assertFalse(out["publishable"])

    def test_null_sr_passthrough_honest(self):
        payload = json.loads(json.dumps(ENGINE_OK))
        for field in ("sr_target1", "sr_target2", "sr_stop_loss"):
            payload["candidates"][0][field] = None
        code, out = self.invoke(lambda: (200, payload))
        self.assertEqual(code, 0, out)
        candidate = out["candidates"][0]
        self.assertIsNone(candidate["sr_target1"])
        self.assertIn("SR stop-loss S/R unavailable", candidate["how_to_buy"])
        self.assertIn("% fallback Target1 53.25", candidate["how_to_buy"])

    def test_option_sr_dual_display_and_unavailable(self):
        payload = json.loads(json.dumps(ENGINE_OK))
        payload["candidates"][0]["option_sr"] = {
            "status": "ok", "prev_date": "2026-12-11",
            "prev_ohlc": {"open": 30.0, "high": 55.0, "low": 20.0,
                          "close": 42.3},
            "classic": {"pivot": 42.30, "r1": 64.40, "r2": 81.80,
                        "r3": 99.0, "s1": 24.90, "s2": 10.0, "s3": 1.0},
            "traditional": {"pivot": 42.30, "r1": 64.40, "r2": 81.80,
                            "r3": 99.0, "s1": 24.90, "s2": 10.0, "s3": 1.0},
            "confluence": {"t1": {"diff": 11.3, "agreement": "divergent"},
                           "t2": {"diff": 1.93, "agreement": "confluent"},
                           "sl": {"diff": 14.53, "agreement": "divergent"}}}
        code, out = self.invoke(lambda: (200, payload))
        self.assertEqual(code, 0, out)
        cand = out["candidates"][0]
        self.assertIn("Option Pivot 42.3", cand["option_sr_summary"])
        self.assertIn("Option R1 64.4", cand["how_to_buy"])
        self.assertIn("T1 diff 11.3 divergent", cand["option_sr_summary"])
        # unavailable honest
        payload["candidates"][0]["option_sr"] = {
            "status": "unavailable", "reason": "prev_day_candles_missing"}
        code, out = self.invoke(lambda: (200, payload))
        self.assertIn("Option S/R unavailable (prev_day_candles_missing)",
                      out["candidates"][0]["option_sr_summary"])

    def test_how_to_buy_never_invents_missing_fields(self):
        self.assertIsNone(run.how_to_buy({"strike": 26100, "side": "CE"}))


if __name__ == "__main__":
    unittest.main()
