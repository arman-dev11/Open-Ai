"""Read-only live Arbitrum collector (resumable, append-only).

Verifies chain 42161, bytecode presence, token decimals, Sushi router/factory and
pair relationships, Aave flash-loan premium, Uniswap V3 slot0/liquidity/quotes and
Sushi reserves/gas — then appends:
  1. a RAW observation line (every value as read) to data/raw_observations.jsonl
  2. a derived Snapshot (provenance="live") to data/live_snapshots.jsonl,
     only if both venue states could be built faithfully.
Raw observations are kept separate from derived opportunities on purpose.

URL credentials are never printed or stored (host only). No transactions are ever
sent; only eth_call/eth_getCode/eth_blockNumber/eth_gasPrice/eth_chainId.

Usage:
  python3 scripts/collect_live.py --once
  python3 scripts/collect_live.py --iterations 100 --interval-seconds 60
  ARBITRUM_RPC_URL=https://... python3 scripts/collect_live.py --once
Exit codes: 0 = verified + snapshot appended; 2 = blocked/failed (see printed error).
"""

from __future__ import annotations

import argparse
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


def _get_code_present(client: JsonRpcClient, address: str) -> bool:
    result = client.call("eth_getCode", [address, "latest"])
    return isinstance(result, str) and result not in ("0x", "")


def _decimals(client: JsonRpcClient, address: str) -> int:
    return decode_uint256_first(client.eth_call(address, encode_decimals()))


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
    gas_price = client.gas_price_wei()
    live = LiveQuoteSource(client)

    code_present = {name: _get_code_present(client, entry.address) for name, entry in CONTRACTS.items()}
    decimals = {sym: _decimals(client, TOKENS[sym].address) for sym in REGISTRY_SPOT_CHECK}
    sushi_router_verified = live.verify_sushi_router()
    premium_ppm = live.aave_flashloan_premium_ppm()

    # Sushi pair for WETH/USDC (native). Token order comes from the pair itself.
    factory = CONTRACTS["SUSHI_V2_FACTORY"].address
    weth_addr, usdc_addr = TOKENS["WETH"].address, TOKENS["USDC"].address
    pair = decode_address_first(client.eth_call(factory, encode_get_pair(weth_addr, usdc_addr)))
    token0 = decode_address_first(client.eth_call(pair, encode_token0()))
    token1 = decode_address_first(client.eth_call(pair, encode_token1()))
    reserve0, reserve1, _ts = decode_get_reserves(client.eth_call(pair, encode_get_reserves()))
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
    uni_pool = decode_address_first(client.eth_call(uni_factory, get_pool_data))
    sqrt_price_x96, tick = decode_slot0(client.eth_call(uni_pool, encode_slot0()))
    liquidity = decode_uint256_first(client.eth_call(uni_pool, encode_liquidity()))
    quote_usdc_10k_weth = live.uniswap_v3_quote(usdc_addr, weth_addr, 500, 10_000 * 10**6)
    quote_weth_1_usdc = live.uniswap_v3_quote(weth_addr, usdc_addr, 500, 10**18)

    raw = {
        "kind": "raw_observation",
        "timestamp": int(time.time()),
        "chain_id": chain_id,
        "block_number": block,
        "gas_price_wei": gas_price,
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
    if not sushi_router_verified:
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
    args = parser.parse_args(argv)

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
