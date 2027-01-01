import random
import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.amm import ConstantProductPool, QuoteError
from arb_bot.profit import (
    CostAssumptions,
    evaluate_cycle,
    flashloan_fee,
    gas_cost_in_token,
)
from arb_bot.risk import (
    ProfitGuardError,
    RiskLimits,
    assert_final_balance_profitable,
    check_opportunity,
)
from arb_bot.scanner import backtest_snapshots, scan_pools
from arb_bot.snapshots import load_snapshots

ROOT = Path(__file__).resolve().parents[1]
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


class TestKnownAnswers(unittest.TestCase):
    def test_flash_fee_ceil(self):
        self.assertEqual(flashloan_fee(1_000_000, 500), 500)  # $1 -> 0.05c
        self.assertEqual(flashloan_fee(1, 500), 1)  # ceil: never rounds to 0 owed
        self.assertEqual(flashloan_fee(1_000_001, 500), 501)  # 500.0005 -> 501

    def test_gas_cost_known_answer(self):
        # 21000 gas @1 gwei, no safety uplift, ETH=$3000, token 6dp:
        # 21000*1e9 wei = 0.000021 ETH -> $0.063 -> 63000 smallest units.
        self.assertEqual(gas_cost_in_token(21_000, 10**9, 10_000, Decimal(3000), 6), 63_000)

    def test_gas_safety_multiplier_applies_upward(self):
        base = gas_cost_in_token(100_000, 10**8, 10_000, Decimal(3000), 6)
        uplifted = gas_cost_in_token(100_000, 10**8, 15_000, Decimal(3000), 6)
        self.assertEqual(uplifted, base * 3 // 2 if (base * 3) % 2 == 0 else uplifted)
        self.assertGreaterEqual(uplifted, base)

    def test_assumptions_reject_underbudgeted_gas(self):
        with self.assertRaises(ValueError):
            cheap_assumptions(gas_safety_bps=9_000)  # <100% is forbidden


class TestCycleEconomics(unittest.TestCase):
    def _pools(self, spread_bps: int = 0):
        # Pool A spot 3000, Pool B spot 3000+spread. Reserves sized for $1.5M depth.
        a = ConstantProductPool("A", "WETH", "USDC", 500 * 10**18, 1_500_000 * 10**6, 500)
        b_usdc = 1_500_000 * 10**6 * (10_000 + spread_bps) // 10_000
        b = ConstantProductPool("B", "WETH", "USDC", 500 * 10**18, b_usdc, 500)
        return a, b

    def test_identical_pools_never_profitable(self):
        a, b = self._pools(0)
        ev = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, cheap_assumptions(), USDC)
        self.assertFalse(ev.profitable)
        self.assertLessEqual(ev.net_profit, 0)

    def test_net_identity_holds(self):
        a, b = self._pools(200)
        ev = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, cheap_assumptions(), USDC)
        self.assertEqual(
            ev.net_profit,
            ev.gross_out
            - (ev.borrow_amount + ev.flash_fee)
            - ev.gas_cost
            - ev.l1_cost
            - ev.uncertainty_cost
            - ev.slippage_buffer,
        )

    def test_min_profit_floor_gates_dust(self):
        a, b = self._pools(50)  # 0.5% spread: barely over 0.05%+0.05% fees
        ev_small = evaluate_cycle(
            a, b, "USDC", 100 * 10**6, cheap_assumptions(min_profit_smallest=1_000_000), USDC
        )
        if ev_small.net_profit > 0:
            self.assertLess(ev_small.net_profit, 1_000_000)
            self.assertFalse(ev_small.profitable)

    def test_same_venue_rejected(self):
        a, _ = self._pools(200)
        with self.assertRaises(QuoteError):
            evaluate_cycle(a, a, "USDC", 10_000 * 10**6, cheap_assumptions(), USDC)

    def test_profit_identity_randomised(self):
        rng = random.Random(7)
        for _ in range(100):
            a, b = self._pools(rng.choice([0, 100, 300, 1000]))
            size = rng.randint(10**6, 50_000 * 10**6)
            # No try/except: sizes are bounded well inside both pools, so any
            # QuoteError here is a real bug and must fail the test loudly.
            ev = evaluate_cycle(a, b, "USDC", size, cheap_assumptions(), USDC)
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


class TestScannerOnFixtures(unittest.TestCase):
    """Fixture outcomes are a designed contract: [profitable, fee-killed, gas/depth-killed]."""

    @classmethod
    def setUpClass(cls):
        cls.snapshots = load_snapshots(ROOT / "fixtures" / "snapshots.jsonl")
        cls.results = backtest_snapshots(
            cls.snapshots, "USDC", USDC, cheap_assumptions(min_profit_smallest=1_000_000)
        )

    def test_three_fixtures_loaded_with_provenance(self):
        self.assertEqual(len(self.results), 3)
        self.assertTrue(all(r.provenance == "fixture" for r in self.results))

    def test_wide_spread_fixture_is_profitable_after_costs(self):
        r = self.results[0]
        self.assertEqual(r.profitable_count, 1)
        self.assertIsNotNone(r.best)
        self.assertTrue(r.best.profitable)
        self.assertEqual(r.best.buy_venue, "uniswap_v3_approx")
        self.assertEqual(r.best.sell_venue, "sushiswap_v2")
        # Net already survived flash fee + safety-multiplied gas + 10bps buffer + $1 floor.
        self.assertGreaterEqual(r.best.net_profit, 1_000_000)

    def test_thin_spread_fixture_killed_by_fees(self):
        r = self.results[1]
        self.assertEqual(r.profitable_count, 0)
        self.assertFalse(r.best.profitable)

    def test_tiny_depth_gas_spike_fixture_killed(self):
        r = self.results[2]
        self.assertEqual(r.profitable_count, 0)
        self.assertFalse(r.best.profitable)

    def test_reverse_direction_not_profitable_on_wide_spread(self):
        snap = self.snapshots[0]
        assumptions = cheap_assumptions(gas_price_wei=snap.gas_price_wei, min_profit_smallest=1_000_000)
        evals = scan_pools(snap.pools(), "USDC", USDC, assumptions)
        by_dir = {(e.buy_venue, e.sell_venue): e for e in evals}
        reverse = by_dir[("sushiswap_v2", "uniswap_v3_approx")]
        self.assertFalse(reverse.profitable)


class TestRiskGate(unittest.TestCase):
    def _ev(self):
        a = ConstantProductPool("A", "WETH", "USDC", 500 * 10**18, 1_500_000 * 10**6, 500)
        b = ConstantProductPool("B", "WETH", "USDC", 500 * 10**18, 1_545_000 * 10**6, 500)
        return evaluate_cycle(a, b, "USDC", 10_000 * 10**6, cheap_assumptions(min_profit_smallest=0), USDC)

    def test_gate_pass_and_fail_closed_reasons(self):
        ev = self._ev()
        limits = RiskLimits(
            max_borrow_smallest=100_000 * 10**6,
            max_gas_price_wei=10**9,
            max_quote_age_seconds=30,
            min_profit_smallest=0,
        )
        ok, reasons = check_opportunity(ev, limits, quote_age_seconds=5, gas_price_wei=10**8)
        self.assertEqual(reasons, [])
        self.assertTrue(ok)

        ok2, reasons2 = check_opportunity(ev, limits, quote_age_seconds=999, gas_price_wei=50 * 10**9)
        self.assertFalse(ok2)
        self.assertTrue(any("quote age" in r for r in reasons2))
        self.assertTrue(any("gas price" in r for r in reasons2))

    def test_executor_guard_mirror(self):
        # Borrow 1_000_000 @500ppm -> must repay 1_000_500 before any profit exists.
        self.assertEqual(assert_final_balance_profitable(1_000_600, 1_000_000, 500, 100), 100)
        with self.assertRaises(ProfitGuardError):
            assert_final_balance_profitable(1_000_550, 1_000_000, 500, 100)
        with self.assertRaises(ProfitGuardError):
            assert_final_balance_profitable(1_000_499, 1_000_000, 500, 0)

    def test_executor_guard_delta_ignores_preexisting_balance(self):
        # Contract held 500_000 pre-existing: start incl. principal = 1_500_000.
        # Final 1_500_600 is only +100 over start+premium(500) -> fails 200 gate.
        with self.assertRaises(ProfitGuardError):
            assert_final_balance_profitable(1_500_600, 1_000_000, 500, 200, start_balance=1_500_000)
        self.assertEqual(
            assert_final_balance_profitable(1_500_700, 1_000_000, 500, 200, start_balance=1_500_000), 200
        )


if __name__ == "__main__":
    unittest.main()
