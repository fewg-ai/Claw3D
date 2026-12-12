"""Unit tests for the 915-backtester runner (scripts/run.py).

Builds a throwaway git repo mimicking sanjaiAI/915-jackpot (specs,
verdicts, a retirement note, frozen inputs, a stub engine module), a
local bare remote, a fake archive and calibration dir. No network,
no real market data, no engine maths — the stub engine only records
its argv and writes placeholder outputs.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUN_PY = Path(__file__).resolve().parent.parent / "scripts" / "run.py"

STUB_ENGINE = """
import argparse, json, os

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--counts-phaseB", action="store_true")
    p.add_argument("--dev", action="store_true")
    for a in ("--archive-dir", "--sessions", "--expiry-map", "--lot-tick",
              "--fees", "--h", "--start", "--end", "--out"):
        p.add_argument(a, required=True)
    args = p.parse_args()
    os.makedirs(args.out, exist_ok=True)
    open(os.path.join(args.out, "ledger.csv"), "w").write("date,classification\\n2023-01-02,completed_trade\\n")
    open(os.path.join(args.out, "report.md"), "w").write("# stub report\\n")
    open(os.path.join(args.out, "engine-argv.json"), "w").write(json.dumps(vars(args)))
    print(json.dumps({"mode": "counts" if args.counts_phaseB else "dev",
                      "rows": 1, "phase_b_passed": True, "censoring": {"D": 1, "U": 0}}))
    if args.dev:
        print(json.dumps({"decision": "survives_development", "completed": 1}))

if __name__ == "__main__":
    main()
"""


def sh(cmd, cwd, env=None):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          env=env or os.environ)
    if proc.returncode != 0:
        raise AssertionError(f"{cmd} failed: {proc.stderr}")
    return proc.stdout.strip()


class RunnerWorld:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="915-runner-test-")
        root = Path(self.tmp)
        self.bare = root / "remote.git"
        self.repo = root / "repo"
        self.archive = root / "archive"
        self.calibration = root / "calibration"
        (self.archive / "spot").mkdir(parents=True)
        (self.archive / "spot" / "2023-01-02.json.gz").write_bytes(b"stub")
        (self.calibration / "freeze").mkdir(parents=True)
        self.write_h(0.02)
        sh(["git", "init", "--bare", str(self.bare)], root)
        sh(["git", "clone", str(self.bare), str(self.repo)], root)
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        self.env = env
        r = self.repo
        (r / "docs/round2").mkdir(parents=True)
        (r / "docs/round1").mkdir(parents=True)
        (r / "docs/round2/frozen").mkdir(parents=True)
        (r / "jackpot").mkdir()
        (r / "jackpot/__init__.py").write_text("")
        (r / "jackpot/s6.py").write_text(STUB_ENGINE)
        for name in ("sessions-2023-2025.json", "expiry-map.json",
                     "lot-tick.json", "fees.json"):
            (r / "docs/round2/frozen" / name).write_text("{}")
        (r / "docs/round2/S6-OD2-spec.md").write_text("# S6-OD2 spec\n")
        (r / "docs/round1/S1-CB2-spec.md").write_text("# S1-CB2 spec\n")
        (r / "docs/round2/S9-XX-spec.md").write_text("# S9-XX spec\n")
        sh(["git", "add", "-A"], r, env)
        sh(["git", "commit", "-m", "specs"], r, env)
        self.s6_sha = sh(["git", "rev-parse", "HEAD"], r, env)
        self.cb2_sha = self.s6_sha
        self.s9_sha = self.s6_sha
        (r / "docs/round2/S6-OD2-verdict-2.md").write_text(
            f"**Verdict: READY**\nSpec at `{self.s6_sha}`\nVERDICT: READY\n")
        (r / "docs/round1/S1-CB2-verdict-2.md").write_text(
            f"VERDICT: READY\nSpec at `{self.cb2_sha}`\n")
        (r / "docs/round1/S1-CB2-gate-b2-outcome.md").write_text(
            f"# Gate note\nSpec at `{self.cb2_sha}`\n"
            "S1-CB2 is retired for the 400-trade validation design.\n")
        (r / "docs/round2/S9-XX-verdict-1.md").write_text(
            f"VERDICT: READY\nSpec at `{self.s9_sha}`\n")
        sh(["git", "add", "-A"], r, env)
        sh(["git", "commit", "-m", "verdicts"], r, env)
        sh(["git", "branch", "-M", "main"], r, env)
        sh(["git", "push", "origin", "main"], r, env)

    def write_h(self, h):
        (self.calibration / "freeze" / "h.json").write_text(
            json.dumps({"h": h, "m_observations": 20000}))

    def remove_h(self):
        (self.calibration / "freeze" / "h.json").unlink()

    def load_runner(self):
        os.environ.update({
            "JACKPOT_REPO": str(self.repo),
            "JACKPOT_DEPLOY_KEY": str(Path(self.tmp) / "no-key"),
            "JACKPOT_KNOWN_HOSTS": str(Path(self.tmp) / "known_hosts"),
            "JACKPOT_ARCHIVE": str(self.archive),
            "JACKPOT_CALIBRATION_DIR": str(self.calibration),
            "JACKPOT_BRIDGE_SOCKET": str(Path(self.tmp) / "no.sock"),
            "HOME": self.tmp,
        })
        spec = importlib.util.spec_from_file_location("runner", RUN_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def invoke(self, mod, argv):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = mod.main.__wrapped__() if hasattr(mod.main, "__wrapped__") else None
        return code, buf.getvalue()

    def run_main(self, mod, argv):
        import contextlib
        import io
        old = sys.argv
        sys.argv = ["run.py", *argv]
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                code = mod.main()
        finally:
            sys.argv = old
        return code, json.loads(buf.getvalue().strip().splitlines()[-1])


class TestRunner(unittest.TestCase):
    def setUp(self):
        self.world = RunnerWorld()
        self.mod = self.world.load_runner()

    def test_counts_run_updates_and_pushes(self):
        code, out = self.world.run_main(self.mod, [
            "--run", "docs/round2/S6-OD2-spec.md", self.world.s6_sha,
            "counts-phaseB"])
        self.assertEqual(code, 0, out)
        self.assertEqual(out["status"], "updated")
        self.assertEqual(out["spec_id"], "S6-OD2")
        self.assertEqual(out["coverage"]["calibration_h"], 0.02)
        ledger = self.world.repo / "backtests/S6-OD2/counts-phaseB/ledger.csv"
        self.assertTrue(ledger.is_file())
        argv = json.loads((ledger.parent / "engine-argv.json").read_text())
        self.assertTrue(argv["counts_phaseB"])
        self.assertEqual(argv["h"], "0.02")
        self.assertEqual(argv["start"], "2023-01-01")
        remote = sh(["git", "ls-remote", "origin", "main"], self.world.repo)
        self.assertIn(out["commit"], remote)

    def test_dev_mode_passes_dev_flag(self):
        code, out = self.world.run_main(self.mod, [
            "--run", "docs/round2/S6-OD2-spec.md", self.world.s6_sha, "dev"])
        self.assertEqual(out["status"], "updated", out)
        argv = json.loads((self.world.repo /
                           "backtests/S6-OD2/dev/engine-argv.json").read_text())
        self.assertTrue(argv["dev"])
        self.assertEqual(out["coverage"]["decision"], "survives_development")

    def test_retired_spec_refused_despite_ready(self):
        code, out = self.world.run_main(self.mod, [
            "--run", "docs/round1/S1-CB2-spec.md", self.world.cb2_sha, "dev"])
        self.assertEqual(code, 1)
        self.assertEqual(out["status"], "retired")
        self.assertIn("S1-CB2-gate-b2-outcome.md", out["detail"])
        self.assertFalse((self.world.repo / "backtests/S1-CB2").exists())

    def test_awaiting_calibration_without_h(self):
        self.world.remove_h()
        code, out = self.world.run_main(self.mod, [
            "--run", "docs/round2/S6-OD2-spec.md", self.world.s6_sha, "dev"])
        self.assertEqual(out["status"], "awaiting_calibration")
        self.assertFalse((self.world.repo / "backtests/S6-OD2").exists())

    def test_awaiting_engine_for_unregistered_spec(self):
        code, out = self.world.run_main(self.mod, [
            "--run", "docs/round2/S9-XX-spec.md", self.world.s9_sha, "dev"])
        self.assertEqual(out["status"], "awaiting_engine")

    def test_gate_refused_without_ready_verdict(self):
        code, out = self.world.run_main(self.mod, [
            "--run", "docs/round2/S6-OD2-spec.md", "0" * 40, "dev"])
        self.assertEqual(out["status"], "gate_refused")

    def test_check_ok_even_before_calibration_freeze(self):
        self.world.remove_h()
        code, out = self.world.run_main(self.mod, ["--check"])
        self.assertEqual(code, 0, out)
        self.assertEqual(out["status"], "check_ok")
        self.assertIsNone(out["coverage"]["calibration_h"])
        self.assertTrue(out["coverage"]["S6-OD2"]["engine_importable"])
        self.assertTrue(out["coverage"]["archive_readable"])


if __name__ == "__main__":
    unittest.main()
