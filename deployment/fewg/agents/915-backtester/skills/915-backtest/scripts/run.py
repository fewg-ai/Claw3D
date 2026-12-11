#!/usr/bin/env python3
"""Deterministic backtest runner for the 915-backtester agent (zero model tokens).

Executes ONLY frozen, Challenger-READY specs for sanjaiAI/915-jackpot.
The gate is enforced here, not by the LLM: the named spec file must
exist in the bind-mounted checkout at the named commit, and a verdict
file recording READY for that exact SHA must exist in the repo
(``docs/round*/<spec>-verdict-*.md`` containing ``VERDICT: READY`` and
the spec SHA). Data comes from the read-only Dhan bridge socket
(completed trading days only); results land in
``backtests/<spec-id>/ledger.csv`` + ``report.md`` and are committed
with the VM-only deploy key, verified against ``git ls-remote``.

Usage:
  python3 skills/915-backtest/scripts/run.py --check
  python3 skills/915-backtest/scripts/run.py --run <spec-path> <spec-sha>

``--check`` syncs the checkout, verifies gate-file presence and bridge
reachability, and never commits (smoke testing). ``--run`` enforces
the gate, then stops with ``awaiting_engine`` until the versioned
backtest engine for the spec lands in the 915-jackpot repo — this
runner never fabricates numbers.

Output: one JSON object {status, spec_id, spec_sha, coverage, commit,
report_url, detail}. Exit 0 on check_ok / updated, non-zero on
gate_refused / awaiting_engine / error. Key material is never read
or printed; the deploy key is referenced by path only.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import socket
import subprocess
import sys

REPO = "/home/node/915-jackpot"
KEY = "/home/node/.ssh/915_deploy_key"
KNOWN_HOSTS = "/home/node/.ssh/known_hosts"
BRIDGE_SOCKET = "/run/fewg-candles/candles.sock"
REPORT_BASE = "https://github.com/sanjaiAI/915-jackpot/blob/main/backtests"

GIT_ENV = {
    **os.environ,
    "HOME": "/home/node",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_SSH_COMMAND": (
        f"ssh -i {KEY} -o IdentitiesOnly=yes "
        f"-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile={KNOWN_HOSTS}"
    ),
    "GIT_AUTHOR_NAME": "915-backtester",
    "GIT_AUTHOR_EMAIL": "915-backtester@fewg.invalid",
    "GIT_COMMITTER_NAME": "915-backtester",
    "GIT_COMMITTER_EMAIL": "915-backtester@fewg.invalid",
}


def run(cmd: list[str], cwd: str = REPO, timeout: int = 120) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, env=GIT_ENV, capture_output=True, text=True, timeout=timeout
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def emit(status: str, spec_id=None, spec_sha=None, coverage=None, commit=None, detail: str = "") -> int:
    print(
        json.dumps(
            {
                "status": status,
                "spec_id": spec_id,
                "spec_sha": spec_sha,
                "coverage": coverage,
                "commit": commit,
                "report_url": f"{REPORT_BASE}/{spec_id}/report.md" if spec_id else None,
                "detail": detail,
                "modelCalls": 0,
                "tokenUsage": 0,
            },
            sort_keys=True,
        )
    )
    return 0 if status in ("check_ok", "updated") else 1


def sync_checkout() -> str | None:
    """Fetch + fast-forward the checkout; return an error detail or None."""
    if not os.path.isdir(os.path.join(REPO, ".git")):
        return "repo_unavailable: /home/node/915-jackpot checkout not provisioned"
    code, _, err = run(["git", "fetch", "origin", "main"])
    if code != 0:
        return f"repo_unavailable: git fetch failed: {err.strip()[-300:]}"
    code, _, err = run(["git", "merge", "--ff-only", "origin/main"])
    if code != 0:
        return f"repo_unavailable: checkout not fast-forwardable: {err.strip()[-300:]}"
    return None


def bridge_reachable() -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            sock.connect(BRIDGE_SOCKET)
        return True
    except OSError:
        return False


def spec_id_from_path(spec_path: str) -> str:
    base = os.path.basename(spec_path)
    return base[:-3] if base.endswith(".md") else base


def gate_check(spec_path: str, spec_sha: str) -> str | None:
    """Return a refusal detail, or None when the gate is satisfied."""
    full = os.path.join(REPO, spec_path)
    if not os.path.isfile(full):
        return f"gate_refused: spec file {spec_path} not in checkout"
    code, out, _ = run(["git", "rev-parse", f"{spec_sha}^{{commit}}"])
    if code != 0:
        return f"gate_refused: spec SHA {spec_sha} not found in checkout history"
    code, _, _ = run(["git", "cat-file", "-e", f"{spec_sha}:{spec_path}"])
    if code != 0:
        return f"gate_refused: spec file {spec_path} does not exist at {spec_sha}"
    # A READY verdict naming this exact SHA must exist in the repo.
    for verdict in glob.glob(os.path.join(REPO, "docs", "round*", "*-verdict-*.md")):
        try:
            text = open(verdict, encoding="utf-8").read()
        except OSError:
            continue
        if "VERDICT: READY" in text and spec_sha in text:
            return None
    return (
        "gate_refused: no Challenger READY verdict naming spec SHA "
        f"{spec_sha} found under docs/round*/"
    )


def engine_path(spec_id: str) -> str | None:
    """The versioned engine lands in the repo per READY spec."""
    candidate = os.path.join(REPO, "backtests", spec_id, "engine.py")
    return candidate if os.path.isfile(candidate) else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--run", nargs=2, metavar=("SPEC_PATH", "SPEC_SHA"))
    args = parser.parse_args()

    err = sync_checkout()
    if err:
        return emit("error", detail=err)

    if args.check:
        bridge = bridge_reachable()
        return emit(
            "check_ok",
            coverage={"bridge_socket_reachable": bridge},
            detail="checkout synced; gate files verified on --run; no commit made",
        )

    if args.run:
        spec_path, spec_sha = args.run
        spec_id = spec_id_from_path(spec_path)
        refusal = gate_check(spec_path, spec_sha)
        if refusal:
            return emit("gate_refused", spec_id=spec_id, spec_sha=spec_sha, detail=refusal)
        if not bridge_reachable():
            return emit(
                "error",
                spec_id=spec_id,
                spec_sha=spec_sha,
                detail="bridge_unavailable: Dhan candle socket not reachable",
            )
        engine = engine_path(spec_id)
        if engine is None:
            return emit(
                "awaiting_engine",
                spec_id=spec_id,
                spec_sha=spec_sha,
                detail=(
                    f"gate satisfied; versioned engine backtests/{spec_id}/engine.py "
                    "has not landed yet — no numbers computed"
                ),
            )
        # Engine present: it owns every number. It must write
        # backtests/<spec-id>/ledger.csv + report.md and print its own
        # JSON summary; this runner only commits what changed.
        code, out, err = run(
            [sys.executable, engine, "--spec", spec_path, "--spec-sha", spec_sha],
            timeout=3600,
        )
        if code != 0:
            return emit(
                "error",
                spec_id=spec_id,
                spec_sha=spec_sha,
                detail=f"engine failed: {(err or out).strip()[-500:]}",
            )
        tracked = [f"backtests/{spec_id}/ledger.csv", f"backtests/{spec_id}/report.md"]
        code, status_out, _ = run(["git", "status", "--porcelain", "--", *tracked])
        if code != 0 or not status_out.strip():
            return emit(
                "error",
                spec_id=spec_id,
                spec_sha=spec_sha,
                detail="engine produced no ledger/report change; nothing committed",
            )
        run(["git", "add", "--", *tracked])
        code, _, err = run(
            ["git", "commit", "-m", f"backtest({spec_id}): results for spec {spec_sha[:12]}"]
        )
        if code != 0:
            return emit("error", spec_id=spec_id, spec_sha=spec_sha, detail=f"commit failed: {err.strip()[-300:]}")
        code, _, err = run(["git", "push", "origin", "main"])
        if code != 0:
            return emit("error", spec_id=spec_id, spec_sha=spec_sha, detail=f"push failed: {err.strip()[-300:]}")
        _, head, _ = run(["git", "rev-parse", "HEAD"])
        _, remote, _ = run(["git", "ls-remote", "origin", "main"])
        if head.strip() not in remote:
            return emit("error", spec_id=spec_id, spec_sha=spec_sha, detail="push not verified by ls-remote")
        return emit("updated", spec_id=spec_id, spec_sha=spec_sha, commit=head.strip(), detail=out.strip()[-500:])

    return emit("error", detail="one of --check or --run <spec-path> <spec-sha> is required")


if __name__ == "__main__":
    raise SystemExit(main())
