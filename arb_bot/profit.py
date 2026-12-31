"""Net-profit engine for a two-venue flash-loan arbitrage cycle.

Cycle: borrow B of token_in → swap token_in→mid on buy_venue → swap mid→token_in on
sell_venue → repay B + flash premium. Net profit is recognised only after subtracting,
conservatively (ceil rounding on everything we pay):
  flash-loan premium + gas (safety-multiplied, converted to token_in smallest units)
  + slippage/staleness buffer.
A cycle is "profitable" iff net >= min_profit_smallest (which defaults to > 0).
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
    eth_price_in_token: Decimal = Decimal(3000)  # human units: e.g. 3000 USDC per ETH
    slippage_buffer_bps: int = 10  # 0.10% of gross output held back as margin
    min_profit_smallest: int = 1_000_000  # $1.00 when token_in is USDC (6dp)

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
    exact = Fraction(effective_gas * gas_price_wei, 10**18) * Fraction(eth_price_in_token)
    exact_smallest = exact * (10**token_decimals)
    return ceil_div(exact_smallest.numerator, exact_smallest.denominator)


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
    net_profit: int  # gross_out - (borrow + flash_fee) - gas_cost - slippage_buffer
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
    buffer_amount = (gross_out * assumptions.slippage_buffer_bps) // BPS_DENOMINATOR
    net = gross_out - (borrow_amount + fee) - gas - buffer_amount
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
        net_profit=net,
        profitable=profitable,
    )
