"""Fork-provenance verdict logic: hash comparison decides wrong-block vs renumbering."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import fork_provenance as fp

H = "0x" + "ab" * 32
H2 = "0x" + "cd" * 32


def hdr(number, hash_):
    return {"number": number, "hash": hash_, "timestamp": 1798760934, "parentHash": H2}


class TestCompareVerdict(unittest.TestCase):
    def test_same_hash_same_number_is_match(self):
        self.assertEqual(
            fp.compare_verdict(hdr(538_498_290, H), hdr(538_498_290, H), 26_753_642), "MATCH_SAME_BLOCK"
        )

    def test_same_hash_number_is_l1_block_number(self):
        # Observed live anomaly shape: Anvil in-EVM number far below the L2 pin.
        verdict = fp.compare_verdict(hdr(538_498_290, H), hdr(26_753_642, H), 26_753_642)
        self.assertEqual(verdict, "MATCH_SAME_HASH_ANVIL_NUMBER_IS_L1")

    def test_same_hash_other_renumbering(self):
        verdict = fp.compare_verdict(hdr(538_498_290, H), hdr(12_345, H), 26_753_642)
        self.assertEqual(verdict, "MATCH_SAME_HASH_RENUMBERED")

    def test_different_hash_is_mismatch(self):
        # The dangerous case: Anvil forked a DIFFERENT block than requested.
        verdict = fp.compare_verdict(hdr(538_498_290, H), hdr(538_498_290, H2), 26_753_642)
        self.assertEqual(verdict, "MISMATCH_DIFFERENT_BLOCK")

    def test_missing_hash_inconclusive(self):
        self.assertEqual(fp.compare_verdict({"error": "x"}, hdr(1, H), 1), "INCONCLUSIVE_MISSING_HASH")


class TestParseHeader(unittest.TestCase):
    def test_hex_fields_decoded(self):
        parsed = fp.parse_header(
            {
                "number": "0x2016a1b2",
                "timestamp": "0x6b3f0",
                "hash": "0x" + "AB" * 32,
                "parentHash": "0x" + "cd" * 32,
                "extra": 1,
            }
        )
        self.assertEqual(parsed["number"], 0x2016A1B2)
        self.assertEqual(parsed["timestamp"], 0x6B3F0)
        self.assertEqual(parsed["hash"], "0x" + "ab" * 32)
        self.assertIn("extra", parsed["keys"])

    def test_non_dict(self):
        self.assertIn("error", fp.parse_header(None))


if __name__ == "__main__":
    unittest.main()
