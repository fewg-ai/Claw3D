import json, os, subprocess, sys, unittest
from pathlib import Path
RUN = Path(__file__).resolve().parents[1] / "scripts" / "run.py"
def run(g, pick):
    env = {**os.environ, "STRATEGY3_GUARDIAN_JSON": json.dumps(g),
           "STRATEGY3_PICK_JSON": json.dumps(pick)}
    out = subprocess.run([sys.executable, str(RUN), "--now"], capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)
POS = {"id":1,"strike":26500,"side":"CE","expiry":"2026-12-22","entry_price":38.6,"ltp":43.1,"pnl":292.5,"spot":25931.5}
PICK = {"spot":25931.5,"day_change_pct":0.5,"pivots":{"pivot":25815.87,"r1":26079.98,"s1":25677.83},
        "ce_candidates":[{"strike":26500,"side":"CE","greeks":{"theta_per_day":-3.0,"delta":0.2},
                          "scenarios":{"spot_up_1pct":60.0}}],"pe_candidates":[]}
class T(unittest.TestCase):
    def test_favourable_ce(self):
        g={"positions":[POS],"headlines":[{"title":"Nifty rally gains record high"}],
           "cues":[{"name":"India VIX","change_pct":2.0},{"name":"S&P 500","change_pct":1.0}],
           "upcoming_events":[],"market_open":True}
        d=run(g,PICK); p=d["positions"][0]
        self.assertGreaterEqual(p["favourability_score"],60)
        self.assertEqual(p["coverage_pct"],100); self.assertIsNotNone(p["scenarios"])
    def test_unfavourable_ce(self):
        g={"positions":[{**POS,"spot":25600}],"headlines":[{"title":"market crash selloff fear"}],
           "cues":[{"name":"India VIX","change_pct":12.0},{"name":"S&P 500","change_pct":-3.0}],
           "upcoming_events":[{"name":"RBI","days_away":1,"kind":"rbi"}],"market_open":True}
        p=run(g,{**PICK,"spot":25600,"day_change_pct":-1.2})["positions"][0]
        self.assertLessEqual(p["favourability_score"],40); self.assertEqual(p["verdict"],"unfavourable")
    def test_missing_caps_and_honest(self):
        g={"positions":[POS],"headlines":[],"cues":None,"upcoming_events":None}
        p=run(g,{"status":"blocked"})["positions"][0]
        self.assertLess(p["coverage_pct"],60); self.assertLessEqual(p["favourability_score"],55)
        self.assertIsNone(p["scenarios"]); self.assertIn("unavailable",p["scenarios_note"])
    def test_no_position(self):
        d=run({"positions":[],"headlines":[],"cues":None,"upcoming_events":[]},{"status":"blocked"})
        self.assertTrue(d["no_open_position"])
if __name__=="__main__": unittest.main()
