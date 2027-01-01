"""Net-profit engine for a two-venue flash-loan arbitrage cycle.

Cycle: borrow B of token_in → swap token_in→mid on buy_venue → swap mid→token_in on
sell_venue → repay B + flash premium. Net profit is recognised only after subtracting,
conservatively (ceil rounding on everything we pay):
  flash-loan premium (read dynamically on-chain by callers; never assumed fixed live)
  + both swap legs' fees/price impact (inside pool quotes; slippage buffer on top)
  + L2 execution gas (safety-multiplied) — NOT the whole tx cost by itself
  + Arbitrum L1 data-posting fee component (calldata × L1 basefee, see l1_fee_in_token)
  + cost-uncertainty uplift on (L2 gas + L1 fee)
  + slippage/staleness buffer.
Repayment itself (principal + premium pulled by the Pool inside the same tx) carries
no separate withdrawal fee on L2; its cost is the premium above, already counted.
2-swap + approval + callback gas is inside gas_units (budgeted, safety-multiplied).

L1 fee method (approximation, deliberately conservative): ArbOS meters posted
calldata at ~16 L1 gas/byte plus a fixed component, priced at the L1 basefee, so
l1_fee_wei ≈ l1_basefee_wei × (tx_calldata_bytes × l1_gas_per_byte + l1_fixed_gas).
Post-4844 blob posting usually makes the true charge lower; treat this as an upper
bound, feed l1_basefee_wei from ArbSys getL1BaseFee() when live (collector does).
Limitations: ArbOS pricing params change by governance; calldata estimate must
match the real calldata of the execution tx; ETH price conversion is an assumption.

A cycle is "profitable" iff net >= min_profit_smallest (configurable; default $1
for 6dp USDC is a floor convention, NOT evidence $1 is an operationally sufficient
margin after uncertainty — set it from measured cost variance before live use).
No floats anywhere in this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from .amm import PPM_DENOMINATOR, Pool, QuoteError
from .units import ceil_div

BPS_DENOMINATOR = 10_000


@dataclass(frozen=True)
class CostAssumptions:
    flashloan_fee_ppm: int = 500  # Aave V3 default 0.05% (DECISIONS.md D7)
    gas_units: int = 350_000  # flash-loan tx + 2 swaps + approvals, budgeted
    gas_price_wei: int = 100_000_000  # 0.1 gwei — Arbitrum-typical order of magnitude
    gas_safety_bps: int = 15_000  # 1.5x safety multiplier on gas
    eth_price_in_token: Decimal = Decimal(
        3000
    )  # human units: e.g. 3000 USDC per ETH (feed live; default is illustrative and conservative-high for USDC)
    slippage_buffer_bps: int = 10  # 0.10% of gross output held back as margin
    min_profit_smallest: int = (
        1_000_000  # $1.00 when token_in is USDC (6dp) — configurable floor, not a sufficiency claim
    )
    # --- Arbitrum L1 data-posting fee component (see module docstring) ---
    l1_basefee_wei: int = 20_000_000_000  # 20 gwei default (conservative); feed ArbSys getL1BaseFee() live
    tx_calldata_bytes: int = 1200  # estimated posted calldata of the execution tx (conservative)
    l1_gas_per_byte: int = 16  # ArbOS calldata metering
    l1_fixed_gas: int = 1400  # ArbOS fixed posting component (approx)
    cost_uncertainty_bps: int = 2500  # 25% uplift (ceil) on L2 gas + L1 fee for estimation error

    def __post_init__(self) -> None:
        if not (0 <= self.flashloan_fee_ppm < PPM_DENOMINATOR):
            raise ValueError("flashloan_fee_ppm out of range")
        if self.gas_units <= 0 or self.gas_price_wei <= 0:
            raise ValueError("gas_units and gas_price_wei must be positive")
        if self.gas_safety_bps < BPS_DENOMINATOR:
            raise ValueError("gas_safety_bps must be >= 100% (no under-budgeting gas)")
        if self.eth_price_in_token <= 0:
            raise ValueError("eth_price_in_token must be positive")
        if not (0 <= self.slippage_buffer_bps < BPS_DENOMINATOR):
            raise ValueError("slippage_buffer_bps out of range")
        if self.min_profit_smallest < 0:
            raise ValueError("min_profit_smallest must be >= 0")
        if self.l1_basefee_wei < 0 or self.tx_calldata_bytes <= 0:
            raise ValueError("l1_basefee_wei must be >= 0 and tx_calldata_bytes > 0")
        if self.l1_gas_per_byte <= 0 or self.l1_fixed_gas < 0:
            raise ValueError("l1 metering params out of range")
        if not (0 <= self.cost_uncertainty_bps < BPS_DENOMINATOR):
            raise ValueError("cost_uncertainty_bps out of range")


def flashloan_fee(amount: int, fee_ppm: int) -> int:
    """Premium owed on top of principal. Ceil: the lender's rounding is never in our favour."""
    if amount <= 0:
        raise ValueError("amount must be positive")
    return ceil_div(amount * fee_ppm, PPM_DENOMINATOR)


def gas_cost_in_token(
    gas_units: int,
    gas_price_wei: int,
    gas_safety_bps: int,
    eth_price_in_token: Decimal,
    token_decimals: int,
) -> int:
    """Gas cost expressed in token_in smallest units, exact Fraction math, rounded UP.

    gas_eth = gas_units * gas_price_wei / 1e18 (ETH)
    cost    = gas_eth * eth_price_in_token (human token units) * 10^token_decimals
    """
    if gas_units <= 0 or gas_price_wei <= 0:
        raise ValueError("gas inputs must be positive")
    if not (0 <= token_decimals <= 255):
        # Mirrors ERC-20 decimals():uint8 range. Negative values would make
        # 10**token_decimals a float and silently corrupt exact Fraction math.
        raise ValueError(f"token_decimals out of range [0, 255]: {token_decimals}")
    effective_gas = ceil_div(gas_units * gas_safety_bps, BPS_DENOMINATOR)
    return _eth_amount_in_token(effective_gas, gas_price_wei, eth_price_in_token, token_decimals)


def _eth_amount_in_token(
    gas_amount: int, price_wei: int, eth_price_in_token: Decimal, token_decimals: int
) -> int:
    """Convert gas×wei-priced ETH cost into token_in smallest units, rounded UP."""
    exact = Fraction(gas_amount * price_wei, 10**18) * Fraction(eth_price_in_token)
    exact_smallest = exact * (10**token_decimals)
    return ceil_div(exact_smallest.numerator, exact_smallest.denominator)


def l1_fee_in_token(
    l1_basefee_wei: int,
    tx_calldata_bytes: int,
    l1_gas_per_byte: int,
    l1_fixed_gas: int,
    eth_price_in_token: Decimal,
    token_decimals: int,
) -> int:
    """Arbitrum L1 data-posting fee in token_in smallest units (ceil).

    l1_gas = tx_calldata_bytes × l1_gas_per_byte + l1_fixed_gas
    fee_wei = l1_gas × l1_basefee_wei  (converted like gas, no safety multiplier —
    the cost-uncertainty uplift in evaluate_cycle covers estimation error here).
    This is an upper-bound approximation under blob posting (see module docs).
    """
    if l1_basefee_wei < 0 or tx_calldata_bytes <= 0 or l1_gas_per_byte <= 0 or l1_fixed_gas < 0:
        raise ValueError("l1 fee inputs out of range")
    if not (0 <= token_decimals <= 255):
        raise ValueError(f"token_decimals out of range [0, 255]: {token_decimals}")
    l1_gas = tx_calldata_bytes * l1_gas_per_byte + l1_fixed_gas
    return _eth_amount_in_token(l1_gas, l1_basefee_wei, eth_price_in_token, token_decimals)


@dataclass(frozen=True)
class CycleEvaluation:
    buy_venue: str
    sell_venue: str
    token_in: str
    token_mid: str
    borrow_amount: int  # smallest units of token_in
    mid_amount: int  # smallest units of token_mid after leg 1
    gross_out: int  # smallest units of token_in after leg 2
    flash_fee: int
    gas_cost: int  # in token_in smallest units
    slippage_buffer: int  # in token_in smallest units
    l1_cost: int  # Arbitrum L1 data-posting fee, token_in smallest units
    uncertainty_cost: int  # uplift on (gas_cost + l1_cost), token_in smallest units
    net_profit: int  # gross_out - (borrow + flash_fee) - gas - l1 - uncertainty - slippage_buffer
    profitable: bool

    def as_dict(self) -> dict:
        return {
            "buy_venue": self.buy_venue,
            "sell_venue": self.sell_venue,
            "token_in": self.token_in,
            "token_mid": self.token_mid,
            "borrow_amount": self.borrow_amount,
            "mid_amount": self.mid_amount,
            "gross_out": self.gross_out,
            "flash_fee": self.flash_fee,
            "gas_cost": self.gas_cost,
            "slippage_buffer": self.slippage_buffer,
            "l1_cost": self.l1_cost,
            "uncertainty_cost": self.uncertainty_cost,
            "net_profit": self.net_profit,
            "profitable": self.profitable,
        }


def evaluate_cycle(
    buy_pool: Pool,
    sell_pool: Pool,
    token_in: str,
    borrow_amount: int,
    assumptions: CostAssumptions,
    token_in_decimals: int,
) -> CycleEvaluation:
    """Evaluate borrow→buy→sell→repay at a fixed size. Raises QuoteError if unquotable."""
    if not (0 <= token_in_decimals <= 255):
        raise ValueError(f"token_in_decimals out of range [0, 255]: {token_in_decimals}")
    if buy_pool.venue_id == sell_pool.venue_id:
        raise QuoteError("buy and sell venues must differ for a two-venue cycle")
    mid_amount, token_mid = buy_pool.quote(token_in, borrow_amount)
    gross_out, out_token = sell_pool.quote(token_mid, mid_amount)
    if out_token != token_in:
        raise QuoteError(f"cycle must end in {token_in}, got {out_token}")
    fee = flashloan_fee(borrow_amount, assumptions.flashloan_fee_ppm)
    gas = gas_cost_in_token(
        assumptions.gas_units,
        assumptions.gas_price_wei,
        assumptions.gas_safety_bps,
        assumptions.eth_price_in_token,
        token_in_decimals,
    )
    l1 = l1_fee_in_token(
        assumptions.l1_basefee_wei,
        assumptions.tx_calldata_bytes,
        assumptions.l1_gas_per_byte,
        assumptions.l1_fixed_gas,
        assumptions.eth_price_in_token,
        token_in_decimals,
    )
    uncertainty = ceil_div((gas + l1) * assumptions.cost_uncertainty_bps, BPS_DENOMINATOR)
    buffer_amount = (gross_out * assumptions.slippage_buffer_bps) // BPS_DENOMINATOR
    net = gross_out - (borrow_amount + fee) - gas - l1 - uncertainty - buffer_amount
    # min_profit gate: recognised profit must clear the floor (default $1). A net of
    # exactly the floor counts; anything below — including dust "profit" — does not.
    profitable = net >= assumptions.min_profit_smallest and net > 0
    return CycleEvaluation(
        buy_venue=buy_pool.venue_id,
        sell_venue=sell_pool.venue_id,
        token_in=token_in,
        token_mid=token_mid,
        borrow_amount=borrow_amount,
        mid_amount=mid_amount,
        gross_out=gross_out,
        flash_fee=fee,
        gas_cost=gas,
        slippage_buffer=buffer_amount,
        l1_cost=l1,
        uncertainty_cost=uncertainty,
        net_profit=net,
        profitable=profitable,
    )
