"""Venue adapter protocol: consistent quote/pool-state interface.

Venue-specific mechanics (CPMM reserves vs V3 spot approximation) stay
inside adapters; strategy code only sees PoolObservation/QuoteObservation.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..domain.errors import VenueQuoteError
from ..domain.models import BlockContext, PoolObservation, QuoteObservation, TokenRef, VenueRef


@runtime_checkable
class VenueAdapter(Protocol):
    @property
    def ref(self) -> VenueRef: ...

    def pool_state(self, block: BlockContext) -> PoolObservation:
        """Current pool state pinned at `block` (or fixture equivalent)."""
        ...

    def quote(self, token_in: TokenRef, amount_in: int, block: BlockContext) -> QuoteObservation:
        """Exact integer quote for amount_in at the adapter's state."""
        ...


__all__ = ["VenueAdapter", "VenueQuoteError"]
