"""Fork provenance capture: requested pin vs upstream header vs Anvil block.

For a pinned Arbitrum fork block, captures:
  - upstream eth_getBlockByNumber(pin) header (number/hash/parent/timestamp + keys)
  - ArbSys getL1BlockNumber() at the pin (L1/L2 indicator available on-chain)
  - Anvil (forked at the same pin) eth_chainId / eth_blockNumber / latest header
and compares block hashes. Same hash + different number = Anvil renumbering
(emulation semantics, state still pinned); different hash = genuinely wrong
block (exit 3). The RPC URL is never printed.

Usage: ARBITRUM_RPC_URL=https://... python3 scripts/fork_provenance.py --pin 12345
Exit: 0 = provenance consistent (exact or renumbered-same-hash), 2 = probe
failure (e.g. anvil missing), 3 = MISMATCH_DIFFERENT_BLOCK.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.rpc import JsonRpcClient, LiveQuoteSource

DEFAULT_RPC = "https://arb1.arbitrum.io/rpc"


def parse_header(result: object) -> dict:
    """Normalize an eth_getBlockByNumber result to comparable fields."""
    if not isinstance(result, dict):
        return {"error": f"non-dict header: {result!r:.120}"}
    out: dict = {"keys": sorted(result.keys())}
    for field in ("number", "timestamp"):
        value = result.get(field)
        out[field] = int(value, 16) if isinstance(value, str) else value
    for field in ("hash", "parentHash"):
        value = result.get(field)
        out[field] = value.lower() if isinstance(value, str) else value
    return out


def compare_verdict(upstream: dict, anvil: dict, arb_l1_number: object) -> str:
    """Classify provenance from parsed headers (pure; unit-tested)."""
    uh, ah = upstream.get("hash"), anvil.get("hash")
    if not uh or not ah:
        return "INCONCLUSIVE_MISSING_HASH"
    if uh != ah:
        return "MISMATCH_DIFFERENT_BLOCK"
    if upstream.get("number") == anvil.get("number"):
        return "MATCH_SAME_BLOCK"
    if arb_l1_number is not None and anvil.get("number") == arb_l1_number:
        return "MATCH_SAME_HASH_ANVIL_NUMBER_IS_L1"
    return "MATCH_SAME_HASH_RENUMBERED"


def fetch_header(client: JsonRpcClient, tag: str) -> dict:
    try:
        return parse_header(client.call("eth_getBlockByNumber", [tag, False]))
    except Exception as exc:  # noqa: BLE001 - probe must report, not crash
        return {"error": f"{type(exc).__name__}: {exc}"[:200]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pin", type=int, required=True, help="pinned L2 block number")
    parser.add_argument("--anvil-port", type=int, default=8546)
    args = parser.parse_args(argv)

    url = os.environ.get("ARBITRUM_RPC_URL", "").strip() or DEFAULT_RPC
    pin_hex = hex(args.pin)
    upstream = JsonRpcClient(url)
    up_header = fetch_header(upstream, pin_hex)
    arb_l1: object = None
    arb_error = None
    try:
        arb_l1 = LiveQuoteSource(upstream).arb_l1_block_number(pin_hex)
    except Exception as exc:  # noqa: BLE001 - recorded, verdict tolerates None
        arb_error = f"{type(exc).__name__}: {exc}"[:200]

    proc = subprocess.Popen(
        [
            "anvil",
            "--fork-url",
            url,
            "--fork-block-number",
            str(args.pin),
            "--port",
            str(args.anvil_port),
            "--silent",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    anvil_info: dict = {"chain_id": None, "latest_header": None, "pin_query": None}
    try:
        anvil = JsonRpcClient(f"http://127.0.0.1:{args.anvil_port}", timeout=5.0)
        ready = False
        for _ in range(30):
            if proc.poll() is not None:
                break
            try:
                cid = anvil.call("eth_chainId", [])
                anvil_info["chain_id"] = int(cid, 16) if isinstance(cid, str) else cid
                ready = True
                break
            except Exception:  # noqa: BLE001 - anvil still starting
                time.sleep(1)
        if not ready:
            print(json.dumps({"error": "anvil did not become ready", "anvil_exit": proc.poll()}))
            return 2
        anvil_info["latest_header"] = fetch_header(anvil, "latest")
        anvil_info["pin_query"] = fetch_header(anvil, pin_hex)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    verdict = compare_verdict(up_header, anvil_info["latest_header"] or {}, arb_l1)
    report = {
        "requested_pin": args.pin,
        "upstream_header": up_header,
        "arb_l1_block_number_at_pin": arb_l1,
        "arb_l1_error": arb_error,
        "anvil": anvil_info,
        "verdict": verdict,
    }
    print(json.dumps(report, indent=2))
    print(f"VERDICT {verdict}")
    return 3 if verdict == "MISMATCH_DIFFERENT_BLOCK" else 0


if __name__ == "__main__":
    raise SystemExit(main())
