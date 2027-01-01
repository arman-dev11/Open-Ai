"""Two-venue cycle scanner + snapshot backtest.

Search: candidate borrow sizes as fractions of the buy pool's token_in reserve, then a
deterministic bounded hill-climb (x1.1 / /1.1 steps) around the best grid point.
Both directions of every venue pair are evaluated. Deterministic: same inputs → same
output, bounded evaluations (no unbounded loops).
"""

from __future__ import annotations

from dataclasses import dataclass

from .amm import Pool, QuoteError
from .profit import CostAssumptions, CycleEvaluation, evaluate_cycle
from .snapshots import Snapshot

_GRID_FRACTIONS = [
    (5, 10_000),
    (1, 1_000),
    (2, 1_000),
    (5, 1_000),
    (1, 100),
    (2, 100),
    (5, 100),
    (10, 100),
]


def candidate_sizes(pool: Pool, token_in: str, max_evals: int = 200) -> list[int]:
    reserve_in, _, _ = pool.reserves_for(token_in)
    sizes = sorted({max(1, reserve_in * num // den) for num, den in _GRID_FRACTIONS})
    return [s for s in sizes if s < reserve_in][:max_evals]


def _try_evaluate(
    buy: Pool, sell: Pool, token_in: str, size: int, assumptions: CostAssumptions, decimals: int
) -> CycleEvaluation | None:
    try:
        return evaluate_cycle(buy, sell, token_in, size, assumptions, decimals)
    except QuoteError:
        return None


def best_for_direction(
    buy: Pool,
    sell: Pool,
    token_in: str,
    token_decimals: int,
    assumptions: CostAssumptions,
    max_evals: int = 200,
) -> CycleEvaluation | None:
    """Best (max net_profit) evaluation for buy→sell, or None if nothing quotable."""
    best: CycleEvaluation | None = None
    evals = 0

    def consider(ev: CycleEvaluation | None) -> None:
        nonlocal best, evals
        evals += 1
        if ev is not None and (best is None or ev.net_profit > best.net_profit):
            best = ev

    try:
        sizes = candidate_sizes(buy, token_in, max_evals)
    except QuoteError:
        return None  # buy pool does not contain token_in at all
    for size in sizes:
        consider(_try_evaluate(buy, sell, token_in, size, assumptions, token_decimals))
        if evals >= max_evals:
            return best
    if best is None:
        return None
    # Hill-climb: scale up/down by 10% while it improves. Bounded by max_evals.
    improved = True
    while improved and evals < max_evals:
        improved = False
        for scaled in (best.borrow_amount * 11 // 10, best.borrow_amount * 10 // 11):
            if scaled <= 0 or scaled == best.borrow_amount:
                continue
            ev = _try_evaluate(buy, sell, token_in, scaled, assumptions, token_decimals)
            evals += 1
            if ev is not None and ev.net_profit > best.net_profit:
                best = ev
                improved = True
                break
            if evals >= max_evals:
                break
    return best


def scan_pools(
    pools: list[Pool],
    token_in: str,
    token_decimals: int,
    assumptions: CostAssumptions,
    max_evals_per_direction: int = 200,
) -> list[CycleEvaluation]:
    """Best evaluation per ordered venue pair (may be unprofitable — caller filters)."""
    # Pools that do not list token_in can never start a cycle; exclude them up
    # front so an unsupported borrow token yields [] rather than an exception.
    usable = [p for p in pools if token_in in (p.token_a, p.token_b)]
    results: list[CycleEvaluation] = []
    for buy in usable:
        for sell in usable:
            if buy.venue_id == sell.venue_id:
                continue
            ev = best_for_direction(
                buy,
                sell,
                token_in,
                token_decimals,
                assumptions,
                max_evals_per_direction,
            )
            if ev is not None:
                results.append(ev)
    results.sort(key=lambda e: e.net_profit, reverse=True)
    return results


@dataclass(frozen=True)
class SnapshotResult:
    timestamp: int
    block_number: int
    provenance: str
    best: CycleEvaluation | None
    profitable_count: int

    def as_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "block_number": self.block_number,
            "provenance": self.provenance,
            "profitable_count": self.profitable_count,
            "best": self.best.as_dict() if self.best else None,
        }


def backtest_snapshots(
    snapshots: list[Snapshot],
    token_in: str,
    token_decimals: int,
    base_assumptions: CostAssumptions,
) -> list[SnapshotResult]:
    """Replay snapshots. Per-snapshot gas price overrides the base assumption.

    Results are only as real as the snapshots: fixture snapshots yield fixture results.
    """
    out: list[SnapshotResult] = []
    for snap in snapshots:
        assumptions = CostAssumptions(
            flashloan_fee_ppm=base_assumptions.flashloan_fee_ppm,
            gas_units=base_assumptions.gas_units,
            gas_price_wei=snap.gas_price_wei,
            gas_safety_bps=base_assumptions.gas_safety_bps,
            eth_price_in_token=base_assumptions.eth_price_in_token,
            slippage_buffer_bps=base_assumptions.slippage_buffer_bps,
            min_profit_smallest=base_assumptions.min_profit_smallest,
        )
        evals = scan_pools(snap.pools(), token_in, token_decimals, assumptions)
        out.append(
            SnapshotResult(
                timestamp=snap.timestamp,
                block_number=snap.block_number,
                provenance=snap.provenance,
                best=evals[0] if evals else None,
                profitable_count=sum(1 for e in evals if e.profitable),
            )
        )
    return out
