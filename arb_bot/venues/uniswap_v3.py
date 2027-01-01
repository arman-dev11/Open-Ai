"""Uniswap V3 adapter.

Offline/fixture state uses the existing V3SpotApproxPool near-tick
approximation (documented approximation — never presented as an exact
pinned live quote). Live read-only quoter access remains available via
chain/live_quote_source (QuoterV2 struct encoding in arb_bot.rpc).
"""

from __future__ import annotations

from fractions import Fraction

from ..amm import QuoteError, V3SpotApproxPool
from ..domain.enums import Provenance, VenueKind
from ..domain.errors import VenueQuoteError
from ..domain.models import BlockContext, PoolObservation, QuoteObservation, TokenRef, VenueRef


class UniswapV3Adapter:
    def __init__(self, observation: PoolObservation) -> None:
        if observation.venue.kind is not VenueKind.V3_SPOT_APPROX:
            raise VenueQuoteError("UniswapV3Adapter requires a v3_spot_approx observation")
        if observation.price_b_per_a is None or observation.depth_a is None:
            raise VenueQuoteError("v3 observation missing price_b_per_a/depth_a")
        self._obs = observation
        self._pool = V3SpotApproxPool(
            observation.venue.venue_id,
            observation.token_a.symbol,
            observation.token_b.symbol,
            Fraction(observation.price_b_per_a),
            observation.depth_a,
            observation.venue.fee_ppm,
        )

    @property
    def ref(self) -> VenueRef:
        return self._obs.venue

    @property
    def pool(self) -> V3SpotApproxPool:
        return self._pool

    @property
    def is_approximation(self) -> bool:
        return True  # near-tick CPMM approximation, not exact V3 tick math

    def pool_state(self, block: BlockContext) -> PoolObservation:
        return self._obs

    def quote(self, token_in: TokenRef, amount_in: int, block: BlockContext) -> QuoteObservation:
        if amount_in <= 0:
            raise VenueQuoteError("quote amount_in must be positive")
        try:
            amount_out, token_out = self._pool.quote(token_in.symbol, amount_in)
        except QuoteError as exc:
            raise VenueQuoteError(str(exc)) from exc
        return QuoteObservation(
            venue=self.ref,
            token_in=token_in.symbol,
            token_out=token_out,
            amount_in=amount_in,
            amount_out=amount_out,
            block=block,
            provenance=self._obs.provenance,
        )


def v3_pool_to_observation(
    pool: V3SpotApproxPool, token_a: TokenRef, token_b: TokenRef, block: BlockContext, provenance: Provenance
) -> PoolObservation:
    assert pool.token_a == token_a.symbol and pool.token_b == token_b.symbol
    return PoolObservation(
        venue=VenueRef(pool.venue_id, VenueKind.V3_SPOT_APPROX, pool.fee_ppm),
        token_a=token_a,
        token_b=token_b,
        block=block,
        provenance=provenance,
        price_b_per_a=f"{pool.price_b_per_a.numerator}/{pool.price_b_per_a.denominator}",
        depth_a=pool.depth_a,
    )


__all__ = ["UniswapV3Adapter", "v3_pool_to_observation"]
