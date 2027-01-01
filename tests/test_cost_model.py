"""Arbitrum execution-cost model tests (complete cost stack).

Pins the full deduction chain in arb_bot.profit.evaluate_cycle:
flash premium (dynamic input) + L2 gas (safety-multiplied) + Arbitrum L1
data-posting fee + cost-uncertainty uplift + slippage buffer, with the
configurable min-profit floor. The $1 default floor is a convention, not
evidence of operational sufficiency (see profit.py docstring).
"""

from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.amm import ConstantProductPool
from arb_bot.profit import CostAssumptions, evaluate_cycle, l1_fee_in_token
from arb_bot.units import ceil_div

USDC = 6


def cheap_assumptions(**kw) -> CostAssumptions:
    base = {
        "flashloan_fee_ppm": 500,
        "gas_units": 350_000,
        "gas_price_wei": 100_000_000,
        "gas_safety_bps": 15_000,
        "eth_price_in_token": Decimal(3000),
        "slippage_buffer_bps": 10,
        "min_profit_smallest": 0,
    }
    base.update(kw)
    return CostAssumptions(**base)


def pools(spread_bps: int):
    a = ConstantProductPool("A", "WETH", "USDC", 500 * 10**18, 1_500_000 * 10**6, 500)
    b_usdc = 1_500_000 * 10**6 * (10_000 + spread_bps) // 10_000
    b = ConstantProductPool("B", "WETH", "USDC", 500 * 10**18, b_usdc, 500)
    return a, b


class TestL1Fee(unittest.TestCase):
    def test_known_answer(self):
        # l1_gas = 1200*16 + 1400 = 20600; *20gwei = 4.12e14 wei = 0.000412 ETH;
        # at $3000/ETH, 6dp token: 0.000412*3000*1e6 = 1,236,000 units exactly.
        self.assertEqual(l1_fee_in_token(20_000_000_000, 1200, 16, 1400, Decimal(3000), 6), 1_236_000)

    def test_ceil_never_zero_for_positive_inputs(self):
        # 1 gas * 1 wei at $3000/6dp is a fraction of a unit — must round UP.
        self.assertEqual(l1_fee_in_token(1, 1, 1, 0, Decimal(3000), 6), 1)

    def test_scales_with_basefee_and_calldata(self):
        base = l1_fee_in_token(10_000_000_000, 1200, 16, 1400, Decimal(3000), 6)
        double_fee = l1_fee_in_token(20_000_000_000, 1200, 16, 1400, Decimal(3000), 6)
        more_bytes = l1_fee_in_token(10_000_000_000, 2400, 16, 1400, Decimal(3000), 6)
        self.assertEqual(double_fee, 2 * base)
        self.assertGreater(more_bytes, base)

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError):
            l1_fee_in_token(-1, 1200, 16, 1400, Decimal(3000), 6)
        with self.assertRaises(ValueError):
            l1_fee_in_token(10**9, 0, 16, 1400, Decimal(3000), 6)
        with self.assertRaises(ValueError):
            l1_fee_in_token(10**9, 1200, 16, 1400, Decimal(3000), 7 + 300)  # decimals > 255


class TestAssumptionValidation(unittest.TestCase):
    def test_l1_and_uncertainty_ranges(self):
        with self.assertRaises(ValueError):
            cheap_assumptions(l1_basefee_wei=-1)
        with self.assertRaises(ValueError):
            cheap_assumptions(tx_calldata_bytes=0)
        with self.assertRaises(ValueError):
            cheap_assumptions(cost_uncertainty_bps=10_000)
        with self.assertRaises(ValueError):
            cheap_assumptions(l1_gas_per_byte=0)


class TestFullCostStack(unittest.TestCase):
    def test_composition_identity_and_known_components(self):
        a, b = pools(200)
        ev = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, cheap_assumptions(), USDC)
        # L2 gas: 350k * 1.5 * 0.1gwei at $3000/6dp = 157,500 (pre-existing known answer).
        self.assertEqual(ev.gas_cost, 157_500)
        self.assertEqual(ev.l1_cost, 1_236_000)
        # Uncertainty: ceil((gas + l1) * 25%) = ceil(1,393,500 * 0.25) = 348,375.
        self.assertEqual(ev.uncertainty_cost, 348_375)
        self.assertEqual(
            ev.uncertainty_cost,
            ceil_div((ev.gas_cost + ev.l1_cost) * 2500, 10_000),
        )
        self.assertEqual(
            ev.net_profit,
            ev.gross_out
            - (ev.borrow_amount + ev.flash_fee)
            - ev.gas_cost
            - ev.l1_cost
            - ev.uncertainty_cost
            - ev.slippage_buffer,
        )
        self.assertTrue(ev.profitable)

    def test_l1_component_is_material_not_gas_alone(self):
        # Total tx cost must NOT be estimated as gasUsed * displayed L2 gas price
        # alone: with a positive L1 basefee the L1 component dominates here.
        a, b = pools(200)
        with_l1 = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, cheap_assumptions(), USDC)
        without_l1 = evaluate_cycle(
            a,
            b,
            "USDC",
            10_000 * 10**6,
            cheap_assumptions(l1_basefee_wei=0, cost_uncertainty_bps=0),
            USDC,
        )
        self.assertGreater(with_l1.l1_cost, with_l1.gas_cost)
        self.assertGreater(without_l1.net_profit, with_l1.net_profit)

    def test_dynamic_premium_flips_outcome(self):
        # Premium is an INPUT read live by callers (collector reads 500ppm on-chain);
        # a governance hike to ~1% must be able to kill the same cycle.
        a, b = pools(200)
        size = 10_000 * 10**6
        ev_normal = evaluate_cycle(a, b, "USDC", size, cheap_assumptions(flashloan_fee_ppm=500), USDC)
        ev_hiked = evaluate_cycle(a, b, "USDC", size, cheap_assumptions(flashloan_fee_ppm=9_999), USDC)
        self.assertTrue(ev_normal.profitable)
        self.assertFalse(ev_hiked.profitable)
        self.assertLess(ev_hiked.net_profit, 0)

    def test_min_profit_floor_is_configurable(self):
        # The floor is a caller-set convention: exact-floor counts, floor+1 does not.
        a, b = pools(200)
        size = 10_000 * 10**6
        ev = evaluate_cycle(a, b, "USDC", size, cheap_assumptions(), USDC)
        at_floor = evaluate_cycle(
            a, b, "USDC", size, cheap_assumptions(min_profit_smallest=ev.net_profit), USDC
        )
        above_floor = evaluate_cycle(
            a, b, "USDC", size, cheap_assumptions(min_profit_smallest=ev.net_profit + 1), USDC
        )
        self.assertTrue(at_floor.profitable)
        self.assertFalse(above_floor.profitable)


if __name__ == "__main__":
    unittest.main()
