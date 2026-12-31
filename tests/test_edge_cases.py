"""Task-2 edge cases: zero/negative, empty liquidity, premium/gas changes, quote
movement, shortfall, invalid decimals/tokens, duplicate/malformed/stale data,
slippage-killed profit, overflow-scale values. Conservative expectations only."""

import json
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.amm import ConstantProductPool, QuoteError, get_amount_out
from arb_bot.profit import (
    CostAssumptions,
    evaluate_cycle,
    flashloan_fee,
    gas_cost_in_token,
)
from arb_bot.risk import ProfitGuardError, assert_final_balance_profitable
from arb_bot.scanner import best_for_direction, scan_pools
from arb_bot.snapshots import Snapshot, VenueState, load_snapshots
from arb_bot.units import format_units, parse_units


def assumptions(**kw):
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


def pool(venue, usdc_reserve, weth_reserve_wad, fee=500):
    return ConstantProductPool(venue, "WETH", "USDC", weth_reserve_wad, usdc_reserve, fee)


class TestZeroNegative(unittest.TestCase):
    def test_zero_and_negative_borrow_rejected(self):
        a, b = pool("A", 1_500_000 * 10**6, 500 * 10**18), pool("B", 1_530_000 * 10**6, 500 * 10**18)
        for bad in (0, -1, -(10**6)):
            with self.assertRaises((QuoteError, ValueError)):
                evaluate_cycle(a, b, "USDC", bad, assumptions(), 6)

    def test_zero_amount_quote_rejected(self):
        with self.assertRaises(QuoteError):
            get_amount_out(0, 10**6, 10**6, 3000)
        with self.assertRaises(QuoteError):
            get_amount_out(-5, 10**6, 10**6, 3000)

    def test_negative_decimals_rejected_everywhere(self):
        with self.assertRaises(ValueError):
            parse_units("1.0", -1)
        with self.assertRaises(ValueError):
            format_units(100, -1)
        with self.assertRaises(ValueError):
            gas_cost_in_token(21_000, 10**9, 10_000, Decimal(3000), -1)
        with self.assertRaises(ValueError):
            gas_cost_in_token(21_000, 10**9, 10_000, Decimal(3000), 256)
        a, b = pool("A", 1_500_000 * 10**6, 500 * 10**18), pool("B", 1_530_000 * 10**6, 500 * 10**18)
        with self.assertRaises(ValueError):
            evaluate_cycle(a, b, "USDC", 10**6, assumptions(), -1)


class TestLiquidityEdges(unittest.TestCase):
    def test_empty_pool_quote_raises_and_scanner_survives(self):
        empty = pool("E", 0, 0)
        normal = pool("A", 1_500_000 * 10**6, 500 * 10**18)
        with self.assertRaises(QuoteError):
            empty.quote("USDC", 1000)
        self.assertEqual(scan_pools([empty, normal], "USDC", 6, assumptions()), [])
        self.assertIsNone(best_for_direction(empty, normal, "USDC", 6, assumptions()))

    def test_tiny_liquidity_bounds(self):
        tiny = pool("T", 10, 10)
        out, _ = tiny.quote("USDC", 9)
        self.assertGreaterEqual(out, 0)
        self.assertLess(out, 10)
        with self.assertRaises(QuoteError):
            tiny.quote("USDC", 10)  # would drain


class TestPremiumAndGasChanges(unittest.TestCase):
    def test_flash_premium_monotonic_and_exact(self):
        self.assertEqual(flashloan_fee(1_000_000, 0), 0)
        self.assertEqual(flashloan_fee(1_000_000, 500), 500)  # 5 bps default
        self.assertEqual(flashloan_fee(1_000_000, 900), 900)  # legacy 9 bps
        self.assertLess(flashloan_fee(10**9, 500), flashloan_fee(10**9, 5_000))

    def test_premium_hike_kills_trade(self):
        a = pool("A", 1_500_000 * 10**6, 500 * 10**18)
        b = pool("B", 1_515_000 * 10**6, 500 * 10**18)  # 1% spread
        cheap = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, assumptions(), 6)
        pricey = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, assumptions(flashloan_fee_ppm=20_000), 6)
        self.assertLess(pricey.net_profit, cheap.net_profit)
        self.assertFalse(pricey.profitable)

    def test_gas_spike_kills_trade_and_cost_scales(self):
        a = pool("A", 1_500_000 * 10**6, 500 * 10**18)
        b = pool("B", 1_515_000 * 10**6, 500 * 10**18)
        calm = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, assumptions(), 6)
        spike = evaluate_cycle(
            a, b, "USDC", 10_000 * 10**6, assumptions(gas_price_wei=2 * 10**12), 6
        )  # 2000 gwei spike
        self.assertGreater(spike.gas_cost, calm.gas_cost)
        self.assertFalse(spike.profitable)
        c1 = gas_cost_in_token(100_000, 10**8, 10_000, Decimal(3000), 6)
        c2 = gas_cost_in_token(100_000, 10**10, 10_000, Decimal(3000), 6)
        self.assertEqual(c2, c1 * 100)


class TestQuoteMovementAndSlippage(unittest.TestCase):
    def test_quote_movement_between_observe_and_execute(self):
        buy = pool("A", 1_500_000 * 10**6, 500 * 10**18)
        sell_then = pool("B", 1_545_000 * 10**6, 500 * 10**18)  # +3% spread
        sell_now = pool("B", 1_485_000 * 10**6, 500 * 10**18)  # spread vanished/reversed
        observed = evaluate_cycle(buy, sell_then, "USDC", 10_000 * 10**6, assumptions(), 6)
        executed = evaluate_cycle(buy, sell_now, "USDC", 10_000 * 10**6, assumptions(), 6)
        self.assertTrue(observed.profitable)
        self.assertFalse(executed.profitable)

    def test_larger_slippage_buffer_kills_marginal_profit(self):
        a = pool("A", 1_500_000 * 10**6, 500 * 10**18)
        b = pool("B", 1_530_000 * 10**6, 500 * 10**18)  # 2% spread
        tight = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, assumptions(slippage_buffer_bps=10), 6)
        wide = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, assumptions(slippage_buffer_bps=500), 6)
        self.assertTrue(tight.profitable)
        self.assertFalse(wide.profitable)
        self.assertGreater(wide.slippage_buffer, tight.slippage_buffer)

    def test_repayment_shortfall_never_profitable(self):
        a = pool("A", 1_500_000 * 10**6, 500 * 10**18)
        b = pool("B", 1_440_000 * 10**6, 500 * 10**18)  # adverse price
        ev = evaluate_cycle(a, b, "USDC", 10_000 * 10**6, assumptions(), 6)
        self.assertLess(ev.gross_out, ev.borrow_amount + ev.flash_fee)
        self.assertFalse(ev.profitable)
        with self.assertRaises(ProfitGuardError):
            assert_final_balance_profitable(ev.borrow_amount + ev.flash_fee - 1, ev.borrow_amount, 500, 0)


class TestInvalidTokensAndData(unittest.TestCase):
    def test_unsupported_token_scanner_returns_empty(self):
        a = pool("A", 1_500_000 * 10**6, 500 * 10**18)
        b = pool("B", 1_530_000 * 10**6, 500 * 10**18)
        self.assertEqual(scan_pools([a, b], "DAI", 18, assumptions()), [])
        self.assertEqual(scan_pools([], "USDC", 6, assumptions()), [])

    def test_duplicate_venue_snapshot_rejected(self):
        v = VenueState("dup", "constant_product", "WETH", "USDC", 3000, reserve_a=1, reserve_b=1)
        with self.assertRaises(ValueError):
            Snapshot(timestamp=1, block_number=1, provenance="fixture", gas_price_wei=1, venues=(v, v))

    def test_malformed_snapshot_lines_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.jsonl"
            path.write_text('{"timestamp": 1}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_snapshots(path)
            path.write_text("not json\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_snapshots(path)
            good = Snapshot(
                timestamp=1,
                block_number=1,
                provenance="fixture",
                gas_price_wei=1,
                venues=(VenueState("v", "constant_product", "WETH", "USDC", 3000, reserve_a=1, reserve_b=1),),
            ).to_dict()
            path.write_text(json.dumps(good) + "\n\n" + json.dumps(good) + "\n", encoding="utf-8")
            self.assertEqual(len(load_snapshots(path)), 2)

    def test_stale_snapshot_detection(self):
        snap = Snapshot(
            timestamp=1_000,
            block_number=1,
            provenance="live",
            gas_price_wei=1,
            venues=(VenueState("v", "constant_product", "WETH", "USDC", 3000, reserve_a=1, reserve_b=1),),
        )
        self.assertFalse(snap.is_stale(1_010, 30))
        self.assertTrue(snap.is_stale(1_031, 30))
        self.assertTrue(snap.is_stale(999, 30))  # future-dated: provenance/clock error


class TestLargeValues(unittest.TestCase):
    def test_huge_reserves_quote_safely(self):
        big = ConstantProductPool("BIG", "WETH", "USDC", 2**200, 2**200, 3000)
        out, _ = big.quote("USDC", 2**190)
        self.assertGreater(out, 0)
        self.assertLess(out, 2**200)

    def test_oversized_borrow_raises_quote_error_not_overflow(self):
        big = ConstantProductPool("BIG", "WETH", "USDC", 2**200, 2**200, 3000)
        other = ConstantProductPool("BIG2", "WETH", "USDC", 2**200, 2**200, 3000)
        with self.assertRaises(QuoteError):
            evaluate_cycle(big, other, "USDC", 2**255, assumptions(), 6)

    def test_huge_gas_cost_is_exact_int(self):
        cost = gas_cost_in_token(10**12, 10**15, 15_000, Decimal(3000), 6)
        self.assertIsInstance(cost, int)
        self.assertGreater(cost, 0)


if __name__ == "__main__":
    unittest.main()
