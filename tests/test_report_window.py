"""Window aggregator: merge/dedupe/coverage math + cost-incomplete candidate gating."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import report_window as rw

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "snapshots.jsonl"


def _raw(block, ts, **kw):
    row = {
        "kind": "raw_observation",
        "status": kw.pop("status", "ok"),
        "timestamp": ts,
        "block_number": block,
        "block_timestamp": ts,
        "chain_id": 42161,
        "l1_basefee_wei": kw.pop("l1", 20_000_000_000),
        "l1_block_number": 26_000_000,
        "l1_basefee_estimate_pinned": kw.pop("l1_est", 21_000_000_000),
        "l1_basefee_estimate_latest_diag": 21_000_000_000,
    }
    row.update(kw)
    return row


class TestAggregate(unittest.TestCase):
    def test_merge_dedupe_gaps_and_incomplete_gating(self):
        with tempfile.TemporaryDirectory() as tmp:
            d1, d2 = Path(tmp) / "run1", Path(tmp) / "run2"
            d1.mkdir()
            d2.mkdir()
            # Fixture snapshots: block 100000000 is profitable under defaults.
            shutil.copy(FIXTURES, d1 / "live_snapshots.jsonl")
            rows1 = [
                _raw(100000000, 1700000000, l1=None, l1_est=None),  # cost-incomplete block
                _raw(100000240, 1700000120),
                _raw(100000480, 1700000240),
            ]
            rows2 = [
                _raw(100000480, 1700000240),  # duplicate of run1 row
                _raw(100000720, 1700000360, status="blocked", error_type="RpcError"),
                _raw(100001000, 1700001500),  # large gap after this point
            ]
            (d1 / "raw_observations.jsonl").write_text("\n".join(json.dumps(r) for r in rows1) + "\n")
            (d2 / "raw_observations.jsonl").write_text(
                "\n".join(json.dumps(r) for r in rows2) + "\n{not json\n"
            )

            rep = rw.aggregate([d1, d2])
            self.assertEqual(rep["observations_total"], 5)  # 6 rows - 1 duplicate
            self.assertEqual(rep["duplicates_merged"], 1)
            self.assertEqual(rep["observations_blocked"], 1)
            self.assertEqual(rep["blocked_by_error_type"], {"RpcError": 1})
            self.assertEqual(rep["malformed_lines"], 1)
            self.assertEqual(rep["snapshots_total"], 3)
            self.assertEqual(rep["span_seconds"], 1500)
            self.assertGreaterEqual(rep["missed_intervals_gt_2x_median"], 1)
            self.assertEqual(rep["cost_incomplete_observations"], 1)
            # The profitable fixture block is cost-incomplete => rejected for GO:
            self.assertEqual(rep["candidates_rejected_cost_incomplete"], 1)
            self.assertIn(100000000, rep["cost_incomplete_candidate_blocks"])
            self.assertEqual(rep["candidates_from_cost_complete_blocks"], [])
            self.assertFalse(rep["live_edge_demonstrated_quote_based_only"])
            self.assertFalse(rep["profitable_execution_demonstrated"])

    def test_cost_complete_profitable_candidate_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            shutil.copy(FIXTURES, d / "live_snapshots.jsonl")
            rows = [
                _raw(100000000, 1700000000),  # complete (estimate present)
                _raw(100000240, 1700000120, l1=None),  # estimate present => complete
                _raw(100000480, 1700000240),
            ]
            (d / "raw_observations.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            rep = rw.aggregate([d])
            self.assertEqual(rep["cost_incomplete_observations"], 0)
            self.assertEqual(rep["candidates_rejected_cost_incomplete"], 0)
            self.assertEqual(len(rep["candidates_from_cost_complete_blocks"]), 1)
            self.assertTrue(rep["live_edge_demonstrated_quote_based_only"])
            # Even then: quote-based only, never execution evidence.
            self.assertFalse(rep["profitable_execution_demonstrated"])

    def test_empty_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = rw.aggregate([Path(tmp)])
            self.assertEqual(rep["observations_total"], 0)
            self.assertIsNone(rep["first_timestamp"])
            self.assertEqual(rep["snapshots_total"], 0)


if __name__ == "__main__":
    unittest.main()
