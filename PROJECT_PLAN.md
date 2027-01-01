# PROJECT_PLAN.md — phase/task map and exit criteria

Supersedes the original Phase 0–6 sketch in spirit; `STATUS.md` holds live state,
`TEST_EVIDENCE.md` holds reproducible evidence, `GO_NO_GO.md` holds the verdict.

| # | Workstream | Exit criteria | State |
|---|---|---|---|
| 0 | Foundations, verified registry | Checksummed registry from official sources; conflicts flagged fail-closed | ✅ Done |
| 1 | Market-data layer (RPC/ABI/snapshots) | Offline-tested codecs; live path implemented, gated on operator RPC | ✅ Offline done; live reads pending B1 |
| 2 | Profit engine + scanner + backtest | Known-answer + invariant + fuzz tests; conservative costs; edge suite | ✅ Done (87 tests) |
| 3 | Executor contract | Compiles; adversarial review; mock EVM tests pass; Foundry suite (CI); audit pending | ✅ Draft verified offline; audit/fork pending |
| 4 | Paper/fork execution | Collector runs live; ≥72h observations; fork cycle attempts | 🚧 3 genuine smoke observations + Anvil read-only PASS + no-edge revert (profitable execution NOT demonstrated); 72h sampling prepared, starts post-merge at first valid scheduled observation |
| 5 | Risk/gas/adversarial hardening | Fail-closed gates; fuzz; static analysis (solhint local, slither CI) | ✅ Offline done |
| 6 | Go/no-go | Evidence-based verdict; flip conditions enumerated | ✅ NO-GO (mainnet) with conditions |

## Continuation tasks (GitHub-verified pass)

- **T1 Baseline:** reproduce prior claims from clean state; fix doc/repro gaps
  (docs added, lockfiles committed). ✅
- **T2 Offline engineering:** edge suite + differential crypto + probe fixes. ✅
- **T3 Foundry/contract testing:** suite authored (CI-run), local EVM harness
  executed 11/11, solhint clean-of-errors, slither in CI. ⚠️ forge binary blocked locally.
- **T4 Live checks:** collector built; 3 genuine CI observations (secret set
  via operator path; sandbox-direct RPC still TLS-blocked). Pinned-block +
  checkpoint/coverage upgrades in this PR. 72h clock not started. 🚧
- **T5 Fork testing:** Anvil pinned read-only PASS; execute-attempt no-edge
  revert (failure path; profitable execution NOT demonstrated). Fork
  provenance capture in this PR (hash-decided). 🚧
- **T6 CI:** five jobs + manual live workflow (fails visibly without secret). ✅ authored; PR checks are the evidence.
- **T7 Docs/evidence:** README/STATUS/DECISIONS/RISKS/GO_NO_GO/TEST_EVIDENCE updated. ✅

## Hard gates (unchanged)

No mainnet deployment/transactions, no real funds/signing, no paid services,
no secrets in repo/workflows added by agents. Live/fork jobs must never report
skip-as-pass.
