# STATUS.md — current state (canonical; PROGRESS.md is the historical log)

**Mainnet verdict: NO-GO.** Offline engineering is complete and verified.
Live evidence (2026-12-31): registry/RPC verification and Anvil fork
connectivity/read-only checks PASSED on 3 genuine CI observations;
**successful profitable end-to-end execution against real forked state is NOT
YET DEMONSTRATED** (the Anvil execute attempt reverted on the no-edge guard —
a valid failure-path test, not a success) and **no profitable live edge is
demonstrated**. 72-hour collection has NOT started. See `GO_NO_GO.md`.

## Completed (verified this session, reproducible from a clean checkout)

- **Baseline reproduced:** prior report's claims re-run and matched exactly
  (52 tests → now 107; ruff/mypy/solc all as reported) before any changes.
- **Python engine (Phases 0–2, 5):** verified Arbitrum registry, integer AMM/profit
  math, scanner, snapshot store with provenance, risk gate — plus this session's
  fixes from adversarial probes: negative/out-of-range token decimals now rejected
  (was a float-corruption `AttributeError`), duplicate venue IDs in a snapshot
  rejected, scanner returns `[]` (not an exception) for unsupported borrow tokens.
- **Edge-case suite (Task 2):** zero/negative, empty/tiny liquidity, premium changes
  (0/5/9 bps…), gas spikes (×100 cost scaling asserted), quote movement between
  observation and execution, slippage-buffer-killed profit, repayment shortfall,
  invalid decimals/tokens, duplicate/malformed/stale observations, 2^200-scale
  values. 18 new tests.
- **Differential crypto (Task 2):** pure-Python Keccak-256 and ABI codecs diffed
  against pycryptodome (true Keccak-256) and eth-abi over random + boundary inputs
  (incl. 135/136/137-byte padding edges). All match. Dev deps pinned in
  `requirements-dev.txt`; differential tests skip visibly without the extras.
- **Contract (Phase 3):** `AtomicArbExecutor.sol` compiles (solc 0.8.26).
  Foundry mock-based suite authored (27 scenarios incl. fuzz, exact min-profit
  boundary trio, original-counterexample regression, lying-router modes,
  zero-amountOutMin rejection, unauthorized, spoofed initiator, reentrant
  router, premium abuse, slippage/deadline, malformed returndata,
  pre-existing-balance masking, zero-output router); executor now rejects
  zero `amountOutMin` on-chain (7,962 bytes) — **CI PASS** (PR run 53053907129; Foundry
  binary download is blocked in this sandbox; exact error in TEST_EVIDENCE.md).
  Equivalent local-EVM harness (ganache/ethers/solc-js) executed here: **11/11 PASS**.
  Solhint: 0 errors (92 style warnings, documented). Slither (CI): final set = 1 Informational + 2 Low (intentional patterns) + 2 High/Medium `reentrancy-balance` triaged by design and covered by the reentrant-router Foundry test; earlier 2 Medium `unused-return` fixed in-contract (details in TEST_EVIDENCE.md).
- **Collector (Task 4):** `scripts/collect_live.py` — one-command, resumable,
  append-only; verifies chain/code/decimals/factory/pair/premium/slot0/liquidity/
  quotes; raw observations separated from derived `live` snapshots; URLs redacted.
  Offline-tested with fake transport. **Genuine live verification achieved 2026-12-31
  via CI** (sandbox egress still TLS-blocks direct RPC): agent-side secret creation
  was denied (gh 403 on public-key fetch); the operator-set secret then let the
  runner collect **2 genuine observations** (blocks 538,497,956 / 538,498,266, chainId
  42161, Sushi router **verified true**, Aave premium 500 ppm, decimals 18/6/6,
  native-USDC pair reserves + UniV3 quotes; full data in CI `live-evidence-*`
  artifacts). Three live bugs found+fixed along the way: urllib UA 403, fail-closed
  router verification, QuoterV2 struct encoding (now c6a5026a). A third genuine
  observation followed (block 538,498,615, run 53057941599). **Smoke cycles only —
  72h collection NOT started.** This PR adds pinned-block reads (every dependent
  read at one block), stale-pin raw-only rejection, checkpoint/resume counters
  and a `--report` coverage summary (blocked-by-error, >2×-median gaps, span).
- **Fork tests (Part C): RUN; read-only PASS, profitable execution NOT DEMONSTRATED**
  (2026-12-31, CI): Forge internal latest-block read-only PASS; **Anvil pinned block
  538,498,290/538,498,635** read-only PASS; Anvil `FORK_EXECUTE=1` attempt reverted
  atomically on the no-edge guard (`succeeded: false`, gas 2,754,465) with zero
  residue — a failure-path pass, never a success claim. Fork provenance is
  **resolved by capture** (run 53059729318): verdict `MATCH_SAME_BLOCK` — pin
  538,501,934, upstream/Anvil headers equal by hash; Anvil's EVM `NUMBER`
  opcode returns an L1-scale number (26,753,731) while `block.timestamp`
  matches the pin era, so only `block.number`-based logic is Anvil-unvalidated
  (executor deadlines are timestamp-based and fork-validated). Pinned ArbSys
  calls revert on the public endpoint; L1 fields are recorded degraded.
  Details in TEST_EVIDENCE.md Part C/E.
- **CI (Task 6):** `.github/workflows/ci.yml` (python, solidity-node, foundry,
  slither, secret-scan, live-smoke) + `live-checks.yml` (manual only; **fails visibly** without
  the operator RPC secret; never reports skip-as-pass). No secrets added by us.
  The `live-smoke` job is a presence oracle + secret-gated collector/fork steps
  (internal fork, Anvil pinned read-only + execution attempt, artifact upload);
  with no secret it warns BLOCKED and skips (probe success ≠ live pass).
- **Test-integrity review (Part A):** the three earlier CI fixes were re-audited —
  fuzz bound replaced by an exact mock-profit precondition with boundary trio
  (51,282,050 / 51,282,051 / 51,282,101 units) + counterexample regression;
  `minOutB=1` confined to two gate-isolation tests, zero mins rejected on-chain,
  lying-router modes prove executor-side amount checks; scanner exclusion proven
  path-exact by planted-secret tests. Matrix: stdlib unittest 107 ran OK
  (skipped=7 extras-absent), pytest/CI 107 passed. Details in TEST_EVIDENCE.md.
- **Secrets hygiene:** `scripts/check_no_secrets.py` clean on tracked files;
  `.env` git-ignored and untracked; `.env.example` credential-free; no signing
  code anywhere (grep-verified); dependencies pinned (Python freeze + npm lockfiles
  now committed, incl. `contracts/package.json`).

## Not done / not run (explicit)

- **Sampling ACTIVE (post-merge):** PR #2 merged 2027-01-01T00:28:23Z (merge
  commit `5f4a395`); default-branch CI PASS 6/6; manual smoke run validated
  artifact handling (NOT clock-starting). Schedule `17 */6 * * *` live on
  main; **first valid scheduled observation pending** — the 72h clock starts
  there, not at merge. Frozen scheduled collector = `4c8900a`; branch-only
  ArbGasInfo-estimate diagnostic + `report_window.py` aggregator prepared
  (need a separate merge approval to affect scheduled runs).
- **Live observations: 4 genuine CI smoke cycles** (blocks 538,497,956 /
  538,498,266 / 538,498,615 / 538,501,895), not a 72-hour collection — the 72h clock has not
  started (it starts at the first valid *scheduled* observation).
- **Profitable fork execution: NOT DEMONSTRATED.** Anvil read-only + no-edge
  atomic revert ran against real forked state; no successful profitable cycle
  has executed anywhere. `contracts/test/ForkArb.t.sol` remains gated by env.
- **Foundry suite locally: NOT RUN** (binary download blocked at GitHub
  release-assets redirect, curl exit 35). It is executed by CI — check the PR's
  `foundry` job for the genuine result; local compile + ganache harness are the
  local evidence meanwhile.
- **Slither locally: NOT RUN to completion** (needs native solc/forge; solc-js
  lacks `--combined-json`). Runs in CI via the Foundry framework.
- **Audit: none. Deployment: none. Real funds: none.**

## Minimum next external step

DONE under conditional approval: PR #2 merged (read-only sampling only;
explicitly NOT deployment/signing/funding/live-trading approval), schedule
active on main, 72h clock pending first valid scheduled observation. End of
window: run aggregator over artifacts, fork-simulate any candidate fresh at
its recorded block, and apply the decision rule (no survivor = no edge; do
not extend/weaken). Mainnet verdict remains NO-GO behind the GO_NO_GO gates.
