# Extending the architecture

## Add a venue

1. Implement `arb_bot.venues.base.VenueAdapter`:
   `ref`, `pool_state(block) -> PoolObservation`, `quote(token_in, amount_in, block) -> QuoteObservation`.
2. Reuse `arb_bot.amm` math where it exists; raise `VenueQuoteError` on
   empty/malformed state (never return fabricated numbers).
3. Bridge existing pool objects → `PoolObservation` in the adapter module.
4. Wire into `pipeline.py` adapter construction + tests (exact-quote
   known-answer, error paths).
5. If the venue state is an approximation, expose it explicitly
   (e.g. `is_approximation`) — silent replacement of exact pinned
   quotes is prohibited.

## Add a strategy

1. Keep venue mechanics out: consume `PoolObservation`/`QuoteObservation` only.
2. Routes: extend `strategy/routes.py` (new `ArbRoute` shapes need a
   domain-model addition + state-machine review).
3. Sizing: deterministic candidates via `strategy/sizing.py`
   (`size_candidates` / `fixed_ladder`). Do not claim optimality unless
   implemented and proven by tests.
4. Scanning: implement `OpportunityScanner` protocol; delegate search to
   existing code where possible instead of reimplementing.

## Add a cost component

1. Extend `arb_bot.profit` (single source of truth) — never compute
   cycle economics in strategy/pipeline code.
2. Label its basis in `L1CostBasis`-style enums; missing basis must
   degrade to cost-incomplete, never zero.
3. Update `costs/model.py` projection + completeness tests + rounding
   known-answers.

## Add a simulation backend

1. Implement `simulation.base.SimulationBackend.run(request)`.
2. Label every result with backend + provenance; `NOT_RUN` when
   prerequisites are unavailable (name them; never fabricate output).
3. A no-edge revert is a failure path; a positive simulation is not
   realized profit. Keep `profitable_execution_demonstrated` semantics
   in reporting untouched.

## Add storage

Implement `storage.base.ResultStore`; local JSONL (`storage/local.py`)
is the reference: append-only, resume-on-open, canonical-hash dedupe.

## Hard rules (all extensions)

- No keys/seeds/signing/broadcast/deployment code — execution stays
  disabled by construction (`BotConfig` rejects any other mode).
- No float token math; integers + explicit decimals only.
- Never import architecture modules from the frozen collector path
  (`scripts/collect_live.py`); never modify flat foundation modules'
  behavior for architecture convenience.
- Every profitability-relevant value carries `BlockContext` provenance;
  cross-block or stale combos are rejected, not averaged.
