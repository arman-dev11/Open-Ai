"""CLI: `python -m arb_bot addresses|backtest|config|pipeline|report|replay`.

backtest replays JSONL snapshots (fixture by default) and prints JSON with provenance.
Fixture output is simulation, not evidence of live profit — see GO_NO_GO.md.
The architecture commands (config/pipeline/report/replay) run the offline
vertical slice: disabled execution only, no RPC, no secrets required.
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


def _pipeline_config(args: argparse.Namespace):
    from .config import BotConfig

    return BotConfig(
        premium_ppm=args.premium_ppm,
        l1_basis_mode=args.l1_basis,
        max_observation_age_seconds=args.max_age_seconds,
        min_profit_smallest=args.min_profit_smallest,
    )


def cmd_config(_args: argparse.Namespace) -> int:
    from .config import BotConfig, diagnose
    from .domain.errors import ConfigError

    try:
        print(json.dumps(diagnose(BotConfig()), indent=2, sort_keys=True))
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    return 0


def _run_pipeline(args: argparse.Namespace, out_dir: str):
    from pathlib import Path

    from .pipeline import OfflinePipeline
    from .snapshots import load_snapshots
    from .storage.local import LocalJsonlStore

    config = _pipeline_config(args)
    config.validate()
    pipeline = OfflinePipeline(config=config, store=LocalJsonlStore(Path(out_dir), config.storage_namespace))
    return pipeline.run(load_snapshots(args.fixtures))


def cmd_pipeline(args: argparse.Namespace) -> int:
    from .reporting import render_human, summary_json

    try:
        summary = _run_pipeline(args, args.out_dir)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: input/config errors become exit 2
        print(f"pipeline error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(render_human(summary))
    print(json.dumps({"counts_by_state": summary_json(summary)["counts_by_state"]}, sort_keys=True))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from pathlib import Path

    from .domain.models import PipelineRunSummary
    from .reporting import render_human
    from .storage.local import LocalJsonlStore

    out_dir = Path(args.data_dir)
    if not out_dir.exists():
        print(f"report error: data dir not found: {out_dir}", file=sys.stderr)
        return 2
    store = LocalJsonlStore(out_dir)
    decisions = store.load_decisions()
    from .reporting import count_by_state, provenance_counts

    summary = PipelineRunSummary(
        run_label=f"stored:{out_dir}",
        config_digest="(from stored decisions)",
        execution_mode="disabled",
        counts_by_state=count_by_state(decisions),
        decisions=tuple(decisions),
        provenance_summary=provenance_counts(decisions),
    )
    print(render_human(summary))
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    import tempfile
    from pathlib import Path

    from .reporting import count_by_state

    try:
        with tempfile.TemporaryDirectory() as tmp:
            s1 = _run_pipeline(args, str(Path(tmp) / "a"))
            s2 = _run_pipeline(args, str(Path(tmp) / "b"))
    except Exception as exc:  # noqa: BLE001 - CLI boundary: errors become exit 2
        print(f"replay error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    def canon(summary):
        return json.dumps([d.to_dict() for d in summary.decisions], sort_keys=True)

    deterministic = canon(s1) == canon(s2) and count_by_state(s1.decisions) == count_by_state(s2.decisions)
    print(
        json.dumps(
            {
                "deterministic": deterministic,
                "decisions": len(s1.decisions),
                "counts_by_state": count_by_state(s1.decisions),
            },
            sort_keys=True,
        )
    )
    return 0 if deterministic else 3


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

    sub.add_parser("config", help="offline configuration/environment diagnosis (no secrets printed)")

    pl = sub.add_parser("pipeline", help="run the offline vertical slice on fixture snapshots")
    pl.add_argument("--fixtures", default="fixtures/snapshots.jsonl")
    pl.add_argument("--out-dir", default="architecture-dev-out")
    pl.add_argument("--premium-ppm", type=int, default=500)
    pl.add_argument("--l1-basis", choices=["assumed", "missing", "observed_estimate"], default="assumed")
    pl.add_argument("--max-age-seconds", type=int, default=3600)
    pl.add_argument("--min-profit-smallest", type=int, default=1_000_000)

    rp = sub.add_parser("report", help="inspect stored architecture-dev decisions")
    rp.add_argument("--data-dir", default="architecture-dev-out")

    rl = sub.add_parser("replay", help="replay fixture observations twice and verify determinism")
    rl.add_argument("--fixtures", default="fixtures/snapshots.jsonl")
    rl.add_argument("--premium-ppm", type=int, default=500)
    rl.add_argument("--l1-basis", choices=["assumed", "missing", "observed_estimate"], default="assumed")
    rl.add_argument("--max-age-seconds", type=int, default=3600)
    rl.add_argument("--min-profit-smallest", type=int, default=1_000_000)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "addresses":
        return cmd_addresses(args)
    if args.command == "backtest":
        return cmd_backtest(args)
    if args.command == "config":
        return cmd_config(args)
    if args.command == "pipeline":
        return cmd_pipeline(args)
    if args.command == "report":
        return cmd_report(args)
    if args.command == "replay":
        return cmd_replay(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
