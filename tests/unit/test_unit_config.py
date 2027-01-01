"""Config: safe offline defaults, validation, disabled execution, redaction."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_bot.config import BotConfig, diagnose
from arb_bot.domain.errors import ConfigError


class TestConfig(unittest.TestCase):
    def test_defaults_are_offline_and_disabled(self):
        cfg = BotConfig().validate()
        self.assertEqual(cfg.execution_mode, "disabled")
        self.assertFalse(cfg.allow_anvil_simulation)
        self.assertEqual(cfg.storage_namespace, "architecture-dev-")

    def test_live_execution_mode_rejected(self):
        for bad in ("live", "enabled", "paper", ""):
            with self.assertRaises(ConfigError):
                BotConfig(execution_mode=bad).validate()

    def test_validation_ranges(self):
        for kwargs in (
            {"token_decimals": 256},
            {"token_decimals": -1},
            {"premium_ppm": 1_000_000},
            {"l1_basefee_wei": 0},
            {"l1_basis_mode": "nope"},
            {"eth_price_in_token": "x"},
        ):
            with self.assertRaises(ConfigError, msg=str(kwargs)):
                BotConfig(**kwargs).validate()

    def test_digest_stable_and_sensitive(self):
        self.assertEqual(BotConfig().digest(), BotConfig().digest())
        self.assertNotEqual(BotConfig().digest(), BotConfig(premium_ppm=600).digest())

    def test_diagnose_redacts_secret_value(self):
        sentinel = "https://user:supersecretvalue123@rpc.example.invalid"
        with mock.patch.dict(os.environ, {"ARBITRUM_RPC_URL": sentinel}):
            diag = diagnose(BotConfig())
        self.assertTrue(diag["rpc_env_present"])
        self.assertNotIn("supersecretvalue123", repr(diag))
        self.assertNotIn(sentinel, repr(diag))


if __name__ == "__main__":
    unittest.main()
