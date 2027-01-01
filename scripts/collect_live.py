"""Read-only live Arbitrum collector (resumable, append-only).

Verifies chain 42161, bytecode presence, token decimals, Sushi router/factory and
pair relationships, Aave flash-loan premium, Uniswap V3 slot0/liquidity/quotes and
Sushi reserves/gas — then appends:
  1. a RAW observation line (every value as read) to data/raw_observations.jsonl
  2. a derived Snapshot (provenance="live") to data/live_snapshots.jsonl,
     only if both venue states could be built faithfully.
Raw observations are kept separate from derived opportunities on purpose.

URL credentials are never printed or stored (host only). No transactions are ever
sent; only eth_call/eth_getCode/eth_blockNumber/eth_gasPrice/eth_chainId/
eth_getBlockByNumber.

Synchronization: one block is pinned per cycle (eth_blockNumber) and EVERY
dependent read (code/decimals/factory/pair/reserves/slot0/liquidity/quotes/
premium/ArbSys L1 fields) is taken at that pinned block via eth_call block
params — sequential "latest" reads on a 0.25s-block chain would mix blocks
and can manufacture phantom spreads. eth_gasPrice has no block parameter in
JSON-RPC and is sampled at cycle time (advisory raw field only). If the
pinned block header is stale (> MAX_PIN_AGE_SECONDS at write time) the raw
observation is still recorded but no derived snapshot is built.

L1-fee sourcing (differential vs current nitro, 2027-01-01): ArbSys
getL1BaseFee/getL1BlockNumber are ABSENT from the current IArbSys dispatch
(unknown selectors revert), matching the live endpoint reverts — so ArbSys
pinned fields are recorded degraded. The maintained replacement is
ArbGasInfo.getL1BaseFeeEstimate (0x6c): attempted at the PIN (recorded
field `l1_basefee_estimate_pinned`, an estimate — lagged, behind the cost
uncertainty uplift if ever used) and at latest as a clearly labelled
diagnostic (`l1_basefee_estimate_latest_diag`). The latest diagnostic is
NEVER substituted into pinned-block profit calculations.

Usage:
  python3 scripts/collect_live.py --once
  python3 scripts/collect_live.py --iterations 100 --interval-seconds 60
  ARBITRUM_RPC_URL=https://... python3 scripts/collect_live.py --once
Exit codes: 0 = verified + snapshot appended; 2 = blocked/failed (see printed error).
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import time
from fractions import Fraction
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.addresses import CHAIN_ID, CONTRACTS, TOKENS
from arb_bot.rpc import (
    JsonRpcClient,
    LiveQuoteSource,
    decode_address_first,
    decode_get_reserves,
    decode_slot0,
    decode_uint256_first,
    encode_decimals,
    encode_get_pair,
    encode_get_reserves,
    encode_liquidity,
    encode_slot0,
    encode_token0,
    encode_token1,
)
from arb_bot.snapshots import (
    KIND_CP,
    KIND_V3_APPROX,
    Snapshot,
    VenueState,
    append_snapshot,
)

DEFAULT_RPC = "https://arb1.arbitrum.io/rpc"  # public endpoint, no credentials
REGISTRY_SPOT_CHECK = ["WETH", "USDC", "USDC.e"]


def redact_url(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.hostname or "?"
    return f"{parsed.scheme}://{host}" + (f":{parsed.port}" if parsed.port else "")


def load_rpc_url() -> str:
    url = os.environ.get("ARBITRUM_RPC_URL", "").strip()
    if url:
        return url
    env_file = Path(__file__).resolve().parents[1] / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("ARBITRUM_RPC_URL="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return value
    return DEFAULT_RPC


MAX_PIN_AGE_SECONDS = 120  # pinned-block age limit for derived snapshots


def _get_code_present(client: JsonRpcClient, address: str, block: str = "latest") -> bool:
    result = client.call("eth_getCode", [address, block])
    return isinstance(result, str) and result not in ("0x", "")


def _decimals(client: JsonRpcClient, address: str, block: str = "latest") -> int:
    return decode_uint256_first(client.eth_call(address, encode_decimals(), block))


def _symbol_for(address: str) -> str | None:
    for tok in TOKENS.values():
        if tok.address.lower() == address.lower():
            return tok.symbol
    return None


def collect_once(client: JsonRpcClient) -> dict:
    """One verification + observation cycle. Returns a report dict; raises on RPC failure."""
    chain_id = int(client.call("eth_chainId", []), 16)  # type: ignore[arg-type]
    if chain_id != CHAIN_ID:
        raise RuntimeError(f"chainId {chain_id} != expected Arbitrum One {CHAIN_ID}")
    block = client.block_number()
    pin = hex(block)  # every dependent read below uses this pinned block
    header = client.call("eth_getBlockByNumber", [pin, False])
    if not isinstance(header, dict) or "timestamp" not in header:
        raise RuntimeError(f"eth_getBlockByNumber({pin}) returned no header: {header!r}")
    block_ts = int(header["timestamp"], 16)  # type: ignore[arg-type]
    gas_price = client.gas_price_wei()  # no block param exists; cycle-time sample (raw only)
    live = LiveQuoteSource(client)

    code_present = {name: _get_code_present(client, entry.address, pin) for name, entry in CONTRACTS.items()}
    decimals = {sym: _decimals(client, TOKENS[sym].address, pin) for sym in REGISTRY_SPOT_CHECK}
    sushi_router_verified = live.verify_sushi_router(pin)
    premium_ppm = live.aave_flashloan_premium_ppm(pin)
    # ArbSys L1 fields are observed cost-model inputs, recorded best-effort:
    # the public endpoint reverts historical ArbSys eth_calls (observed
    # 2026-12-31, run 53059307168: getL1BaseFee at pin reverted while every
    # other pinned read succeeded). A revert is recorded (fields null) —
    # never silently replaced by a latest-block read (that would mix blocks).
    l1_basefee_wei = None
    l1_block_number = None
    arb_l1_error = None
    try:
        l1_basefee_wei = live.arb_l1_basefee_wei(pin)
    except Exception as exc:  # noqa: BLE001 - recorded degradation, not fatal
        arb_l1_error = f"getL1BaseFee@{pin}: {type(exc).__name__}"[:200]
    try:
        l1_block_number = live.arb_l1_block_number(pin)
    except Exception as exc:  # noqa: BLE001 - recorded degradation, not fatal
        arb_l1_error = (arb_l1_error + "; " if arb_l1_error else "") + (
            f"getL1BlockNumber@{pin}: {type(exc).__name__}"[:200]
        )
    # Maintained replacement (ArbGasInfo estimate): pinned attempt (legitimate
    # pinned observation if the endpoint serves it) + latest DIAGNOSTIC.
    # The diagnostic is raw-labelled only — never used in snapshot/profit.
    l1_est_pinned = None
    l1_est_latest_diag = None
    try:
        l1_est_pinned = live.arb_gasinfo_l1_basefee_estimate(pin)
    except Exception as exc:  # noqa: BLE001 - recorded degradation, not fatal
        arb_l1_error = (arb_l1_error + "; " if arb_l1_error else "") + (
            f"ArbGasInfoEst@{pin}: {type(exc).__name__}"[:160]
        )
    try:
        l1_est_latest_diag = live.arb_gasinfo_l1_basefee_estimate("latest")
    except Exception as exc:  # noqa: BLE001 - diagnostic only, recorded
        arb_l1_error = (arb_l1_error + "; " if arb_l1_error else "") + (
            f"ArbGasInfoEstLatestDiag: {type(exc).__name__}"[:160]
        )

    # Sushi pair for WETH/USDC (native). Token order comes from the pair itself.
    factory = CONTRACTS["SUSHI_V2_FACTORY"].address
    weth_addr, usdc_addr = TOKENS["WETH"].address, TOKENS["USDC"].address
    pair = decode_address_first(client.eth_call(factory, encode_get_pair(weth_addr, usdc_addr), pin))
    token0 = decode_address_first(client.eth_call(pair, encode_token0(), pin))
    token1 = decode_address_first(client.eth_call(pair, encode_token1(), pin))
    reserve0, reserve1, _ts = decode_get_reserves(client.eth_call(pair, encode_get_reserves(), pin))
    sym0, sym1 = _symbol_for(token0), _symbol_for(token1)

    # Uniswap V3 WETH/USDC 0.05% pool via factory getPool + slot0 + liquidity.
    uni_factory = CONTRACTS["UNISWAP_V3_FACTORY"].address
    from arb_bot.keccak import function_selector
    from arb_bot.rpc import _addr_word, _u256  # local reuse of probe encoders

    get_pool_data = (
        function_selector("getPool(address,address,uint24)")
        + _addr_word(weth_addr)
        + _addr_word(usdc_addr)
        + _u256(500)
    )
    uni_pool = decode_address_first(client.eth_call(uni_factory, get_pool_data, pin))
    sqrt_price_x96, tick = decode_slot0(client.eth_call(uni_pool, encode_slot0(), pin))
    liquidity = decode_uint256_first(client.eth_call(uni_pool, encode_liquidity(), pin))
    quote_usdc_10k_weth = live.uniswap_v3_quote(usdc_addr, weth_addr, 500, 10_000 * 10**6, pin)
    quote_weth_1_usdc = live.uniswap_v3_quote(weth_addr, usdc_addr, 500, 10**18, pin)

    raw = {
        "kind": "raw_observation",
        "timestamp": block_ts,
        "chain_id": chain_id,
        "block_number": block,
        "block_timestamp": block_ts,
        "block_hash": header.get("hash"),
        "pinned_block": pin,
        "gas_price_wei": gas_price,
        "l1_basefee_wei": l1_basefee_wei,
        "l1_block_number": l1_block_number,
        "l1_basefee_estimate_pinned": l1_est_pinned,
        "l1_basefee_estimate_latest_diag": l1_est_latest_diag,
        "arb_l1_error": arb_l1_error,
        "code_present": code_present,
        "decimals": decimals,
        "sushi_router_verified": sushi_router_verified,
        "aave_flashloan_premium_ppm": premium_ppm,
        "sushi_pair": {
            "address": pair,
            "token0": token0,
            "token1": token1,
            "symbol0": sym0,
            "symbol1": sym1,
            "reserve0": reserve0,
            "reserve1": reserve1,
        },
        "uniswap_v3": {
            "pool_0_05pct": uni_pool,
            "sqrt_price_x96": sqrt_price_x96,
            "tick": tick,
            "liquidity": liquidity,
            "quote_10000USDC_to_WETH": quote_usdc_10k_weth,
            "quote_1WETH_to_USDC": quote_weth_1_usdc,
        },
    }

    snapshot = None
    skip_reason = None
    pin_age = int(time.time()) - block_ts
    if pin_age > MAX_PIN_AGE_SECONDS:
        skip_reason = f"pinned block stale (age {pin_age}s > {MAX_PIN_AGE_SECONDS}s) — raw only"
    elif not sushi_router_verified:
        skip_reason = "Sushi router factory() mismatch — refusing derived Sushi venue"
    elif sym0 is None or sym1 is None:
        skip_reason = f"Sushi pair tokens not in registry ({token0}, {token1}) — raw only"
    elif {sym0, sym1} != {"WETH", "USDC"}:
        skip_reason = f"Sushi pair is {sym0}/{sym1}, not WETH/native-USDC — raw only"
    else:
        sushi_venue = VenueState(
            venue_id="sushiswap_v2_live",
            kind=KIND_CP,
            token_a=sym0,
            token_b=sym1,
            fee_ppm=3000,
            reserve_a=reserve0,
            reserve_b=reserve1,
        )
        # UniV3 token0 = WETH (0x82.. < 0xaf..). Raw price = (sqrtP/2^96)^2 token1/token0.
        if sqrt_price_x96 <= 0 or liquidity <= 0:
            skip_reason = "UniV3 slot0/liquidity unusable — raw only"
        else:
            price_b_per_a = Fraction(sqrt_price_x96 * sqrt_price_x96, 2**192)
            depth_a = (liquidity * 2**96) // sqrt_price_x96  # virtual token0 reserve
            uni_venue = VenueState(
                venue_id="uniswap_v3_live_approx",
                kind=KIND_V3_APPROX,
                token_a="WETH",
                token_b="USDC",
                fee_ppm=500,
                price_b_per_a=str(price_b_per_a),
                depth_a=depth_a,
            )
            snapshot = Snapshot(
                timestamp=raw["timestamp"],
                block_number=block,
                provenance="live",
                gas_price_wei=gas_price,
                venues=(sushi_venue, uni_venue),
            )
    return {"raw": raw, "snapshot": snapshot, "skip_reason": skip_reason}


def update_checkpoint(data_dir: Path, report: dict) -> dict:
    """Persist cumulative cycle counters; resumes across restarts (append-only raw
    files are the ground truth, the checkpoint is a convenience summary)."""
    path = data_dir / "collector_checkpoint.json"
    data_dir.mkdir(parents=True, exist_ok=True)
    state: dict = {
        "cycles_total": 0,
        "by_status": {},
        "first_timestamp": None,
        "last_timestamp": None,
        "last_block_number": None,
    }
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state.update(loaded)
        except (OSError, ValueError):
            pass  # corrupt checkpoint: restart counters (raw files unaffected)
    status = str(report.get("status", "unknown"))
    state["cycles_total"] = int(state.get("cycles_total", 0)) + 1
    by_status = state.setdefault("by_status", {})
    by_status[status] = int(by_status.get(status, 0)) + 1
    now = int(time.time())
    if state.get("first_timestamp") is None:
        state["first_timestamp"] = now
    state["last_timestamp"] = now
    raw = report.get("raw") or {}
    if isinstance(raw.get("block_number"), int):
        state["last_block_number"] = raw["block_number"]
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(path)
    return state


def coverage_report(data_dir: Path) -> dict:
    """Coverage/gap statistics over append-only files (raw kept separate from derived).

    Gaps: intervals between successive raw timestamps exceeding 2x the median
    interval count as missed intervals (only meaningful with >=3 observations).
    """
    raw_path = data_dir / "raw_observations.jsonl"
    snap_path = data_dir / "live_snapshots.jsonl"
    rows: list[dict] = []
    if raw_path.exists():
        for line in raw_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    blocked = [r for r in rows if r.get("status") == "blocked"]
    by_error: dict[str, int] = {}
    for r in blocked:
        key = str(r.get("error_type", "unknown"))
        by_error[key] = by_error.get(key, 0) + 1
    stamps = sorted(int(r["timestamp"]) for r in rows if isinstance(r.get("timestamp"), int))
    gaps: list[int] = []
    missed = 0
    max_gap = 0
    if len(stamps) >= 3:
        diffs = [b - a for a, b in itertools.pairwise(stamps)]
        ordered = sorted(diffs)
        median = ordered[len(ordered) // 2]
        gaps = [d for d in diffs if median > 0 and d > 2 * median]
        missed = len(gaps)
        max_gap = max(diffs)
        _ = median
    n_snap = len(snap_path.read_text(encoding="utf-8").splitlines()) if snap_path.exists() else 0
    blocks = [r["block_number"] for r in rows if isinstance(r.get("block_number"), int)]
    return {
        "observations_total": len(rows),
        "observations_blocked": len(blocked),
        "observations_ok": len(rows) - len(blocked),
        "blocked_by_error_type": by_error,
        "snapshots_derived": n_snap,
        "first_timestamp": stamps[0] if stamps else None,
        "last_timestamp": stamps[-1] if stamps else None,
        "span_seconds": (stamps[-1] - stamps[0]) if len(stamps) >= 2 else 0,
        "missed_intervals_gt_2x_median": missed,
        "max_interval_seconds": max_gap,
        "first_block": blocks[0] if blocks else None,
        "last_block": blocks[-1] if blocks else None,
    }


def append_raw(path: Path, raw: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(raw) + "\n")


def run_once(client: JsonRpcClient, data_dir: Path) -> dict:
    """Collect one cycle and append files. Returns report incl. status. Never raises
    for RPC/verification failures — they are recorded as blocked observations."""
    try:
        result = collect_once(client)
    except Exception as exc:  # noqa: BLE001 - by design: ANY failure is recorded
        # verbatim as a blocked observation; narrowing would risk losing evidence
        # (e.g. unexpected decode errors) and the caller fails closed on status.
        error = {
            "kind": "raw_observation",
            "timestamp": int(time.time()),
            "status": "blocked",
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
        append_raw(data_dir / "raw_observations.jsonl", error)
        return {"status": "blocked", "error": error}
    append_raw(data_dir / "raw_observations.jsonl", result["raw"])
    if result["snapshot"] is not None:
        append_snapshot(data_dir / "live_snapshots.jsonl", result["snapshot"])
        return {"status": "snapshot_appended", "raw": result["raw"]}
    return {"status": "raw_only", "skip_reason": result["skip_reason"], "raw": result["raw"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="single cycle then exit")
    parser.add_argument("--iterations", type=int, default=1)
    parser.add_argument("--interval-seconds", type=int, default=60)
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--report", action="store_true", help="print coverage report and exit (no RPC)")
    args = parser.parse_args(argv)

    if args.report:
        print(json.dumps(coverage_report(Path(args.data_dir)), indent=2))
        return 0

    url = load_rpc_url()
    print(f"collector target: {redact_url(url)} (credentials redacted)")
    client = JsonRpcClient(url)
    data_dir = Path(args.data_dir)
    iterations = 1 if args.once else max(1, args.iterations)
    exit_code = 0
    for i in range(iterations):
        report = run_once(client, data_dir)
        status = report["status"]
        print(f"[{i + 1}/{iterations}] status={status}")
        update_checkpoint(data_dir, report)
        if status == "blocked":
            err = report["error"]
            print(f"BLOCKED: {err['error_type']}: {err['error']}")
            print(
                "Recorded in data/raw_observations.jsonl. Set ARBITRUM_RPC_URL to an "
                "endpoint reachable from this machine and rerun (resumable append)."
            )
            exit_code = 2
            if args.once:
                break
        elif status == "raw_only":
            print(f"raw observation appended; snapshot skipped: {report.get('skip_reason')}")
        else:
            print("live snapshot appended to data/live_snapshots.jsonl")
        if i + 1 < iterations:
            time.sleep(max(0, args.interval_seconds))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
