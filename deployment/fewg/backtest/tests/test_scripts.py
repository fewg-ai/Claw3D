"""Test the same entrypoints mounted read-only into the gateway."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch, MagicMock

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
import invoke  # noqa: E402


class AgentScriptTests(unittest.TestCase):
    args = ["--session-id", "smoke-2026-12-07", "--decision-time", "2026-12-07T10:00:01+05:30"]

    def test_exact_role_and_http_contract(self):
        for role, key in (("picker", "fewg-strike-picker"), ("checker", "fewg-strike-checker"),
                          ("improver", "fewg-strike-improvement")):
            conn = MagicMock()
            reply = conn.getresponse.return_value
            reply.status = 200
            reply.read.return_value = b'{"status":"PASS","publication_state":"WITHHELD","publishable":false,"deployment_scope":"backtest","mode":"REPLAY"}'
            with patch.dict(os.environ, FEWG_STRIKE_ENGINE_URL="http://invalid", HTTP_PROXY="http://invalid"), \
                    patch.object(invoke, "HTTPConnection", return_value=conn) as client, \
                    patch.object(sys, "argv", [role, *self.args]), patch.object(sys, "path", sys.path.copy()), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as exit_code:
                runpy.run_path(str(BIN / role), run_name="__main__")
            self.assertEqual(exit_code.exception.code, 0)
            client.assert_called_once_with("fewg-strike-engine-backtest", 8080, timeout=15)
            method, path, body, headers = conn.request.call_args.args
            self.assertEqual((method, path, headers), ("POST", "/invoke", {"Content-Type": "application/json"}))
            self.assertEqual(json.loads(body), dict(skill=key, session_id=self.args[1], decision_time=self.args[3], mode="REPLAY"))

    def test_reject_before_network(self):
        with patch.object(invoke, "HTTPConnection") as conn:
            for args in (["--now"], self.args + ["--input", "test.json"], self.args + ["--output", "file"],
                         self.args + ["--mode", "LIVE_PAPER"], self.args[:3] + ["2026-12-07T10:00:01"],
                         self.args[:3] + ["2026-11-31T10:00:01Z"], self.args[:3] + ["2026-12-07T10:01:00-00:00"],
                         ["--session-id", "../db", *self.args[2:]], ["--credential", "dummy", *self.args],
                         ["--session-id", "https://host", *self.args[2:]]):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    invoke.run("fewg-strike-picker", args)
            conn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
