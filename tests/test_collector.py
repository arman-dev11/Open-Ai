"""Collector tests with a fake JSON-RPC transport. No network, no credentials.
The blocked path (transport failure) is asserted to record an observation and
report status=blocked rather than fabricate a snapshot."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import collect_live

from arb_bot.addresses import CONTRACTS, TOKENS
from arb_bot.keccak import function_selector
from arb_bot.rpc import JsonRpcClient
from arb_bot.snapshots import load_snapshots


def word(n: int) -> bytes:
    return n.to_bytes(32, "big")


def addr_word(address: str) -> bytes:
    return b"\x00" * 12 + bytes.fromhex(address[2:].lower())


def sel(sig: str) -> bytes:
    return function_selector(sig)


# sqrtPriceX96 for raw price 3e-9 (3000 USDC/WETH in smallest units):
# sqrt(3e-9) * 2^96
SQRT_P = math.isqrt(3 * 2**192 // 10**9)
LIQUIDITY = 36_500_000_000_000_000
PAIR = "0x" + "ab" * 20
UNI_POOL = "0x" + "cd" * 20


def fake_transport(payload: dict) -> dict:
    pid = payload["id"]
    method = payload["method"]
    if method == "eth_chainId":
        return {"jsonrpc": "2.0", "id": pid, "result": "0xa4b1"}  # 42161
    if method == "eth_blockNumber":
        return {"jsonrpc": "2.0", "id": pid, "result": "0x1000"}
    if method == "eth_getBlockByNumber":
        return {
            "jsonrpc": "2.0",
            "id": pid,
            "result": {
                "number": "0x1000",
                "timestamp": hex(int(__import__("time").time())),
                "hash": "0x" + "11" * 32,
                "parentHash": "0x" + "22" * 32,
                "transactions": [],
            },
        }
    if method == "eth_gasPrice":
        return {"jsonrpc": "2.0", "id": pid, "result": "0x174876e800"}  # 100 gwei-ish hex
    if method == "eth_getCode":
        return {"jsonrpc": "2.0", "id": pid, "result": "0x60806040"}
    if method == "eth_call":
        params = payload["params"][0]
        to = params["to"].lower()
        data = bytes.fromhex(params["data"][2:])
        selector = data[:4]
        result = None
        if selector == sel("decimals()"):
            dec = 6 if to == TOKENS["USDC"].address.lower() else 18
            result = word(dec)
        elif selector == sel("factory()") and to == CONTRACTS["SUSHI_V2_ROUTER"].address.lower():
            result = addr_word(CONTRACTS["SUSHI_V2_FACTORY"].address)
        elif selector == sel("getL1BaseFeeEstimate()"):
            result = word(21_000_000_000)
        elif selector == sel("getL1BaseFee()"):
            result = word(20_000_000_000)
        elif selector == sel("getL1BlockNumber()"):
            result = word(26_000_000)
        elif selector == sel("FLASHLOAN_PREMIUM_TOTAL()"):
            result = word(5)  # 5 bps
        elif selector == sel("getPair(address,address)"):
            result = addr_word(PAIR)
        elif selector == sel("token0()"):
            result = addr_word(TOKENS["WETH"].address)
        elif selector == sel("token1()"):
            result = addr_word(TOKENS["USDC"].address)
        elif selector == sel("getReserves()"):
            result = word(500 * 10**18) + word(1_515_000 * 10**6) + word(1_700_000_000)
        elif selector == sel("getPool(address,address,uint24)"):
            result = addr_word(UNI_POOL)
        elif selector == sel("slot0()"):
            result = word(SQRT_P) + word((1 << 256) - 10) + word(1) + word(0) * 4
        elif selector == sel("liquidity()"):
            result = word(LIQUIDITY)
        elif selector == sel("quoteExactInputSingle((address,address,uint256,uint24,uint160))"):
            token_in = "0x" + data[16:36].hex()
            if token_in == TOKENS["USDC"].address.lower():
                result = word(3333 * 10**15) + word(0) * 3
            else:
                result = word(2990 * 10**6) + word(0) * 3
        if result is None:
            return {
                "jsonrpc": "2.0",
                "id": pid,
                "error": {"code": -32000, "message": f"unexpected call {selector.hex()}->{to}"},
            }
        return {"jsonrpc": "2.0", "id": pid, "result": "0x" + result.hex()}
    return {"jsonrpc": "2.0", "id": pid, "error": {"code": -32601, "message": method}}


class TestCollectorHappyPath(unittest.TestCase):
    def test_collect_once_builds_live_snapshot(self):
        client = JsonRpcClient("", transport=fake_transport)
        result = collect_live.collect_once(client)
        raw = result["raw"]
        self.assertEqual(raw["chain_id"], 42161)
        self.assertTrue(raw["sushi_router_verified"])
        self.assertEqual(raw["aave_flashloan_premium_ppm"], 500)
        self.assertEqual(raw["sushi_pair"]["symbol0"], "WETH")
        self.assertEqual(raw["sushi_pair"]["symbol1"], "USDC")
        self.assertIsNotNone(result["snapshot"])
        snap = result["snapshot"]
        self.assertEqual(snap.provenance, "live")
        venues = {v.venue_id: v for v in snap.venues}
        sushi = venues["sushiswap_v2_live"]
        self.assertEqual((sushi.reserve_a, sushi.reserve_b), (500 * 10**18, 1_515_000 * 10**6))
        uni = venues["uniswap_v3_live_approx"]
        # Derived smallest-unit price should imply ~3000 USDC per WETH (human):
        from fractions import Fraction

        price = Fraction(uni.price_b_per_a)  # USDC6 per WETH-wei
        human = price * Fraction(10**18, 10**6)
        self.assertTrue(2950 < float(human) < 3050, float(human))

    def test_run_once_appends_raw_and_snapshot(self):
        client = JsonRpcClient("", transport=fake_transport)
        with tempfile.TemporaryDirectory() as tmp:
            report = collect_live.run_once(client, Path(tmp))
            self.assertEqual(report["status"], "snapshot_appended")
            raw_lines = (Path(tmp) / "raw_observations.jsonl").read_text().splitlines()
            self.assertEqual(len(raw_lines), 1)
            self.assertEqual(json.loads(raw_lines[0])["kind"], "raw_observation")
            snaps = load_snapshots(Path(tmp) / "live_snapshots.jsonl")
            self.assertEqual(len(snaps), 1)
            # Resumable: a second run appends rather than truncates.
            collect_live.run_once(client, Path(tmp))
            self.assertEqual(len(load_snapshots(Path(tmp) / "live_snapshots.jsonl")), 2)


class TestCollectorBlockedPath(unittest.TestCase):
    def test_transport_failure_records_blocked_observation(self):
        def boom(payload):
            raise ConnectionError("name resolution failed for arb-host (simulated)")

        client = JsonRpcClient("", transport=boom)
        with tempfile.TemporaryDirectory() as tmp:
            report = collect_live.run_once(client, Path(tmp))
            self.assertEqual(report["status"], "blocked")
            self.assertIn("name resolution failed", report["error"]["error"])
            self.assertFalse((Path(tmp) / "live_snapshots.jsonl").exists())
            lines = (Path(tmp) / "raw_observations.jsonl").read_text().splitlines()
            self.assertEqual(json.loads(lines[0])["status"], "blocked")


class TestUrlRedaction(unittest.TestCase):
    def test_credentials_never_in_redacted_url(self):
        url = "https://arb-mainnet.g.alchemy.com/v2/FAKEKEY"
        redacted = collect_live.redact_url(url)
        self.assertNotIn("FAKEKEY", redacted)
        self.assertIn("arb-mainnet.g.alchemy.com", redacted)


class TestPinnedBlockAndCoverage(unittest.TestCase):
    def _recording_transport(self):
        calls = []

        def transport(payload):
            calls.append(payload)
            return fake_transport(payload)

        return transport, calls

    def test_all_dependent_reads_use_pinned_block(self):
        transport, calls = self._recording_transport()
        client = JsonRpcClient("", transport=transport)
        result = collect_live.collect_once(client)
        self.assertEqual(result["raw"]["block_number"], 0x1000)
        self.assertEqual(result["raw"]["pinned_block"], "0x1000")
        self.assertEqual(result["raw"]["l1_basefee_wei"], 20_000_000_000)
        self.assertEqual(result["raw"]["l1_block_number"], 26_000_000)
        self.assertEqual(result["raw"]["l1_basefee_estimate_pinned"], 21_000_000_000)
        self.assertEqual(result["raw"]["l1_basefee_estimate_latest_diag"], 21_000_000_000)
        checked = 0
        diag_latest = 0
        for payload in calls:
            if payload["method"] in ("eth_call", "eth_getCode"):
                params = payload["params"]
                # The ONLY permitted non-pinned read: the labelled ArbGasInfo
                # latest diagnostic (raw-only, never enters snapshot/profit).
                if (
                    payload["method"] == "eth_call"
                    and str(params[0].get("to", "")).lower().endswith("006c")
                    and params[0].get("data") == "0xf5d6ded7"
                    and params[1] == "latest"
                ):
                    diag_latest += 1
                    continue
                self.assertEqual(params[1], "0x1000", payload)
                checked += 1
        self.assertEqual(diag_latest, 1)
        self.assertGreater(checked, 10)  # dependent reads really happened

    def test_stale_pinned_block_skips_snapshot_but_keeps_raw(self):
        def stale_transport(payload):
            if payload["method"] == "eth_getBlockByNumber":
                return {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "number": "0x1000",
                        "timestamp": hex(int(__import__("time").time()) - 3600),
                        "hash": "0x" + "11" * 32,
                        "parentHash": "0x" + "22" * 32,
                        "transactions": [],
                    },
                }
            return fake_transport(payload)

        client = JsonRpcClient("", transport=stale_transport)
        result = collect_live.collect_once(client)
        self.assertIsNone(result["snapshot"])
        self.assertIn("stale", result["skip_reason"])
        self.assertEqual(result["raw"]["l1_basefee_wei"], 20_000_000_000)  # raw preserved

    def test_checkpoint_resumes_and_coverage_counts_gaps(self):
        import time as _time

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            ok_client = JsonRpcClient("", transport=fake_transport)
            r1 = collect_live.run_once(ok_client, data_dir)
            collect_live.update_checkpoint(data_dir, r1)

            def boom(payload):
                raise RuntimeError("transport down")

            bad_client = JsonRpcClient("", transport=boom)
            r2 = collect_live.run_once(bad_client, data_dir)
            self.assertEqual(r2["status"], "blocked")
            state = collect_live.update_checkpoint(data_dir, r2)
            self.assertEqual(state["cycles_total"], 2)
            self.assertEqual(state["by_status"], {"snapshot_appended": 1, "blocked": 1})
            # Craft timestamps with one large gap for the missed-interval counter.
            raw_path = data_dir / "raw_observations.jsonl"
            rows = [json.loads(x) for x in raw_path.read_text().splitlines() if x.strip()]
            base = int(_time.time())
            for row, ts in zip(rows, [base, base + 60]):
                row["timestamp"] = ts
            extra = dict(rows[0])
            extra["timestamp"] = base + 120
            extra2 = dict(rows[0])
            extra2["timestamp"] = base + 1200
            rows += [extra, extra2]
            raw_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            cov = collect_live.coverage_report(data_dir)
            self.assertEqual(cov["observations_total"], 4)
            self.assertEqual(cov["observations_blocked"], 1)
            self.assertEqual(cov["snapshots_derived"], 1)
            self.assertEqual(cov["missed_intervals_gt_2x_median"], 1)
            self.assertEqual(cov["max_interval_seconds"], 1080)

    def test_arbsys_revert_recorded_not_fatal(self):
        # Public endpoint observed reverting historical ArbSys calls (run
        # 53059307168): collector must still append snapshot, fields null.
        def arbsys_down(payload):
            if payload["method"] == "eth_call":
                params = payload["params"][0]
                if str(params.get("to", "")).lower().endswith("0064") and len(params.get("data", "")) == 10:
                    return {
                        "jsonrpc": "2.0",
                        "id": payload["id"],
                        "error": {"code": 3, "message": "execution reverted", "data": "0x"},
                    }
            return fake_transport(payload)

        client = JsonRpcClient("", transport=arbsys_down)
        result = collect_live.collect_once(client)
        self.assertIsNotNone(result["snapshot"])  # cycle still derives
        self.assertIsNone(result["raw"]["l1_basefee_wei"])
        self.assertIsNone(result["raw"]["l1_block_number"])
        self.assertIn("getL1BaseFee", result["raw"]["arb_l1_error"])
        # ArbGasInfo pinned estimate still succeeded (different precompile):
        self.assertEqual(result["raw"]["l1_basefee_estimate_pinned"], 21_000_000_000)


if __name__ == "__main__":
    unittest.main()
