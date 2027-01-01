# PROGRESS.md — Arbitrum arbitrage research (full-autonomy run)

> **Superseded for status by `STATUS.md`** (continuation pass, Tasks 1–7). Kept as the original session log; phase rows below are historical.
Read this first each session. Status as of 2026-12-31 (sandbox session 1).

## Phase status

| Phase | Scope | Status | Exit evidence |
|---|---|---|---|
| 0 | Foundations: scaffold, docs, verified address registry | ✅ DONE | Registry validates (`python3 -m arb_bot addresses` → OK). Addresses from official Uniswap/Arbitrum/Aave sources; Sushi+Aave flagged on-chain-verify (conflict found). Keccak/EIP-55 pinned by vectors + SHA3/SHAKE-oracle cross-check. |
| 1 | Market data layer (RPC client, ABI codecs, snapshot store) | ✅ DONE offline / ⚠️ live unverified | ABI encode/decode unit-tested on synthetic returns; fake-transport client tests; JSONL store with provenance. **No live call executed** — sandbox network cannot reach Arbitrum RPC (allowlist only). |
| 2 | Profit engine + scanner + backtest | ✅ DONE | 52 tests green (unittest + pytest/hypothesis), mypy + ruff clean. Fixture replay: planted 1.5% spread profitable after all costs; 0.1% spread and gas-spike cases correctly rejected. Fixtures are synthetic — not live evidence. |
| 3 | Executor contract | ✅ DRAFT compiled / ⚠️ unaudited, no fork test | solc 0.8.26 compiles clean (7,629 bytes, `contracts/compile.js`). Adversarial review fixed: balance-delta profit gate (was absolute-balance), owner rescue, stack-frame refactor (no via-IR needed). Python guard mirrors contract logic + delta test. |
| 4 | Paper/fork execution | 🚧 BLOCKED (fixture replay done) | Blocked on: operator RPC + fork tooling (neither available in sandbox). Next actions below. |
| 5 | Risk, gas model, adversarial review | ✅ DONE (offline) | RiskLimits fail-closed gate; gas safety 1.5×; hypothesis fuzz invariants; contract review findings fixed (see Phase 3). Live calibration pending Phase 4. |
| 6 | Go/no-go report | ✅ DONE → **NO-GO (mainnet)** | See `GO_NO_GO.md`. No live data exists yet; flipping requires operator RPC + 72h live snapshots + fork tests + audit. |

## Key incidents & lessons (evidence the gates work)

1. **Keccak round-constant typos (caught by tests):** hand-typed RC table had two
   nibble-dropped constants (indices 11–12: `0x800a`/`0x808b` for `0x8000000a`/`0x8000808b`),
   making every digest wrong while staying self-consistent. Diagnosed by generating RC from
   the spec LFSR and by SHA3/SHAKE oracle comparison (`hashlib`). Fix: RC now generated in
   code, never transcribed. Also fixed pad10*1 edge at `len % 136 == 135` (must merge to
   `0x81`). My own remembered test constants also had typos (abc 65-char string;
   `getAmountsOut` selector is `d06ca61f`, not `2ed8e388` — confirmed via published 4byte).
2. **Edit-tool race:** parallel edits to the same file silently overwrote each other twice.
   Rule now: one edit per file per block, verify by grep.
3. **Contract stack-too-deep ×2:** solved by struct params + internal settlement function.
4. **Hypothesis-absent import crash:** fuzz decorators now stubbed; stdlib-only runs skip.

## Quality gates (latest run, all reproducible offline)

```
python3 -m unittest discover -s tests        → 52 ran, OK (2 skipped: hypothesis absent)
pytest tests -q  (venv: pytest+hypothesis)   → 52 passed
mypy arb_bot                                 → Success, 12 files
ruff check arb_bot tests scripts             → All checks passed
ruff format                                  → applied
python3 -m compileall arb_bot tests scripts  → OK
cd contracts && node compile.js              → solc 0.8.26, 0 errors, 7,629 bytes
python3 -m arb_bot backtest                  → fixture: 1/3 profitable (by design, synthetic)
```

## Blockers

- **B1 (needs operator):** Arbitrum RPC URL for read-only live quotes/snapshots.
  Sandbox egress is allowlist-only (github/npm/pypi); `arb1.arbitrum.io` unreachable here.
- **B2 (needs operator):** fork tooling + any deployment/funding — approval gates per brief §6.
- **B3 (data):** Sushi pair stable-leg identity (native USDC vs USDC.e) + router factory —
  resolvable in minutes once B1 clears; flagged in registry until then.

## Next actions (in order)

1. Operator sets `ARBITRUM_RPC_URL` (read-only key) in `.env` on a machine with egress.
2. Run on-chain verification reads; record results here; clear/keep registry flags.
3. Collect ≥72h `live` snapshots (Sushi reserves via `getReserves`, UniV3 via QuoterV2);
   replay backtest; update GO_NO_GO with live evidence — accept NO-GO if none survives costs.
4. Foundry fork tests for executor; calibrate gas units; independent audit.
5. Revisit GO_NO_GO. No mainnet tx, deployment, or token approval without explicit approval.

## Approval gates honoured this session

No mainnet transactions, no deployments, no real funds, no credentials requested or stored,
no private keys handled (grep-verified). All assumptions recorded in `DECISIONS.md`.
