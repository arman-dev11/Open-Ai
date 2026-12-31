# GO / NO-GO Report — Arbitrum WETH/USDC Arbitrage (Phase 6, interim)

**Verdict: NO-GO for mainnet execution with real funds.**
**GO for continued simulation + read-only live data collection (operator-supplied RPC).**

Rationale in one line: the offline engine is correct and conservative, but there is
**zero live market evidence** in this environment — no Arbitrum RPC access was available
in the authoring sandbox (network allowlist), so no real quote, pool reserve, gas price,
or flash-loan premium has been observed. Simulated fixture profit is not evidence.

## Gate criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Profit engine correct (fees, decimals, gas, rounding) | ✅ PASS (offline) | 52 tests: hand-computed known-answer vectors (CP quote 906, gas $0.063→63000), seeded invariants (300 cases), hypothesis fuzz (200 CP + 150 profit cases), profit identity on every evaluation. `python3 -m unittest discover -s tests` + `pytest` both green. |
| 2 | Costs conservative, never relaxed to manufacture profit | ✅ PASS | Ceil rounding on everything paid; gas 1.5× safety multiplier; 10 bps slippage buffer; $1 min-profit floor; flash premium from Aave default 5 bps with on-chain read required live. Fixture case 2 (0.1% spread) and case 3 (gas spike/tiny depth) correctly rejected. |
| 3 | Profitable on LIVE Arbitrum data after all costs | ❓ UNKNOWN — no data | No live snapshots collected (sandbox cannot reach Arbitrum RPC). Fixture case 1 (+$20.72 on $4,400 borrow) is synthetic by construction (planted 1.5% spread) and proves only that the math recognises a genuine edge when present. |
| 4 | Contract addresses verified | ⚠️ PARTIAL | Uniswap V3/V2 + WETH + USDC/USDC.e from official docs (EIP-55 validated). SushiSwap router/factory and Aave Pool flagged `verify_onchain_before_live`: Sushi router has a conflicting secondary listing; must pass `router.factory()` on-chain check (`LiveQuoteSource.verify_sushi_router`). |
| 5 | Executor contract safe | ⚠️ DRAFT ONLY | Compiles clean (solc 0.8.26, 7,629 bytes). Design: pool-only callback, router allowlist, deadline, per-leg `amountOutMin`, delta-balance profit gate (adversarial review caught and fixed absolute-balance masking). **Never executed on a fork, never audited.** Deployment with funds without both is a no-go. |
| 6 | Fork/paper execution evidence | ❌ NOT DONE | Blocked on operator RPC + local EVM fork tooling (Foundry/Hardhat not in sandbox). Python fixture replay is not a fork test. |
| 7 | Keys / fund safety | ✅ BY DESIGN | No private-key code anywhere (grep-verified); read-only RPC only; executor worst case is a revert (gas loss), never mid-cycle principal loss, *if* deployed as written. |
| 8 | Type safety & lint | ✅ PASS | mypy clean (12 files), ruff check clean, compileall clean. |

## What the fixture backtest does and does not show

```
ts=1700000000 fixture  best_net=+20.719018 USDC  borrow=4399.999998  profitable=True   (planted 1.5% spread)
ts=1700000120 fixture  best_net=-0.157925  USDC  borrow=0.106238     profitable=False  (0.1% spread < fees)
ts=1700000240 fixture  best_net=-7.813967  USDC  borrow=12.099997    profitable=False  (5 gwei + $5k depth)
```

Shows: the scanner finds the planted direction, sizes it, and the gates kill the two
unprofitable regimes for the right reasons (fees; gas/depth). Does **not** show: that
such spreads exist on Arbitrum, persist after competing bots, or survive real gas/MEV.

## Conditions to flip to GO (all required, in order)

1. Operator supplies a read-only Arbitrum RPC URL (`.env`, git-ignored) — approval gate.
2. On-chain verification recorded: Sushi `router.factory()`, Sushi WETH pair token legs
   (native USDC vs USDC.e!), Aave `FLASHLOAN_PREMIUM_TOTAL()`, Uniswap V3 pool `slot0`.
3. Collect ≥72h live snapshots; replay through `arb_bot.scanner.backtest_snapshots`;
   **live** (provenance=`live`) net-positive opportunities must exist after costs with
   realistic gas. If none: honest NO-GO stands — do not relax assumptions to flip it.
4. Fork-test `AtomicArbExecutor` end-to-end (Foundry) incl. revert-on-unprofitable case;
   calibrate `gas_units` from fork traces.
5. Independent security review/audit of the executor.
6. Only then: deployment + funding decision = explicit operator approval gate.

## Economics reality check (why live evidence matters)

Break-even spread ≈ DEX fees (0.05% V3 tier … 0.3% V2) × 2 legs + flash premium 0.05%
+ gas/size + buffer. On Arbitrum gas is genuinely cheap (~$0.05–0.20/cycle at 0.1 gwei
× 350k units × 1.5 safety), so the binding constraint is **fee spread vs competing
arbitrageurs**, not gas — except when size is capped by pool depth. Whether residual
mispricing ≥ ~0.4–0.7% regularly survives to a retail-latency bot is an empirical
question only step 3 can answer.
