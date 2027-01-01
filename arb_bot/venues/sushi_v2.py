"""SushiSwap V2 (constant-product) adapter over arb_bot.amm — reuses exact
integer CPMM math; holds a PoolObservation as its state source."""

from __future__ import annotations

from ..amm import ConstantProductPool, QuoteError
from ..domain.enums import Provenance, VenueKind
from ..domain.errors import VenueQuoteError
from ..domain.models import BlockContext, PoolObservation, QuoteObservation, TokenRef, VenueRef


class SushiV2Adapter:
    def __init__(self, observation: PoolObservation) -> None:
        if observation.venue.kind.value != "constant_product":
            raise VenueQuoteError("SushiV2Adapter requires a constant_product observation")
        if observation.reserve_a is None or observation.reserve_b is None:
            raise VenueQuoteError("constant_product observation missing reserves")
        self._obs = observation
        self._pool = ConstantProductPool(
            observation.venue.venue_id,
            observation.token_a.symbol,
            observation.token_b.symbol,
            observation.reserve_a,
            observation.reserve_b,
            observation.venue.fee_ppm,
        )

    @property
    def ref(self) -> VenueRef:
        return self._obs.venue

    @property
    def pool(self) -> ConstantProductPool:
        return self._pool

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


def cp_pool_to_observation(
    pool: ConstantProductPool,
    token_a: TokenRef,
    token_b: TokenRef,
    block: BlockContext,
    provenance: Provenance,
    fee_ppm: int | None = None,
) -> PoolObservation:
    """Bridge existing amm pools → domain observations (used by the pipeline)."""
    assert pool.token_a == token_a.symbol and pool.token_b == token_b.symbol
    return PoolObservation(
        venue=VenueRef(
            pool.venue_id, VenueKind.CONSTANT_PRODUCT, pool.fee_ppm if fee_ppm is None else fee_ppm
        ),
        token_a=token_a,
        token_b=token_b,
        block=block,
        provenance=provenance,
        reserve_a=pool.reserve_a,
        reserve_b=pool.reserve_b,
    )


__all__ = ["SushiV2Adapter", "cp_pool_to_observation"]
