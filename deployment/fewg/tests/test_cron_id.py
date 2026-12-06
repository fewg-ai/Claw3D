"""Issue #21: cron lookup distinguishes absent from lookup failure."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cron_id.py"


def run(payload, name="pooja priest hanuman chant"):
    return subprocess.run([sys.executable, str(SCRIPT), name],
                          input=payload, capture_output=True, text=True)


class CronIdTest(unittest.TestCase):
    def test_pretty_printed_json_finds_job(self):
        doc = {"jobs": [{"id": "abc-1", "name": "pooja priest hanuman chant"},
                        {"id": "def-2", "name": "other"}]}
        result = run(json.dumps(doc, indent=2))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "abc-1")

    def test_absent_job_prints_nothing(self):
        result = run(json.dumps({"jobs": [{"id": "x", "name": "other"}]}))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "")

    def test_unparseable_input_is_lookup_failure(self):
        result = run("gateway timeout")
        self.assertEqual(result.returncode, 2)

    def test_wrong_shape_is_lookup_failure(self):
        result = run(json.dumps({"jobs": "nope"}))
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
