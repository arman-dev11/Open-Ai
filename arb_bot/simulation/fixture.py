"""Fixture/mock simulation backend: exact integer token-flow simulation
through venue adapters (borrow -> leg A -> leg B -> premium repayment ->
balance-delta gate). Clearly labelled FIXTURE — never an Anvil/fork result.

Executor semantics mirrored (AtomicArbExecutor.sol):
- leg outputs below amountOutMin => revert (SIMULATED_REVERT);
- final delta below premium+minProfit => no-edge revert (SIMULATED_NO_EDGE),
  a failure-path outcome, NOT a successful execution;
- otherwise SIMULATED_NET_POSITIVE (simulation only, not realized profit).
"""

from __future__ import annotations

from ..domain.enums import Provenance, SimulationBackendKind, SimulationStatus
from ..domain.models import SimulationRequest, SimulationResult, TokenRef
from ..venues.base import VenueAdapter


def _ceil_premium(amount: int, premium_ppm: int) -> int:
    return -(-amount * premium_ppm // 1_000_000)


class FixtureSimulationBackend:
    def __init__(self, adapters: dict[str, VenueAdapter], tokens: dict[str, TokenRef]) -> None:
        self._adapters = adapters
        self._tokens = tokens

    def run(self, request: SimulationRequest) -> SimulationResult:
        route = request.route
        try:
            buy = self._adapters[route.buy_venue.venue_id]
            sell = self._adapters[route.sell_venue.venue_id]
        except KeyError as exc:
            return SimulationResult(
                SimulationBackendKind.FIXTURE,
                SimulationStatus.ERROR,
                f"missing venue adapter: {exc}",
                request.block,
                Provenance.FIXTURE,
            )
        borrow_ref = self._tokens[route.borrow_token]
        mid_ref = self._tokens[route.mid_token]
        q1 = buy.quote(borrow_ref, request.amount_in, request.block)
        if q1.amount_out < request.amount_out_min_a:
            return SimulationResult(
                SimulationBackendKind.FIXTURE,
                SimulationStatus.REVERT,
                f"leg1 output {q1.amount_out} < amountOutMinA {request.amount_out_min_a} "
                "(executor would revert on slippage)",
                request.block,
                Provenance.FIXTURE,
                final_balance_delta=None,
                executor_would_revert=True,
            )
        q2 = sell.quote(mid_ref, q1.amount_out, request.block)
        if q2.amount_out < request.amount_out_min_b:
            return SimulationResult(
                SimulationBackendKind.FIXTURE,
                SimulationStatus.REVERT,
                f"leg2 output {q2.amount_out} < amountOutMinB {request.amount_out_min_b} "
                "(executor would revert on slippage)",
                request.block,
                Provenance.FIXTURE,
                final_balance_delta=None,
                executor_would_revert=True,
            )
        premium = _ceil_premium(request.amount_in, request.premium_ppm)
        delta = q2.amount_out - request.amount_in - premium
        if delta < request.min_profit:
            return SimulationResult(
                SimulationBackendKind.FIXTURE,
                SimulationStatus.NO_EDGE,
                f"final delta {delta} < premium-adjusted gate (premium {premium} + "
                f"min_profit {request.min_profit}); no-edge atomic revert — "
                "failure path, not successful execution",
                request.block,
                Provenance.FIXTURE,
                final_balance_delta=delta,
                executor_would_revert=True,
            )
        return SimulationResult(
            SimulationBackendKind.FIXTURE,
            SimulationStatus.NET_POSITIVE,
            f"fixture token-flow delta {delta} >= min_profit {request.min_profit} "
            "after premium repayment (simulation only; gas/L1 already charged "
            "in the cost model that gated this request)",
            request.block,
            Provenance.FIXTURE,
            final_balance_delta=delta,
            executor_would_revert=False,
        )


__all__ = ["FixtureSimulationBackend"]
