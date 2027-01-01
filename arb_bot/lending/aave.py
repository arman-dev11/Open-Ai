"""Aave flash-loan premium boundary (read-only).

Premium is always an explicit integer ppm input to the cost model —
never hard-coded inside strategy code. Live reads reuse the existing
LiveQuoteSource (pinned-block eth_call) via chain.live_quote_source.
"""

from __future__ import annotations

from typing import Protocol


class PremiumProvider(Protocol):
    def premium_ppm(self, block_number: int | None = None) -> int:
        """Flash-loan premium in ppm at the given block (None = current)."""
        ...


class StaticPremiumProvider:
    """Deterministic configured premium (offline/fixture use)."""

    def __init__(self, ppm: int) -> None:
        if not (0 <= ppm < 1_000_000):
            raise ValueError(f"premium ppm out of range: {ppm}")
        self._ppm = ppm

    def premium_ppm(self, block_number: int | None = None) -> int:
        return self._ppm


class LivePremiumProvider:
    """Read-only live premium via the existing LiveQuoteSource (pinned)."""

    def __init__(self, live_source: object) -> None:
        self._live = live_source

    def premium_ppm(self, block_number: int | None = None) -> int:
        block = "latest" if block_number is None else hex(block_number)
        return int(self._live.aave_flashloan_premium_ppm(block))  # type: ignore[attr-defined]


__all__ = ["LivePremiumProvider", "PremiumProvider", "StaticPremiumProvider"]
