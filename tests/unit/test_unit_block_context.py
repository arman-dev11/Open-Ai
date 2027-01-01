"""Block provenance: same-block pinning, hash mismatch, staleness."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_bot.chain.block_context import (
    FixtureBlockContextProvider,
    make_fixture_context,
    require_fresh,
    require_same_block,
)
from arb_bot.domain.errors import CrossBlockObservationError, StaleObservationError
from arb_bot.domain.models import BlockContext


def ctx(num, ts=1_700_000_000, h="0x" + "aa" * 32, chain=42161):
    return BlockContext(chain, num, h, ts, ts, "test")


class TestBlockContext(unittest.TestCase):
    def test_same_block_ok(self):
        self.assertEqual(require_same_block([ctx(5), ctx(5)]).block_number, 5)

    def test_cross_block_rejected(self):
        with self.assertRaises(CrossBlockObservationError):
            require_same_block([ctx(5), ctx(6)])

    def test_cross_chain_rejected(self):
        with self.assertRaises(CrossBlockObservationError):
            require_same_block([ctx(5), ctx(5, chain=1)])

    def test_hash_mismatch_rejected(self):
        with self.assertRaises(CrossBlockObservationError):
            require_same_block([ctx(5, h="0x" + "aa" * 32), ctx(5, h="0x" + "bb" * 32)])

    def test_none_hash_tolerated(self):
        require_same_block([ctx(5, h=None), ctx(5)])

    def test_stale_rejected_fresh_ok(self):
        c = ctx(5, ts=1_700_000_000)
        require_fresh(c, 1_700_000_100, 3600)
        with self.assertRaises(StaleObservationError):
            require_fresh(c, 1_700_007_200, 3600)

    def test_fixture_provider(self):
        provider = FixtureBlockContextProvider({7: make_fixture_context(42161, 7, 1_700_000_000)})
        self.assertEqual(provider.context_for(7).block_number, 7)
        with self.assertRaises(CrossBlockObservationError):
            provider.context_for(8)


if __name__ == "__main__":
    unittest.main()
