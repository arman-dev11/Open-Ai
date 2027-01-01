"""Verified Arbitrum registry access (reuses arb_bot.addresses; no duplicate data)."""

from __future__ import annotations

from typing import Protocol

from ..addresses import CHAIN_ID, CHAIN_NAME, CONTRACTS, TOKENS, validate_registry
from ..domain.errors import RegistryValidationError
from ..domain.models import TokenRef


class Registry(Protocol):
    """Read-only verified-registry interface used by venues/lending/simulation."""

    def token(self, symbol: str) -> TokenRef: ...

    def contract_address(self, key: str) -> str: ...

    def validate(self) -> None: ...


class VerifiedRegistry:
    """Adapter over arb_bot.addresses (the single source of verified data)."""

    chain_id = CHAIN_ID
    chain_name = CHAIN_NAME

    def token(self, symbol: str) -> TokenRef:
        try:
            entry = TOKENS[symbol]
        except KeyError:
            raise RegistryValidationError(f"unknown token symbol: {symbol!r}") from None
        return TokenRef(symbol=symbol, address=entry.address, decimals=entry.decimals)

    def contract_address(self, key: str) -> str:
        try:
            return CONTRACTS[key].address
        except KeyError:
            raise RegistryValidationError(f"unknown contract key: {key!r}") from None

    def validate(self) -> None:
        problems = validate_registry()
        if problems:
            raise RegistryValidationError("; ".join(problems))


__all__ = ["CHAIN_ID", "CHAIN_NAME", "Registry", "VerifiedRegistry"]
