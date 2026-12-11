#!/usr/bin/env python3
"""Deterministic daily runner for the jega-monitor agent (zero model tokens).

Syncs the bind-mounted sanjaiAI/jega-strategy checkout to origin/main,
runs the repository's frozen daily evaluator
(``daily_monitoring/evaluate.py --daily``), and — only when the ledger
or report changed — commits ``daily_monitoring/`` and pushes it back to
``main`` with the VM-only deploy key, verifying the push by comparing
``git ls-remote`` with local HEAD. The evaluator owns every number;
this script only moves files and reports what happened.

Usage:
  python3 skills/jega-monitor/scripts/run.py --daily
  python3 skills/jega-monitor/scripts/run.py --check

``--check`` fetches, runs the evaluator's dry ``--report`` verification,
discards any working-tree change and never commits (smoke testing).

Output: one JSON object {status, evaluated, new_priced, commit,
report_url, detail}. Exit 0 on updated / no_new_data / check_ok,
non-zero on error. Key material is never read or printed; the deploy
key is referenced by path only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys

REPO = "/home/node/jega-strategy"
KEY = "/home/node/.ssh/jega_deploy_key"
KNOWN_HOSTS = "/home/node/.ssh/known_hosts"
REPORT_URL = "https://github.com/sanjaiAI/jega-strategy/blob/main/daily_monitoring/report.md"
TRACKED = ("daily_monitoring/ledger.csv", "daily_monitoring/report.md")

GIT_ENV = {
    **os.environ,
    "HOME": "/home/node",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_SSH_COMMAND": (
        f"ssh -i {KEY} -o IdentitiesOnly=yes "
        f"-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile={KNOWN_HOSTS}"
    ),
    "GIT_AUTHOR_NAME": "jega-monitor",
    "GIT_AUTHOR_EMAIL": "jega-monitor@fewg.invalid",
    "GIT_COMMITTER_NAME": "jega-monitor",
    "GIT_COMMITTER_EMAIL": "jega-monitor@fewg.invalid",
}


def run(cmd: list[str], cwd: str = REPO, timeout: int = 120) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, env=GIT_ENV, capture_output=True, text=True, timeout=timeout
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def emit(status: str, evaluated=None, new_priced: int = 0, commit=None, detail: str = "") -> int:
    print(
        json.dumps(
            {
                "status": status,
                "evaluated": evaluated if evaluated is not None else [],
                "new_priced": new_priced,
                "commit": commit,
                "report_url": REPORT_URL,
                "detail": detail,
                "modelCalls": 0,
                "tokenUsage": 0,
            },
            sort_keys=True,
        )
    )
    return 0 if status in ("updated", "no_new_data", "check_ok") else 5


def tail(text: str, limit: int = 500) -> str:
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def sync() -> str | None:
    """Fetch and hard-reset the checkout to origin/main. Error text or None."""
    if not os.path.isdir(os.path.join(REPO, ".git")):
        return (
            f"repo_unavailable: {REPO} is not a git checkout "
            "(host prep /opt/fewg/jega-monitor not provisioned yet)"
        )
    rc, _, err = run(["git", "fetch", "origin", "main"])
    if rc != 0:
        return f"git fetch failed: {tail(err)}"
    rc, _, err = run(["git", "reset", "--hard", "origin/main"])
    if rc != 0:
        return f"git reset failed: {tail(err)}"
    return None


def digest(path: str) -> str | None:
    full = os.path.join(REPO, path)
    if not os.path.isfile(full):
        return None
    with open(full, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def parse_summary(stdout: str) -> dict:
    """Evaluator prints one JSON summary; tolerate a trailing JSON line."""
    text = (stdout or "").strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                value = json.loads(line)
                return value if isinstance(value, dict) else {}
            except json.JSONDecodeError:
                continue
    return {}


def evaluated_dates(summary: dict) -> list[str]:
    dates = summary.get("dates") or summary.get("evaluated") or []
    if isinstance(dates, (str, int)):
        dates = [dates]
    out: list[str] = []
    for item in dates if isinstance(dates, list) else []:
        if isinstance(item, dict):
            day = item.get("date") or item.get("day")
            if day:
                out.append(str(day))
        elif item:
            out.append(str(item))
    return out


def daily() -> int:
    error = sync()
    if error:
        return emit("error", detail=error)
    before = {path: digest(path) for path in TRACKED}
    rc, out, err = run(
        ["python3", "daily_monitoring/evaluate.py", "--daily"], timeout=900
    )
    if rc != 0:
        return emit("error", detail=f"evaluator failed: {tail(err or out)}")
    summary = parse_summary(out)
    dates = evaluated_dates(summary)
    new_priced = summary.get("new_priced", summary.get("priced", 0))
    try:
        new_priced = int(new_priced)
    except (TypeError, ValueError):
        new_priced = 0
    changed = any(digest(path) != before[path] for path in TRACKED)
    if not changed:
        return emit(
            "no_new_data",
            evaluated=dates,
            new_priced=new_priced,
            detail="ledger and report unchanged after evaluation",
        )
    rc, _, err = run(["git", "add", "daily_monitoring/"])
    if rc != 0:
        return emit("error", evaluated=dates, detail=f"git add failed: {tail(err)}")
    label = ", ".join(dates) if dates else "daily update"
    rc, _, err = run(
        ["git", "commit", "-m", f"daily_monitoring: {label} (jega-monitor)"]
    )
    if rc != 0:
        return emit("error", evaluated=dates, detail=f"git commit failed: {tail(err)}")
    rc, head, err = run(["git", "rev-parse", "HEAD"])
    head = head.strip()
    if rc != 0 or not head:
        return emit("error", evaluated=dates, detail=f"git rev-parse failed: {tail(err)}")
    rc, _, err = run(["git", "push", "origin", "main"])
    if rc != 0:
        return emit(
            "error", evaluated=dates, commit=head, detail=f"git push failed: {tail(err)}"
        )
    rc, remote, err = run(["git", "ls-remote", "origin", "main"])
    remote_sha = remote.split()[0] if remote.split() else ""
    if rc != 0 or remote_sha != head:
        return emit(
            "error",
            evaluated=dates,
            commit=head,
            detail=f"push verification failed: ls-remote {remote_sha or tail(err)} != HEAD {head}",
        )
    return emit(
        "updated",
        evaluated=dates,
        new_priced=new_priced,
        commit=head,
        detail="ledger and report committed and push verified",
    )


def check() -> int:
    error = sync()
    if error:
        return emit("error", detail=error)
    rc, out, err = run(
        ["python3", "daily_monitoring/evaluate.py", "--report"], timeout=900
    )
    # Dry verification only: discard whatever the report pass rewrote.
    run(["git", "reset", "--hard", "origin/main"])
    if rc != 0:
        return emit("error", detail=f"evaluator --report failed: {tail(err or out)}")
    if not os.path.isfile(os.path.join(REPO, "daily_monitoring/report.md")):
        return emit("error", detail="daily_monitoring/report.md missing after --report")
    return emit("check_ok", detail="fetch and evaluator --report verification passed; no commit made")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jega-monitor")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--daily", action="store_true", help="evaluate new completed days, commit and push")
    mode.add_argument("--check", action="store_true", help="dry verification only; never commits")
    args = parser.parse_args(argv)
    return daily() if args.daily else check()


if __name__ == "__main__":
    sys.exit(main())
