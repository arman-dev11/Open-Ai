"""Integration: offline vertical slice end-to-end on fixture snapshots."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_bot.config import BotConfig
from arb_bot.domain.enums import DecisionState, Provenance
from arb_bot.pipeline import OfflinePipeline
from arb_bot.snapshots import load_snapshots
from arb_bot.storage.local import LocalJsonlStore

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "snapshots.jsonl"
STALE_PAIR = ROOT / "tests" / "fixtures" / "stale_pair.jsonl"


class TestPipelineSlice(unittest.TestCase):
    def test_end_to_end_classification(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalJsonlStore(Path(tmp))
            summary = OfflinePipeline(config=BotConfig(), store=store).run(load_snapshots(FIXTURES))
            self.assertEqual(len(summary.decisions), 6)
            self.assertEqual(summary.counts_by_state.get("REJECTED_NO_NET_EDGE"), 5)
            self.assertEqual(summary.counts_by_state.get("EXECUTION_DISABLED"), 1)
            self.assertEqual(summary.simulation_counts.get("NET_POSITIVE"), 1)
            self.assertEqual(summary.provenance_summary.get("fixture"), 6)
            self.assertEqual(summary.execution_mode, "disabled")
            for d in summary.decisions:
                self.assertEqual(d.provenance, Provenance.FIXTURE)
                if d.simulation is not None:
                    self.assertEqual(d.simulation.provenance, Provenance.FIXTURE)
            # persisted under architecture-dev namespace, resumable
            self.assertTrue((Path(tmp) / "architecture-dev-decisions.jsonl").exists())
            self.assertEqual(len(store.load_decisions()), 6)

    def test_missing_l1_basis_all_cost_incomplete(self):
        cfg = BotConfig(l1_basis_mode="missing")
        summary = OfflinePipeline(config=cfg).run(load_snapshots(FIXTURES))
        self.assertEqual(summary.counts_by_state.get("COST_INCOMPLETE"), 6)
        self.assertEqual(summary.simulation_counts.get("NET_POSITIVE", 0), 0)

    def test_stale_snapshots_rejected(self):
        cfg = BotConfig(max_observation_age_seconds=60)
        summary = OfflinePipeline(config=cfg).run(load_snapshots(STALE_PAIR))
        stale = [d for d in summary.decisions if d.state is DecisionState.REJECTED_STALE]
        self.assertEqual(len(stale), 1)  # older snapshot; latest is the reference

    def test_replay_determinism(self):
        snaps = load_snapshots(FIXTURES)
        a = OfflinePipeline(config=BotConfig()).run(snaps)
        b = OfflinePipeline(config=BotConfig()).run(snaps)
        canon = lambda s: json.dumps([d.to_dict() for d in s.decisions], sort_keys=True)
        self.assertEqual(canon(a), canon(b))
        self.assertEqual(a.counts_by_state, b.counts_by_state)

    def test_no_secret_value_in_stored_files(self):
        sentinel = "https://u:TOPSECRETVALUE@rpc.invalid"
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"ARBITRUM_RPC_URL": sentinel}):
                OfflinePipeline(config=BotConfig(), store=LocalJsonlStore(Path(tmp))).run(
                    load_snapshots(FIXTURES)
                )
            blob = "".join(p.read_text() for p in Path(tmp).glob("*.jsonl"))
        self.assertNotIn("TOPSECRETVALUE", blob)
        self.assertNotIn(sentinel, blob)


if __name__ == "__main__":
    unittest.main()
