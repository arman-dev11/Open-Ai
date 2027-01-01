"""Domain models: serialization round-trips, invariants, schema versioning."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_bot.domain.enums import (
    DecisionState,
    L1CostBasis,
    Provenance,
    SimulationBackendKind,
    SimulationStatus,
    VenueKind,
)
from arb_bot.domain.errors import ArbBotError
from arb_bot.domain.models import (
    ArbRoute,
    BlockContext,
    CostBreakdown,
    OpportunityCandidate,
    OpportunityDecision,
    PoolObservation,
    QuoteObservation,
    SimulationRequest,
    SimulationResult,
    TokenRef,
    TradeSizeCandidate,
    VenueRef,
)


def _ctx():
    return BlockContext(42161, 123, "0x" + "ab" * 32, 1_700_000_000, 1_700_000_005, "test", "v1")


def _token(sym="USDC"):
    return TokenRef(sym, "0xaf88d065e77c8cC2239327C5EDb3A432268e5831", 6)


class TestRoundTrips(unittest.TestCase):
    def test_token_and_venue(self):
        self.assertEqual(TokenRef.from_dict(_token().to_dict()), _token())
        v = VenueRef("v", VenueKind.CONSTANT_PRODUCT, 3000)
        self.assertEqual(VenueRef.from_dict(v.to_dict()), v)

    def test_block_context(self):
        self.assertEqual(BlockContext.from_dict(_ctx().to_dict()), _ctx())

    def test_pool_and_quote_observation(self):
        obs = PoolObservation(
            VenueRef("v", VenueKind.CONSTANT_PRODUCT, 3000),
            _token("WETH"),
            _token(),
            _ctx(),
            Provenance.FIXTURE,
            reserve_a=10,
            reserve_b=20,
        )
        self.assertEqual(PoolObservation.from_dict(obs.to_dict()), obs)
        q = QuoteObservation(obs.venue, "WETH", "USDC", 5, 9, _ctx(), Provenance.LIVE)
        self.assertEqual(QuoteObservation.from_dict(q.to_dict()), q)

    def test_route_size_candidate_costs(self):
        route = ArbRoute(
            "USDC",
            "WETH",
            VenueRef("a", VenueKind.CONSTANT_PRODUCT, 3000),
            VenueRef("b", VenueKind.V3_SPOT_APPROX, 500),
        )
        self.assertEqual(ArbRoute.from_dict(route.to_dict()), route)
        size = TradeSizeCandidate("USDC", 100)
        self.assertEqual(TradeSizeCandidate.from_dict(size.to_dict()), size)
        costs = CostBreakdown(
            gross_out=105,
            borrow_amount=100,
            flash_fee=1,
            gas_cost=2,
            l1_cost=None,
            uncertainty_cost=None,
            slippage_buffer=0,
            net_profit=None,
            l1_basis=L1CostBasis.MISSING,
        )
        self.assertEqual(CostBreakdown.from_dict(costs.to_dict()), costs)
        self.assertFalse(costs.complete)

    def test_candidate_request_result_decision(self):
        route = ArbRoute(
            "USDC",
            "WETH",
            VenueRef("a", VenueKind.CONSTANT_PRODUCT, 3000),
            VenueRef("b", VenueKind.V3_SPOT_APPROX, 500),
        )
        costs = CostBreakdown(
            gross_out=105,
            borrow_amount=100,
            flash_fee=1,
            gas_cost=2,
            l1_cost=1,
            uncertainty_cost=1,
            slippage_buffer=0,
            net_profit=0,
            l1_basis=L1CostBasis.ASSUMED,
        )
        cand = OpportunityCandidate(
            route, TradeSizeCandidate("USDC", 100), 50, 105, costs, _ctx(), Provenance.FIXTURE
        )
        self.assertEqual(OpportunityCandidate.from_dict(cand.to_dict()), cand)
        req = SimulationRequest(
            route,
            100,
            50,
            105,
            1_000_000,
            1_700_000_300,
            _ctx(),
            SimulationBackendKind.FIXTURE,
            Provenance.FIXTURE,
            500,
        )
        self.assertEqual(SimulationRequest.from_dict(req.to_dict()), req)
        params = req.to_swap_params("0xROWA", "0xROWB", ("0xA", "0xB"), ("0xB", "0xA"))
        self.assertEqual(
            list(params.keys()),
            [
                "routerA",
                "routerB",
                "pathA",
                "pathB",
                "amountOutMinA",
                "amountOutMinB",
                "minProfit",
                "deadline",
            ],
        )
        res = SimulationResult(
            SimulationBackendKind.FIXTURE,
            SimulationStatus.NO_EDGE,
            "no edge",
            _ctx(),
            Provenance.FIXTURE,
            0,
            True,
        )
        self.assertEqual(SimulationResult.from_dict(res.to_dict()), res)
        dec = OpportunityDecision(cand, DecisionState.SIMULATED_NO_EDGE, ("r",), res, Provenance.FIXTURE)
        self.assertEqual(OpportunityDecision.from_dict(dec.to_dict()), dec)


class TestInvariants(unittest.TestCase):
    def test_token_decimals_range(self):
        with self.assertRaises(ArbBotError):
            TokenRef("X", None, 256)
        with self.assertRaises(ArbBotError):
            TokenRef("X", None, -1)

    def test_cost_missing_basis_cannot_be_complete(self):
        with self.assertRaises(ArbBotError):
            CostBreakdown(105, 100, 1, 2, 1, 1, 0, 0, L1CostBasis.MISSING)

    def test_future_schema_rejected(self):
        data = _token().to_dict()
        data["schema_version"] = 999
        with self.assertRaises(ArbBotError):
            TokenRef.from_dict(data)

    def test_route_venues_must_differ(self):
        v = VenueRef("a", VenueKind.CONSTANT_PRODUCT, 3000)
        with self.assertRaises(ArbBotError):
            ArbRoute("USDC", "WETH", v, v)


class TestReportingApproximation(unittest.TestCase):
    def test_human_report_surfaces_v3_approximation(self):
        from arb_bot.domain.models import PipelineRunSummary
        from arb_bot.reporting import render_human

        route = ArbRoute(
            "USDC",
            "WETH",
            VenueRef("a", VenueKind.CONSTANT_PRODUCT, 3000),
            VenueRef("b", VenueKind.V3_SPOT_APPROX, 500),
        )
        costs = CostBreakdown(
            gross_out=105,
            borrow_amount=100,
            flash_fee=1,
            gas_cost=2,
            l1_cost=1,
            uncertainty_cost=1,
            slippage_buffer=0,
            net_profit=0,
            l1_basis=L1CostBasis.ASSUMED,
        )
        cand = OpportunityCandidate(
            route, TradeSizeCandidate("USDC", 100), 50, 105, costs, _ctx(), Provenance.FIXTURE
        )
        dec = OpportunityDecision(cand, DecisionState.REJECTED_NO_NET_EDGE, ("x",), None, Provenance.FIXTURE)
        summary = PipelineRunSummary("t", "d", "disabled", {"REJECTED_NO_NET_EDGE": 1}, (dec,), {}, {})
        text = render_human(summary)
        self.assertIn("v3_spot_approx", text)
        self.assertIn("approximation", text.lower())

    def test_human_report_no_warning_without_v3(self):
        from arb_bot.domain.models import PipelineRunSummary
        from arb_bot.reporting import render_human

        route = ArbRoute(
            "USDC",
            "WETH",
            VenueRef("a", VenueKind.CONSTANT_PRODUCT, 3000),
            VenueRef("b", VenueKind.CONSTANT_PRODUCT, 3000),
        )
        costs = CostBreakdown(
            gross_out=105,
            borrow_amount=100,
            flash_fee=1,
            gas_cost=2,
            l1_cost=1,
            uncertainty_cost=1,
            slippage_buffer=0,
            net_profit=0,
            l1_basis=L1CostBasis.ASSUMED,
        )
        cand = OpportunityCandidate(
            route, TradeSizeCandidate("USDC", 100), 50, 105, costs, _ctx(), Provenance.FIXTURE
        )
        dec = OpportunityDecision(cand, DecisionState.REJECTED_NO_NET_EDGE, ("x",), None, Provenance.FIXTURE)
        summary = PipelineRunSummary("t", "d", "disabled", {"REJECTED_NO_NET_EDGE": 1}, (dec,), {}, {})
        self.assertNotIn("WARNING", render_human(summary))


if __name__ == "__main__":
    unittest.main()
