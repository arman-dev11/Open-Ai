"""Venue adapters, cost completeness, sizing, fixture simulation."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_bot.amm import ConstantProductPool, V3SpotApproxPool, get_amount_out
from arb_bot.chain.block_context import make_fixture_context
from arb_bot.costs.arbitrum import AssumedL1Basis, MissingL1Basis
from arb_bot.costs.model import SingleCycleCostModel
from arb_bot.domain.enums import L1CostBasis, Provenance, SimulationStatus
from arb_bot.domain.errors import VenueQuoteError
from arb_bot.domain.models import TokenRef
from arb_bot.profit import CostAssumptions
from arb_bot.simulation.fixture import FixtureSimulationBackend
from arb_bot.strategy.sizing import fixed_ladder, size_candidates
from arb_bot.venues.sushi_v2 import SushiV2Adapter, cp_pool_to_observation
from arb_bot.venues.uniswap_v3 import UniswapV3Adapter, v3_pool_to_observation

WETH = TokenRef("WETH", "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1", 18)
USDC = TokenRef("USDC", "0xaf88d065e77c8cC2239327C5EDb3A432268e5831", 6)
CTX = make_fixture_context(42161, 100, 1_700_000_000)


def cp_obs():
    pool = ConstantProductPool("cp", "WETH", "USDC", 1000 * 10**18, 3_000_000 * 10**6, 3000)
    return cp_pool_to_observation(pool, WETH, USDC, CTX, Provenance.FIXTURE), pool


class TestVenues(unittest.TestCase):
    def test_sushi_quote_matches_exact_math(self):
        obs, pool = cp_obs()
        adapter = SushiV2Adapter(obs)
        q = adapter.quote(WETH, 10**18, CTX)
        self.assertEqual(q.amount_out, get_amount_out(10**18, pool.reserve_a, pool.reserve_b, 3000))
        self.assertEqual(q.token_out, "USDC")

    def test_sushi_errors(self):
        obs, _ = cp_obs()
        adapter = SushiV2Adapter(obs)
        with self.assertRaises(VenueQuoteError):
            adapter.quote(WETH, 0, CTX)
        with self.assertRaises(VenueQuoteError):
            adapter.quote(TokenRef("DAI", None, 18), 10**18, CTX)

    def test_v3_adapter_approximation_labelled(self):
        from fractions import Fraction

        pool = V3SpotApproxPool("v3", "WETH", "USDC", Fraction(3000_000000, 10**18), 500 * 10**18, 500)
        obs = v3_pool_to_observation(pool, WETH, USDC, CTX, Provenance.FIXTURE)
        adapter = UniswapV3Adapter(obs)
        self.assertTrue(adapter.is_approximation)
        q = adapter.quote(USDC, 3000 * 10**6, CTX)
        self.assertEqual(q.token_out, "WETH")
        self.assertGreater(q.amount_out, 0)


class TestCostCompleteness(unittest.TestCase):
    def _pools(self):
        buy = ConstantProductPool("a", "WETH", "USDC", 1000 * 10**18, 3_000_000 * 10**6, 3000)
        sell = ConstantProductPool("b", "WETH", "USDC", 1000 * 10**18, 3_100_000 * 10**6, 3000)
        return buy, sell

    def test_assumed_basis_complete(self):
        buy, sell = self._pools()
        model = SingleCycleCostModel(CostAssumptions(), AssumedL1Basis(20_000_000_000))
        costs = model.evaluate(
            buy_pool=buy,
            sell_pool=sell,
            borrow_token="USDC",
            amount_in=10_000 * 10**6,
            token_decimals=6,
            block=CTX,
        )
        self.assertTrue(costs.complete)
        self.assertEqual(costs.l1_basis, L1CostBasis.ASSUMED)
        self.assertIsNotNone(costs.net_profit)

    def test_missing_basis_incomplete_never_zero(self):
        buy, sell = self._pools()
        model = SingleCycleCostModel(CostAssumptions(), MissingL1Basis())
        costs = model.evaluate(
            buy_pool=buy,
            sell_pool=sell,
            borrow_token="USDC",
            amount_in=10_000 * 10**6,
            token_decimals=6,
            block=CTX,
        )
        self.assertFalse(costs.complete)
        self.assertIsNone(costs.net_profit)
        self.assertIsNone(costs.l1_cost)


class TestSizing(unittest.TestCase):
    def test_candidates_deterministic_positive_bounded(self):
        pool = ConstantProductPool("a", "WETH", "USDC", 1000 * 10**18, 3_000_000 * 10**6, 3000)
        a = size_candidates(pool, "USDC")
        b = size_candidates(pool, "USDC")
        self.assertEqual(a, b)
        self.assertTrue(all(c.amount > 0 for c in a))
        self.assertTrue(all(c.amount < pool.reserve_b for c in a))

    def test_fixed_ladder_dedupes_and_sorts(self):
        ladder = fixed_ladder(1000, ((1, 2), (1, 4), (1, 2), (0, 1)), "USDC")
        self.assertEqual([c.amount for c in ladder], [250, 500])


class TestFixtureSimulation(unittest.TestCase):
    def _backend_and_request(self, min_a, min_b, min_profit):
        from arb_bot.domain.enums import SimulationBackendKind
        from arb_bot.domain.models import ArbRoute, SimulationRequest

        buy_pool = ConstantProductPool("buy", "USDC", "WETH", 3_000_000 * 10**6, 1000 * 10**18, 3000)
        sell_pool = ConstantProductPool("sell", "WETH", "USDC", 1000 * 10**18, 3_100_000 * 10**6, 3000)
        buy_obs = cp_pool_to_observation(buy_pool, USDC, WETH, CTX, Provenance.FIXTURE)
        sell_obs = cp_pool_to_observation(sell_pool, WETH, USDC, CTX, Provenance.FIXTURE)
        adapters = {"buy": SushiV2Adapter(buy_obs), "sell": SushiV2Adapter(sell_obs)}
        backend = FixtureSimulationBackend(adapters, {"USDC": USDC, "WETH": WETH})
        route = ArbRoute("USDC", "WETH", buy_obs.venue, sell_obs.venue)
        req = SimulationRequest(
            route,
            10_000 * 10**6,
            min_a,
            min_b,
            min_profit,
            1_700_000_300,
            CTX,
            SimulationBackendKind.FIXTURE,
            Provenance.FIXTURE,
            500,
        )
        return backend, req, buy_pool, sell_pool

    def test_net_positive_path(self):
        backend, req, buy_pool, sell_pool = self._backend_and_request(0, 0, 1)
        # exact quotes as mins
        mid, _ = buy_pool.quote("USDC", req.amount_in)
        out, _ = sell_pool.quote("WETH", mid)
        req = type(req)(
            req.route,
            req.amount_in,
            mid,
            out,
            1,
            req.deadline,
            req.block,
            req.backend,
            req.provenance,
            req.premium_ppm,
        )
        res = backend.run(req)
        self.assertEqual(res.status, SimulationStatus.NET_POSITIVE)
        self.assertIsNotNone(res.final_balance_delta)
        self.assertGreater(res.final_balance_delta, 0)

    def test_slippage_revert(self):
        backend, req, _buy_pool, _sell = self._backend_and_request(10**30, 0, 1)
        res = backend.run(req)
        self.assertEqual(res.status, SimulationStatus.REVERT)
        self.assertTrue(res.executor_would_revert)

    def test_no_edge_is_failure_path(self):
        backend, req, buy_pool, sell_pool = self._backend_and_request(0, 0, 10**18)
        mid, _ = buy_pool.quote("USDC", req.amount_in)
        out, _ = sell_pool.quote("WETH", mid)
        req = type(req)(
            req.route,
            req.amount_in,
            mid,
            out,
            10**18,
            req.deadline,
            req.block,
            req.backend,
            req.provenance,
            req.premium_ppm,
        )
        res = backend.run(req)
        self.assertEqual(res.status, SimulationStatus.NO_EDGE)
        self.assertTrue(res.executor_would_revert)


if __name__ == "__main__":
    unittest.main()
