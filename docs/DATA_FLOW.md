# Data flow — offline vertical slice

```
fixtures/snapshots.jsonl
  └─► load_snapshots (arb_bot.snapshots, unchanged)
        └─► per snapshot: BlockContext(fixture_snapshot, hash=None recorded)
              ├─ stale? (age vs max snapshot ts > max_observation_age_seconds)
              │     └─► REJECTED_STALE
              ├─ PoolObservation[] via venue bridges (registry TokenRefs)
              │     └─► storage: architecture-dev-observations.jsonl (deduped)
              ├─ build_routes(USDC) ──► ArbRoute(s)
              ├─ scanner.scan_pools (existing grid + hill-climb, per-snapshot gas)
              │     └─► CycleEvaluation (best per ordered pair)
              ├─ SingleCycleCostModel.evaluate
              │     └─► CostBreakdown (L1 basis: assumed|missing|observed_estimate)
              └─► OpportunityCandidate ──► state machine
                    ├─ costs incomplete ─► COST_INCOMPLETE
                    ├─ net < floor ──────► REJECTED_NO_NET_EDGE
                    └─ net >= floor ─────► SIMULATION_REQUIRED
                                                 └─► FixtureSimulationBackend
                                                       exact integer token flow:
                                                       borrow → A → B → repay premium
                                                       ├─ below leg min ─► SIMULATED_REVERT
                                                       ├─ delta < gate ──► SIMULATED_NO_EDGE
                                                       └─ delta >= gate ─► SIMULATED_NET_POSITIVE
                                                 └─► EXECUTION_DISABLED (terminal)
        └─► storage: architecture-dev-decisions.jsonl (deduped, resumable)
              └─► PipelineRunSummary ──► reporting (human table + JSON counts)
```

Provenance rules at every hop:

- every observation/decision carries `BlockContext` (chain, number, hash
  or honest `None`, block ts, observed-at, source) + `Provenance` label;
- dependent reads for one decision must share one block
  (`require_same_block`) — cross-block combos are rejected, mirroring the
  frozen collector's pinned-block discipline;
- `fixture` labels propagate to simulation results — a fixture-simulated
  positive can never be re-labelled as fork/live evidence;
- amounts stay integers (smallest units) end-to-end; decimals travel
  with `TokenRef`.
