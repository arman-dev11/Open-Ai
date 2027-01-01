"""Test-integrity tests for scripts/check_no_secrets.py (Part A.3).

The scanner excludes exactly one resolved path — itself — because its own
source necessarily contains secret-pattern strings. These tests prove the
exclusion is path-exact and cannot hide secrets in other files or paths:
a copied scanner under a different name IS flagged, and planted secrets in
runtime files, other scripts, and root files are all detected.

Secret-like strings are assembled dynamically so this test file itself
contains no contiguous trigger literals for the CI secret scan.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCANNER = REPO / "scripts" / "check_no_secrets.py"

# Dynamically assembled so no contiguous trigger literal appears in this file.
_KEY_NAME = "PRIVATE" + "_" + "KEY"
PLANTED_ASSIGNMENT = f"{_KEY_NAME} = 'abcd1234efgh5678'\n"
PLANTED_RPC = "endpoint = 'https://" + "node.alchemy" + ".com/v2/" + "Ab3" * 8 + "'\n"
PLANTED_HEX64 = "h = '0x" + "cd" * 32 + "'\n"
CLEAN_TEXT = "value = 42  # ordinary configuration\n"


def _run_scanner_copy(extra_files: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a copy of the scanner inside a synthetic foreign repo root."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "scripts").mkdir()
        shutil.copy2(SCANNER, root / "scripts" / "check_no_secrets.py")
        for rel, content in extra_files.items():
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(root / "scripts" / "check_no_secrets.py")],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )


class TestScannerExclusionScope(unittest.TestCase):
    def test_scanner_alone_is_clean_in_foreign_repo(self) -> None:
        proc = _run_scanner_copy({"arb_bot/clean.py": CLEAN_TEXT})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("secret scan clean", proc.stdout)

    def test_planted_secret_detected_in_other_files_and_paths(self) -> None:
        # Runtime code, a DIFFERENT script in the same directory, a root
        # script, and a text file: none may hide behind the self-exclusion.
        for rel in (
            "arb_bot/config.py",
            "scripts/deploy_helper.py",
            "deploy.py",
            "notes.txt",
        ):
            with self.subTest(path=rel):
                proc = _run_scanner_copy({rel: PLANTED_ASSIGNMENT})
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("private-key-assignment", proc.stdout)

    def test_scanner_copy_under_other_name_is_flagged(self) -> None:
        # Exclusion is by exact resolved path, not by content or filename
        # pattern: an identical copy under another name must be flagged.
        scanner_source = SCANNER.read_text(encoding="utf-8")
        proc = _run_scanner_copy({"scripts/scanner_copy.py": scanner_source})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("scanner_copy.py", proc.stdout)

    def test_rpc_and_hex64_rules_by_path(self) -> None:
        proc = _run_scanner_copy({"arb_bot/rpc_cfg.py": PLANTED_RPC})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("rpc-url-with-key", proc.stdout)

        proc = _run_scanner_copy({"arb_bot/vectors.py": PLANTED_HEX64})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("hex64", proc.stdout)

        # Same 64-hex content under tests/ is a public test vector: allowed.
        proc = _run_scanner_copy({"tests/test_vectors.py": PLANTED_HEX64})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_scan_text_itself_has_no_exclusion(self) -> None:
        # The exclusion lives only in main()'s exact-path skip; scan_text
        # flags the scanner's own source under ANY path, including its own.
        spec = importlib.util.spec_from_file_location("check_no_secrets", SCANNER)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source = SCANNER.read_text(encoding="utf-8")
        self.assertTrue(module.scan_text(source, SCANNER))
        self.assertTrue(module.scan_text(source, Path("scripts/renamed.py")))
        self.assertTrue(module.scan_text(source, Path("arb_bot/anything.py")))


if __name__ == "__main__":
    unittest.main()
