"""Deterministic trade-size candidates.

Reuses the existing scanner.candidate_sizes grid (fractions of in-reserve).
This is a bounded deterministic ladder, NOT a claim of mathematical
optimality. The hill-climb in arb_bot.scanner.best_for_direction remains
the only local search, inside the scanner itself.
"""

from __future__ import annotations

from ..amm import Pool
from ..domain.models import TradeSizeCandidate
from ..scanner import candidate_sizes


def size_candidates(pool: Pool, borrow_token: str, max_evals: int = 200) -> list[TradeSizeCandidate]:
    return [
        TradeSizeCandidate(token=borrow_token, amount=s)
        for s in candidate_sizes(pool, borrow_token, max_evals)
    ]


def fixed_ladder(total: int, fractions: tuple[tuple[int, int], ...], token: str) -> list[TradeSizeCandidate]:
    """Explicit (num, den) fraction ladder of a total amount (deterministic)."""
    out: list[TradeSizeCandidate] = []
    seen: set[int] = set()
    for num, den in fractions:
        amount = total * num // den
        if amount > 0 and amount not in seen:
            seen.add(amount)
            out.append(TradeSizeCandidate(token=token, amount=amount))
    return sorted(out, key=lambda c: c.amount)


__all__ = ["fixed_ladder", "size_candidates"]
