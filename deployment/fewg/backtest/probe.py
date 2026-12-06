#!/usr/bin/env python3
"""Read-only operator acceptance. Never opens a DB, talks to a broker or runs a model."""

import argparse
import ipaddress
import json
from pathlib import Path
import subprocess

GW = "fewg-openclaw"
BT = GW + "-backtest"
ENGINE = "fewg-strike-engine"
STUDIO = "fewg-claw3d"
NET = "fewg-strike-network"
BT_NET = "fewg-strike-backtest-network"
CONTROL = "fewg-backtest-control"
EGRESS = "fewg-backtest-egress"
ROLES = {"picker", "checker", "improver"}


def command(*args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def check(ok, label):
    if not ok:
        raise SystemExit("FAIL: " + label)
    print("PASS:", label)


def networks(container):
    return json.loads(command("docker", "inspect", "-f", "{{json .NetworkSettings.Networks}}", container))


def from_container(container, *args):
    return command("docker", "exec", container, *args)


def tcp(container, host, port):
    js = """const s=require('node:net').connect(+process.argv[2],process.argv[1]);
      s.setTimeout(2000); s.on('connect',()=>{console.log('open');s.destroy()});
      s.on('timeout',()=>{console.log('closed');s.destroy()});s.on('error',()=>console.log('closed'))"""
    result = from_container(container, "node", "-e", js, host, str(port))
    if result not in {"open", "closed"}:
        raise SystemExit("invalid TCP probe response")
    return result == "open"


def registration():
    subprocess.run(["bash", str(Path(__file__).with_name("networks.sh")), "check"], check=True)
    ids = {"backtest-strike-" + role for role in ROLES}
    roster = json.loads(from_container(BT, "node", "openclaw.mjs", "agents", "list", "--json"))
    check({agent["id"] for agent in roster} == ids, "gateway CLI lists only the three registered office agents")
    config = json.loads(from_container(BT, "node", "-e", """const c=require(process.env.HOME+'/.openclaw/openclaw.json');
      console.log(JSON.stringify({agents:c.agents.entries,trust:c.gateway.trustedProxies,auth:c.gateway.auth.mode}))"""))
    check(config["trust"] == ["172.30.254.2"] and config["auth"] == "trusted-proxy", "only Studio may assert identity")
    for role in sorted(ROLES):
        aid = "backtest-strike-" + role
        entry = config["agents"][aid]
        check(entry["workspace"].endswith("/workspace-" + aid) and entry["agentDir"].endswith("/agents/" + aid + "/agent")
              and entry["skills"] == ["backtest-" + role], f"{aid}: separate workspace, agent dir and skill")
    check(set(networks(BT)) == {BT_NET, CONTROL, EGRESS} and set(networks(GW)) == {NET, "fewg-claw3d-network"},
          "gateways do not share any network")
    def egress(container):
        js = ("import socket,sys\n"
              "s=socket.socket(); s.settimeout(3)\n"
              "try:\n s.connect(('1.1.1.1',443)); print('open')\n"
              "except Exception:\n print('closed')")
        return from_container(container, "python3", "-c", js) == "open"
    check(egress(BT), "backtest gateway has model-provider egress")
    check(not egress(ENGINE + "-backtest") and not egress("fewg-strike-market-data-backtest"),
          "backtest department has no egress")
    check(set(networks(STUDIO)) == {CONTROL, "fewg-claw3d-network"} and networks(STUDIO)[CONTROL]["IPAddress"] == "172.30.254.2",
          "Studio on control planes only")
    for suffix, own, other, network, cidr in (
        ("", GW, BT, NET, "172.19.0.0/16"),
        ("-backtest", BT, GW, BT_NET, "172.29.0.0/24"),
    ):
        for name, port in ((ENGINE + suffix, 8080), ("fewg-strike-market-data" + suffix, 8081)):
            attached = networks(name)
            check(set(attached) == {network}, f"{name}: department-only")
            ip = attached[network]["IPAddress"]
            check(ipaddress.ip_address(ip) in ipaddress.ip_network(cidr), f"{name}: expected department address")
            for dest in (name, ip):
                check(tcp(own, dest, port), f"{own} reaches {dest}:{port}")
                check(not tcp(other, dest, port), f"{other} cannot reach {dest}:{port}")
                check(not tcp(STUDIO, dest, port), f"Studio cannot reach {dest}:{port}")
    check(tcp(STUDIO, BT, 18789) and tcp(STUDIO, GW, 18789), "Studio reaches both control endpoints")
    check(not tcp(BT, GW, 18789) and not tcp(GW, "172.30.254.3", 18789), "no cross-gateway control access")
    health = json.loads(from_container(BT, "node", "-e",
        "fetch('http://fewg-strike-engine-backtest:8080/health').then(r=>r.json()).then(j=>console.log(JSON.stringify(j)))"))
    check(health.get("status") == "ok" and health.get("deployment_scope") == "backtest"
          and health.get("orders") is False and health.get("live_feeds") is False, "reachable engine is replay-only")


def fixture():
    # Only on the operator-selected disposable stack with development's sealed smoke export.
    for role, time, status in (
        ("picker", "10:00:01", "CANDIDATES_READY"), ("checker", "10:00:01", "PASS"),
        ("checker", "10:01:01", "UNKNOWN"), ("improver", "10:00:01", "REPLAYED_LIMITED"),
    ):
        out = json.loads(from_container(BT, "/opt/fewg/replay/" + role, "--session-id", "smoke-2026-12-07",
                                       "--decision-time", "2026-12-07T" + time + "+05:30"))
        check(out.get("origin_kind") == "smoke_fixture" and out.get("status") == status
              and out.get("publishable") is False and out.get("publication_state") == "WITHHELD"
              and out.get("model_calls") == 0, f"test-only {role}: {status}, WITHHELD")
        if role == "picker":
            check(all(out["legs"][side]["candidate"] for side in ("CE", "PE")), "both recorded diagnostic candidates")
        if role == "improver":
            check(out["evidence_tier"] == "T2" and out["sample_counts"]["outcomes"] > 0
                  and out["analyses"]["7.5"]["proposal"]["status"] == "DRAFT", "T2 recorded outcomes; draft only")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-only-fixture", action="store_true", help="requires a separate sealed smoke dataset")
    options = parser.parse_args()
    registration()
    if options.test_only_fixture:
        fixture()
