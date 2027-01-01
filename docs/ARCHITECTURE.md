# Architecture — modular offline arbitrage research pipeline

Status: **simulation/research only. Mainnet verdict: NO-GO.** This architecture
contains no signing, broadcast, deployment, wallet, or funding path. Live
execution is explicitly excluded (see §7).

## 1. Component diagram

```
                 ┌──────────────────────────────┐
                 │           config.py          │  BotConfig (execution_mode="disabled" only)
                 │  offline defaults, digest    │  diagnose(): presence booleans only
                 └──────────────┬───────────────┘
                                │ validated BotConfig
┌──────────────┐   ┌────────────▼───────────────┐   ┌──────────────────┐
│ chain/       │   │         pipeline.py        │   │  strategy/       │
│ rpc.py       │   │  OfflinePipeline           │◄──│ routes · sizing  │
│ registry.py  │   │  fixture snapshots ->      │   │ scanner (adapter │
│ block_context│   │  decisions -> summary      │   │  over scanner.py)│
└──────┬───────┘   └─────┬──────────────┬───────┘   └──────────────────┘
       │ protocol        │              │
       │        ┌────────▼───┐   ┌──────▼─────────┐
       │        │ venues/    │   │ costs/         │
       │        │ sushi_v2   │   │ model (adapter │
       │        │ uniswap_v3 │──►│  over profit.py)│
       │        └────────────┘   │ arbitrum (basis)│
       │                         └──────┬─────────┘
       │                                │ CostBreakdown (explicit L1 basis)
       │   ┌────────────────────┐  ┌────▼───────────────────┐
       └──►│ lending/aave.py    │  │ simulation/            │
           │ PremiumProvider    │  │ fixture (exact flow)   │
           │ (static | live RO) │  │ anvil (wired, NOT RUN │
           └────────────────────┘  │  without prerequisites)│
                                   └────┬───────────────────┘
                                        │ SimulationResult (labelled)
┌──────────────┐   ┌────────────────────▼───────────────────┐
│ storage/     │◄──│ domain/                                │
│ local JSONL  │   │ models · enums · errors · transitions  │
│ resume+dedupe│   │ (state machine; EXECUTION_DISABLED)    │
└──────┬───────┘   └────────────────────────────────────────┘
       │
┌──────▼───────┐   ┌────────────────────────────────────────┐
│ reporting.py │   │ contracts/AtomicArbExecutor.sol        │
│ human + JSON │   │ UNAUDITED draft; mock/fork tests only; │
└──────────────┘   │ never deployed from this codebase      │
                   └────────────────────────────────────────┘
```

## 2. Data-flow diagram

```
fixtures/snapshots.jsonl ──► Snapshot ──► PoolObservation[] (BlockContext, provenance)
                                                │  store: architecture-dev-observations.jsonl
                                                ▼
                                     build_routes(borrow=USDC)
                                                ▼
              scanner.scan_pools (existing grid+hill-climb, unchanged)
                                                ▼
              CycleEvaluation ──► SingleCycleCostModel ──► CostBreakdown
                                   (profit.evaluate_cycle; L1 basis explicit)
                                                ▼
              OpportunityCandidate ──► DecisionStateMachine
                    net<floor ──► REJECTED_NO_NET_EDGE        (terminal)
                    L1 missing ─► COST_INCOMPLETE             (terminal)
                    net>=floor ─► SIMULATION_REQUIRED ──► FixtureSimulationBackend
                                       │                      (exact token flow)
                                       ├─ NOT_RUN ─► SIMULATION_NOT_RUN ─┐
                                       ├─ revert ──► SIMULATED_REVERT ─────┤
                                       ├─ no-edge ─► SIMULATED_NO_EDGE ────┤
                                       └─ positive ► SIMULATED_NET_POSITIVE┘
                                                                      ▼
                                                              EXECUTION_DISABLED
                                                ▼
              store: architecture-dev-decisions.jsonl ──► reporting (human/JSON)
```

## 3. Module responsibilities

| Module | Responsibility | Reuses |
|---|---|---|
| `arb_bot/config.py` | `BotConfig` (disabled-execution invariant), digest, redacted `diagnose()` | — |
| `arb_bot/pipeline.py` | Offline vertical-slice orchestration, deterministic (snapshot-derived reference time) | scanner, snapshots |
| `arb_bot/reporting.py` | State/simulation counts, human + JSON rendering | domain models |
| `arb_bot/domain/` | Versioned typed models, enums, errors, decision state machine | — |
| `arb_bot/chain/rpc.py` | `ReadOnlyRpc` protocol + adapter | `arb_bot.rpc.JsonRpcClient` (existing) |
| `arb_bot/chain/registry.py` | Token/contract registry protocol | `arb_bot.addresses` (existing verified data) |
| `arb_bot/chain/block_context.py` | BlockContext construction; same-block + staleness checks | domain models |
| `arb_bot/venues/` | Quote/pool-state adapters (CPMM exact; V3 near-tick approximation labelled) | `arb_bot.amm` (existing integer math) |
| `arb_bot/lending/` | Premium providers (static offline / live read-only pinned) | `LiveQuoteSource` (existing) |
| `arb_bot/strategy/` | Routes, deterministic sizing ladder, scanner adapter | `arb_bot.scanner` (existing search) |
| `arb_bot/costs/` | Cost projection + L1-basis providers | `arb_bot.profit.evaluate_cycle`, `l1_fee_in_token` (existing) |
| `arb_bot/simulation/` | Fixture exact-flow backend; Anvil backend (wired, NOT RUN without prereqs) | venue adapters, registry |
| `arb_bot/storage/` | Append-only JSONL, resume, dedupe (canonical-hash keys) | domain models |
| `arb_bot/{keccak,units,amm,profit,snapshots,scanner,risk,rpc,addresses}.py` | **Unchanged foundations** (frozen collector imports them) | — |
| `contracts/` | Executor draft + mocks + Foundry tests (unchanged) | — |

## 4. Dependency direction

Dependencies point inward/downward only:

```
cli ─► pipeline ─► {strategy, costs, simulation, storage, chain, venues, lending} ─► domain
                    └─► existing flat modules (amm/profit/scanner/snapshots/addresses/rpc)
domain ─► (nothing in arb_bot)
```

- `domain/` imports nothing from the rest of `arb_bot`.
- Adapters (`venues`, `strategy.scanner`, `costs.model`, `chain.rpc`) wrap
  existing implementations; there are **no parallel implementations** of
  Keccak/ABI, AMM math, registry data, search, or cycle economics.
- The frozen scheduled collector (`scripts/collect_live.py`) imports only
  the unchanged flat modules. **No architecture module is imported by it,
  and its behavior cannot change from this branch.**

## 5. Domain models and decision states

Versioned (`schema_version=1`, future schemas rejected) typed models:
`TokenRef`, `VenueRef`, `BlockContext`, `PoolObservation`,
`QuoteObservation`, `ArbRoute`, `TradeSizeCandidate`, `CostBreakdown`,
`OpportunityCandidate`, `SimulationRequest`, `SimulationResult`,
`OpportunityDecision`, `PipelineRunSummary`. Amounts are integers
(smallest units) with explicit decimals; no float token math anywhere.

Every observation carries chain ID, block number, block hash where the
source provides it (fixtures: `None`, recorded honestly — never invented),
block timestamp, observation timestamp, source/provenance, and collector
version where applicable.

Decision states (see `domain/transitions.py` for the enforced graph):
`RAW → REJECTED_INVALID | REJECTED_STALE | REJECTED_NO_ROUTE |
COST_INCOMPLETE | REJECTED_NO_NET_EDGE | SIMULATION_REQUIRED →
SIMULATION_NOT_RUN | SIMULATED_REVERT | SIMULATED_NO_EDGE |
SIMULATED_NET_POSITIVE → EXECUTION_DISABLED`.

Rules: missing L1 basis ⇒ `COST_INCOMPLETE` (never zero-cost, never
"profitable"); raw spreads are not net profit; fixture ≠ live;
simulated-positive ≠ realized profit; a no-edge revert is a failure
path (`SIMULATED_NO_EDGE`), never a successful execution.

## 6. Mode boundaries

| Mode | Where | Status in this codebase |
|---|---|---|
| Offline (fixtures) | `pipeline` command, `FixtureSimulationBackend` | ✅ implemented + tested |
| Read-only live sampling | frozen `scripts/collect_live.py` on `main` schedule | ✅ running separately (unchanged here) |
| Fork simulation | `simulation/anvil.py` + gated `ForkArb.t.sol` | ⚠️ wired; NOT RUN without anvil/forge/RPC prerequisites |
| **Live execution** | — | ❌ **does not exist** (no signer/broadcaster/deployer anywhere) |

## 7. Explicitly excluded live-execution path

By design there is: no private-key/seed handling, no `eth_sendTransaction`
or raw-transaction submission, no deployment scripts, no wallet funding,
no execution-mode config value other than `disabled` (anything else is a
`ConfigError`). The executor contract remains an **unaudited draft**,
mock-tested only; profitable end-to-end execution against real forked
state has **not** been demonstrated (see `TEST_EVIDENCE.md`).

## 8. Contract integration boundary

`SimulationRequest.to_swap_params(router_a, router_b, path_a, path_b)`
maps 1:1 onto `AtomicArbExecutor.SwapParams {routerA, routerB, pathA,
pathB, amountOutMinA, amountOutMinB, minProfit, deadline}` using
registry addresses supplied by the caller. The fixture backend mirrors
executor semantics (per-leg minima, premium repayment, balance-delta /
min-profit gate, timestamp deadline). Callback authentication, router
allowlists, slippage/deadline, repayment validation, balance-delta
accounting, and profit gating remain enforced **on-chain** in the
contract and covered by the existing Foundry mock suite (unchanged).

## 9. Current limitations & future extension points

- V3 venue state offline is a near-tick approximation (`is_approximation`
  labelled); exact live quotes require the read-only LiveQuoteSource path.
- Anvil backend execution path is prerequisite-gated and unverified in
  environments without anvil/forge/RPC (returns NOT RUN/ERROR, never a
  fabricated result).
- L1 basis in offline mode is an explicit assumption (`ASSUMED`), or
  `MISSING` ⇒ cost-incomplete. Observed-estimate basis requires a live
  read-only source wired by the caller.
- Sizing is a deterministic grid + the existing bounded hill-climb —
  no optimality claim.
- Future: additional venues behind `VenueAdapter`; persistent store
  behind `ResultStore`; route shapes beyond 2-leg cycles (new
  `ArbRoute` variants + state-machine review).
