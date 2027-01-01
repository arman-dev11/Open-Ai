"""Offline-first configuration.

Safe defaults: execution permanently disabled (any other mode is a
ConfigError), no RPC needed, no secrets read except presence booleans
for diagnostics. The RPC URL env var is referenced by NAME only.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from decimal import Decimal

from .domain.errors import ConfigError
from .profit import CostAssumptions

EXECUTION_DISABLED = "disabled"
RPC_ENV_NAME = "ARBITRUM_RPC_URL"


@dataclass(frozen=True)
class BotConfig:
    execution_mode: str = EXECUTION_DISABLED
    chain_id: int = 42161
    borrow_token: str = "USDC"
    token_decimals: int = 6
    premium_ppm: int = 500
    gas_units: int = 350_000
    gas_safety_bps: int = 15_000
    slippage_buffer_bps: int = 10
    min_profit_smallest: int = 1_000_000  # $1 at 6dp; configurable convention
    eth_price_in_token: str = "3000"
    l1_basefee_wei: int = 20_000_000_000  # assumption basis (fixture mode)
    l1_basis_mode: str = "assumed"  # assumed | missing | observed_estimate
    max_observation_age_seconds: int = 3600
    simulation_deadline_seconds: int = 300
    max_evals_per_direction: int = 200
    storage_namespace: str = "architecture-dev-"
    allow_anvil_simulation: bool = False

    def validate(self) -> BotConfig:
        if self.execution_mode != EXECUTION_DISABLED:
            raise ConfigError(
                f"execution_mode must be {EXECUTION_DISABLED!r} in this architecture; "
                f"got {self.execution_mode!r} (live execution is excluded by design)"
            )
        if not (0 <= self.token_decimals <= 255):
            raise ConfigError(f"token_decimals out of range: {self.token_decimals}")
        if not (0 <= self.premium_ppm < 1_000_000):
            raise ConfigError(f"premium_ppm out of range: {self.premium_ppm}")
        if self.gas_units <= 0 or self.gas_safety_bps <= 0 or self.slippage_buffer_bps < 0:
            raise ConfigError("gas parameters must be positive")
        if self.min_profit_smallest < 0:
            raise ConfigError("min_profit_smallest must be >= 0")
        if self.l1_basefee_wei <= 0:
            raise ConfigError("l1_basefee_wei must be positive (never a silent zero)")
        if self.l1_basis_mode not in ("assumed", "missing", "observed_estimate"):
            raise ConfigError(f"unknown l1_basis_mode: {self.l1_basis_mode!r}")
        if self.max_observation_age_seconds < 0 or self.simulation_deadline_seconds <= 0:
            raise ConfigError("age/deadline parameters invalid")
        try:
            Decimal(self.eth_price_in_token)
        except Exception as exc:
            raise ConfigError(f"eth_price_in_token not a decimal: {self.eth_price_in_token!r}") from exc
        if not self.storage_namespace:
            raise ConfigError("storage_namespace required")
        return self

    def to_cost_assumptions(self, gas_price_wei: int) -> CostAssumptions:
        return CostAssumptions(
            flashloan_fee_ppm=self.premium_ppm,
            gas_units=self.gas_units,
            gas_price_wei=gas_price_wei,
            gas_safety_bps=self.gas_safety_bps,
            eth_price_in_token=Decimal(self.eth_price_in_token),
            slippage_buffer_bps=self.slippage_buffer_bps,
            min_profit_smallest=self.min_profit_smallest,
            l1_basefee_wei=self.l1_basefee_wei,
        )

    def digest(self) -> str:
        canonical = json.dumps(self.public_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def public_dict(self) -> dict:
        """Safe-to-print view (contains no secret values by construction)."""
        return {
            "execution_mode": self.execution_mode,
            "chain_id": self.chain_id,
            "borrow_token": self.borrow_token,
            "token_decimals": self.token_decimals,
            "premium_ppm": self.premium_ppm,
            "gas_units": self.gas_units,
            "gas_safety_bps": self.gas_safety_bps,
            "slippage_buffer_bps": self.slippage_buffer_bps,
            "min_profit_smallest": self.min_profit_smallest,
            "eth_price_in_token": self.eth_price_in_token,
            "l1_basefee_wei": self.l1_basefee_wei,
            "l1_basis_mode": self.l1_basis_mode,
            "max_observation_age_seconds": self.max_observation_age_seconds,
            "simulation_deadline_seconds": self.simulation_deadline_seconds,
            "max_evals_per_direction": self.max_evals_per_direction,
            "storage_namespace": self.storage_namespace,
            "allow_anvil_simulation": self.allow_anvil_simulation,
            "rpc_env_name": RPC_ENV_NAME,
        }


def diagnose(config: BotConfig) -> dict:
    """Environment diagnosis with presence booleans only — never values."""
    config.validate()
    return {
        "config": config.public_dict(),
        "config_digest": config.digest(),
        "rpc_env_present": bool(os.environ.get(RPC_ENV_NAME, "").strip()),
        "anvil_present": shutil.which("anvil") is not None,
        "forge_present": shutil.which("forge") is not None,
        "offline_ready": True,
        "note": "Offline pipeline requires no RPC and no secrets. "
        "Execution mode is disabled by design; there is no signing, "
        "broadcast, deployment, or wallet path in this architecture.",
    }


__all__ = ["EXECUTION_DISABLED", "RPC_ENV_NAME", "BotConfig", "diagnose"]
