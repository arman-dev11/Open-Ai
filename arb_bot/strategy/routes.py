"""Route construction: ordered two-venue cycles returning to the borrow
token. Pure structure — no quoting, no economics."""

from __future__ import annotations

from ..domain.models import ArbRoute, PoolObservation


def build_routes(observations: list[PoolObservation], borrow_token: str) -> list[ArbRoute]:
    """All (buy, sell) ordered pairs sharing a mid token != borrow token."""
    usable = [o for o in observations if borrow_token in (o.token_a.symbol, o.token_b.symbol)]
    routes: list[ArbRoute] = []
    for buy in usable:
        mid = buy.token_b.symbol if buy.token_a.symbol == borrow_token else buy.token_a.symbol
        if mid == borrow_token:
            continue
        for sell in usable:
            if sell.venue.venue_id == buy.venue.venue_id:
                continue
            if {sell.token_a.symbol, sell.token_b.symbol} != {borrow_token, mid}:
                continue
            routes.append(
                ArbRoute(borrow_token=borrow_token, mid_token=mid, buy_venue=buy.venue, sell_venue=sell.venue)
            )
    return routes


__all__ = ["build_routes"]
