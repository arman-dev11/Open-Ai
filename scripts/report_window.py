"""End-of-window coverage + opportunity aggregator (offline; no RPC).

Merges per-run sampling artifacts (raw_observations.jsonl / live_snapshots.jsonl
from one or more data dirs / artifact extractions) and reports:

- raw/valid/blocked counts (blocked by error type), wall-clock span, block
  range, gaps > 2x median interval (missed intervals), duplicates merged;
- cost-incomplete observations: blocks whose raw row has BOTH the ArbSys
  `l1_basefee_wei` AND the pinned ArbGasInfo `l1_basefee_estimate_pinned`
  unavailable — candidates from those blocks CANNOT support a GO decision;
- snapshot replay through the scanner backtester under explicitly stated
  assumptions (premium ppm, L1 basefee assumption, ETH price, $1 floor);
  profitable candidates split by cost-complete vs cost-incomplete blocks.

Quote-based/simulated results only. This tool NEVER claims realized profit or
successful execution; `profitable_execution_demonstrated` is always False.

Usage:
  python3 scripts/report_window.py --data-dir run1 --data-dir run2 --out window.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.profit import CostAssumptions
from arb_bot.scanner import backtest_snapshots
from arb_bot.snapshots import Snapshot, load_snapshots


def _read_jsonl(path: Path) -> tuple[list[dict], int]:
    rows: list[dict] = []
    bad = 0
    if not path.exists():
        return rows, bad
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(obj, dict):
            rows.append(obj)
        else:
            bad += 1
    return rows, bad


def _is_cost_complete(raw: dict) -> bool:
    """L1 fee basis observed at the pin (ArbSys exact or ArbGasInfo estimate)."""
    return raw.get("l1_basefee_wei") is not None or raw.get("l1_basefee_estimate_pinned") is not None


def aggregate(
    data_dirs: list[Path],
    *,
    token_in: str = "USDC",
    token_decimals: int = 6,
    premium_ppm: int = 500,
    l1_basefee_wei: int = 20_000_000_000,
    eth_price: str = "3000",
    min_profit_smallest: int = 1_000_000,
) -> dict:
    raw_rows: list[dict] = []
    snapshots: list[Snapshot] = []
    malformed = 0
    for d in data_dirs:
        rows, bad = _read_jsonl(d / "raw_observations.jsonl")
        raw_rows.extend(rows)
        malformed += bad
        snap_path = d / "live_snapshots.jsonl"
        if snap_path.exists():
            try:
                snapshots.extend(load_snapshots(snap_path))
            except Exception:  # noqa: BLE001 - count via line scan fallback
                lines, bad2 = _read_jsonl(snap_path)
                malformed += bad2 + len(lines)
    # Dedupe raw by (block_number, timestamp): artifact re-uploads happen.
    seen: set[tuple] = set()
    deduped: list[dict] = []
    duplicates = 0
    for row in raw_rows:
        key = (row.get("block_number"), row.get("timestamp"))
        if key in seen and None not in key:
            duplicates += 1
            continue
        seen.add(key)
        deduped.append(row)

    blocked = [r for r in deduped if r.get("status") == "blocked"]
    by_error: dict[str, int] = {}
    for r in blocked:
        k = str(r.get("error_type", "unknown"))
        by_error[k] = by_error.get(k, 0) + 1
    stamps = sorted(int(r["timestamp"]) for r in deduped if isinstance(r.get("timestamp"), int))
    missed = 0
    max_gap = 0
    median_interval = None
    if len(stamps) >= 3:
        diffs = [b - a for a, b in itertools.pairwise(stamps)]
        ordered = sorted(diffs)
        median_interval = ordered[len(ordered) // 2]
        missed = sum(1 for x in diffs if median_interval > 0 and x > 2 * median_interval)
        max_gap = max(diffs)
    blocks = [r["block_number"] for r in deduped if isinstance(r.get("block_number"), int)]
    incomplete_blocks = {
        r["block_number"]
        for r in deduped
        if isinstance(r.get("block_number"), int) and not _is_cost_complete(r)
    }

    assumptions = CostAssumptions(
        flashloan_fee_ppm=premium_ppm,
        l1_basefee_wei=l1_basefee_wei,
        eth_price_in_token=Decimal(eth_price),
        min_profit_smallest=min_profit_smallest,
    )
    results = backtest_snapshots(snapshots, token_in, token_decimals, assumptions) if snapshots else []
    profitable_complete: list[dict] = []
    profitable_incomplete_blocks: list[int] = []
    profitable_total = 0
    for res in results:
        if res.profitable_count <= 0:
            continue
        profitable_total += res.profitable_count
        if res.block_number in incomplete_blocks:
            profitable_incomplete_blocks.append(res.block_number)
        else:
            profitable_complete.append(
                {
                    "block_number": res.block_number,
                    "timestamp": res.timestamp,
                    "profitable_count": res.profitable_count,
                    "best_net_profit": str(res.best.net_profit) if res.best else None,
                }
            )

    return {
        "kind": "sampling_window_report",
        "data_dirs": [str(d) for d in data_dirs],
        "assumptions": {
            "token_in": token_in,
            "token_decimals": token_decimals,
            "premium_ppm": premium_ppm,
            "l1_basefee_wei_assumption": l1_basefee_wei,
            "eth_price_in_token": eth_price,
            "min_profit_smallest": min_profit_smallest,
            "note": "L1 basefee is an assumption unless a block is cost-complete "
            "(observed ArbSys/ArbGasInfo at pin); incomplete-block candidates "
            "cannot support GO regardless of this replay.",
        },
        "observations_total": len(deduped),
        "observations_valid": len(deduped) - len(blocked),
        "observations_blocked": len(blocked),
        "blocked_by_error_type": by_error,
        "duplicates_merged": duplicates,
        "malformed_lines": malformed,
        "snapshots_total": len(snapshots),
        "first_timestamp": stamps[0] if stamps else None,
        "last_timestamp": stamps[-1] if stamps else None,
        "span_seconds": (stamps[-1] - stamps[0]) if len(stamps) >= 2 else 0,
        "median_interval_seconds": median_interval,
        "missed_intervals_gt_2x_median": missed,
        "max_interval_seconds": max_gap,
        "first_block": blocks[0] if blocks else None,
        "last_block": blocks[-1] if blocks else None,
        "cost_incomplete_observations": sum(
            1
            for r in deduped
            if isinstance(r.get("block_number"), int) and r["block_number"] in incomplete_blocks
        ),
        "cost_incomplete_blocks": sorted(incomplete_blocks),
        "candidates_profitable_total": profitable_total,
        "candidates_from_cost_complete_blocks": profitable_complete,
        "candidates_rejected_cost_incomplete": len(profitable_incomplete_blocks),
        "cost_incomplete_candidate_blocks": sorted(profitable_incomplete_blocks),
        "profitable_execution_demonstrated": False,
        "live_edge_demonstrated_quote_based_only": len(profitable_complete) > 0,
        "note": "Quote-based replay under stated assumptions; NOT realized profit "
        "and NOT execution evidence. Fresh same-block fork simulation is "
        "required before any candidate counts toward GO.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", action="append", required=True, help="artifact dir (repeatable)")
    parser.add_argument("--token", default="USDC")
    parser.add_argument("--token-decimals", type=int, default=6)
    parser.add_argument("--premium-ppm", type=int, default=500)
    parser.add_argument("--l1-basefee-wei", type=int, default=20_000_000_000)
    parser.add_argument("--eth-price", default="3000")
    parser.add_argument("--min-profit-smallest", type=int, default=1_000_000)
    parser.add_argument("--out", default=None, help="also write JSON report here")
    args = parser.parse_args(argv)
    report = aggregate(
        [Path(d) for d in args.data_dir],
        token_in=args.token,
        token_decimals=args.token_decimals,
        premium_ppm=args.premium_ppm,
        l1_basefee_wei=args.l1_basefee_wei,
        eth_price=args.eth_price,
        min_profit_smallest=args.min_profit_smallest,
    )
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
