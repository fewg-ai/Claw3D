#!/usr/bin/env python3
"""Strategy3 Researcher: deterministic market favourability per position.

Reuses Risk Guardian collector JSON (subprocess sibling script) for
positions/headlines/cues/events, engine /strategy3-pick for
spot/pivots/greeks/scenarios when present. Score 0-100 per open
position from weighted factors; missing factor = 0 contribution and
lower coverage (never improves score; coverage<60 caps at 55).
News sentiment is a crude deterministic keyword lexicon, labelled.
No orders, publishable:false, WITHHELD.
Env stubs for tests: STRATEGY3_GUARDIAN_JSON, STRATEGY3_PICK_JSON.
"""
import argparse, json, os, subprocess, sys, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
IST = timezone(timedelta(hours=5, minutes=30))
ENGINE_URL = os.environ.get("FEWG_STRIKE_ENGINE_URL", "http://fewg-strike-engine:8080")
BULL = ("rally","surge","gain","gains","rise","rises","jump","record high","rate cut","dovish","strong","beat")
BEAR = ("fall","falls","drop","drops","slump","crash","selloff","weak","fear","decline","plunge","rate hike","hawkish","war")

def guardian_json():
    stub = os.environ.get("STRATEGY3_GUARDIAN_JSON")
    if stub: return json.loads(stub)
    script = os.environ.get("STRATEGY3_GUARDIAN_SCRIPT") or str(
        Path(__file__).resolve().parents[4] /
        "workspace-strategy3-risk-guardian/skills/strategy3-risk-guardian/scripts/run.py")
    # parents: scripts->skill->skills->workspace-researcher->.openclaw
    if not Path(script).exists():
        return {"status":"unavailable","reason":"guardian_script_missing","positions":[],"headlines":[],"cues":None,"upcoming_events":[]}
    out = subprocess.run([sys.executable, script, "--now"], capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout)

def pick_json():
    stub = os.environ.get("STRATEGY3_PICK_JSON")
    if stub: return json.loads(stub)
    try:
        req = urllib.request.Request(f"{ENGINE_URL}/strategy3-pick", data=b"{}",
            headers={"Content-Type":"application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode())
    except Exception as exc:
        return {"status":"blocked","reason":"engine_unavailable","detail":str(exc)[:200]}

def factor(name, weight, contribution, reason, present=True):
    return {"factor":name,"weight":weight,
            "contribution":round(contribution,2) if present else 0,
            "reason":reason,"present":present}

def favourability(pos, g, pick):
    side = pos.get("side"); sign = 1 if side=="CE" else -1
    spot = pos.get("spot") or pick.get("spot")
    pivots = pick.get("pivots") or pos.get("pivots") or {}
    cues = {c["name"]:c.get("change_pct") for c in g.get("cues") or []}
    factors = []
    # spot vs pivot (20)
    if spot and pivots.get("pivot"):
        d = (spot-pivots["pivot"])/pivots["pivot"]*100*sign
        factors.append(factor("spot_vs_pivot",20,max(-20,min(20,d*20)),
            f"spot {spot} vs pivot {pivots['pivot']} ({d:+.2f}% favourable-direction)"))
    else: factors.append(factor("spot_vs_pivot",20,0,"spot/pivot unavailable",False))
    # distance to target vs stop spot levels (15)
    r1,s1 = pivots.get("r1"),pivots.get("s1")
    if spot and r1 and s1:
        tgt,stp = (r1,s1) if side=="CE" else (s1,r1)
        dt,ds = abs(tgt-spot),abs(spot-stp)
        ratio = ds/(dt+ds) if dt+ds else .5
        factors.append(factor("target_stop_distance",15,(ratio-.5)*30,
            f"target spot {tgt} ({dt:.0f}pts) stop spot {stp} ({ds:.0f}pts)"))
    else: factors.append(factor("target_stop_distance",15,0,"R1/S1 unavailable",False))
    # day direction (15)
    chg = pick.get("day_change_pct", cues.get("NIFTY 50"))
    if chg is not None:
        factors.append(factor("day_direction",15,max(-15,min(15,chg*sign*15)),
            f"NIFTY day {chg:+.2f}% for {side}"))
    else: factors.append(factor("day_direction",15,0,"day change unavailable",False))
    # VIX (10): rising VIX supports long premium, sharp rise = fear
    vix = cues.get("India VIX")
    if vix is not None:
        c = 5 if 0<=vix<5 else -8 if vix>=8 else -3 if vix<-3 else 0
        factors.append(factor("india_vix",10,c,f"India VIX {vix:+.2f}%"))
    else: factors.append(factor("india_vix",10,0,"VIX unavailable",False))
    # global cues (15)
    glob = [cues[k] for k in ("S&P 500","Nikkei 225") if cues.get(k) is not None]
    if glob:
        avg = sum(glob)/len(glob)
        factors.append(factor("global_cues",15,max(-15,min(15,avg*sign*7)),
            f"global avg {avg:+.2f}% (S&P/Nikkei)"))
    else: factors.append(factor("global_cues",15,0,"global cues unavailable",False))
    # news lexicon (15) crude
    headlines = g.get("headlines") or []
    if headlines:
        bull = sum(1 for h in headlines if any(w in h["title"].lower() for w in BULL))
        bear = sum(1 for h in headlines if any(w in h["title"].lower() for w in BEAR))
        net = (bull-bear)*sign
        factors.append(factor("news_lexicon_crude",15,max(-15,min(15,net*2)),
            f"keyword counts bullish {bull} bearish {bear} (crude lexicon, not NLP)"))
    else: factors.append(factor("news_lexicon_crude",15,0,"no headlines",False))
    # event proximity (5)
    events = g.get("upcoming_events")
    if events is not None:
        soon = [e for e in events if e.get("days_away",99)<=2 and e.get("kind")!="holiday"]
        factors.append(factor("event_proximity",5,-5 if soon else 2,
            f"event within 2d: {soon[0]['name']}" if soon else "no major event within 2d"))
    else: factors.append(factor("event_proximity",5,0,"calendar unavailable",False))
    # theta (5)
    cand = next((c for c in (pick.get("ce_candidates") or [])+(pick.get("pe_candidates") or [])
                 if c.get("strike")==pos.get("strike") and c.get("side")==side), {})
    greeks = cand.get("greeks") or pos.get("greeks") or {}
    theta = greeks.get("theta_per_day") if isinstance(greeks,dict) else None
    if theta is not None and pos.get("ltp"):
        pct = abs(theta)/pos["ltp"]*100
        factors.append(factor("theta_decay",5,-5 if pct>15 else -2 if pct>7 else 2,
            f"theta {theta}/day = {pct:.1f}% of premium/day"))
    else: factors.append(factor("theta_decay",5,0,"greeks unavailable (engine shadow not live)",False))
    coverage = round(sum(f["weight"] for f in factors if f["present"]))
    score = max(0,min(100,50+sum(f["contribution"] for f in factors)))
    if coverage < 60: score = min(score,55)
    verdict = "favourable" if score>=65 else "unfavourable" if score<=40 else "mixed"
    scenarios = cand.get("scenarios") if cand else None
    return {"position_id":pos.get("id"),"strike":pos.get("strike"),"side":side,
        "expiry":pos.get("expiry"),"entry_price":pos.get("entry_price"),
        "ltp":pos.get("ltp"),"pnl":pos.get("pnl"),
        "favourability_score":round(score,1),"verdict":verdict,
        "coverage_pct":coverage,"factors":factors,
        "greeks":greeks or None,
        "scenarios":scenarios,
        "scenarios_note":None if scenarios else "scenario premiums unavailable (greeks/scenarios engine shadow not live)",
        "dual_sr":pos.get("dual_sr")}

def cmd_now():
    g, pick = guardian_json(), pick_json()
    positions = g.get("positions") or []
    return 0, {"status":"ok","as_of":datetime.now(IST).isoformat(),
        "market_open":g.get("market_open"),"spot":pick.get("spot"),
        "pivots":pick.get("pivots"),"risk_rules":g.get("risk_rules"),
        "upcoming_events":g.get("upcoming_events"),
        "positions":[favourability(p,g,pick) for p in positions],
        "no_open_position":not positions,
        "backtest_note":"probabilities only from recorded backtest evidence; none attached = no probability claimed",
        "publishable":False,"publication_state":"WITHHELD"}

def main(argv=None):
    p=argparse.ArgumentParser(); p.add_argument("--now",action="store_true",required=True); p.parse_args(argv)
    try: code,payload=cmd_now()
    except Exception as exc:
        code,payload=3,{"status":"error","reason":"researcher_failed","detail":f"{type(exc).__name__}: {exc}"[:300],
                        "publishable":False,"publication_state":"WITHHELD"}
    print(json.dumps(payload,indent=2,sort_keys=True)); return code
if __name__=="__main__": sys.exit(main())
