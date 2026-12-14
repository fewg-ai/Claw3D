#!/usr/bin/env python3
"""Minimal `docker compose` stand-in for tests/seed-race.sh (Claw3D #33 item 5).

Seed runs (`run --rm --no-deps ... --entrypoint node SERVICE ...`) execute
for real in the pinned OpenClaw image against disposable volumes, so the
production seed scripts are what is tested. Two runtime behaviours are
modelled in-process, because they caused the incidents:

* Studio persists its in-memory settings when it stops. A running Studio
  holds whatever it loaded at start (initially a stale snapshot), so a
  seed written while it still runs is overwritten on stop.
* The gateway imports legacy cron/jobs.json into its own job store at
  start; `exec ... cron list|add|edit|disable|remove` operate on that store.

Environment: FAKE_STATE (state dir), FAKE_IMAGE (node image), and
FAKE_CONFIG_VOLUME / FAKE_WORKSPACE_VOLUME / FAKE_DATA_VOLUME.
"""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

STATE = Path(os.environ["FAKE_STATE"])
IMAGE = os.environ["FAKE_IMAGE"]
SERVICE_MOUNTS = {
    "fewg-openclaw": [
        f"{os.environ['FAKE_CONFIG_VOLUME']}:/home/node/.openclaw",
        f"{os.environ['FAKE_WORKSPACE_VOLUME']}:/home/node/.openclaw/workspace",
    ],
    "fewg-claw3d": [f"{os.environ['FAKE_DATA_VOLUME']}:/data"],
}
SETTINGS = "/data/openclaw/claw3d/settings.json"
JOBS = "/home/node/.openclaw/cron/jobs.json"


def load(name, default):
    path = STATE / name
    return json.loads(path.read_text()) if path.exists() else default


def save(name, value):
    (STATE / name).write_text(json.dumps(value, indent=2) + "\n")


def in_volume(service, script, stdin=None):
    """Run a shell snippet as uid 1000 with the service's volumes mounted."""
    args = ["docker", "run", "--rm", "-i", "--network", "none", "--user", "1000:1000"]
    for mount in SERVICE_MOUNTS[service]:
        args += ["-v", mount]
    args += ["--entrypoint", "sh", IMAGE, "-c", script]
    result = subprocess.run(args, input=stdin, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        raise SystemExit(result.returncode)
    return result.stdout


def compose_run(argv):
    passthrough, i = [], 0
    while argv[i].startswith("-"):
        flag = argv[i]
        if flag in ("--rm", "--no-deps"):
            i += 1
        elif flag in ("-e", "-v", "--entrypoint"):
            passthrough += [flag, argv[i + 1]]
            i += 2
        else:
            raise SystemExit(f"fake compose: unsupported run flag {flag}")
    service, command = argv[i], argv[i + 1:]
    args = ["docker", "run", "--rm", "--network", "none", "--user", "1000:1000"]
    for mount in SERVICE_MOUNTS[service]:
        args += ["-v", mount]
    args += passthrough + [IMAGE] + command
    return subprocess.run(args, check=False).returncode


def studio_stop():
    studio = load("studio.json", {"running": False})
    if studio["running"]:
        in_volume("fewg-claw3d", f"mkdir -p {os.path.dirname(SETTINGS)} && cat > {SETTINGS}",
                  stdin=studio["memory"])
    save("studio.json", {"running": False})


def up():
    settings = in_volume("fewg-claw3d", f"cat {SETTINGS} 2>/dev/null || true")
    save("studio.json", {"running": True, "memory": settings})
    legacy = in_volume("fewg-openclaw", f"cat {JOBS} 2>/dev/null || true")
    store = load("cron.json", [])
    known = {job["id"] for job in store}
    for job in (json.loads(legacy).get("jobs", []) if legacy.strip() else []):
        if job.get("id") not in known:
            store.append({"id": job["id"], "name": job["name"],
                      "enabled": job.get("enabled", True),
                      "schedule": job.get("schedule")})
    save("cron.json", store)
    return 0


def flag_value(args, flag):
    return args[args.index(flag) + 1]


def cron(args):
    store = load("cron.json", [])
    action = args[0]
    if action == "list":
        print(json.dumps({"jobs": store}, indent=2))
        return 0
    if action == "add":
        store.append({"id": str(uuid.uuid4()), "name": flag_value(args, "--name"),
                      "enabled": True,
                      "schedule": {"kind": "cron", "expr": flag_value(args, "--cron"),
                                   "tz": flag_value(args, "--tz")}})
    elif action == "remove":
        store = [j for j in store if j["id"] != args[1]]
    elif action in ("edit", "disable"):
        job = next((j for j in store if j["id"] == args[1]), None)
        if job is None:
            return 1
        if action == "disable":
            job["enabled"] = False
        else:
            if "--model" in args:
                job["model"] = flag_value(args, "--model")
            if "--cron" in args:
                job["schedule"] = {"kind": "cron", "expr": flag_value(args, "--cron"),
                                   "tz": flag_value(args, "--tz")}
    else:
        raise SystemExit(f"fake compose: unsupported cron action {action}")
    save("cron.json", store)
    return 0


def main(argv):
    command = argv[0]
    if command == "run":
        return compose_run(argv[1:])
    if command == "stop":
        if argv[1:] != ["fewg-claw3d"]:
            raise SystemExit(f"fake compose: unsupported stop {argv[1:]}")
        studio_stop()
        return 0
    if command == "up":
        return up()
    if command == "exec":
        rest = [a for a in argv[1:] if a != "-T"]
        if rest[:3] != ["fewg-openclaw", "node", "openclaw.mjs"] or rest[3] != "cron":
            raise SystemExit(f"fake compose: unsupported exec {rest}")
        return cron(rest[4:])
    raise SystemExit(f"fake compose: unsupported command {command}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
