# RISKS.md — unresolved risks (honest list; mitigations noted, none hidden)

## Contract risks (AtomicArbExecutor — DRAFT, unaudited)

- **R1 No independent audit.** Design review + mock tests only. Deployment with
  funds before audit + fork tests remains prohibited by our own gate.
- **R2 V2-router legs only.** Uniswap V3 SwapRouter02 is not supported by the
  executor's interface; a V3 adapter is future work and new attack surface.
- **R3 Owner trust.** Owner can allowlist routers, pause, rescue funds, and is the
  only initiator. A compromised owner key can lose funds held by / routed through
  the contract. No multisig/timelock in v1. Owner must be a multisig in production.
- **R4 External-call surface.** Executor calls allowlisted routers and the Aave
  Pool with token approvals. A malicious/buggy allowlisted router could misuse
  approvals (bounded to amounts approved in-flight + atomic revert). Allowlist
  changes are owner-gated but unaudited-by-design. Mitigations beyond the atomic
  profit gate: zero `amountOutMin` rejected on-chain, router-returned amounts
  verified, lying-router modes covered in Foundry tests. Residual trust in
  allowlisted routers remains (owner must vet + multisig, see R3).
- **R5 Mock ≠ fork ≠ mainnet.** MockPool mints flash loans (no real liquidity
  limits); MockRouter uses fixed rates (no AMM curve). Passing mock tests says
  nothing about live pool behaviour, fee-on-transfer tokens, rebasing tokens, or
  Arbitrum precompile/gas quirks. Fork tests are prepared but NOT RUN.
- **R6 Solhint style warnings (92)** are mostly NatSpec/gas-style; reviewed, no
  security-rule errors. Slither (CI) final set: Low/Informational intentional
  patterns + 2 High/Medium `reentrancy-balance` notes on `_executeSwaps`,
  triaged as by-design (internal-only, pool-authenticated callback, lock held
  across the flash-loan call) and covered by the reentrant-router mock test.
  Triage is reasoning + mock evidence, not an audit — see TEST_EVIDENCE.md.

## Calculation / market risks

- **R7 No live edge evidence.** Break-even spread ≈ 0.4–0.7%+ (fees ×2 + flash
  premium + buffer). Whether residual mispricing survives competition at our
  latency is unknown until live collection runs. Fixture profits are synthetic.
- **R8 Python model ≠ EVM arithmetic.** Python ints are unbounded; EVM uint256
  overflow reverts. Scanner sizes are fractions of reserves so EVM overflow is
  implausible for quotable sizes, but the model itself never emulates overflow.
  Executor-side, Solidity 0.8 checked arithmetic reverts on overflow (safe).
- **R9 V3 approximation.** Offline V3 modelling is a spot-fitted constant-product
  curve, NOT tick-exact. Live sizing must use QuoterV2. Divergence grows with size.
- **R10 Gas model uncalibrated.** 350k units × 1.5 safety is a budget, not a
  measurement. Arbitrum L1-fee spikes or sequencer congestion could exceed it;
  the min-profit floor absorbs small errors, not regime changes.
- **R11 Flash premium governance.** Aave can change the 5 bps default; live code
  reads it on-chain (`FLASHLOAN_PREMIUM_TOTAL`) — collector records it; never
  trust the constant live.
- **R12 USDC vs USDC.e.** Mixing native USDC and bridged USDC.e would silently
  break cycles. Collector refuses derived snapshots unless the Sushi pair legs
  are exactly WETH/native-USDC; registry flags remain until verified live.

## Dependency / supply-chain risks

- **R13 Pure-Python Keccak** is unusual. Mitigated by differential tests vs
  pycryptodome + published vectors + SHA3/SHAKE oracle checks during debugging,
  and the RC constants are now generated (a transcription typo previously shipped
  and was caught by vectors). Still: prefer the library in production contexts.
- **R14 Toolchain egress gaps.** Foundry and native-solc/Slither binaries cannot
  be downloaded in this sandbox (GitHub release-assets blocked); sandbox-direct
  Arbitrum RPC is TLS-blocked. Live verification therefore runs in CI: the agent's
  `gh secret set` was denied (403 public-key fetch — integration lacks secrets
  write scope), the operator set `ARBITRUM_RPC_URL` (public endpoint), and the
  `live-smoke` job now collects genuine observations + Anvil pinned-fork results
  (see TEST_EVIDENCE). Residual: every push now spends public-endpoint RPC budget
  (collector + 3 fork executions); rate-limiting by the public endpoint remains
  possible and would surface as blocked observations, never silent passes.
  be downloaded in this sandbox (GitHub release-assets blocked). Mitigated by CI
  execution + solc-js/ganache harness; residual risk is CI/local divergence
  until the Foundry CI job result is inspected on the PR. **Live-data egress is
  doubly blocked:** sandbox TLS to Arbitrum RPC fails, and the
  `ARBITRUM_RPC_URL` repo secret is *not set* (CI presence-oracle proven,
  run 53053907129); manual `live-checks` dispatch is 404 until this branch's
  workflow exists on `main`. Until an operator sets a read-only secret, every
  live/fork gate stays NOT RUN by construction. *(Superseded 2026-12-31: the
  secret was later set via the operator path; genuine CI observations and fork
  steps ran — see TEST_EVIDENCE Part B/C. The 404-until-on-main note still
  applies to manual dispatch and to `schedule`.)*
- **R15 Pinned-but-young versions.** `requirements-dev.txt` and
  `contracts/package-lock.json` pin exact versions as installed from the sandbox
  index on 2026-12-31. CI verifies them on GitHub runners; any drift there is a
  finding to fix, not ignore.
- **R16 ganache/ethers are test-only.** The evm-tests harness must never be used
  to interact with mainnet; it is a local simulator with Paris-opcode bytecode.

## Operational risks

- **R17 RPC trust.** A malicious/compromised RPC can lie about quotes/reserves.
  Derived snapshots are only as good as the endpoint; cross-check critical reads
  (factory/pair/premium) and require fork-simulation agreement before any GO.
- **R18 MEV/competition.** Even a real spread can vanish between quote and
  inclusion. The executor's atomic revert bounds loss to gas; it cannot create edge.
- **R19 Stale-data decisions.** Snapshot `is_stale` + risk-gate age checks exist,
  but a future live runner must actually wire `now - timestamp` checks on every
  cycle; the collector records timestamps/block numbers to make that possible.
- **R20 Anvil block-number semantics — RESOLVED by capture (2026-12-31,
  run 53059729318):** verdict `MATCH_SAME_BLOCK` (pin 538,501,934; upstream vs
  Anvil header hash equality). Anvil's EVM `NUMBER` opcode returns an
  L1-scale number (26,753,731) on Arbitrum forks while `block.timestamp` is
  exact (1798762017). Residual: `block.number`-dependent logic is
  Anvil-unvalidated (executor deadlines are timestamp-based ⇒ validated).
  Related: pinned ArbSys `getL1BaseFee()`/`getL1BlockNumber()` revert on the
  public endpoint — L1 cost inputs recorded degraded (null + error), never
  latest-substituted. Cross-block quote mixing (phantom spreads) is mitigated
  collector-side by pinned-block reads + stale-pin raw-only rejection (D18).
