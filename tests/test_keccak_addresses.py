import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arb_bot.addresses import CONTRACTS, TOKENS, validate_registry
from arb_bot.keccak import checksum_address, function_selector, is_valid_checksum, keccak256


class TestKeccak(unittest.TestCase):
    def test_empty_vector(self):
        self.assertEqual(
            keccak256(b"").hex(),
            "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
        )

    def test_abc_vector(self):
        self.assertEqual(
            keccak256(b"abc").hex(),
            "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45",
        )

    def test_padding_edge_lengths_vs_independent_construction(self):
        # Reference sponge with FIPS-style q-formulation padding, sharing only the
        # permutation. Catches the len % rate == rate-1 merge-to-0x81 edge case.
        from arb_bot.keccak import _keccak_f1600

        def reference(data: bytes) -> bytes:
            rate = 136
            q = rate - (len(data) % rate)
            if q == 1:
                padded = bytearray(data) + bytearray([0x81])
            else:
                padded = bytearray(data) + bytearray([0x01]) + bytearray(q - 2) + bytearray([0x80])
            state = [0] * 25
            for off in range(0, len(padded), rate):
                block = padded[off : off + rate]
                for i in range(rate // 8):
                    state[i] ^= int.from_bytes(block[i * 8 : (i + 1) * 8], "little")
                _keccak_f1600(state)
            return b"".join(state[i].to_bytes(8, "little") for i in range(4))

        for n in (0, 1, 134, 135, 136, 137, 271, 272, 500):
            data = b"x" * n
            self.assertEqual(keccak256(data), reference(data), f"length {n}")

    def test_pangram_known_vector(self):
        self.assertEqual(
            keccak256(b"The quick brown fox jumps over the lazy dog").hex(),
            "4d741b6f1eb29cb2a9b9911c82f56fa8d73b04959d3d9d222895df6c0b28aa15",
        )

    def test_multi_block_input_is_stable_and_differs_from_sha3(self):
        import hashlib

        data = b"x" * 500  # spans multiple 136-byte rate blocks
        self.assertEqual(len(keccak256(data)), 32)
        self.assertNotEqual(keccak256(data), hashlib.sha3_256(data).digest())
        self.assertEqual(keccak256(data), keccak256(data))

    def test_known_function_selectors(self):
        # Widely published ERC-20 / Uniswap selector constants.
        self.assertEqual(function_selector("transfer(address,uint256)").hex(), "a9059cbb")
        # d06ca61f is the published 4byte selector for getAmountsOut(uint256,address[])
        # (an earlier draft wrongly expected 2ed8e388 from memory).
        self.assertEqual(function_selector("getAmountsOut(uint256,address[])").hex(), "d06ca61f")
        self.assertEqual(
            function_selector("swapExactTokensForTokens(uint256,uint256,address[],address,uint256)").hex(),
            "38ed1739",
        )


class TestEIP55(unittest.TestCase):
    # Examples published in the EIP-55 specification.
    VECTORS = (
        "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed",
        "0xfB6916095ca1df60bB79Ce92cE3Ea74c37c5d359",
        "0xdbF03B407c01E7cD3CBea99509d93f8DDDC8C6FB",
    )

    def test_eip55_spec_vectors(self):
        for vector in self.VECTORS:
            self.assertEqual(checksum_address(vector.lower()), vector)
            self.assertTrue(is_valid_checksum(vector))
            self.assertFalse(is_valid_checksum(vector.lower()))

    def test_rejects_bad_inputs(self):
        for bad in ["0x1234", "0x" + "zz" * 20, "0x" + "ab" * 21]:
            with self.assertRaises(ValueError):
                checksum_address(bad)


class TestRegistry(unittest.TestCase):
    def test_registry_validates(self):
        self.assertEqual(validate_registry(), [])

    def test_required_tokens_present_with_decimals(self):
        self.assertEqual(TOKENS["WETH"].decimals, 18)
        self.assertEqual(TOKENS["USDC"].decimals, 6)
        self.assertEqual(TOKENS["USDC.e"].decimals, 6)
        self.assertNotEqual(TOKENS["USDC"].address.lower(), TOKENS["USDC.e"].address.lower())

    def test_sushi_router_flagged_for_onchain_verification(self):
        # DECISIONS.md D2: conflicting secondary listing -> must fail closed.
        self.assertEqual(CONTRACTS["SUSHI_V2_ROUTER"].status, "verify_onchain_before_live")
        self.assertEqual(CONTRACTS["AAVE_V3_POOL"].status, "verify_onchain_before_live")

    def test_core_venues_verified_official(self):
        for name in ["UNISWAP_V3_QUOTERV2", "UNISWAP_V3_SWAPROUTER02", "UNISWAP_V3_FACTORY"]:
            self.assertEqual(CONTRACTS[name].status, "verified_official_docs", name)


if __name__ == "__main__":
    unittest.main()
