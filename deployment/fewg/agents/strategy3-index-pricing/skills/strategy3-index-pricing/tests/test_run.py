import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUN = Path(__file__).resolve().parents[1] / "scripts" / "run.py"
spec = importlib.util.spec_from_file_location("index_pricing_run", RUN)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

NOW = "2026-12-15T10:00:00+05:30"
# Quote whose mid is the BS price at spot 25852, IV 12%, expiry
# 2026-12-22 15:30 IST (~7.23 days): computed in setUp via the module
# only to build a self-consistent fixture; assertions below check
# independently known values and monotonicity, not the fixture.
QUOTE = {"status": "ok", "spot": 25852.45, "bid": 34.30, "ask": 34.45,
         "ltp": 34.35, "lot_size": 65, "market_open": True,
         "as_of": NOW}


def cli(args, env_extra):
    env = {**os.environ, "STRATEGY3_NOW_ISO": NOW, **env_extra}
    out = subprocess.run([sys.executable, str(RUN), *args],
                         capture_output=True, text=True, env=env)
    return out.returncode, json.loads(out.stdout)


class BlackScholes(unittest.TestCase):
    def test_known_values(self):
        # Textbook: S=K=100, T=1, r=5%, sigma=20% -> call 10.4506, put 5.5735.
        self.assertAlmostEqual(mod.bs_price(100, 100, 1, 0.2, "CE", rate=0.05), 10.4506, places=3)
        self.assertAlmostEqual(mod.bs_price(100, 100, 1, 0.2, "PE", rate=0.05), 5.5735, places=3)

    def test_put_call_parity(self):
        s, k, t, iv, r = 25852.45, 26500, 7.23 / 365, 0.12, 0.065
        call = mod.bs_price(s, k, t, iv, "CE", rate=r)
        put = mod.bs_price(s, k, t, iv, "PE", rate=r)
        self.assertAlmostEqual(call - put, s - k * math.exp(-r * t), places=6)

    def test_iv_roundtrip_and_failure(self):
        price = mod.bs_price(25852.45, 26500, 7.23 / 365, 0.13, "CE")
        self.assertAlmostEqual(
            mod.solve_iv(price, 25852.45, 26500, 7.23 / 365, "CE"), 0.13, places=3)
        # Premium below intrinsic value cannot solve.
        self.assertIsNone(mod.solve_iv(1.0, 27000, 26500, 7.23 / 365, "CE"))

    def test_breakeven_spot_solve(self):
        years, iv = 7.23 / 365, 0.12
        entry = mod.bs_price(25852.45, 26500, years, iv, "CE")
        spot = mod.solve_spot_for_premium(entry, 26500, years, iv, "CE")
        self.assertAlmostEqual(spot, 25852.45, places=1)
        # PE premium falls as spot rises; solve must still bracket.
        entry_pe = mod.bs_price(25852.45, 25200, years, iv, "PE")
        spot_pe = mod.solve_spot_for_premium(entry_pe * 1.5, 25200, years, iv, "PE")
        self.assertLess(spot_pe, 25852.45)


class Cli(unittest.TestCase):
    def test_quote_scenarios(self):
        code, d = cli(["--quote", "2026-12-22", "26500", "CE",
                       "--entry", "38.60", "--qty", "65"],
                      {"STRATEGY3_QUOTE_STUB_JSON": json.dumps(QUOTE)})
        self.assertEqual(code, 0)
        self.assertFalse(d["publishable"])
        self.assertEqual(d["publication_state"], "WITHHELD")
        c = d["contracts"][0]
        self.assertEqual(c["status"], "ok")
        self.assertEqual(c["entry_source"], "owner")
        offsets = [s["spot_offset"] for s in c["scenarios"]]
        self.assertEqual(offsets, [-300, -200, -100, -50, 0, 50, 100, 200, 300])
        premiums = [s["premium_estimate"] for s in c["scenarios"]]
        self.assertEqual(premiums, sorted(premiums))  # CE rises with spot
        self.assertAlmostEqual(premiums[4], 34.38, delta=0.6)  # ~mid at spot 0
        self.assertGreater(c["delta"], 0)
        self.assertLess(c["theta_per_day"], 0)
        self.assertGreater(c["breakeven_spot"], QUOTE["spot"])  # entry above market
        self.assertGreater(c["spot_for_plus_100pct"], c["spot_for_plus_50pct"])
        self.assertLess(c["tomorrow_flat_spot_premium"], premiums[4])
        row0 = c["scenarios"][4]
        # P&L is computed from the unrounded premium, so allow the
        # rounding of premium_estimate (<=0.005 x lot) as slack.
        self.assertAlmostEqual(row0["pnl_per_lot"],
                               (row0["premium_estimate"] - 38.60) * 65, delta=0.5)
        self.assertNotIn("pivot", json.dumps(d).lower().replace("no s/r or pivot levels", ""))

    def test_top_picks_uses_engine_greeks(self):
        cand = {"rank": 1, "strike": 26500, "side": "CE", "expiry": "2026-12-22",
                "bid": 34.30, "ask": 34.45, "ltp": 34.35, "buy_at": 34.45,
                "lot_size": 65, "greeks": {"iv": 12.5, "delta": 0.21,
                                           "theta_per_day": -3.1}}
        pick = {"status": "ok", "spot": 25852.45, "expiry": "2026-12-22",
                "direction": "negative", "preferred_side": "CE",
                "market_open": True, "as_of": NOW,
                "ce_candidates": [cand], "pe_candidates": []}
        code, d = cli(["--top-picks"],
                      {"STRATEGY3_PICK_STUB_JSON": json.dumps(pick)})
        self.assertEqual(code, 0)
        c = d["contracts"][0]
        self.assertEqual(c["iv_source"], "engine")
        self.assertAlmostEqual(c["iv"], 0.125)
        self.assertEqual(c["delta"], 0.21)
        self.assertEqual(c["entry_source"], "assumed_buy_at")

    def test_position_reads_tracker_state(self):
        state = {"version": 1, "next_id": 2, "positions": [
            {"id": 1, "expiry": "2026-12-22", "strike": 26500, "side": "CE",
             "entry_price": 38.60, "qty": 65, "status": "open"}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(state, fh)
            path = fh.name
        code, d = cli(["--position"],
                      {"STRATEGY3_TRACKER_STATE": path,
                       "STRATEGY3_QUOTE_STUB_JSON": json.dumps(QUOTE)})
        self.assertEqual(code, 0)
        self.assertFalse(d["no_open_position"])
        self.assertEqual(d["contracts"][0]["entry_price"], 38.60)

    def test_no_position(self):
        code, d = cli(["--position"],
                      {"STRATEGY3_TRACKER_STATE": "/nonexistent/state.json"})
        self.assertEqual(code, 0)
        self.assertTrue(d["no_open_position"])

    def test_blocked_passthrough(self):
        blocked = {"status": "blocked", "reason": "dhan_bridge_unavailable",
                   "detail": "reader.sock missing"}
        code, d = cli(["--quote", "2026-12-22", "26500", "CE"],
                      {"STRATEGY3_QUOTE_STUB_JSON": json.dumps(blocked)})
        self.assertEqual(code, 3)
        self.assertEqual(d["reason"], "dhan_bridge_unavailable")
        self.assertEqual(d["detail"], "reader.sock missing")

    def test_iv_failure_honest(self):
        bad = {**QUOTE, "spot": 27000, "bid": 0.9, "ask": 1.1, "ltp": 1.0}
        code, d = cli(["--quote", "2026-12-22", "26500", "CE"],
                      {"STRATEGY3_QUOTE_STUB_JSON": json.dumps(bad)})
        self.assertEqual(code, 0)
        c = d["contracts"][0]
        self.assertEqual(c["status"], "unavailable")
        self.assertEqual(c["reason"], "iv_solve_failed")
        self.assertIsNone(c["scenarios"])


if __name__ == "__main__":
    unittest.main()
