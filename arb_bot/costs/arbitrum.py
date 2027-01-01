"""Arbitrum L1-fee basis providers.

The L1 fee itself is computed ONLY by arb_bot.profit.l1_fee_in_token
(no parallel calculation). A basis provider decides where the per-gas
L1 price comes from and labels it; MISSING means the resulting
CostBreakdown must be cost-incomplete (never a zero-cost assumption).
"""

from __future__ import annotations

from typing import Protocol

from ..domain.enums import L1CostBasis
from ..domain.models import BlockContext


class L1BasisProvider(Protocol):
    def basis_at(self, block: BlockContext) -> tuple[L1CostBasis, int | None]:
        """(basis label, L1 price per gas in wei) at the pinned block."""
        ...


class MissingL1Basis:
    """No L1 basis available → every candidate is cost-incomplete."""

    def basis_at(self, block: BlockContext) -> tuple[L1CostBasis, int | None]:
        return (L1CostBasis.MISSING, None)


class AssumedL1Basis:
    """Explicit offline assumption (fixture replay). Labelled ASSUMED so it
    can never be mistaken for an observed live basis."""

    def __init__(self, l1_basefee_wei: int) -> None:
        if l1_basefee_wei <= 0:
            raise ValueError("assumed l1_basefee_wei must be positive")
        self._wei = l1_basefee_wei

    def basis_at(self, block: BlockContext) -> tuple[L1CostBasis, int | None]:
        return (L1CostBasis.ASSUMED, self._wei)


class ObservedEstimateL1Basis:
    """Live pinned basis via ArbGasInfo.getL1BaseFeeEstimate (read-only).

    Uses the existing LiveQuoteSource helper; any revert → MISSING.
    """

    def __init__(self, live_source: object) -> None:
        self._live = live_source

    def basis_at(self, block: BlockContext) -> tuple[L1CostBasis, int | None]:
        if block.block_hash is None and block.source.startswith("fixture"):
            return (L1CostBasis.MISSING, None)
        try:
            wei = int(self._live.arb_gasinfo_l1_basefee_estimate(hex(block.block_number)))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - recorded as missing, never zero
            return (L1CostBasis.MISSING, None)
        return (L1CostBasis.OBSERVED_ESTIMATE, wei)


__all__ = ["AssumedL1Basis", "L1BasisProvider", "MissingL1Basis", "ObservedEstimateL1Basis"]
