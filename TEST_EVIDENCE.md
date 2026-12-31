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
| `python3 -m unittest discover -s tests` | **84 ran, OK (skipped=7)** — skips = 2 hypothesis + 5 differential (extras absent in stdlib env; visible, justified). See Part A.4 matrix |
| `pytest tests -q` (venv) | **84 passed, 4 subtests passed** (incl. hypothesis fuzz + pycryptodome/eth-abi differential + scanner planted-secret subTests) |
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
| `forge test` (CI) | **PASS** — PR run 53053907129 `foundry` job (build + 27-scenario mock suite incl. fuzz, exact profit-boundary trio, lying-router modes, reentrant-router test; fork test early-returned without RPC secret = NOT RUN). Earlier failures were test-design issues, fixed + re-verified (Part A below) |
| `slither` (local) | **NOT RUN to completion locally** — needs forge (blocked) or native solc `--combined-json` (absent in solc-js; exact errors in the toolchain block above) |
| `slither` (CI) | Job PASS (run 53053907129); final annotation set (locations via API, re-fetched): `low-level-calls` Informational @rescueEther (owner-only + nonReentrant — intentional); `timestamp` Low @executeOperation (deadline semantics — intentional); `reentrancy-events` Low (event ordering only, no state depends on it); `reentrancy-balance` High/Medium x2 @_executeSwaps — **triaged by design + test**: `_executeSwaps` is internal-only, reachable solely via the pool-authenticated callback (`msg.sender==pool`, `initiator==this`); routers are owner-allowlisted; `_locked` is held by `executeArbitrage` across `flashLoanSimple→callback` (hence the callback itself carries no `nonReentrant` — it would self-revert; rationale now in NatSpec); new `test_ReentrantRouterCannotSpoofOrNest` proves a hostile router's callback-spoof/nested-execute/nested-rescue attempts all fail mid-swap while the atomic profit gate still settles the honest path. Earlier `unused-return` x2 (Medium/Medium) were **FIXED** in-contract (verify router amounts ≥ mins; harness 11/11) and no longer appear. Residual: allowlisted-router trust (RISKS R4) + unaudited draft — findings documented, never silently suppressed |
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
| stdlib (system python3, no extras) | `python3 -m unittest discover -s tests` | 84 | 7 = 2 hypothesis (`test_fuzz_invariants`) + 5 differential (`test_differential_keccak_abi`: pycryptodome/eth-abi absent) | 77 run OK |
| venv / CI python job (extras installed) | `pytest tests -q` | 84 (+4 subtests) | 0 | 84 passed |

Per-file pytest counts: collector 4, differential 5, edge_cases 18, fuzz 2,
keccak_addresses 12, profit_scanner 17, rpc_snapshots 10, secret_scan 5, units_amm 11.
The CI python job installs `requirements-dev.txt` **before** both its unittest and
pytest steps, so the prestigious-environment skips do not occur in primary CI
(run 53053907129 python job PASS). Full offline suite re-run locally for Part A:
unittest 84 OK (skipped=7), pytest 84 passed, ruff/mypy clean, ganache harness 11/11,
solc-js multi-file compile 0 errors.

## Live RPC smoke test (Part B) — BLOCKED, exact evidence

No read-only endpoint was reachable by any route; **zero genuine observations** exist
(chainId/block/code/decimals/factory/Aave premium all UNVERIFIED live):

| Route | Exact outcome |
|---|---|
| Sandbox env | `ARBITRUM_RPC_URL` absent (presence boolean checked; value never accessed) |
| Local collector vs default public endpoint | `python3 scripts/collect_live.py --once` → exit 2, `RpcError: transport failed for eth_chainId: <urlopen error TLS/SSL connection has been closed (EOF) (_ssl.c:992)>`; raw blocked observation appended to git-ignored `data/raw_observations.jsonl` |
| GitHub secret enumeration | `gh secret list` → HTTP 403 "Resource not accessible by integration" (presence unknowable this way; values never exposed) |
| Manual workflow dispatch | `gh workflow run live-checks.yml --ref arena/94c23df3-open-ai` → HTTP 404 (workflow_dispatch requires the workflow on the default branch; unreachable pre-merge) |
| CI presence oracle (new `live-smoke` job) | PR run 53053907129 annotation `live-blocked-no-rpc-secret`: "ARBITRUM_RPC_URL secret is NOT set"; collector/fork steps **skipped** (job conclusion is a probe result, NOT a live pass) |

## Fork tests (Part C) — NOT RUN

No endpoint (above), no local `forge`/`anvil` binaries in the sandbox (`which` empty;
Foundry download blocked, see toolchain block), and the CI fork steps skipped for lack
of the secret. `ForkArb.t.sol` compiles and remains gated. Honest limitation for when
the secret exists: the CI job uses Forge's internal fork at the latest block — Part C's
"Anvil + pinned block" requirement is **not yet met** by that path and must be addressed
(pinned `FORK_BLOCK`, recorded traces) before fork results are claimed here. No mock
result is relabelled as a fork result.

## Live collection (Part D) — NOT STARTED

Prerequisite validation (Part B) failed, so the collector was not started and the
72-hour clock has **not** started; no coverage/gap claims are made. The resumable
append-only collector is ready. A single blocking 72h CI job remains rejected; the
honest future shape is post-merge scheduled one-cycle runs persisting `data/` as
artifacts with gaps/errors recorded — infrastructure that does not exist yet and must
not be implied to have run.

## Limitations of this evidence

- Mock routers use fixed rates; MockPool mints loans. No AMM curve, fee-on-transfer,
  or real-liquidity behaviour is exercised locally.
- Python profit model cannot overflow; EVM paths were exercised only via mocks.
- Keccak differential coverage is strong but the pure-Python implementation remains
  a liability vs a maintained library (see RISKS R13).
- Foundry/Slither outcomes above are from PR run 53053907129 (all code jobs pass on head `e65d04b`; the secret-gated live-smoke job probes BLOCKED, see Part B).
  Re-check annotations after contract changes: artifact/log downloads are
  egress-blocked from the authoring sandbox, annotations are the visible channel.
