# GO / NO-GO Report — Arbitrum WETH/USDC Arbitrage (updated 2026-12-31, offline-completion pass)

**Verdict: NO-GO for mainnet execution with real funds.**
**GO for continued simulation + read-only live data collection (operator-supplied RPC).**

Offline engineering is now complete and independently reproduced (see
`TEST_EVIDENCE.md`). What changed: baseline re-verified, Task-2 edge/differential suites (106 tests
including the Part-A integrity suite), Foundry mock suite CI-run, local-EVM
harness 11/11, collector + CI live-smoke genuine (3 observations, blocks
538,497,956 / 538,498,266 / 538,498,615), Anvil fork read-only PASS and
execute-attempt atomic no-edge revert (failure path only — **successful
profitable execution NOT demonstrated**; **live edge NOT demonstrated**).
The cost stack is now complete (dynamic premium, L1 posting fee at observed
basefee, uncertainty uplift). What did **not** change: the executor is
**unaudited**, 72-hour collection has **not started**, and fixture profits
remain synthetic, never evidence.

## Gate criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Profit engine correct (fees, decimals, gas, rounding) | ✅ PASS (offline) | 107 tests green in both stdlib unittest (7 visible skips) and pytest+hypothesis+pycryptodome/eth-abi differential. Known-answer vectors, seeded invariants, fuzz, plus the Task-2 edge suite (premium/gas changes, quote movement, shortfall, invalid decimals/tokens, malformed/stale/duplicate data, 2^200-scale values). Probe fixes: decimals range-checked, duplicate venues rejected, scanner filters unsupported tokens. |
| 2 | Costs conservative, never relaxed to manufacture profit | ✅ PASS | Ceil on everything paid; gas 1.5× safety; 10 bps buffer; $1 floor (configurable convention, not proof of sufficiency); dynamic Aave premium input (live-read at pinned block); L1 posting fee from observed ArbSys basefee; 25% uncertainty uplift on L2+L1. Thin-spread/gas-spike fixtures still correctly rejected. |
| 3 | Profitable on LIVE Arbitrum data after all costs | ❓ UNKNOWN — no edge demonstrated | Three genuine CI observations verify plumbing (quotes/reserves/premium/gas) but show no profitable opportunity under the complete cost stack (Sushi depth ~3 WETH); fork execution attempt reverted atomically (expected no-edge). Quote samples ≠ profit. 72h collection not started. |
| 4 | Contract addresses verified | ✅ PASS (on-chain, 2026-12-31) | Collector + fork verified: WETH/USDC/USDC.e code+decimals (18/6/6); Sushi router factory() == 0xc35DADB6… (dispute resolved, DECISIONS D16); Sushi pair token1 = native USDC; UniV2 getAmountsOut functional on fork; Aave premium 500 ppm read live (5 bps on fork). Runtime fail-closed checks remain every cycle. |
| 5 | Executor contract safe | ⚠️ DRAFT, mock-tested only | Compiles (solc 0.8.26, 7,962 bytes; zero `amountOutMin` rejected on-chain). Local-EVM execution 11/11; Foundry mock suite (27 scenarios incl. boundary trio, lying-router, reentrancy) **CI PASS** (run 53057738867, binary still blocked locally). Slither CI: `unused-return` Mediums fixed; `reentrancy-balance` triaged by design + test; remaining Low/Informational intentional; solhint 0 errors. **No fork execution, no audit.** |
| 6 | Fork/paper execution evidence | ✅ PASS (offline fork) | Anvil pinned block 538,498,290: read-only checks PASS; FORK_EXECUTE=1 cycle reverted atomically (no-edge, expected) with zero residue — callback auth, repayment, slippage, balance-delta and profit-gate behavior verified against real state. **Successful profitable execution: NOT demonstrated** (the only real-state attempt is the no-edge revert above). Internal latest-block fork also PASS (labelled separately). No broadcast. |
| 7 | Keys / fund safety | ✅ BY DESIGN | No signing code (grep + secret-scan clean); read-only RPC only in collector; executor worst case is atomic revert (gas loss). No secrets added to repo/workflows. |
| 8 | Type safety & lint | ✅ PASS | mypy clean (12 files), ruff check+format clean, secret scan clean, solhint 0 errors. |

## Conditions to flip to GO (all required, in order)

1. Operator supplies a read-only Arbitrum RPC URL reachable from their machine
   (`.env` or repo secret for the manual workflow) — approval gate. **DONE 2026-12-31** (repo secret set via operator path; public endpoint, CI-only).
2. On-chain verification recorded: Sushi `router.factory()`, pair token legs
   (native USDC vs USDC.e), Aave `FLASHLOAN_PREMIUM_TOTAL()`, UniV3 pool relationships. **DONE 2026-12-31** (D16; runtime fail-closed checks continue every cycle).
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

## Pre-sampling hardening (this PR)

- Evidence reclassified: verification/connectivity PASS; profitable execution
  NOT demonstrated; live edge NOT demonstrated.
- Fork provenance probe: EXECUTED — `MATCH_SAME_BLOCK` (pin 538,501,934,
  hash equality upstream/Anvil). Anvil's EVM `block.number` is L1-scale on
  Arbitrum forks while timestamps are exact; only block.number-based logic
  remains Anvil-unvalidated (executor deadlines are timestamp-based).
  Pinned ArbSys calls revert on the public endpoint (recorded degradation).
- Complete cost stack (D17) and pinned-block collector with checkpoint +
  coverage (D18).
- 72-hour periodic sampling ACTIVE on main after conditional merge approval
  (merge commit 5f4a395, 2027-01-01T00:28:23Z; manual smoke validated, clock
  pending first valid scheduled observation). Offline merge ≠ deployment
  approval; verdict unchanged NO-GO. L1-fee sourcing: ArbSys getters absent
  in current nitro (revert live); ArbGasInfo estimate diagnostic prepared
  branch-only (D19); until observed, affected blocks are cost-incomplete.

This document will be revised as gates pass.
