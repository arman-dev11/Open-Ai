# TOOLS.md — toolchain inventory (what we rely on, and its limits here)

## Python (3.11, runtime stdlib-only)

| Tool | Version (pinned) | Purpose | Notes |
|---|---|---|---|
| unittest (stdlib) | 3.11 | Default test runner | Works with zero installs; hypothesis/differential tests skip visibly |
| pytest | 9.2.0 | CI/dev runner | `requirements-dev.txt` |
| hypothesis | 6.179.0 | Property/fuzz invariants | Optional at runtime (skips cleanly) |
| ruff | 0.17.8 | Lint + format | `ruff check` / `ruff format --check` in CI |
| mypy | 2.5.0 | Type checking | `mypy arb_bot --ignore-missing-imports` |
| pycryptodome | 4.8.1 | Keccak-256 differential oracle (tests only) | True Keccak padding, unlike SHA3 |
| eth-abi | 6.0.0 | ABI differential oracle (tests only) | Encoding/decoding comparisons |

## Solidity / EVM

| Tool | Version | Purpose | Sandbox status |
|---|---|---|---|
| solc-js | 0.8.26 (exact, npm) | Compile executor + mocks + tests | ✅ Works (npm registry reachable); lockfile committed |
| Foundry (forge) | stable (CI) | Canonical contract test suite | ❌ Binary download blocked locally: GitHub 302 → `objects.githubusercontent.com`, curl exit 35. CI installs via `foundry-rs/foundry-toolchain` |
| ganache + ethers | 7.9.2 / 6.13.4 (exact, npm devDeps) | Local EVM execution harness (`contracts/evm-tests`) | ✅ 11/11 PASS. Paris-opcode compile (ganache rejects Cancun PUSH0) |
| solhint | 6.2.5 (exact, npm devDep) | Lint | ✅ 0 errors, 92 style warnings (`.solhint.json`) |
| Slither | 0.11.6 (CI pip) | Static analysis | ❌ Locally blocked: needs native solc (`--combined-json` absent in solc-js) or forge. CI job runs it via Foundry framework |

## Ethereum libraries referenced by the design (not executed locally)

- Uniswap V3 QuoterV2 / SwapRouter02, SushiSwap V2 Router, Aave V3 Pool —
  addresses in `arb_bot/addresses.py` with sources; Sushi/Aave flagged
  verify-on-chain before any live reliance.

## Explicitly NOT used

- No private-key tooling, no signing libraries in runtime code.
- No Hardhat (would need compiler downloads from non-allowlisted hosts here).
- No forge-std (custom minimal cheatcode interface keeps supply chain small;
  revisit if the suite grows).
