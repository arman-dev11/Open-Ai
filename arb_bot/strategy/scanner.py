"""Opportunity scanner boundary — delegates to arb_bot.scanner.scan_pools
(existing grid + hill-climb; no parallel search implementation)."""

from __future__ import annotations

from typing import Protocol

from ..amm import Pool
from ..profit import CostAssumptions, CycleEvaluation
from ..scanner import scan_pools


class OpportunityScanner(Protocol):
    def scan(
        self,
        pools: list[Pool],
        borrow_token: str,
        token_decimals: int,
        assumptions: CostAssumptions,
        max_evals_per_direction: int = 200,
    ) -> list[CycleEvaluation]:
        """Best evaluation per ordered venue pair (may be unprofitable)."""
        ...


class ExistingScannerAdapter:
    def scan(
        self,
        pools: list[Pool],
        borrow_token: str,
        token_decimals: int,
        assumptions: CostAssumptions,
        max_evals_per_direction: int = 200,
    ) -> list[CycleEvaluation]:
        return scan_pools(pools, borrow_token, token_decimals, assumptions, max_evals_per_direction)


__all__ = ["ExistingScannerAdapter", "OpportunityScanner"]
