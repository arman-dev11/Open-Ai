"""Cost model boundary: wraps arb_bot.profit.evaluate_cycle (single source
of truth for cycle economics) and projects to domain CostBreakdown with
explicit L1-basis completeness. No parallel profit math."""

from __future__ import annotations

from dataclasses import replace as _dc_replace
from typing import Protocol

from ..amm import Pool
from ..domain.enums import L1CostBasis
from ..domain.models import BlockContext, CostBreakdown
from ..profit import CostAssumptions, evaluate_cycle
from .arbitrum import L1BasisProvider


class CostModel(Protocol):
    def evaluate(
        self,
        *,
        buy_pool: Pool,
        sell_pool: Pool,
        borrow_token: str,
        amount_in: int,
        token_decimals: int,
        block: BlockContext,
    ) -> CostBreakdown: ...


class SingleCycleCostModel:
    """Delegates to profit.evaluate_cycle; applies the L1-basis completeness
    rule: MISSING basis => l1/uncertainty/net are None (cost-incomplete)."""

    def __init__(
        self,
        assumptions: CostAssumptions,
        l1_basis: L1BasisProvider,
        gas_price_wei_override: int | None = None,
    ) -> None:
        self._assumptions = assumptions
        self._basis = l1_basis
        self._gas_override = gas_price_wei_override

    def evaluate(
        self,
        *,
        buy_pool: Pool,
        sell_pool: Pool,
        borrow_token: str,
        amount_in: int,
        token_decimals: int,
        block: BlockContext,
    ) -> CostBreakdown:
        basis, wei = self._basis.basis_at(block)
        assumptions = self._assumptions
        if wei is not None:
            assumptions = _dc_replace(assumptions, l1_basefee_wei=wei)
        if self._gas_override is not None:
            assumptions = _dc_replace(assumptions, gas_price_wei=self._gas_override)
        ev = evaluate_cycle(buy_pool, sell_pool, borrow_token, amount_in, assumptions, token_decimals)
        if basis is L1CostBasis.MISSING:
            return CostBreakdown(
                gross_out=ev.gross_out,
                borrow_amount=ev.borrow_amount,
                flash_fee=ev.flash_fee,
                gas_cost=ev.gas_cost,
                l1_cost=None,
                uncertainty_cost=None,
                slippage_buffer=ev.slippage_buffer,
                net_profit=None,
                l1_basis=L1CostBasis.MISSING,
            )
        return CostBreakdown(
            gross_out=ev.gross_out,
            borrow_amount=ev.borrow_amount,
            flash_fee=ev.flash_fee,
            gas_cost=ev.gas_cost,
            l1_cost=ev.l1_cost,
            uncertainty_cost=ev.uncertainty_cost,
            slippage_buffer=ev.slippage_buffer,
            net_profit=ev.net_profit,
            l1_basis=basis,
        )


__all__ = ["CostModel", "SingleCycleCostModel"]
