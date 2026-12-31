"""CLI: `python -m arb_bot addresses|backtest`.

backtest replays JSONL snapshots (fixture by default) and prints JSON with provenance.
Fixture output is simulation, not evidence of live profit — see GO_NO_GO.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal

from .addresses import CHAIN_ID, CHAIN_NAME, CONTRACTS, TOKENS, validate_registry
from .profit import CostAssumptions
from .scanner import backtest_snapshots
from .snapshots import load_snapshots
from .units import format_units


def cmd_addresses(_args: argparse.Namespace) -> int:
    problems = validate_registry()
    print(f"# {CHAIN_NAME} (chain {CHAIN_ID}) registry — {len(TOKENS)} tokens, {len(CONTRACTS)} contracts")
    for sym, tok in TOKENS.items():
        print(f"TOKEN  {sym:8} {tok.address}  decimals={tok.decimals}  {tok.notes}")
    for key, entry in CONTRACTS.items():
        print(f"CONTRACT {key:24} {entry.address}  status={entry.status}")
        print(f"         {entry.name} | source: {entry.source_url}")
        if entry.notes:
            print(f"         notes: {entry.notes}")
    if problems:
        print("\nVALIDATION PROBLEMS:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("\nRegistry validation: OK (EIP-55 round-trip, unique addresses).")
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    snapshots = load_snapshots(args.fixtures)
    assumptions = CostAssumptions(
        flashloan_fee_ppm=args.flashloan_fee_ppm,
        gas_units=args.gas_units,
        gas_price_wei=int(Decimal(args.gas_price_gwei) * 10**9),
        eth_price_in_token=Decimal(args.eth_price_usdc),
        slippage_buffer_bps=args.slippage_buffer_bps,
        min_profit_smallest=args.min_profit_usdc6,
    )
    results = backtest_snapshots(snapshots, "USDC", 6, assumptions)
    report = {
        "token_in": "USDC (native, 6dp)",
        "assumptions": {
            "flashloan_fee_ppm": assumptions.flashloan_fee_ppm,
            "gas_units": assumptions.gas_units,
            "gas_price_source": "per-snapshot gas_price_wei (base --gas-price-gwei only "
            "used if a snapshot were missing it; see scanner)",
            "gas_safety_bps": assumptions.gas_safety_bps,
            "eth_price_usdc": str(assumptions.eth_price_in_token),
            "slippage_buffer_bps": assumptions.slippage_buffer_bps,
            "min_profit_smallest": assumptions.min_profit_smallest,
        },
        "snapshots": [r.as_dict() for r in results],
        "disclaimer": "Provenance per snapshot. 'fixture' results are synthetic simulation "
        "and are NOT evidence of live profit.",
    }
    print(json.dumps(report, indent=2))
    profitable = sum(1 for r in results if r.profitable_count > 0)
    print(
        f"# profitable snapshots: {profitable}/{len(results)} "
        f"(token_in USDC, smallest-unit net after all costs)",
        file=sys.stderr,
    )
    for r in results:
        if r.best is not None:
            print(
                f"# ts={r.timestamp} provenance={r.provenance} "
                f"best_net={format_units(r.best.net_profit, 6)} USDC "
                f"borrow={format_units(r.best.borrow_amount, 6)} USDC "
                f"profitable={r.best.profitable}",
                file=sys.stderr,
            )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="arb_bot", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("addresses", help="print + validate the Arbitrum address registry")

    bt = sub.add_parser("backtest", help="replay JSONL snapshots through the profit engine")
    bt.add_argument("--fixtures", default="fixtures/snapshots.jsonl")
    bt.add_argument("--flashloan-fee-ppm", type=int, default=500)
    bt.add_argument("--gas-units", type=int, default=350_000)
    bt.add_argument(
        "--gas-price-gwei",
        default="0.1",
        help="fallback base gas price (per-snapshot gas_price_wei wins in replay)",
    )
    bt.add_argument("--eth-price-usdc", default=os.environ.get("ARB_ETH_PRICE_USDC", "3000"))
    bt.add_argument("--slippage-buffer-bps", type=int, default=10)
    bt.add_argument(
        "--min-profit-usdc6",
        type=int,
        default=1_000_000,
        help="minimum recognised profit in USDC smallest units (default $1)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "addresses":
        return cmd_addresses(args)
    if args.command == "backtest":
        return cmd_backtest(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
