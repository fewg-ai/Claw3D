#!/usr/bin/env python3
"""Deterministic backtest runner for the 915-backtester agent (zero model tokens).

Executes ONLY frozen, Challenger-READY specs for sanjaiAI/915-jackpot.
The gate is enforced here, not by the LLM:

1. The named spec file must exist in the bind-mounted checkout at the
   named commit, and a verdict file recording READY for that exact SHA
   must exist in the repo (``docs/round*/<spec>-verdict-*.md``
   containing a ``Verdict: READY`` line and the spec SHA).
2. A spec with a gate-retirement record (a ``*gate*outcome*`` or
   ``*retire*`` note under ``docs/round*/`` naming the spec SHA or id
   and recording it retired — e.g. S1-CB2 after its B2 counts-gate
   failure) is refused with status ``retired`` even though its READY
   verdict still exists.
3. The spec must have a registered versioned engine (ENGINE_REGISTRY);
   otherwise the runner stops with ``awaiting_engine``.
4. The calibrated spread allowance ``h`` must exist in the calibration
   freeze (``h.json``); the runner never invents it
   (``awaiting_calibration`` until the freeze lands).

The engine (``python3 -m jackpot.s6`` for S6-OD2) owns every number:
it reads the recorded-data archive (completed days only) plus the
frozen inputs committed in the repo (``docs/round2/frozen/``), writes
``backtests/<spec-id>/<mode>/ledger.csv`` + ``report.md``, and this
runner commits only that directory with the VM-only deploy key,
verifying the push against ``git ls-remote``.

Usage:
  python3 skills/915-backtest/scripts/run.py --check
  python3 skills/915-backtest/scripts/run.py --run <spec-path> <spec-sha> <mode>

``<mode>`` is ``counts-phaseB`` (operational counts only; the engine
suppresses all P&L fields) or ``dev`` (full development ledger +
kill-rule evaluation). ``--check`` syncs the checkout and verifies
gate files, engine import, frozen inputs and archive readability
without computing or committing (smoke-safe); a missing calibration
freeze is reported in coverage, not treated as a check failure.

Output: one JSON object {status, spec_id, spec_sha, mode, coverage,
commit, report_url, detail}. Exit 0 on check_ok / updated, non-zero
otherwise. Key material is never read or printed; the deploy key is
referenced by path only. Paths are env-overridable for tests
(JACKPOT_REPO, JACKPOT_DEPLOY_KEY, JACKPOT_KNOWN_HOSTS,
JACKPOT_ARCHIVE, JACKPOT_CALIBRATION_DIR, JACKPOT_BRIDGE_SOCKET).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import socket
import subprocess
import sys

REPO = os.environ.get("JACKPOT_REPO", "/home/node/915-jackpot")
KEY = os.environ.get("JACKPOT_DEPLOY_KEY", "/home/node/.ssh/915_deploy_key")
KNOWN_HOSTS = os.environ.get("JACKPOT_KNOWN_HOSTS", "/home/node/.ssh/known_hosts")
ARCHIVE = os.environ.get("JACKPOT_ARCHIVE", "/home/node/915-archive")
CALIBRATION_DIR = os.environ.get("JACKPOT_CALIBRATION_DIR", "/home/node/915-calibration")
BRIDGE_SOCKET = os.environ.get("JACKPOT_BRIDGE_SOCKET", "/run/fewg-candles/candles.sock")
REPORT_BASE = "https://github.com/sanjaiAI/915-jackpot/blob/main/backtests"

# Versioned engines by spec id. A spec without an entry stops at
# awaiting_engine: this runner never fabricates numbers.
ENGINE_REGISTRY = {
    "S6-OD2": {
        "module": "jackpot.s6",
        "start": "2023-01-01",
        "end": "2025-12-31",
        "frozen_dir": "docs/round2/frozen",
        "sessions": "sessions-2023-2025.json",
        "expiry_map": "expiry-map.json",
        "lot_tick": "lot-tick.json",
        "fees": "fees.json",
    },
}

MODES = ("counts-phaseB", "dev")

GIT_ENV = {
    **os.environ,
    "HOME": os.environ.get("HOME", "/home/node"),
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


def emit(status: str, spec_id=None, spec_sha=None, mode=None, coverage=None,
         commit=None, detail: str = "") -> int:
    print(
        json.dumps(
            {
                "status": status,
                "spec_id": spec_id,
                "spec_sha": spec_sha,
                "mode": mode,
                "coverage": coverage,
                "commit": commit,
                "report_url": (
                    f"{REPORT_BASE}/{spec_id}/{mode}/report.md"
                    if spec_id and mode else None
                ),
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
        return "repo_unavailable: 915-jackpot checkout not provisioned"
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
    if base.endswith(".md"):
        base = base[:-3]
    if base.endswith("-spec"):
        base = base[:-5]
    return base


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def retirement_record(spec_id: str, spec_sha: str) -> str | None:
    """Return the repo-relative retirement note for this spec, if any.

    A gate-outcome / retirement note under docs/round*/ that names the
    spec SHA (or is filed under the spec id) and records the spec as
    retired. Retirement beats READY: the S1-CB2 READY verdict remains
    on record, but its B2 gate note retired the formulation, and no
    backtest may run for it."""
    for note in sorted(glob.glob(os.path.join(REPO, "docs", "round*", "*.md"))):
        name = os.path.basename(note).lower()
        if "gate" not in name and "retire" not in name:
            continue
        text = _read(note)
        if "retired" not in text.lower():
            continue
        if name.startswith(spec_id.lower()) or (
                spec_sha in text and spec_id in text):
            return os.path.relpath(note, REPO)
    return None


def gate_check(spec_path: str, spec_sha: str) -> tuple[str, str] | None:
    """Return (status, detail) refusal, or None when the gate passes."""
    full = os.path.join(REPO, spec_path)
    if not os.path.isfile(full):
        return "gate_refused", f"gate_refused: spec file {spec_path} not in checkout"
    code, _, _ = run(["git", "rev-parse", f"{spec_sha}^{{commit}}"])
    if code != 0:
        return "gate_refused", f"gate_refused: spec SHA {spec_sha} not found in checkout history"
    code, _, _ = run(["git", "cat-file", "-e", f"{spec_sha}:{spec_path}"])
    if code != 0:
        return "gate_refused", f"gate_refused: spec file {spec_path} does not exist at {spec_sha}"
    spec_id = spec_id_from_path(spec_path)
    retired = retirement_record(spec_id, spec_sha)
    if retired:
        return "retired", (
            f"retired: {spec_id} was retired by {retired}; "
            "no backtest may run for a retired formulation"
        )
    for verdict in glob.glob(os.path.join(REPO, "docs", "round*", "*-verdict-*.md")):
        text = _read(verdict)
        # Verdict files record e.g. "**Verdict: READY**"; match the
        # verdict line case-insensitively, never a bare READY mention.
        if re.search(r"verdict\s*:\s*ready", text, re.IGNORECASE) \
                and spec_sha in text:
            return None
    return "gate_refused", (
        "gate_refused: no Challenger READY verdict naming spec SHA "
        f"{spec_sha} found under docs/round*/"
    )


def load_h() -> tuple[float | None, str]:
    """Calibrated h from the calibration freeze; (None, detail) if absent.

    The freeze writes <calibration>/freeze/h.json; frozen/h.json is
    accepted first so the layout can be renamed without a code change.
    h is never defaulted or invented."""
    for sub in ("frozen", "freeze"):
        path = os.path.join(CALIBRATION_DIR, sub, "h.json")
        if os.path.isfile(path):
            try:
                h = float(json.loads(_read(path))["h"])
            except (ValueError, KeyError, TypeError) as exc:
                return None, f"calibration h.json unreadable at {path}: {exc}"
            if not (0.0 <= h < 1.0):
                return None, f"calibrated h out of range [0,1): {h}"
            return h, path
    return None, f"no h.json under {CALIBRATION_DIR}/frozen or /freeze"


def frozen_inputs(engine: dict) -> tuple[dict[str, str], str | None]:
    """Absolute paths for the engine's frozen inputs, or an error detail."""
    paths = {}
    for key in ("sessions", "expiry_map", "lot_tick", "fees"):
        p = os.path.join(REPO, engine["frozen_dir"], engine[key])
        if not os.path.isfile(p):
            return {}, f"frozen input missing: {engine['frozen_dir']}/{engine[key]}"
        paths[key] = p
    return paths, None


def archive_status() -> dict:
    spot = os.path.join(ARCHIVE, "spot")
    count = 0
    if os.path.isdir(spot):
        try:
            count = sum(1 for f in os.listdir(spot) if f.endswith(".json.gz"))
        except OSError:
            count = 0
    return {"archive_dir": ARCHIVE, "spot_sessions": count,
            "archive_readable": count > 0}


def engine_importable(module: str) -> bool:
    code, _, _ = run([sys.executable, "-c", f"import {module}"], timeout=60)
    return code == 0


def parse_engine_summary(stdout: str) -> dict:
    """Collect the engine's trailing JSON object(s) from stdout."""
    summary: dict = {}
    decoder = json.JSONDecoder()
    text = stdout.strip()
    while text:
        idx = text.rfind("\n{")
        candidate = text[idx + 1:] if idx >= 0 else text
        try:
            obj, _ = decoder.raw_decode(candidate)
        except ValueError:
            break
        if isinstance(obj, dict):
            summary.update(obj)
        if idx < 0:
            break
        text = text[:idx].strip()
    return summary


def do_check() -> int:
    coverage: dict = {"bridge_socket_reachable": bridge_reachable()}
    problems = []
    for spec_id, engine in sorted(ENGINE_REGISTRY.items()):
        entry = {"engine_importable": engine_importable(engine["module"])}
        _, ferr = frozen_inputs(engine)
        entry["frozen_inputs_ok"] = ferr is None
        if ferr:
            problems.append(ferr)
        if not entry["engine_importable"]:
            problems.append(f"engine {engine['module']} not importable")
        coverage[spec_id] = entry
    coverage.update(archive_status())
    if not coverage["archive_readable"]:
        problems.append(f"archive unreadable: no spot sessions under {ARCHIVE}")
    h, h_detail = load_h()
    coverage["calibration_h"] = h
    coverage["calibration"] = h_detail if h is None else "frozen"
    if problems:
        return emit("error", coverage=coverage, detail="; ".join(problems))
    return emit(
        "check_ok",
        coverage=coverage,
        detail="checkout synced; engine, frozen inputs and archive verified; "
               "gate enforced on --run; no commit made",
    )


def do_run(spec_path: str, spec_sha: str, mode: str) -> int:
    spec_id = spec_id_from_path(spec_path)
    if mode not in MODES:
        return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    detail=f"mode must be one of {MODES}")
    refusal = gate_check(spec_path, spec_sha)
    if refusal:
        status, detail = refusal
        return emit(status, spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    detail=detail)
    engine = ENGINE_REGISTRY.get(spec_id)
    if engine is None:
        return emit(
            "awaiting_engine", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
            detail=f"gate satisfied; no versioned engine registered for "
                   f"{spec_id} — no numbers computed",
        )
    if not engine_importable(engine["module"]):
        return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    detail=f"engine {engine['module']} not importable in checkout")
    inputs, ferr = frozen_inputs(engine)
    if ferr:
        return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    detail=ferr)
    coverage = archive_status()
    if not coverage["archive_readable"]:
        return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    coverage=coverage,
                    detail=f"archive_unavailable: no spot sessions under {ARCHIVE}")
    h, h_detail = load_h()
    if h is None:
        return emit(
            "awaiting_calibration", spec_id=spec_id, spec_sha=spec_sha,
            mode=mode, coverage=coverage,
            detail=f"gate satisfied; calibrated h not frozen yet ({h_detail}) "
                   "— no numbers computed",
        )
    coverage["calibration_h"] = h
    out_rel = f"backtests/{spec_id}/{mode}"
    out_dir = os.path.join(REPO, out_rel)
    os.makedirs(out_dir, exist_ok=True)
    cmd = [
        sys.executable, "-m", engine["module"],
        "--counts-phaseB" if mode == "counts-phaseB" else "--dev",
        "--archive-dir", ARCHIVE,
        "--sessions", inputs["sessions"],
        "--expiry-map", inputs["expiry_map"],
        "--lot-tick", inputs["lot_tick"],
        "--fees", inputs["fees"],
        "--h", repr(h),
        "--start", engine["start"],
        "--end", engine["end"],
        "--out", out_dir,
    ]
    code, out, err = run(cmd, timeout=3600)
    if code != 0:
        return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    coverage=coverage,
                    detail=f"engine failed: {(err or out).strip()[-500:]}")
    summary = parse_engine_summary(out)
    coverage.update(summary)
    tracked = [f"{out_rel}/ledger.csv", f"{out_rel}/report.md"]
    for rel in tracked:
        if not os.path.isfile(os.path.join(REPO, rel)):
            return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                        coverage=coverage,
                        detail=f"engine did not write {rel}; nothing committed")
    code, status_out, _ = run(["git", "status", "--porcelain", "--", *tracked])
    _, head, _ = run(["git", "rev-parse", "HEAD"])
    if code == 0 and not status_out.strip():
        return emit("updated", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    coverage=coverage, commit=head.strip(),
                    detail="engine outputs unchanged; already committed at HEAD")
    run(["git", "add", "--", *tracked])
    code, _, err = run(
        ["git", "commit", "-m",
         f"backtest({spec_id}): {mode} results for spec {spec_sha[:12]}"]
    )
    if code != 0:
        return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    coverage=coverage, detail=f"commit failed: {err.strip()[-300:]}")
    code, _, err = run(["git", "push", "origin", "main"])
    if code != 0:
        return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    coverage=coverage, detail=f"push failed: {err.strip()[-300:]}")
    _, head, _ = run(["git", "rev-parse", "HEAD"])
    _, remote, _ = run(["git", "ls-remote", "origin", "main"])
    if head.strip() not in remote:
        return emit("error", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                    coverage=coverage, detail="push not verified by ls-remote")
    return emit("updated", spec_id=spec_id, spec_sha=spec_sha, mode=mode,
                coverage=coverage, commit=head.strip(),
                detail=json.dumps(summary, sort_keys=True)[-500:])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--run", nargs=3,
                        metavar=("SPEC_PATH", "SPEC_SHA", "MODE"))
    args = parser.parse_args()

    err = sync_checkout()
    if err:
        return emit("error", detail=err)

    if args.check:
        return do_check()
    if args.run:
        return do_run(*args.run)
    return emit("error", detail="one of --check or --run <spec-path> <spec-sha> <mode> is required")


if __name__ == "__main__":
    raise SystemExit(main())
