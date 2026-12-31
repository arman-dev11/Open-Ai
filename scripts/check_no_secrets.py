"""Fail if likely secrets are present in tracked files.

Scans git-tracked text files for: private-key assignments/blocks, long key-like
hex strings in runtime code (test vectors under tests/ are allowlisted by path),
RPC URLs embedding API keys, cloud key patterns. Docs may quote public test
vectors (keccak hashes) — those live under tests/ or in *.md and are not flagged
for the 64-hex rule, but private-key/RPC-key patterns are flagged everywhere.

Usage: python3 scripts/check_no_secrets.py [--self-test]
Exit 0 = clean, 1 = findings (printed as path:line:rule, never the secret itself
beyond a redacted prefix).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("private-key-block", re.compile(r"BEGIN[ A-Z]*PRIVATE KEY")),
    (
        "private-key-assignment",
        re.compile(
            r"(?i)(private[_-]?key|secret[_-]?key|mnemonic|seed[_-]?phrase)\s*[:=]\s*['\"][^'\"]{8,}['\"]"
        ),
    ),
    (
        "rpc-url-with-key",
        re.compile(
            r"https?://[^\s'\"]*(alchemy\.com|infura\.io|quicknode)[^\s'\"]{0,40}/[A-Za-z0-9_\-]{16,}"
        ),
    ),
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("openai-style-key", re.compile(r"sk-[A-Za-z0-9_\-]{20,}")),
]
HEX64 = re.compile(r"\b0x[0-9a-fA-F]{64}\b")
HEX64_BARE = re.compile(r"\b[0-9a-fA-F]{64}\b")
TEXT_SUFFIXES = {".py", ".sol", ".js", ".json", ".toml", ".md", ".yml", ".yaml", ".txt", ".example", ""}


def tracked_files(root: Path) -> list[Path]:
    out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        return [
            p
            for p in root.rglob("*")
            if p.is_file() and ".git" not in p.parts and "node_modules" not in p.parts
        ]
    return [root / line for line in out.stdout.splitlines() if line.strip()]


def scan_text(text: str, path: Path) -> list[tuple[str, int]]:
    findings: list[tuple[str, int]] = []
    lines = text.splitlines()
    in_tests = "tests" in path.parts
    for idx, line in enumerate(lines, start=1):
        for rule, pattern in RULES:
            if pattern.search(line):
                findings.append((rule, idx))
        if not in_tests and path.suffix not in (".md",):
            # 64-hex secrets only count outside tests/docs (keccak test vectors
            # and documented hashes are public constants, not credentials).
            # Bare 64-hex additionally needs key-like context on the line, so
            # public hash constants quoted in docstrings are not flagged.
            if HEX64.search(line):
                findings.append(("hex64-0x-secret-candidate", idx))
            elif HEX64_BARE.search(line) and re.search(r"(?i)key|secret|token|auth|credential", line):
                findings.append(("hex64-bare-secret-candidate", idx))
    return findings


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--self-test" in argv:
        cases = [
            ("PRIVATE_KEY = 'abcd1234efgh5678'\n", Path("x.py"), True),
            ("data = 'hello world'\n", Path("x.py"), False),
            # test vector under tests/ must not trip hex64 rule:
            ("h='0x" + "ab" * 32 + "'\n", Path("tests/test_x.py"), False),
            ("h='0x" + "ab" * 32 + "'\n", Path("arb_bot/x.py"), True),
        ]
        for text, path, expect_hit in cases:
            got = scan_text(text, path)
            assert bool(got) == expect_hit, (text, path, got)
        print("self-test OK")
        return 0

    root = Path(__file__).resolve().parents[1]
    findings = 0
    # This scanner necessarily contains secret-pattern strings (and a synthetic
    # self-test fixture); excluding itself is not a blind spot for other files.
    self_path = Path(__file__).resolve()
    for path in tracked_files(root):
        if path.resolve() == self_path:
            continue
        if path.suffix not in TEXT_SUFFIXES and path.name not in (".env.example",):
            continue
        if "node_modules" in path.parts or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for rule, line_no in scan_text(text, path):
            rel = path.relative_to(root) if path.is_relative_to(root) else path
            print(f"{rel}:{line_no}: {rule} (value redacted)")
            findings += 1
    if findings:
        print(f"FAIL: {findings} potential secret finding(s)")
        return 1
    print("secret scan clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
