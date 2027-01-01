"""Property/fuzz invariants. Runs under unittest/pytest when hypothesis is installed;
skips cleanly in stdlib-only environments (seeded invariant loops in
test_units_amm/test_profit_scanner still cover the same properties)."""

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.amm import ConstantProductPool, get_amount_in, get_amount_out
from arb_bot.profit import CostAssumptions, evaluate_cycle

try:
    from hypothesis import given, settings
    from hypothesis import strategies as st

    HAS_HYPOTHESIS = True
except ImportError:  # pragma: no cover - stdlib-only environments
    HAS_HYPOTHESIS = False

    def given(*_args, **_kwargs):
        return lambda fn: fn

    def settings(*_args, **_kwargs):
        return lambda fn: fn

    class _StubStrategies:
        def __getattr__(self, _name):
            return lambda *_a, **_k: None

    st = _StubStrategies()


@unittest.skipUnless(HAS_HYPOTHESIS, "hypothesis not installed")
class TestFuzzInvariants(unittest.TestCase):
    @given(
        reserve_in=st.integers(min_value=10**6, max_value=10**15),
        reserve_out=st.integers(min_value=10**6, max_value=10**15),
        fee_ppm=st.integers(min_value=0, max_value=50_000),
        frac=st.floats(min_value=0.0001, max_value=0.3),
    )
    @settings(max_examples=200, deadline=None)
    def test_cp_output_bounds_and_k(self, reserve_in, reserve_out, fee_ppm, frac):
        amount_in = max(1, int(reserve_in * frac))
        out = get_amount_out(amount_in, reserve_in, reserve_out, fee_ppm)
        self.assertGreater(out, 0)
        self.assertLess(out, reserve_out)
        # k must not decrease (fees stay in the pool)
        self.assertGreaterEqual((reserve_in + amount_in) * (reserve_out - out), reserve_in * reserve_out)
        # amount_in recovered from out never exceeds the original input by funding out:
        # get_amount_in(out) <= amount_in OR quoting it yields >= out (round-trip cover)
        needed = get_amount_in(out, reserve_in, reserve_out, fee_ppm)
        self.assertGreaterEqual(get_amount_out(needed, reserve_in, reserve_out, fee_ppm), out)

    @given(
        spread_bps=st.integers(min_value=0, max_value=500),
        size_usdc=st.integers(min_value=10**6, max_value=200_000 * 10**6),
        gas_price_wei=st.integers(min_value=10**7, max_value=10**11),
    )
    @settings(max_examples=150, deadline=None)
    def test_profit_identity_fuzz(self, spread_bps, size_usdc, gas_price_wei):
        a = ConstantProductPool("A", "WETH", "USDC", 500 * 10**18, 1_500_000 * 10**6, 500)
        b_usdc = 1_500_000 * 10**6 * (10_000 + spread_bps) // 10_000
        b = ConstantProductPool("B", "WETH", "USDC", 500 * 10**18, b_usdc, 500)
        assumptions = CostAssumptions(
            gas_price_wei=gas_price_wei,
            eth_price_in_token=Decimal(3000),
            min_profit_smallest=0,
        )
        ev = evaluate_cycle(a, b, "USDC", size_usdc, assumptions, 6)
        self.assertEqual(
            ev.net_profit,
            ev.gross_out
            - (ev.borrow_amount + ev.flash_fee)
            - ev.gas_cost
            - ev.l1_cost
            - ev.uncertainty_cost
            - ev.slippage_buffer,
        )
        self.assertEqual(ev.profitable, ev.net_profit > 0)
        self.assertGreaterEqual(ev.gas_cost, 0)
        self.assertGreaterEqual(ev.l1_cost, 0)
        self.assertGreaterEqual(ev.uncertainty_cost, 0)
        self.assertGreaterEqual(ev.flash_fee, 0)


if __name__ == "__main__":
    unittest.main()
