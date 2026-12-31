"""Generate synthetic fixture snapshots (provenance="fixture").

Three scenarios designed to exercise the profit gates honestly:
  1. ts=1700000000: 1.5% venue spread, normal gas        -> profitable after costs.
  2. ts=1700000120: 0.1% spread (< DEX+flash fees)       -> NOT profitable.
  3. ts=1700000240: 1.5% spread but tiny depth + 5 gwei  -> NOT profitable (gas/depth).

These numbers are invented for testing. They are not market data. Run:
    python3 scripts/make_fixtures.py
"""

import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.snapshots import KIND_CP, KIND_V3_APPROX, Snapshot, VenueState, append_snapshot

USDC6 = 10**6
WETH18 = 10**18
OUT = Path(__file__).resolve().parents[1] / "fixtures" / "snapshots.jsonl"


def sushi_cp(usdc_depth: int, spot_usdc_per_weth: int) -> VenueState:
    reserve_b = usdc_depth  # USDC (token_b)
    reserve_a = usdc_depth * WETH18 // (spot_usdc_per_weth * USDC6)  # WETH (token_a)
    return VenueState(
        venue_id="sushiswap_v2",
        kind=KIND_CP,
        token_a="WETH",
        token_b="USDC",
        fee_ppm=3000,
        reserve_a=reserve_a,
        reserve_b=reserve_b,
    )


def uniswap_v3_approx(spot: int, depth_usdc: int) -> VenueState:
    # token_a=WETH, token_b=USDC; price_b_per_a in smallest units: USDC6 per WETH18 unit.
    # Human spot S usdc/WETH -> smallest price = S * 1e6 / 1e18 = S / 1e12.
    return VenueState(
        venue_id="uniswap_v3_approx",
        kind=KIND_V3_APPROX,
        token_a="WETH",
        token_b="USDC",
        fee_ppm=500,
        price_b_per_a=str(Fraction(spot * USDC6, WETH18)),
        depth_a=depth_usdc * WETH18 // (spot * USDC6),
    )


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("", encoding="utf-8")  # regenerate from scratch (idempotent)
    cases = [
        # (ts, block, gas_price_wei, sushi_spot, sushi_depth_usdc, uni_spot, uni_depth_usdc)
        (1_700_000_000, 100_000_000, 100_000_000, 3045, 1_500_000, 3000, 2_000_000),  # 0.1 gwei
        (1_700_000_120, 100_000_240, 100_000_000, 3003, 1_500_000, 3000, 2_000_000),
        (1_700_000_240, 100_000_480, 5_000_000_000, 3045, 5_000, 3000, 5_000),  # 5 gwei, tiny
    ]
    for ts, block, gas, sushi_spot, sushi_depth, uni_spot, uni_depth in cases:
        snap = Snapshot(
            timestamp=ts,
            block_number=block,
            provenance="fixture",
            gas_price_wei=gas,
            venues=(
                sushi_cp(sushi_depth * USDC6, sushi_spot),
                uniswap_v3_approx(uni_spot, uni_depth * USDC6),
            ),
        )
        append_snapshot(OUT, snap)
        print(f"wrote ts={ts} block={block} gas={gas} sushi_spot={sushi_spot} uni_spot={uni_spot}")
    print(f"fixtures -> {OUT}")


if __name__ == "__main__":
    main()
