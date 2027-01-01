"""Pre-trade risk limits + the executor profit guard (Python mirror of the Solidity check).

The Solidity AtomicArbExecutor reverts unless final_balance >= principal + premium +
min_profit. `required_final_balance` / `assert_final_balance_profitable` encode the same
condition here so scanner results and contract behaviour cannot silently drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass

from .profit import CycleEvaluation, flashloan_fee


@dataclass(frozen=True)
class RiskLimits:
    max_borrow_smallest: int  # hard cap on flash-loan size (token_in smallest units)
    max_gas_price_wei: int  # refuse to trade when gas spikes past this
    max_quote_age_seconds: int  # refuse stale quotes
    min_profit_smallest: int  # mirrors executor minimum

    def __post_init__(self) -> None:
        if self.max_borrow_smallest <= 0 or self.max_gas_price_wei <= 0:
            raise ValueError("limits must be positive")
        if self.max_quote_age_seconds < 0 or self.min_profit_smallest < 0:
            raise ValueError("limits must be non-negative")


def check_opportunity(
    ev: CycleEvaluation,
    limits: RiskLimits,
    *,
    quote_age_seconds: int,
    gas_price_wei: int,
) -> tuple[bool, list[str]]:
    """Fail-closed risk gate. Returns (allowed, reasons). Never raises."""
    reasons: list[str] = []
    if not ev.profitable:
        reasons.append("evaluation is not profitable after costs")
    if ev.borrow_amount > limits.max_borrow_smallest:
        reasons.append(f"borrow {ev.borrow_amount} exceeds max_borrow {limits.max_borrow_smallest}")
    if ev.net_profit < limits.min_profit_smallest:
        reasons.append(f"net profit {ev.net_profit} below min_profit {limits.min_profit_smallest}")
    if gas_price_wei > limits.max_gas_price_wei:
        reasons.append(f"gas price {gas_price_wei} wei exceeds cap {limits.max_gas_price_wei}")
    if quote_age_seconds > limits.max_quote_age_seconds:
        reasons.append(f"quote age {quote_age_seconds}s exceeds max {limits.max_quote_age_seconds}s")
    if quote_age_seconds < 0:
        reasons.append("negative quote age (clock/provenance error) — failing closed")
    return (not reasons), reasons


class ProfitGuardError(RuntimeError):
    """Mirror of the executor's revert condition."""


def required_final_balance(
    borrow_amount: int,
    premium_ppm: int,
    *,
    start_balance: int | None = None,
) -> int:
    """Final balance required at callback end, mirroring AtomicArbExecutor delta logic.

    start_balance is the contract balance at callback entry INCLUDING the borrowed
    principal (default: principal only, i.e. zero pre-existing balance). The contract
    requires final >= start_balance + premium + min_profit, so pre-existing funds can
    never masquerade as trading profit.
    """
    start = borrow_amount if start_balance is None else start_balance
    return start + flashloan_fee(borrow_amount, premium_ppm)


def assert_final_balance_profitable(
    final_balance: int,
    borrow_amount: int,
    premium_ppm: int,
    min_profit_smallest: int,
    *,
    start_balance: int | None = None,
) -> int:
    """Return realised profit, or raise ProfitGuardError (the EVM tx would revert)."""
    required = required_final_balance(borrow_amount, premium_ppm, start_balance=start_balance)
    profit = final_balance - required
    if profit < min_profit_smallest:
        raise ProfitGuardError(
            f"final balance {final_balance} leaves profit {profit} < required "
            f"min_profit {min_profit_smallest} (required_final={required})"
        )
    return profit
