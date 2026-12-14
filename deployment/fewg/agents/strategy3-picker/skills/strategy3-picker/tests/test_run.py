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
        self.assertIn("Target1 53.25", candidate["how_to_buy"])
        self.assertFalse(out["publishable"])
        self.assertEqual(out["publication_state"], "WITHHELD")
        self.assertEqual(out["modelCalls"], 0)

    def test_blocked_exit_3(self):
        code, out = self.invoke(lambda: (200, {
            "status": "blocked", "reason": "market_closed",
            "detail": "outside market hours",
            "publishable": False, "publication_state": "WITHHELD"}))
        self.assertEqual(code, 3)
        self.assertEqual(out["reason"], "market_closed")

    def test_transport_failure_exit_5(self):
        def boom():
            raise OSError("connection refused")
        code, out = self.invoke(boom)
        self.assertEqual(code, 5)
        self.assertEqual(out["reason"], "engine_unavailable")
        self.assertFalse(out["publishable"])

    def test_how_to_buy_never_invents_missing_fields(self):
        self.assertIsNone(run.how_to_buy({"strike": 26100, "side": "CE"}))


if __name__ == "__main__":
    unittest.main()
