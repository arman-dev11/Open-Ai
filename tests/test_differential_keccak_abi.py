"""Differential tests: our pure-Python Keccak-256 / ABI codecs vs mature libraries
(pycryptodome Keccak, eth-abi) when available. Proper Keccak-256 oracle (NOT
SHA3-256: different padding). Skips visibly when the dev extras are not installed;
CI installs them (see requirements-dev.txt)."""

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot import rpc
from arb_bot.keccak import function_selector, keccak256

try:
    from Crypto.Hash import keccak as _crypto_keccak

    def ref_keccak256(data: bytes) -> bytes:
        return _crypto_keccak.new(digest_bits=256, data=data).digest()

    HAS_CRYPTO = True
except ImportError:  # pragma: no cover
    HAS_CRYPTO = False

try:
    import eth_abi

    HAS_ETH_ABI = True
except ImportError:  # pragma: no cover
    HAS_ETH_ABI = False


@unittest.skipUnless(HAS_CRYPTO, "pycryptodome not installed (see requirements-dev.txt)")
class TestKeccakDifferential(unittest.TestCase):
    def test_random_and_edge_lengths(self):
        rng = random.Random(20261231)
        cases = [b"", b"abc", b"x" * 135, b"x" * 136, b"x" * 137, b"x" * 271, b"x" * 272]
        cases += [
            bytes(rng.randrange(256) for _ in range(n)) for n in (1, 31, 32, 63, 64, 100, 200, 500, 1000)
        ]
        for data in cases:
            self.assertEqual(keccak256(data), ref_keccak256(data), f"len={len(data)}")

    def test_selectors_match_reference(self):
        for sig in (
            "transfer(address,uint256)",
            "getAmountsOut(uint256,address[])",
            "quoteExactInputSingle(address,address,uint24,uint256,uint160)",
            "getReserves()",
            "slot0()",
            "factory()",
            "FLASHLOAN_PREMIUM_TOTAL()",
            "decimals()",
        ):
            self.assertEqual(function_selector(sig), ref_keccak256(sig.encode())[:4], sig)


@unittest.skipUnless(
    HAS_CRYPTO and HAS_ETH_ABI, "pycryptodome + eth-abi not installed (see requirements-dev.txt)"
)
class TestAbiDifferential(unittest.TestCase):
    def test_get_amounts_out_encoding(self):
        path = ["0xaf88d065e77c8cC2239327C5EDb3A432268e5831", "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1"]
        ours = rpc.encode_get_amounts_out(123_456_789, path)
        selector = ref_keccak256(b"getAmountsOut(uint256,address[])")[:4]
        theirs = selector + eth_abi.encode(["uint256", "address[]"], [123_456_789, path])
        self.assertEqual(ours, theirs)

    def test_quote_exact_input_single_encoding(self):
        token_in = "0xaf88d065e77c8cC2239327C5EDb3A432268e5831"
        token_out = "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1"
        recip = "0x" + "0" * 37 + "aa1"
        ours = rpc.encode_quote_exact_input_single(token_in, token_out, 500, 10**9, recipient=recip)
        selector = ref_keccak256(b"quoteExactInputSingle((address,address,uint24,address,uint256,uint160))")[
            :4
        ]
        theirs = selector + eth_abi.encode(
            ["address", "address", "uint24", "address", "uint256", "uint160"],
            [token_in, token_out, 500, recip, 10**9, 0],
        )
        self.assertEqual(ours, theirs)

    def test_decoders_against_eth_abi_encoded_returns(self):
        blob = eth_abi.encode(["uint256[]"], [[1000, 2, 5]])
        self.assertEqual(rpc.decode_amounts_out(blob), [1000, 2, 5])
        blob = eth_abi.encode(["uint256", "uint256", "uint256"], [11, 22, 33])
        self.assertEqual(rpc.decode_get_reserves(blob), (11, 22, 33))
        blob = eth_abi.encode(
            ["uint160", "int24", "uint16", "uint16", "uint16", "uint8", "bool"],
            [1 << 96, -100, 1, 2, 3, 0, True],
        )
        self.assertEqual(rpc.decode_slot0(blob), (1 << 96, -100))


if __name__ == "__main__":
    unittest.main()
