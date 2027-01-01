"""Storage resume/dedupe/corruption + Anvil backend NOT_RUN + disabled execution."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_bot.chain.block_context import make_fixture_context
from arb_bot.domain.enums import (
    DecisionState,
    Provenance,
    SimulationBackendKind,
    SimulationStatus,
    VenueKind,
)
from arb_bot.domain.errors import StorageError
from arb_bot.domain.models import ArbRoute, OpportunityDecision, SimulationRequest, VenueRef
from arb_bot.simulation.anvil import AnvilSimulationBackend, anvil_prerequisites
from arb_bot.storage.local import LocalJsonlStore

CTX = make_fixture_context(42161, 100, 1_700_000_000)


def _decision(tag="x"):
    return OpportunityDecision(
        candidate=None, state=DecisionState.COST_INCOMPLETE, reasons=(tag,), provenance=Provenance.FIXTURE
    )


class TestStorage(unittest.TestCase):
    def test_resume_and_dedupe(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalJsonlStore(Path(tmp))
            self.assertTrue(store.append_decision(_decision("a")))
            self.assertFalse(store.append_decision(_decision("a")))  # duplicate
            self.assertEqual(store.skipped_duplicates, 1)
            reopened = LocalJsonlStore(Path(tmp))  # resume: keys reloaded
            self.assertFalse(reopened.append_decision(_decision("a")))
            self.assertTrue(reopened.append_decision(_decision("b")))
            self.assertEqual(len(reopened.load_decisions()), 2)

    def test_corrupt_line_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalJsonlStore(Path(tmp))
            store.decisions_path.write_text("{not json}\n")
            with self.assertRaises(StorageError):
                LocalJsonlStore(Path(tmp))

    def test_namespace_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalJsonlStore(Path(tmp))
            self.assertTrue(store.decisions_path.name.startswith("architecture-dev-"))


class TestAnvilBackend(unittest.TestCase):
    def _request(self):
        route = ArbRoute(
            "USDC",
            "WETH",
            VenueRef("a", VenueKind.CONSTANT_PRODUCT, 3000),
            VenueRef("b", VenueKind.V3_SPOT_APPROX, 500),
        )
        return SimulationRequest(
            route, 100, 90, 95, 1, 1_700_000_300, CTX, SimulationBackendKind.ANVIL, Provenance.FORK, 500
        )

    def test_not_run_without_prerequisites(self):
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch("arb_bot.simulation.anvil.shutil.which", return_value=None),
        ):
            self.assertTrue(anvil_prerequisites(allow=False))
            res = AnvilSimulationBackend(allow=False).run(self._request())
        self.assertEqual(res.status, SimulationStatus.NOT_RUN)
        self.assertNotIn("http", res.reason)  # no URL value ever recorded


if __name__ == "__main__":
    unittest.main()
