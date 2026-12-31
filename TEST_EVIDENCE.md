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
| `cd contracts && node compile.js` | solc 0.8.26, 7,884 bytes after Slither fix (7,629 before), 0 errors |
| `python3 -m arb_bot backtest --fixtures fixtures/snapshots.jsonl` | 1/3 profitable (synthetic fixture, by design) |

Gaps found vs prior docs and fixed this session: missing STATUS/RISKS/PROJECT_PLAN/
TOOLS docs (created); `contracts/package.json`+lock were git-ignored (now tracked,
solc pinned exact 0.8.26); no Python lockfile (added `requirements-dev.txt`); no CI (added).

## Python gates after changes (Tasks 2, 4, 6)

| Command | Outcome |
|---|---|
| `python3 -m unittest discover -s tests` | **79 ran, OK (7 skipped)** — skips = 2 hypothesis + 5 differential (extras absent in stdlib env; visible, justified) |
| `pytest tests -q` (venv) | **79 passed** (incl. hypothesis fuzz + pycryptodome/eth-abi differential) |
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
| `cd contracts && npm ci && npm run compile` | solc 0.8.26, 7,884 bytes after Slither fix |
| `cd contracts && npm run lint:sol` (solhint 6.2.5) | **0 errors, 92 warnings** (NatSpec/gas-style; 1 error fixed by tightening pragma to ^0.8.26). No security-rule errors (no tx.origin, no suicide, no shadowing hits) |
| `cd contracts && npm run test:evm` (ganache+ethers local EVM) | **11 passed, 0 failed**: profit success + pool repayment, unprofitable revert, $5M pre-existing-balance masking revert (+intact after), non-owner revert, deadline revert, malformed returndata revert, zero-output router revert, 5% premium revert. Paris-opcode compile (ganache rejects Cancun PUSH0) |
| `forge test` (local) | **NOT RUN — Foundry binary unavailable in sandbox** (below) |
| `forge test` (CI) | **PASS** — PR run 53052600078 `foundry` job (build + 18-scenario mock suite incl. fuzz and reentrant-router test; fork test early-returned without RPC secret = NOT RUN). Earlier failures were test-design issues (router minOut masking the gate; fuzz below $1 gate), fixed + re-verified |
| `slither` (local) | **NOT RUN to completion locally** — needs forge (blocked) or native solc `--combined-json` (absent in solc-js; exact errors in the toolchain block above) |
| `slither` (CI) | Job PASS (run 53052600078); final annotation set (locations via API): `low-level-calls` Informational @rescueEther (owner-only + nonReentrant — intentional); `timestamp` Low @executeOperation (deadline semantics — intentional); `reentrancy-events` Low (event ordering only, no state depends on it); `reentrancy-balance` High/Medium x2 @_executeSwaps — **triaged by design + test**: `_executeSwaps` is internal-only, reachable solely via the pool-authenticated callback (`msg.sender==pool`, `initiator==this`); routers are owner-allowlisted; `_locked` is held by `executeArbitrage` across `flashLoanSimple→callback` (hence the callback itself carries no `nonReentrant` — it would self-revert; rationale now in NatSpec); new `test_ReentrantRouterCannotSpoofOrNest` proves a hostile router's callback-spoof/nested-execute/nested-rescue attempts all fail mid-swap while the atomic profit gate still settles the honest path. Earlier `unused-return` x2 (Medium/Medium) were **FIXED** in-contract (verify router amounts ≥ mins; harness 11/11) and no longer appear. Residual: allowlisted-router trust (RISKS R4) + unaudited draft — findings documented, never silently suppressed |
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

## Limitations of this evidence

- Mock routers use fixed rates; MockPool mints loans. No AMM curve, fee-on-transfer,
  or real-liquidity behaviour is exercised locally.
- Python profit model cannot overflow; EVM paths were exercised only via mocks.
- Keccak differential coverage is strong but the pure-Python implementation remains
  a liability vs a maintained library (see RISKS R13).
- Foundry/Slither outcomes above are from PR run 53052600078 (all 5 jobs pass on head `e82fe62`).
  Re-check annotations after contract changes: artifact/log downloads are
  egress-blocked from the authoring sandbox, annotations are the visible channel.
