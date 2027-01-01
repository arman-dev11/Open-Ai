# TEST_EVIDENCE.md — commands actually executed, outcomes, limitations

All runs in the Arena sandbox on 2026-12-31 (system date), Debian 12, Python 3.11.2,
Node v22.22.3. Dev venv: `/tmp/lintvenv` (pytest/hypothesis/ruff/mypy/pycryptodome/
eth-abi/slither/pyyaml per `requirements-dev.txt` + CI pins). Re-running the commands
below from a clean checkout should reproduce these results (allow for timing).

## Baseline reproduction (Task 1) — matched prior report exactly

| Command | Outcome |
|---|---|
| `python3 -m unittest discover -s tests` | 52 ran, OK (2 skipped: hypothesis absent in stdlib env) |
| `pytest tests -q` | 52 passed |
| `ruff check arb_bot tests scripts` | All checks passed |
| `mypy arb_bot --ignore-missing-imports` | Success, 12 files |
| `cd contracts && node compile.js` | solc 0.8.26, 7,629 bytes at baseline (7,884 after Slither fix; 7,962 after zero-min guard), 0 errors |
| `python3 -m arb_bot backtest --fixtures fixtures/snapshots.jsonl` | 1/3 profitable (synthetic fixture, by design) |

Gaps found vs prior docs and fixed this session: missing STATUS/RISKS/PROJECT_PLAN/
TOOLS docs (created); `contracts/package.json`+lock were git-ignored (now tracked,
solc pinned exact 0.8.26); no Python lockfile (added `requirements-dev.txt`); no CI (added).

## Python gates after changes (Tasks 2, 4, 6)

| Command | Outcome |
|---|---|
| `python3 -m unittest discover -s tests` | **87 ran, OK (skipped=7)** — skips = 2 hypothesis + 5 differential (extras absent in stdlib env; visible, justified). See Part A.4 matrix |
| `pytest tests -q` (venv) | **87 passed, 4 subtests passed** (incl. hypothesis fuzz + pycryptodome/eth-abi differential + scanner planted-secret subTests) |
| `ruff check arb_bot tests scripts` | All checks passed (after fixing C408 literal; BLE001 in collector carries an explanatory noqa: any failure must be recorded, not swallowed) |
| `ruff format arb_bot tests scripts` | Applied; tests re-verified after formatting |
| `mypy arb_bot --ignore-missing-imports` | Success, 12 files |
| `python3 scripts/check_no_secrets.py --self-test` | OK (4 cases incl. tests/-allowlisted hash vectors) |
| `python3 scripts/check_no_secrets.py` | secret scan clean (tracked files) |

New tests this session: `tests/test_edge_cases.py` (18: zero/negative borrow &
decimals, empty/tiny liquidity, premium 0/5/9bps→2% monotonic + hike-kills-trade,
gas ×100 scaling + spike kills, quote movement observe→execute, slippage buffer
10→500bps kills profit, repayment shortfall, unsupported token → `[]`, duplicate
venue rejected, malformed JSONL rejected, stale/future snapshot detection,
2^200-reserve quotes, 2^255 borrow → QuoteError). Probes before fixes showed:
negative decimals crashed with float `AttributeError`; duplicate venues accepted;
both fixed in `profit.py`/`snapshots.py`/`scanner.py` and pinned by tests.

Differential results: Keccak vs pycryptodome identical on seeded-random inputs of
lengths 0,1,31,32,63,64,100,135,136,137,200,271,272,500,1000 and 8 selectors;
ABI encodings byte-identical vs eth-abi for `getAmountsOut` and
`quoteExactInputSingle`; decoders match eth-abi-encoded returns.

## Solidity gates

| Command | Outcome |
|---|---|
| `node` solc-js standard-JSON compile of executor+mocks+tests (multi-file) | 0 errors (after fixing: HEVM address length, ATTACKER checksum, UniV2 router EIP-55 checksum — confirmed against our checker + solc) |
| `cd contracts && npm ci && npm run compile` | solc 0.8.26, 7,962 bytes after zero-min guard |
| `cd contracts && npm run lint:sol` (solhint 6.2.5) | **0 errors, 92 warnings** (NatSpec/gas-style; 1 error fixed by tightening pragma to ^0.8.26). No security-rule errors (no tx.origin, no suicide, no shadowing hits) |
| `cd contracts && npm run test:evm` (ganache+ethers local EVM) | **11 passed, 0 failed**: profit success + pool repayment, unprofitable revert, $5M pre-existing-balance masking revert (+intact after), non-owner revert, deadline revert, malformed returndata revert, zero-output router revert, 5% premium revert. Paris-opcode compile (ganache rejects Cancun PUSH0) |
| `forge test` (local) | **NOT RUN — Foundry binary unavailable in sandbox** (below) |
| `forge test` (CI) | **PASS** — PR run 53057738867 `foundry` job (build + 27-scenario mock suite incl. fuzz, exact profit-boundary trio, lying-router modes, reentrant-router test; fork test early-returned without RPC secret = NOT RUN). Earlier failures were test-design issues, fixed + re-verified (Part A below) |
| `slither` (local) | **NOT RUN to completion locally** — needs forge (blocked) or native solc `--combined-json` (absent in solc-js; exact errors in the toolchain block above) |
| `slither` (CI) | Job PASS (run 53057738867); final annotation set (locations via API, re-fetched): `low-level-calls` Informational @rescueEther (owner-only + nonReentrant — intentional); `timestamp` Low @executeOperation (deadline semantics — intentional); `reentrancy-events` Low (event ordering only, no state depends on it); `reentrancy-balance` High/Medium x2 @_executeSwaps — **triaged by design + test**: `_executeSwaps` is internal-only, reachable solely via the pool-authenticated callback (`msg.sender==pool`, `initiator==this`); routers are owner-allowlisted; `_locked` is held by `executeArbitrage` across `flashLoanSimple→callback` (hence the callback itself carries no `nonReentrant` — it would self-revert; rationale now in NatSpec); new `test_ReentrantRouterCannotSpoofOrNest` proves a hostile router's callback-spoof/nested-execute/nested-rescue attempts all fail mid-swap while the atomic profit gate still settles the honest path. Earlier `unused-return` x2 (Medium/Medium) were **FIXED** in-contract (verify router amounts ≥ mins; harness 11/11) and no longer appear. Residual: allowlisted-router trust (RISKS R4) + unaudited draft — findings documented, never silently suppressed |
| Fork tests (`ForkArb.t.sol`) | **NOT RUN** — no reachable RPC (below). Prepared, compiles, gated |

### Exact toolchain blockage evidence (local)

```
$ curl -sL https://github.com/foundry-rs/foundry/releases/download/stable/foundry_stable_linux_amd64.tar.gz
→ HTTP 302 to objects.githubusercontent.com/... then curl exit 35 (SSL connect error; egress blocked)

$ slither AtomicArbExecutor.sol --compile-force-framework solc --solc <solc-js shim>
→ InvalidCompilation: unknown option '--combined-json'   (solc-js CLI lacks native-s binary flags)
$ slither ... (foundry framework)
→ FileNotFoundError: 'forge'  (binary unavailable, see above)
```

## Live checks (Task 4) — attempted, blocked, recorded

```
$ python3 scripts/collect_live.py --once        # ARBITRUM_RPC_URL unset → default public endpoint
collector target: https://arb1.arbitrum.io (credentials redacted)
[1/1] status=blocked
BLOCKED: RpcError: transport failed for eth_chainId: <urlopen error TLS/SSL connection has been closed (EOF) (_ssl.c:992)>
exit code 2
```

Recorded verbatim in `data/raw_observations.jsonl` (git-ignored). **Zero genuine live
observations exist.** The 72-hour collection period has not started. Collector
happy/blocked paths are unit-tested offline (`tests/test_collector.py`, fake transport).

## Fork tests (Task 5) — NOT RUN

No compatible RPC reachable from this sandbox; Foundry binary also unavailable
locally. `contracts/test/ForkArb.t.sol` compiles and is gated on
`ARBITRUM_RPC_URL` (+ optional `FORK_EXECUTE=1` for a local-fork atomic attempt;
nothing is ever broadcast). CI `live-checks` workflow fails visibly without the
secret. Local mock/ganache results above must not be reported as fork results.


## Test-integrity review (Part A, 2026-12-31) — CI fixes re-examined

### A.1 Foundry amount bound: original counterexample + exact boundary

Original CI failure: fuzz inputs from $1 asserted successful execution, but at the mock
spread (3000→3060, ~1.95% net of the 5bps premium) a $1 loan profits ~$0.0195 and a $10
loan $0.194999 — neither can clear the executor's $1 `minProfit` gate. **The input was
genuinely valid; the property precondition was wrong, and the executor behaved
correctly** (revert = no principal loss). The first fix ($100k lower bound) would have
concealed the entire sub-$100k regime, so it was replaced: the fuzz precondition is now
actual mock profit (`_mockProfit(amount) >= MIN_PROFIT`, mirroring MockRouter/MockPool
floor math) with amounts fuzzed from $1 to $1M. Pinned regressions in
`AtomicArbExecutor.t.sol`:

| Test | Amount | Mock profit | Expected |
|---|---|---|---|
| `test_OriginalFuzzCounterexampleReverts` | 10,000,000 ($10) | 194,999 | reverts `unprofitable: reverting` |
| `test_BoundaryBelowMinProfitReverts` | 51,282,050 | 999,999 = MIN−1 | reverts |
| `test_BoundaryAtMinProfitSucceeds` | 51,282,051 | 1,000,000 = MIN | succeeds, sweeps exactly MIN |
| `test_BoundaryAboveMinProfitSucceeds` | 51,282,101 | 1,000,001 = MIN+1 | succeeds, sweeps exactly MIN+1 |
| `test_SmallLoanAboveGateSucceeds` | $100 | 1,949,999 | succeeds |

Coverage retained across regimes: below-gate small ($1–$51.28), boundary/small
($51.28–$100), default $10k, fuzz to $1M.

### A.2 Router amountOutMin: isolation vs protection

Near-zero mins now appear **only** as `1` (minimal positive) in the two gate-isolation
tests (`test_UnprofitableExecutionReverts`, `test_PreExistingBalanceCannotMaskLoss`),
whose purpose is to let the router succeed so the executor's own gate is the reverting
layer. Zero appears only in `test_ZeroAmountOutMinRejected`. Production hardening:
`executeArbitrage` now reverts `"zero amountOutMin"` unless both mins are > 0 — even the
owner (the only caller) cannot silently disable slippage protection. Independent
protection evidence retained/added: `test_SlippageFailureReverts` (router-side
enforcement), MockRouter mode 4 (lying router returns success with honest amounts below
`amountOutMin`, no enforcement) → `test_LyingRouterBelowMinimumRejectedLeg1/Leg2` revert
`"leg1/leg2 output below minimum"` via the executor's returned-amount checks; mode 5
(false report, transfers 0) → `test_LyingRouterFalseReportRejected` reverts
`"no mid balance after leg 1"`. Off-chain, the Python profit engine applies a slippage
buffer (default 10 bps, `arb_bot/profit.py`) before any opportunity passes the risk gate.

### A.3 Secret-scanner exclusion scope

The exclusion in `scripts/check_no_secrets.py:main` is a single exact resolved-path
comparison (`path.resolve() == self_path`); `scan_text` itself excludes nothing (proven
by test). New `tests/test_secret_scan.py` (5 tests) runs the scanner inside synthetic
foreign repos: clean alone; planted assignment detected in `arb_bot/config.py`,
`scripts/deploy_helper.py` (sibling script — no directory exclusion), `deploy.py`,
`notes.txt`; an identical scanner copy under `scripts/scanner_copy.py` **is flagged**
(path-exact, not content/name-based); RPC-URL and hex64 rules fire by path (tests/
allowlisted for hash vectors). Planted strings are assembled dynamically so the test
file itself passes the CI scan (verified clean on tracked files).

### A.4 Test matrix reconciliation (84 collected)

| Environment | Command | Ran | Skipped (visible) | Passed |
|---|---|---|---|---|
| stdlib (system python3, no extras) | `python3 -m unittest discover -s tests` | 87 | 7 = 2 hypothesis (`test_fuzz_invariants`) + 5 differential (`test_differential_keccak_abi`: pycryptodome/eth-abi absent) | 80 run OK |
| venv / CI python job (extras installed) | `pytest tests -q` | 87 (+4 subtests) | 0 | 87 passed |

Per-file pytest counts: collector 4, differential 5, edge_cases 18, fuzz 2,
keccak_addresses 12, profit_scanner 17, rpc_snapshots 13, secret_scan 5, units_amm 11.
The CI python job installs `requirements-dev.txt` **before** both its unittest and
pytest steps, so the prestigious-environment skips do not occur in primary CI
(run 53053907129 python job PASS). Full offline suite re-run locally for Part A:
unittest 87 OK (skipped=7), pytest 87 passed, ruff/mypy clean, ganache harness 11/11,
solc-js multi-file compile 0 errors.

## Live verification campaign (Part B/C/D, 2026-12-31) — genuine, via CI + public endpoint

Chronology (all exact errors preserved; sandbox direct RPC remains TLS-blocked, so the
GitHub runner performed the live calls against the user-authorized public endpoint):

1. **Secret creation by agent FAILED** (403): `gh secret set ARBITRUM_RPC_URL` →
   `failed to fetch public key: HTTP 403: Resource not accessible by integration
   (.../actions/secrets/public-key)`, exit 1. No bypass attempted. The secret is
   nonetheless **SET** now (CI presence oracle flipped to `rpc-secret-present`) —
   i.e. it was set outside the agent's attempted path, presumably by the operator.
   Value never printed/read back anywhere; workflows were inspected first (env-only
   mapping, presence checks, collector URL redaction — no logging of the value).
2. **First genuine collector run reached the endpoint but HTTP 403** on `eth_chainId`
   (urllib default User-Agent rejected). Fixed: explicit honest UA + Accept header
   in `arb_bot/rpc.py` (and pin probe), regression-tested.
3. **Next revert pinpointed by enriched errors** (`eth_call(to, selector)` context):
   first the disputed-router path (now fail-closed `verify=false` on revert), then
   QuoterV2. Two wrong encodings were eliminated live: V1 selector `f7729d43`, then a
   recipient-inserted 6-word struct `505980ab`. Correct deployed struct verified from
   Uniswap `IQuoterV2` source: `(tokenIn, tokenOut, amountIn, fee, sqrtPriceLimitX96)`,
   selector `c6a5026a`. Diagnostic probes confirmed pools/liquidity beforehand
   (native500 pool `0xc6962004…`, liquidity 918,121,530,386,764,061; bridged pools also
   exist with liquidity; QuoterV2 code 8,273 bytes at the docs-confirmed address).
   One diagnostic anomaly remains unexplained and unused: `quoteExactInput(bytes)`
   returned `invalid opcode: INVALID` — the struct path (used everywhere) works.

### Genuine observations (3 collector cycles; annotations are the visible record,
full raw+snapshot uploaded as CI artifact `live-evidence-<run_id>` per run)

| Run | Block | ts | gas_price_wei | chain | Sushi verified | Aave premium | Decimals |
|---|---|---|---|---|---|---|---|
| 53057558936 | 538,497,956 | 1798760831 | 20,000,000 | 42161 ✓ | **true** | 500 ppm | WETH 18, USDC 6, USDC.e 6 |
| 53057738867 | 538,498,266 | 1798760930 | 20,040,000 | 42161 ✓ | **true** | 500 ppm | same |
| 53057941599 | 538,498,615 | (artifact) | 20,012,000 | 42161 ✓ | **true** | 500 ppm | same |

Sushi pair (both runs, unchanged reserves — illiquid pair, no trades in window):
`0x57b85fef094e10b5eecdf350af688299e9553378`, token0=WETH, token1=**native USDC**,
reserves 3,020,377,398,148,929,060 wei WETH / 4,830,216,974 USDC units.
UniV3 native-USDC 0.05% pool `0xc6962004f452be9203591991d15f6b388e09e8d0`:
liquidity 918,121,530,386,764,061; quote 10,000 USDC → 6.262659580169424220 WETH;
quote 1 WETH → 1,594,665,149 USDC units (spot ≈ $1,595/WETH). Derived `live`
snapshot appended in-runner on verified cycles (artifact `data/live_snapshots.jsonl`);
fixture data untouched and separate. **These are quote samples, not realized profit.**

### Fork tests genuinely run (Part C)

- Forge internal latest-block fork (`ForkArbTest`, read-only): **PASS** (gas 418,896).
- **Anvil pinned-block** 538,498,290 (latest 538,498,300 − 10), read-only checks:
  **PASS** (gas 418,896) — chainId, code presence, decimals (18/6), Sushi `factory()`
  equality, Aave premium 5 bps, UniV3 quotes + roundtrip 10,000 → 9,984.56 USDC
  (fees/impact loss, as expected), all observed via `ForkObserved` annotations.
- **Anvil pinned-block EXECUTION attempt** (`FORK_EXECUTE=1`, local fork only, nothing
  broadcast): cycle **reverted atomically** — `ForkExecuteOutcome(succeeded: false,
  "expected when no edge")`, executor residue checks passed (gas 2,754,465). The
  UniV2→Sushi roundtrip losing to fees is the expected no-edge outcome; atomicity and
  balance-delta accounting held against real chain state.
- **Evidence classification (binding):** registry/RPC verification PASS;
  Anvil fork connectivity/read-only PASS; atomic unprofitable-cycle
  revert/residue PASS (failure path); **successful end-to-end profitable
  execution against real forked state NOT YET DEMONSTRATED** (only attempt
  above reverted no-edge); **profitable live edge NOT DEMONSTRATED**.
  A no-edge revert must never be relabelled a successful execution.
- Block-number provenance (in-EVM 26,753,642 vs pin 538,498,290, ts 1798760934)
  is resolved by capture, not assertion deletion: `scripts/fork_provenance.py`
  (CI step added in this PR) records requested pin, upstream header
  (number/hash/parent/timestamp), Anvil chainId + latest header, and ArbSys
  `getL1BlockNumber()`/`getL1BaseFee()` at the pin. Hash equality decides:
  same hash + Anvil number == ArbSys L1 number ⇒ Anvil `evm` semantics expose
  the L1-side number (expected); different hash ⇒ wrong block (CI exit 3).
  The captured verdict (MATCH_SAME_BLOCK) is recorded in Part E below.
  Residual unvalidated surface, stated exactly: `block.number`-dependent
  logic only (timestamp-based deadline/staleness is validated — executor
  deadline uses `block.timestamp`).
- Rate limits/archive: none encountered (all steps passed; pin is latest−10 on the
  public endpoint, no archive needed). Public endpoint remains unsuitable as
  production infrastructure (user-noted; CI-only here).

### Collection (Part D) — still NOT a 72-hour collection

Three one-cycle smoke observations exist. **No continuous collection has started** and
no coverage is claimed beyond those cycles + per-push CI reruns. This PR upgrades the
collector: one pinned block per cycle for all dependent reads (no cross-block
mixing), block timestamp/hash + ArbSys L1 basefee/block recorded per observation,
stale-pin (>120s) raw-only rejection, checkpoint/resume counters, and a
`--report` coverage summary (blocked-by-error-type, gaps >2× median interval,
span, block range). A prepared `sample-72h.yml` workflow schedules periodic
sampling (every ~150s for ~100 min, 4 runs/day) — GitHub `schedule` only fires
from the default branch, so the 72-hour window (clock = first valid scheduled
observation) starts only after this offline PR is merged under a separate
approval. Periodic sampling ≠ continuous/per-block/MEV-competitive monitoring.

### Part E — this PR (cost model, pinned collector, provenance probe; offline)

- Cost model completed in `arb_bot/profit.py`: dynamic `premium_ppm` input,
  both swap fees/impact, slippage buffer, L2 gas, L1 posting fee
  (`l1_fee_in_token`: (bytes×16+1400) gas × observed `getL1BaseFee()`,
  ETH-priced ceiling), repayment/withdrawal inside the L2 estimate, 25%
  uncertainty uplift on (L2+L1). Known answer: 20 gwei/$3000/6dp/1200B →
  1,236,000 units. `gasUsed × 0.02 gwei` alone is explicitly NOT the model.
  Probe (cheap assumptions, 200 bps/$10k): net 39,027,719 with L1 1,236,000 +
  uncertainty 348,375 — model probe only, not live profit. $1 floor unchanged
  as a configurable convention.
- Offline suites: 106 unittest (skipped=7 hypothesis-stubbed), pytest 106,
  incl. new `tests/test_cost_model.py`, pinned-block/stale/checkpoint/coverage
  collector tests, and provenance-verdict unit tests (same-hash wrong-number
  vs different-hash wrong-block distinction pinned).
- Fork provenance CI capture: **EXECUTED, verdict `MATCH_SAME_BLOCK`**
  (runs 53059729318 / 53059721855 on head 247041b). Requested pin
  538,501,934; upstream header number 538,501,934 ts 1798762017; Anvil latest
  header number 538,501,934 (hash equality holds — the JSON-RPC layer pins
  the exact L2 block). `arb_l1_block_number_at_pin`: **null** — ArbSys pinned
  eth_calls revert on the public endpoint (both getters; see below), so the
  L1 number could not be confirmed via ArbSys this run.
- **Resolution of the block-number discrepancy:** Anvil's JSON-RPC block
  number/header are the correct L2 pin (hash-proven), but the EVM `NUMBER`
  opcode inside contracts on an Anvil Arbitrum fork returns an L1-scale
  number (26,753,731 this run; 26,753,642 earlier) while `block.timestamp`
  matches the pin era exactly (1798762017). Expected Anvil-emulation
  semantics, NOT a wrong pin and NOT an upstream anomaly. Precise residual:
  `block.number`-dependent logic is Anvil-unvalidated on Arbitrum forks; the
  executor's deadline is `block.timestamp`-based (AtomicArbExecutor.sol:182)
  and its fork behavior is therefore validated. Forge internal latest-fork
  numbers are likewise emulator semantics.
- Collector pinned cycle (same runs): block 538,501,895 ts 1798762007,
  Sushi verified, premium 500 ppm — with `l1_basefee_wei`/`l1_block_number`
  **null + `arb_l1_error` recorded**: pinned ArbSys `getL1BaseFee()` reverts
  on the public endpoint while every other pinned read succeeds (first seen
  run 53059307168, which blocked the cycle; fixed to recorded-degradation
  in 247041b). L1 basefee for cost modelling must therefore come from a
  source that serves ArbSys historically (or be treated as an explicit
  assumption with the revert recorded) — never silently latest-substituted.

### Part F — Merge + sampling activation + ArbSys differential (2027-01-01)

- **Merge (conditional approval executed):** pre-merge checks all passed —
  base `main`, head exactly `4c8900a36cc3…`, run 53060173825 6/6 on that SHA,
  clean tree, `contents: read` on all workflows, secret env-only/boolean
  oracle, no `pull_request_target`, no signing/deploy paths in repo code.
  Repo is **public** ⇒ standard runners free (~1,200 runner-min/72h at the
  prepared cadence, no billing). Merged non-destructively:
  merge commit `5f4a39593413…` (2027-01-01T00:28:23Z). Default-branch CI on
  the merge commit: **PASS 6/6** (run 53062280368, incl. genuine live-smoke).
- **Manual smoke (NOT a scheduled observation):** `sample-72h` dispatched
  with iterations=2 (run 53062470691): success, artifact
  `sample72-53062470691` uploaded (raw/checkpoint/coverage). This validates
  scheduling/artifact handling only and does **not** start the 72h clock.
- **Schedule ACTIVE on main:** cron `17 */6 * * *`, ~150s cadence, 40 samples
  (~100 min) per run, timeout 180m, concurrency group `sample-72h`
  (no overlap). **First valid scheduled observation: PENDING** (first cron
  fire after activation; clock starts there). Frozen collector for scheduled
  runs = `4c8900a`. Periodic sampling in a 72h wall-clock window — never
  described as continuous/per-block/MEV-competitive.
- **ArbSys differential vs current nitro (OffchainLabs/nitro master,
  `crates/precompiles/src/arbsys.rs`):** the `IArbSys` dispatch contains NO
  `getL1BaseFee`/`getL1BlockNumber`; unknown selectors burn-all-gas revert —
  exactly the live-endpoint behavior observed (run 53059307168). The
  maintained replacement is **ArbGasInfo (0x6c) `getL1BaseFeeEstimate()`**
  (`arbgasinfo.rs`: reads ArbOS L1-pricing state; an estimate that lags
  spikes). Branch change (post-merge, needs its own merge approval; frozen
  scheduled collector unaffected): collector records the estimate at the pin
  (`l1_basefee_estimate_pinned`, raw-only) and at latest as a labelled
  diagnostic (`l1_basefee_estimate_latest_diag`, never fed to profit).
  Until merged + observed, blocks remain cost-incomplete when both ArbSys
  and pinned estimate are unavailable (aggregator enforces the GO block).
- **Window aggregator prepared:** `scripts/report_window.py` (merge/dedupe
  artifacts → coverage/gaps/blocked-by-error, cost-incomplete tally,
  snapshot replay under stated assumptions split complete/incomplete,
  `profitable_execution_demonstrated` always False). Tests in
  `tests/test_report_window.py`.

## Limitations of this evidence

- Mock routers use fixed rates; MockPool mints loans. No AMM curve, fee-on-transfer,
  or real-liquidity behaviour is exercised locally.
- Python profit model cannot overflow; EVM paths were exercised only via mocks.
- Keccak differential coverage is strong but the pure-Python implementation remains
  a liability vs a maintained library (see RISKS R13).
- Foundry/Slither outcomes above are from PR run 53057738867 (all jobs pass on head `68eb800`, incl. secret-gated live-smoke with genuine observations, see Part B). Provenance/cost/collector evidence is from runs 53059729318/53059721855 on head `247041b` (all six jobs pass); ArbSys pinned-call reverts on the public endpoint are recorded evidence, not hidden.
  Re-check annotations after contract changes: artifact/log downloads are
  egress-blocked from the authoring sandbox, annotations are the visible channel.
