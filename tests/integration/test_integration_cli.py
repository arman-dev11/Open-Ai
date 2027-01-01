"""Integration: CLI exit codes for config/pipeline/report/replay."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_bot.cli import main

ROOT = Path(__file__).resolve().parents[2]


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestCli(unittest.TestCase):
    def test_config_ok_and_redacted(self):
        sentinel = "TOPSECRETVALUE"
        with mock.patch.dict(os.environ, {"ARBITRUM_RPC_URL": f"https://u:{sentinel}@rpc.invalid"}):
            code, out, _ = _run(["config"])
        self.assertEqual(code, 0)
        self.assertNotIn(sentinel, out)
        parsed = json.loads(out)
        self.assertEqual(parsed["config"]["execution_mode"], "disabled")
        self.assertTrue(parsed["offline_ready"])

    def test_pipeline_and_report_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixtures = str(ROOT / "fixtures" / "snapshots.jsonl")
            code, out, _ = _run(["pipeline", "--fixtures", fixtures, "--out-dir", tmp])
            self.assertEqual(code, 0, out)
            self.assertIn("EXECUTION_DISABLED", out)
            code, out, _ = _run(["report", "--data-dir", tmp])
            self.assertEqual(code, 0, out)
            self.assertIn("total decisions: 6", out)
            code, out, _ = _run(["replay", "--fixtures", fixtures])
            self.assertEqual(code, 0, out)
            self.assertIn('"deterministic": true', out)

    def test_failures_are_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, _ = _run(["pipeline", "--fixtures", "/nonexistent.jsonl", "--out-dir", tmp])
            self.assertEqual(code, 2)
            code, _, _ = _run(["report", "--data-dir", str(Path(tmp) / "missing")])
            self.assertEqual(code, 2)

    def test_existing_commands_still_work(self):
        code, out, _ = _run(["addresses"])
        self.assertEqual(code, 0)
        self.assertIn("42161", out)


if __name__ == "__main__":
    unittest.main()
