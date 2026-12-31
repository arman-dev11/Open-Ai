"""AMM quote math (integer smallest units only).

- ConstantProductPool: exact UniswapV2/SushiSwap-V2 style math with a fee in ppm.
  amount_out = reserve_out * amount_in * (1e6 - fee_ppm)
               // (reserve_in * 1e6 + amount_in * (1e6 - fee_ppm))
  For fee_ppm=3000 this is exactly the V2 997/1000 formula with EVM floor division.

- V3SpotApproxPool: a constant-product curve FITTED at a spot price + depth, used ONLY
  for offline fixture simulation. It is NOT tick-exact Uniswap V3 math. Live V3 sizing
  must use QuoterV2 eth_call quotes (see arb_bot.rpc.LiveQuoteSource). See DECISIONS.md D6.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

PPM_DENOMINATOR = 1_000_000


class QuoteError(ValueError):
    """Raised for unquotable inputs (zero/negative amount, draining the pool, bad fee)."""


def _check_fee(fee_ppm: int) -> None:
    if not (0 <= fee_ppm < PPM_DENOMINATOR):
        raise QuoteError(f"fee_ppm out of range [0, 1e6): {fee_ppm}")


def get_amount_out(amount_in: int, reserve_in: int, reserve_out: int, fee_ppm: int) -> int:
    _check_fee(fee_ppm)
    if amount_in <= 0:
        raise QuoteError("amount_in must be positive")
    if reserve_in <= 0 or reserve_out <= 0:
        raise QuoteError("reserves must be positive")
    if amount_in >= reserve_in:
        raise QuoteError("amount_in would drain the pool (constant-product model)")
    amount_in_with_fee = amount_in * (PPM_DENOMINATOR - fee_ppm)
    numerator = reserve_out * amount_in_with_fee
    denominator = reserve_in * PPM_DENOMINATOR + amount_in_with_fee
    return numerator // denominator


def get_amount_in(amount_out: int, reserve_in: int, reserve_out: int, fee_ppm: int) -> int:
    """Minimum amount_in for a desired amount_out (ceil — you pay the rounding)."""
    _check_fee(fee_ppm)
    if amount_out <= 0:
        raise QuoteError("amount_out must be positive")
    if reserve_in <= 0 or reserve_out <= 0 or amount_out >= reserve_out:
        raise QuoteError("amount_out must be < reserve_out and reserves positive")
    numerator = reserve_in * amount_out * PPM_DENOMINATOR
    denominator = (reserve_out - amount_out) * (PPM_DENOMINATOR - fee_ppm)
    return numerator // denominator + 1


@dataclass(frozen=True)
class ConstantProductPool:
    venue_id: str
    token_a: str  # symbol, e.g. "WETH"
    token_b: str  # symbol, e.g. "USDC"
    reserve_a: int  # smallest units
    reserve_b: int  # smallest units
    fee_ppm: int

    def reserves_for(self, token_in: str) -> tuple[int, int, str]:
        if token_in == self.token_a:
            return self.reserve_a, self.reserve_b, self.token_b
        if token_in == self.token_b:
            return self.reserve_b, self.reserve_a, self.token_a
        raise QuoteError(f"{self.venue_id}: token {token_in!r} not in pool ({self.token_a}/{self.token_b})")

    def quote(self, token_in: str, amount_in: int) -> tuple[int, str]:
        reserve_in, reserve_out, token_out = self.reserves_for(token_in)
        return get_amount_out(amount_in, reserve_in, reserve_out, self.fee_ppm), token_out

    def spot_price(self, token_in: str) -> Fraction:
        """Reserves-implied price of 1 unit (smallest) of token_in, in smallest units of the other."""
        reserve_in, reserve_out, _ = self.reserves_for(token_in)
        return Fraction(reserve_out, reserve_in)


@dataclass(frozen=True)
class V3SpotApproxPool:
    """Offline approximation of a concentrated-liquidity pool near its current tick.

    `price_b_per_a` is spot units of token_b per 1 smallest unit of token_a (Fraction).
    `depth_a` is virtual reserve of token_a in smallest units. The implied token_b reserve
    is floored to an integer, so the curve's spot price may deviate by <1 smallest unit of
    token_b from the stated price — acceptable for fixtures, NOT for live sizing.
    """

    venue_id: str
    token_a: str
    token_b: str
    price_b_per_a: Fraction
    depth_a: int
    fee_ppm: int

    @property
    def reserve_a(self) -> int:
        return self.depth_a

    @property
    def reserve_b(self) -> int:
        return int(self.depth_a * self.price_b_per_a)  # Fraction -> floor via int()

    def _as_cp(self) -> ConstantProductPool:
        return ConstantProductPool(
            self.venue_id,
            self.token_a,
            self.token_b,
            self.reserve_a,
            self.reserve_b,
            self.fee_ppm,
        )

    def reserves_for(self, token_in: str) -> tuple[int, int, str]:
        return self._as_cp().reserves_for(token_in)

    def quote(self, token_in: str, amount_in: int) -> tuple[int, str]:
        return self._as_cp().quote(token_in, amount_in)

    def spot_price(self, token_in: str) -> Fraction:
        return self._as_cp().spot_price(token_in)


# A pool is anything with .venue_id, .quote(token_in, amount_in) -> (amount_out, token_out),
# and .reserves_for(token_in) -> (reserve_in, reserve_out, token_out).
Pool = ConstantProductPool | V3SpotApproxPool
