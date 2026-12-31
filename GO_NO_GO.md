# GO / NO-GO Report — Arbitrum WETH/USDC Arbitrage (updated 2026-12-31, offline-completion pass)

**Verdict: NO-GO for mainnet execution with real funds.**
**GO for continued simulation + read-only live data collection (operator-supplied RPC).**

Offline engineering is now complete and independently reproduced (see
`TEST_EVIDENCE.md`). What changed this session: baseline re-verified from clean
state, Task-2 edge/differential suites added (87 tests), Foundry mock suite
authored (CI-run; binary blocked locally), local-EVM harness executed 11/11,
collector built and attempted (**blocked**: TLS EOF to arb1.arbitrum.io, recorded),
CI added. What did **not** change: there are still **zero genuine live Arbitrum
observations**, fork tests have **NOT RUN**, and the executor is **unaudited**.
Fixture profits remain synthetic and are never evidence.

## Gate criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Profit engine correct (fees, decimals, gas, rounding) | ✅ PASS (offline) | 87 tests green in both stdlib unittest (7 visible skips) and pytest+hypothesis+pycryptodome/eth-abi differential. Known-answer vectors, seeded invariants, fuzz, plus the Task-2 edge suite (premium/gas changes, quote movement, shortfall, invalid decimals/tokens, malformed/stale/duplicate data, 2^200-scale values). Probe fixes: decimals range-checked, duplicate venues rejected, scanner filters unsupported tokens. |
| 2 | Costs conservative, never relaxed to manufacture profit | ✅ PASS | Ceil on everything paid; gas 1.5× safety; 10 bps buffer; $1 floor; live premium must be read on-chain. Thin-spread and gas-spike fixtures still correctly rejected. |
| 3 | Profitable on LIVE Arbitrum data after all costs | ❓ UNKNOWN — no edge demonstrated | Two genuine CI observations (blocks 538,497,956 / 538,498,266) verify plumbing (quotes/reserves/premium/gas) but show no profitable opportunity; fork execution attempt reverted atomically (expected no-edge). Quote samples ≠ profit. 72h collection not started. |
| 4 | Contract addresses verified | ✅ PASS (on-chain, 2026-12-31) | Collector + fork verified: WETH/USDC/USDC.e code+decimals (18/6/6); Sushi router factory() == 0xc35DADB6… (dispute resolved, DECISIONS D16); Sushi pair token1 = native USDC; UniV2 getAmountsOut functional on fork; Aave premium 500 ppm read live (5 bps on fork). Runtime fail-closed checks remain every cycle. |
| 5 | Executor contract safe | ⚠️ DRAFT, mock-tested only | Compiles (solc 0.8.26, 7,962 bytes; zero `amountOutMin` rejected on-chain). Local-EVM execution 11/11; Foundry mock suite (27 scenarios incl. boundary trio, lying-router, reentrancy) **CI PASS** (run 53057738867, binary still blocked locally). Slither CI: `unused-return` Mediums fixed; `reentrancy-balance` triaged by design + test; remaining Low/Informational intentional; solhint 0 errors. **No fork execution, no audit.** |
| 6 | Fork/paper execution evidence | ✅ PASS (offline fork) | Anvil pinned block 538,498,290: read-only checks PASS; FORK_EXECUTE=1 cycle reverted atomically (no-edge, expected) with zero residue — callback auth, repayment, slippage, balance-delta and profit-gate behavior verified against real state. Internal latest-block fork also PASS (labelled separately). No broadcast. |
| 7 | Keys / fund safety | ✅ BY DESIGN | No signing code (grep + secret-scan clean); read-only RPC only in collector; executor worst case is atomic revert (gas loss). No secrets added to repo/workflows. |
| 8 | Type safety & lint | ✅ PASS | mypy clean (12 files), ruff check+format clean, secret scan clean, solhint 0 errors. |

## Conditions to flip to GO (all required, in order)

1. Operator supplies a read-only Arbitrum RPC URL reachable from their machine
   (`.env` or repo secret for the manual workflow) — approval gate.
2. On-chain verification recorded: Sushi `router.factory()`, pair token legs
   (native USDC vs USDC.e), Aave `FLASHLOAN_PREMIUM_TOTAL()`, UniV3 pool relationships.
3. ≥72h of genuine `live` snapshots replayed through the backtester; conservative
   net-positive opportunities must exist. If none: honest NO-GO stands — do not
   relax assumptions to flip it.
4. Fork tests actually run (pinned block recorded) incl. atomic execution attempt;
   calibrate gas from traces; Foundry + Slither CI jobs green and reviewed.
5. Independent security review/audit of the executor.
6. Only then: deployment/funding decision = explicit operator approval gate.

## Economics reality check (unchanged)

Break-even spread ≈ DEX fees (0.05% V3 … 0.3% V2) × 2 legs + flash premium 0.05%
+ gas/size + buffer. Arbitrum gas is cheap; the binding constraint is fee spread
vs competing arbitrageurs and size capped by depth. Only step 3 can answer whether
residual mispricing ≥ ~0.4–0.7% regularly survives.
