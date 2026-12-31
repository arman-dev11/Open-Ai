import random
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.amm import (
    ConstantProductPool,
    QuoteError,
    V3SpotApproxPool,
    get_amount_in,
    get_amount_out,
)
from arb_bot.units import format_units, parse_units


class TestUnits(unittest.TestCase):
    def test_parse_and_format(self):
        self.assertEqual(parse_units("1.5", 6), 1_500_000)
        self.assertEqual(parse_units("0.000001", 6), 1)
        self.assertEqual(parse_units("2", 18), 2 * 10**18)
        self.assertEqual(format_units(1_500_000, 6), "1.5")
        self.assertEqual(format_units(1, 6), "0.000001")
        self.assertEqual(format_units(2 * 10**18, 18), "2")

    def test_parse_rejects_unrepresentable(self):
        with self.assertRaises(ValueError):
            parse_units("0.0000001", 6)  # 7th decimal cannot exist in 6dp token
        with self.assertRaises(ValueError):
            parse_units("not-a-number", 6)

    def test_round_trip(self):
        for value in [0, 1, 999, 1_000_000, 123_456_789]:
            self.assertEqual(parse_units(format_units(value, 6), 6), value)


class TestConstantProduct(unittest.TestCase):
    def test_known_answer_vector(self):
        # Hand-derived: reserves 10000/10000, in=1000, fee 0.3% (997/1000):
        # out = floor(10000*1000*997000 / (10000*1e6 + 1000*997000))
        #     = floor(9_970_000_000_000 / 10_997_000_000) = 906
        self.assertEqual(get_amount_out(1000, 10_000, 10_000, 3000), 906)

    def test_zero_fee_known_answer(self):
        # out = 10000*1000/(10000+1000) = 909.09 -> 909
        self.assertEqual(get_amount_out(1000, 10_000, 10_000, 0), 909)

    def test_get_amount_in_rounds_up_to_cover(self):
        out = get_amount_out(1000, 10_000, 10_000, 3000)
        needed = get_amount_in(out, 10_000, 10_000, 3000)
        self.assertLessEqual(needed, 1000)
        self.assertGreaterEqual(get_amount_out(needed, 10_000, 10_000, 3000), out)

    def test_rejects_bad_inputs(self):
        for args in [
            (0, 100, 100, 3000),
            (-5, 100, 100, 3000),
            (10, 0, 100, 3000),
            (100, 100, 100, 3000),
            (10, 100, 100, 1_000_000),
        ]:
            with self.assertRaises(QuoteError):
                get_amount_out(*args)

    def test_pool_quote_both_directions(self):
        pool = ConstantProductPool("v", "WETH", "USDC", 500 * 10**18, 1_500_000 * 10**6, 3000)
        out, tok = pool.quote("USDC", 3000 * 10**6)
        self.assertEqual(tok, "WETH")
        self.assertGreater(out, 0)
        back, tok2 = pool.quote("WETH", out)
        self.assertEqual(tok2, "USDC")
        # Round trip through one pool can never profit (fees + impact + flooring).
        self.assertLess(back, 3000 * 10**6)
        with self.assertRaises(QuoteError):
            pool.quote("DAI", 100)

    def test_k_non_decreasing_invariant_seeded(self):
        rng = random.Random(42)
        for _ in range(300):
            ri = rng.randint(10**6, 10**12)
            ro = rng.randint(10**6, 10**12)
            amt = rng.randint(1, ri // 3)
            out = get_amount_out(amt, ri, ro, 3000)
            self.assertGreater(out, 0)
            self.assertLess(out, ro)
            # Constant-product invariant with fee retained in pool: k must not decrease.
            self.assertGreaterEqual((ri + amt) * (ro - out), ri * ro)


class TestV3Approx(unittest.TestCase):
    def test_spot_and_impact_behaviour(self):
        # token_a=WETH attack... price_b_per_a smallest: 3000 USDC/WETH -> 3000*1e6/1e18.
        pool = V3SpotApproxPool(
            "uni3",
            "WETH",
            "USDC",
            Fraction(3000 * 10**6, 10**18),
            depth_a=10**21,
            fee_ppm=500,
        )
        small, _ = pool.quote("USDC", 1000 * 10**6)
        large, _ = pool.quote("USDC", 100_000 * 10**6)
        # Larger trade gets a worse average price (impact), both directions quotable.
        self.assertLess(large / (100_000 * 10**6), small / (1000 * 10**6))
        reserve_in, _, _ = pool.reserves_for("USDC")
        self.assertGreater(reserve_in, 0)

    def test_approx_is_labelled_distinct_type(self):
        from arb_bot import amm

        self.assertIn("NOT for live sizing", amm.V3SpotApproxPool.__doc__)


if __name__ == "__main__":
    unittest.main()
