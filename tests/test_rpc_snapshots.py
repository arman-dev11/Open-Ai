import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.addresses import CONTRACTS, TOKENS
from arb_bot.keccak import function_selector
from arb_bot.rpc import (
    JsonRpcClient,
    LiveQuoteSource,
    RpcError,
    decode_amounts_out,
    decode_get_reserves,
    decode_slot0,
    encode_get_amounts_out,
    encode_quote_exact_input_single,
)
from arb_bot.snapshots import Snapshot, VenueState, load_snapshots


def word(n: int) -> bytes:
    return n.to_bytes(32, "big")


class TestEncoding(unittest.TestCase):
    def test_get_amounts_out_layout(self):
        data = encode_get_amounts_out(1000, ["0x" + "11" * 20, "0x" + "22" * 20])
        self.assertEqual(data[:4].hex(), "d06ca61f")  # published getAmountsOut selector
        self.assertEqual(int.from_bytes(data[4:36], "big"), 1000)
        self.assertEqual(int.from_bytes(data[36:68], "big"), 64)  # tail offset
        self.assertEqual(int.from_bytes(data[68:100], "big"), 2)  # path length
        self.assertEqual(data[100:132], b"\x00" * 12 + bytes.fromhex("11" * 20))
        self.assertEqual(len(data), 4 + 64 + 32 + 64)

    def test_quote_exact_input_single_layout(self):
        recip = "0x" + "0" * 37 + "aa1"
        data = encode_quote_exact_input_single(
            TOKENS["USDC"].address, TOKENS["WETH"].address, 500, 12345, recipient=recip
        )
        # Struct-form selector (QuoterV2); V1 five-param selector reverts live.
        self.assertEqual(
            data[:4],
            function_selector("quoteExactInputSingle((address,address,uint24,address,uint256,uint160))"),
        )
        words = [data[4 + i * 32 : 4 + (i + 1) * 32] for i in range(6)]
        self.assertEqual(int.from_bytes(words[2], "big"), 500)  # fee tier uint24
        self.assertEqual(int.from_bytes(words[3], "big"), int(recip, 16))  # recipient
        self.assertEqual(int.from_bytes(words[4], "big"), 12345)  # amountIn
        self.assertEqual(int.from_bytes(words[5], "big"), 0)  # sqrtPriceLimit

    def test_decoders_on_synthetic_returns(self):
        self.assertEqual(decode_get_reserves(word(111) + word(222) + word(333)), (111, 222, 333))
        sqrt_price, tick = decode_slot0(word(1 << 96) + word((1 << 256) - 100))
        self.assertEqual((sqrt_price, tick), (1 << 96, -100))
        amounts = decode_amounts_out(word(32) + word(3) + word(1000) + word(2) + word(5))
        self.assertEqual(amounts, [1000, 2, 5])
        with self.assertRaises(RpcError):
            decode_amounts_out(word(32) + word(2) + word(1))  # truncated second element
        with self.assertRaises(RpcError):
            decode_uint256_short()


def decode_uint256_short():
    from arb_bot.rpc import decode_address_first

    return decode_address_first(b"\x00" * 10)


class TestClientWithFakeTransport(unittest.TestCase):
    def _client(self, handler):
        return JsonRpcClient("", transport=handler)

    def test_eth_call_and_parsers(self):
        seen = {}

        def handler(payload):
            seen.update(payload)
            if payload["method"] == "eth_blockNumber":
                return {"jsonrpc": "2.0", "id": payload["id"], "result": "0x10"}
            if payload["method"] == "eth_call":
                return {"jsonrpc": "2.0", "id": payload["id"], "result": "0x" + (word(777).hex())}
            raise AssertionError(payload)

        client = self._client(handler)
        self.assertEqual(client.block_number(), 16)
        self.assertEqual(client.eth_call("0x" + "00" * 20, b"\x01\x02"), word(777))

    def test_rpc_error_surfaces(self):
        client = self._client(
            lambda p: {"jsonrpc": "2.0", "id": p["id"], "error": {"code": -32000, "message": "revert"}}
        )
        with self.assertRaises(RpcError):
            client.block_number()

    def test_transport_failure_is_rpc_error_not_silent(self):
        def boom(payload):
            raise ConnectionError("dns failed")

        with self.assertRaises(RpcError):
            self._client(boom).block_number()

    def test_default_transport_sends_user_agent(self):
        # Regression (live CI): public endpoints 403 the urllib default UA.
        import json as _json
        from unittest.mock import patch

        from arb_bot.rpc import USER_AGENT, _urllib_transport_factory

        captured = {}

        class _Resp:
            def read(self):
                return _json.dumps({"jsonrpc": "2.0", "id": 1, "result": "0x1"}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_urlopen(request, timeout=None):
            captured["ua"] = request.get_header("User-agent")
            captured["ct"] = request.get_header("Content-type")
            return _Resp()

        with patch("arb_bot.rpc.urllib.request.urlopen", fake_urlopen):
            transport = _urllib_transport_factory("https://example.invalid/rpc", 5.0)
            out = transport({"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []})
        self.assertEqual(out["result"], "0x1")
        self.assertEqual(captured["ua"], USER_AGENT)
        self.assertIn("application/json", captured["ct"] or "")

    def test_eth_call_error_includes_target_and_selector(self):
        from arb_bot.rpc import JsonRpcClient, RpcError

        def err_transport(payload):
            return {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "error": {"code": 3, "message": "execution reverted"},
            }

        client = JsonRpcClient("https://example.invalid/rpc", transport=err_transport)
        with self.assertRaises(RpcError) as cm:
            client.eth_call("0x000000000000000000000000000000000000dEaD", bytes.fromhex("c45a0155"))
        msg = str(cm.exception)
        self.assertIn("0x000000000000000000000000000000000000dEaD", msg)
        self.assertIn("0xc45a0155", msg)

    def test_verify_sushi_router_revert_is_false_not_raise(self):
        # Disputed-router gate fails closed: reverting factory() -> False.
        from arb_bot.rpc import JsonRpcClient, LiveQuoteSource

        def err_transport(payload):
            return {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "error": {"code": 3, "message": "execution reverted"},
            }

        client = JsonRpcClient("https://example.invalid/rpc", transport=err_transport)
        self.assertFalse(LiveQuoteSource(client).verify_sushi_router())

    def test_empty_url_without_transport_rejected(self):
        with self.assertRaises(ValueError):
            JsonRpcClient("")

    def test_live_source_uses_registry_addresses(self):
        calls = []

        def handler(payload):
            calls.append(payload)
            params = payload["params"][0]
            if params["data"].startswith("0x" + function_selector("factory()").hex()):
                factory = CONTRACTS["SUSHI_V2_FACTORY"].address
                return {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": "0x" + (b"\x00" * 12 + bytes.fromhex(factory[2:])).hex(),
                }
            return {"jsonrpc": "2.0", "id": payload["id"], "result": "0x" + word(42).hex()}

        source = LiveQuoteSource(self._client(handler))
        self.assertTrue(source.verify_sushi_router())
        self.assertEqual(calls[0]["params"][0]["to"].lower(), CONTRACTS["SUSHI_V2_ROUTER"].address.lower())
        self.assertEqual(
            source.uniswap_v3_quote(TOKENS["USDC"].address, TOKENS["WETH"].address, 500, 10**6), 42
        )


class TestSnapshotsRoundTrip(unittest.TestCase):
    def test_round_trip_and_provenance_guard(self):
        snap = Snapshot(
            timestamp=1,
            block_number=2,
            provenance="live",
            gas_price_wei=3,
            venues=(VenueState("v", "constant_product", "WETH", "USDC", 3000, reserve_a=10, reserve_b=20),),
        )
        clone = Snapshot.from_dict(snap.to_dict())
        self.assertEqual(clone, snap)
        with self.assertRaises(ValueError):
            Snapshot(timestamp=1, block_number=2, provenance="made-up", gas_price_wei=3, venues=snap.venues)

    def test_generated_fixtures_parse(self):
        path = Path(__file__).resolve().parents[1] / "fixtures" / "snapshots.jsonl"
        snaps = load_snapshots(path)
        self.assertEqual(len(snaps), 3)
        for snap in snaps:
            pools = snap.pools()
            self.assertEqual({p.venue_id for p in pools}, {"sushiswap_v2", "uniswap_v3_approx"})


if __name__ == "__main__":
    unittest.main()
