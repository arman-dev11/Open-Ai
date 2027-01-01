# DECISIONS.md — defaults and judgement calls

Recorded autonomously per the full-autonomy brief. Each entry: context → decision → why → revisit trigger.

## D1. Network & venues (Phase 0)
- **Decision:** Arbitrum One (42161). Pair WETH/native-USDC. Venues: Uniswap V3 (QuoterV2 +
  SwapRouter02) and SushiSwap V2 (Router + Factory).
- **Why:** Brief default. Both are established, liquid Arbitrum DEXes.
- **Revisit:** Add Balancer/Camelot only after v1 scanner proves value on live data.

## D2. Address sourcing & the SushiSwap router conflict
- **Decision:** Registry stores only addresses confirmed in official docs
  (Uniswap deployments page, Arbitrum Bridge docs, Aave address book via Eco/DeFi-Kit),
  each with source URL. SushiSwap V2 Router `0x1b02dA8C…9506` and Factory `0xc35D…b74C4`
  (Eco docs) are flagged `verify_onchain_before_live` because a secondary source lists a
  different router (`0xf2614A23…c55`). Before any live use, call `router.factory()` on-chain
  and require it to equal the expected Sushi factory.
- **Why:** A wrong router is a total-loss bug; conflicting listings must fail closed.
- **Revisit:** Clear the flag only with an on-chain `factory()` read recorded in PROGRESS.md.

## D3. Native USDC vs USDC.e
- **Decision:** v1 cycles borrow and end in **native USDC** (`0xaf88d065…5831`, 6 dp).
  USDC.e (`0xff970a61…bcc8`) is registered but never silently substituted.
- **Why:** They are distinct tokens/markets; assuming 1:1 fungibility for size is unsafe.
  Pre-live checklist must confirm the Sushi WETH pair's stable leg is native USDC
  (`getPair` + token0/token1 read), else use a USDC.e-specific cycle design.
- **Revisit:** After on-chain pair inspection.

## D4. Language & dependencies
- **Decision:** Python 3.11, **standard library only** at runtime (unittest, urllib, Decimal,
  Fraction). Pure-Python Keccak-256 implemented in-repo and pinned by test vectors.
- **Why:** Sandbox/offline reproducibility; zero supply-chain install risk for the core math.
  The environment here can only reach allowlisted hosts, so live RPC is unavailable in-session.
- **Revisit:** Optional `web3.py` adapter later; core math must not depend on it.

## D5. Money math
- **Decision:** Integer smallest units everywhere. Fees via ppm arithmetic with explicit
  floor (quotes, matching EVM) vs ceil (costs we pay: flash premium, gas) rounding.
  ETH→USDC gas conversion uses exact `Fraction(Decimal)` math, rounded up.
- **Why:** Float error on money is how fake "profit" is born.
- **Revisit:** Never. Floats only for display, outside the engine.

## D6. Uniswap V3 modelling honesty
- **Decision:** Offline fixtures use a `V3SpotApproxPool` (constant-product curve fitted at a
  spot price/depth). It is **not** tick-exact V3 math and is labelled as such everywhere.
  Any live sizing must use QuoterV2 `eth_call` (`arb_bot.rpc.LiveQuoteSource`).
- **Why:** Presenting an approximation as an exact V3 quote would fabricate edge.
- **Revisit:** Implement exact tick math only if live data shows the approximation misleads.

## D7. Conservative default costs (explicit, overridable)
- Aave flash-loan premium default **5 bps (500 ppm, 0.05%)** per Aave V3 docs; governance can
  change it → live code must read `FLASHLOAN_PREMIUM_TOTAL()` from the Pool.
- Gas: 350,000 units for a flash-loan + 2-swap cycle × **1.5× safety multiplier**, priced from
  the snapshot's gas price (fixture default 0.1 gwei). Arbitrum gas is cheap; the multiplier
  absorbs L1-fee variance. Still, fees (DEX + flash) dominate break-even (~0.4%+ round trip).
- Slippage/staleness buffer default **10 bps** subtracted before profit is recognised;
  minimum recognised profit default **$1.00** (1,000,000 USDC smallest units).
- **Why:** Under-costing is the classic self-deception in arb research. Honest completion
  (brief §7) requires a well-supported no-go over an inflated go.
- **Revisit:** Calibrate gas units against a fork simulation (Phase 4 gate).

## D8. Execution design (draft contract)
- **Decision:** Owner-initiated Aave `flashLoanSimple`; callback executes only allowlisted
  router targets with pre-encoded calldata; whole tx reverts unless final balance ≥
  principal + premium + owner-set minimum profit.
- **Why:** Atomicity is the safety property: worst case is gas spent, never principal lost
  mid-cycle. Allowlist prevents arbitrary-call abuse of the executor.
- **Revisit:** Independent audit + fork tests are mandatory before any deployment with funds.

## D9. No credentials / no mainnet in this session
- **Decision:** No private-key handling, no transaction sending, no deployment. Live read-only
  quotes require the operator's own `ARBITRUM_RPC_URL` in `.env` (git-ignored).
- **Why:** Approval gates (brief §6) + sandbox network policy.
- **Revisit:** Only on explicit operator approval with funds at risk acknowledged.

## D10. Executor profit gate uses balance-delta (adversarial-review fix)
- **Context:** First draft required `final >= principal + premium + minProfit` using the
  absolute final balance. If the executor ever held pre-existing `asset` balance, a losing
  trade could still pass the gate (pre-existing funds masking the loss).
- **Decision:** Measure from callback-entry balance (which includes the just-received
  principal): require `final >= startBalance + premium + minProfit`; sweep only
  `final - startBalance - premium`. Pre-existing funds stay put, recoverable via owner-only
  `rescueToken`. Python mirror: `risk.required_final_balance(..., start_balance=...)`.
- **Why:** The gate must measure trading P&L, not custody. Lesson generalised: state your
  accounting identity, then attack it.
- **Revisit:** Never relax; audit must re-verify.

## D11. Fuzz/property testing via hypothesis (optional dev dep)
- **Decision:** Property tests (CP bounds/k-invariant, profit identity) run under hypothesis
  when installed, skip cleanly under stdlib-only. Seeded invariant loops cover the same
  properties without the dependency.
- **Why:** Brief requires fuzz/invariant gates; runtime must stay stdlib-only (D4).
- **Revisit:** If hypothesis properties repeatedly find nothing, keep — cheap insurance.

## D12. Differential-tested custom crypto (keep, but verify against libraries)
- **Decision:** Keep the pure-Python Keccak/ABI codecs (stdlib-only runtime, D4) but gate
  them with differential tests vs pycryptodome/eth-abi (dev extras, pinned). Any future
  divergence fails CI. SHA3/SHAKE are NOT accepted as Keccak oracles (padding differs);
  during debugging they were used only to isolate the permutation, final proof is
  differential vs true Keccak-256 + published vectors/selectors.
- **Revisit:** If differential tests ever flake or the implementation needs speed, replace
  with pycryptodome at runtime and re-pin.

## D13. Foundry suite without forge-std; local EVM harness as sandbox substitute
- **Decision:** Foundry tests use a minimal hand-written cheatcode interface (no forge-std
  dependency). Because the Foundry binary cannot be downloaded in the authoring sandbox
  (release-assets egress blocked, curl exit 35), `contracts/evm-tests/` (ganache+ethers+
  solc-js, Paris opcodes) provides executable local-EVM evidence. The Foundry suite is the
  canonical suite and runs in CI; harness results are reported as local-EVM, never as
  Foundry or fork results.
- **Revisit:** Retire/keep harness based on CI reliability; never let the two diverge in
  scenario coverage without noting it.

## D14. Pragma tightened to ^0.8.26; solhint errors fail, warnings documented
- **Decision:** `pragma solidity ^0.8.26` to match the pinned compiler everywhere
  (foundry.toml, solc-js). Solhint recommended set: errors fail CI, warnings tolerated
  and listed in TEST_EVIDENCE (92 style warnings at adoption).

## D15. Probe-driven validation fixes (negative decimals, duplicate venues, scanner filter)
- **Decision:** Adversarial probes found three Python-side gaps, all fixed + pinned by
  tests: token decimals validated to [0,255] before any 10**decimals math; snapshots
  reject duplicate venue_ids; scanner excludes pools lacking the borrow token instead
  of raising. Principle: untrusted-ish inputs (snapshots, config) fail closed at the
  boundary, scanners degrade to "no opportunity", never to exceptions-as-control-flow
  in the hot path (QuoteError still guards single quotes).

## D16. Sushi router dispute resolved on-chain; QuoterV2 struct corrected from live evidence
- **Decision:** On 2026-12-31 the collector verified on-chain (blocks 538,497,956 and
  538,498,266) that SushiSwap V2 Router `0x1b02dA8Cb0d097eB8D57A175b88c7D8b47997506`.factory()
  == `0xc35DADB65012eC5796536bD9864eD8773aBc74C4` (Eco listing correct; the conflicting
  secondary listing rejected). Runtime verification stays fail-closed every cycle
  regardless (D2). Same live campaign corrected the QuoterV2 encoding to the deployed
  struct `(tokenIn, tokenOut, amountIn, fee, sqrtPriceLimitX96)` (selector c6a5026a) in
  both Python and ForkArb — prior V1/recipient-inserted forms reverted on every pool.
- **Revisit:** If factory() ever mismatches, collector records raw-only and refuses
  derived Sushi snapshots (existing designed path).

## D17. Complete Arbitrum cost stack (this PR, 2026-12-31)
- **Decision:** `evaluate_cycle` charges dynamic Aave premium (`premium_ppm`
  input; collector reads it live at the pinned block) + both swap fees/impact +
  slippage buffer + L2 gas (repayment/withdrawal included in the estimate) +
  L1 data/posting fee (`l1_fee_in_token`: (calldata_bytes×16 + 1400) gas ×
  observed ArbSys `getL1BaseFee()`, converted at the ETH price, ceiling) +
  25% uncertainty uplift on (L2+L1). Total-cost-as-`gasUsed × 0.02 gwei` alone
  is rejected (omits L1 + uncertainty). The $1 floor remains a configurable
  convention, not evidence of sufficiency.

## D18. Pinned-block collector + hash-decided fork provenance (this PR, 2026-12-31)
- **Decision:** One pinned block per collector cycle; every dependent read at
  that block; stale pins (>120s) keep raw data, skip derived snapshots;
  checkpoint counters + `--report` coverage (blocked-by-error, >2×-median
  gaps). Fork provenance is decided by block-hash equality between the
  upstream header at the pin and Anvil's forked latest header, with ArbSys
  `getL1BlockNumber()` explaining renumbering; different hash = wrong block =
  CI failure (exit 3). Captured verdict 2026-12-31 (run 53059729318):
  `MATCH_SAME_BLOCK` at pin 538,501,934 — Anvil JSON-RPC pins correctly;
  its EVM `block.number` is L1-scale (26,753,731) with exact timestamps, so
  only block.number-based logic is Anvil-unvalidated. Pinned ArbSys calls
  revert on the public endpoint (recorded degraded, never substituted).
  72-hour sampling is periodic sampling inside a window
  whose clock starts at the first valid scheduled observation; the prepared
  workflow schedules only from the default branch (merge = separate gate,
  not deployment approval).

## D19. ArbSys L1 getters are gone in current nitro; ArbGasInfo estimate is the maintained path (2027-01-01)
- **Evidence:** OffchainLabs/nitro master `arbsys.rs` IArbSys dispatch has no
  getL1BaseFee/getL1BlockNumber (unknown selector = burn-all-gas revert),
  matching live endpoint reverts at pin. ArbGasInfo (0x6c)
  `getL1BaseFeeEstimate()` reads ArbOS L1-pricing state (estimate, lags).
- **Decision:** collector records pinned ArbGasInfo estimate (raw-only) and a
  latest-block labelled diagnostic; NEVER substitutes latest into pinned
  profit. Blocks with neither ArbSys nor pinned estimate are
  cost-incomplete and their candidates cannot support GO (enforced in
  `scripts/report_window.py`). Estimate-based L1 fees, if ever used in
  profit, must stay behind the uncertainty uplift and be labelled.
- **Merge discipline:** PR #2 merged under conditional approval (merge commit
  5f4a395); scheduled collector frozen at 4c8900a. This diagnostic change is
  branch-only until a separate merge approval; it is additive/raw-only, so
  pinned fields stay comparable across the change.
