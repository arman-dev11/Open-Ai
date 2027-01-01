"""Offline vertical slice pipeline.

configuration -> fixture observations -> block-context/provenance checks
-> routes -> scanner (existing) -> conservative costs (existing engine,
explicit L1 basis) -> decision state machine -> fixture simulation ->
persisted results -> PipelineRunSummary.

Deterministic for identical inputs: reference time is derived from the
snapshots themselves (max timestamp), never the wall clock. Live
execution is outside this pipeline by construction.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .amm import ConstantProductPool
from .chain.block_context import make_fixture_context, require_fresh, require_same_block
from .chain.registry import Registry, VerifiedRegistry
from .config import BotConfig
from .costs.arbitrum import AssumedL1Basis, MissingL1Basis, ObservedEstimateL1Basis
from .costs.model import SingleCycleCostModel
from .domain.enums import DecisionState, Provenance, SimulationBackendKind, SimulationStatus
from .domain.errors import CrossBlockObservationError, StaleObservationError
from .domain.models import (
    OpportunityCandidate,
    OpportunityDecision,
    PipelineRunSummary,
    PoolObservation,
    SimulationRequest,
    TradeSizeCandidate,
)
from .domain.transitions import DecisionStateMachine
from .reporting import count_by_state, provenance_counts
from .simulation.base import SimulationBackend
from .simulation.fixture import FixtureSimulationBackend
from .snapshots import Snapshot
from .storage.base import ResultStore
from .strategy.routes import build_routes
from .strategy.scanner import ExistingScannerAdapter, OpportunityScanner
from .venues.base import VenueAdapter
from .venues.sushi_v2 import SushiV2Adapter, cp_pool_to_observation
from .venues.uniswap_v3 import UniswapV3Adapter, v3_pool_to_observation

BackendFactory = Callable[[dict[str, VenueAdapter], dict], SimulationBackend]


def _default_backend_factory(adapters: dict[str, VenueAdapter], tokens: dict) -> SimulationBackend:
    return FixtureSimulationBackend(adapters, tokens)


@dataclass
class OfflinePipeline:
    config: BotConfig
    registry: Registry = field(default_factory=VerifiedRegistry)
    scanner: OpportunityScanner = field(default_factory=ExistingScannerAdapter)
    store: ResultStore | None = None
    backend_factory: BackendFactory = _default_backend_factory
    live_source: object | None = None  # only for observed_estimate basis

    def __post_init__(self) -> None:
        self.config.validate()
        self.machine = DecisionStateMachine()

    def _basis_provider(self):
        mode = self.config.l1_basis_mode
        if mode == "assumed":
            return AssumedL1Basis(self.config.l1_basefee_wei)
        if mode == "missing":
            return MissingL1Basis()
        if self.live_source is None:
            from .domain.errors import ConfigError

            raise ConfigError("l1_basis_mode=observed_estimate requires a live read-only source")
        return ObservedEstimateL1Basis(self.live_source)

    def run(self, snapshots: list[Snapshot], run_label: str | None = None) -> PipelineRunSummary:
        cfg = self.config
        decisions: list[OpportunityDecision] = []
        if not snapshots:
            return PipelineRunSummary(
                run_label=run_label or "offline-fixture-0snap",
                config_digest=cfg.digest(),
                execution_mode=cfg.execution_mode,
                counts_by_state={},
                decisions=(),
                provenance_summary={},
                simulation_counts={},
            )
        ref_ts = max(s.timestamp for s in snapshots)
        basis = self._basis_provider()
        for snap in snapshots:
            decisions.extend(self._run_snapshot(snap, ref_ts, basis))
        summary = PipelineRunSummary(
            run_label=run_label or f"offline-fixture-{len(snapshots)}snap",
            config_digest=cfg.digest(),
            execution_mode=cfg.execution_mode,
            counts_by_state=count_by_state(decisions),
            decisions=tuple(decisions),
            provenance_summary=provenance_counts(decisions),
            simulation_counts={
                st: sum(1 for d in decisions if d.simulation is not None and d.simulation.status.value == st)
                for st in ("NOT_RUN", "REVERT", "NO_EDGE", "NET_POSITIVE", "ERROR")
            },
        )
        return summary

    def _decision(self, candidate, state, reasons, provenance, simulation=None):
        d = OpportunityDecision(
            candidate=candidate, state=DecisionState.RAW, reasons=(), simulation=None, provenance=provenance
        )
        d = self.machine.transition(d, state, *reasons)
        if simulation is not None:
            d = OpportunityDecision(
                candidate=d.candidate,
                state=d.state,
                reasons=d.reasons,
                simulation=simulation,
                provenance=d.provenance,
            )
        if self.store is not None:
            self.store.append_decision(d)
        return d

    def _run_snapshot(self, snap: Snapshot, ref_ts: int, basis) -> list[OpportunityDecision]:
        cfg = self.config
        provenance = Provenance.LIVE if snap.provenance == "live" else Provenance.FIXTURE
        ctx = make_fixture_context(
            cfg.chain_id, snap.block_number, snap.timestamp, source=f"fixture_snapshot:{snap.provenance}"
        )
        pools = snap.pools()
        tokens = {}
        observations: list[PoolObservation] = []
        adapters: dict[str, VenueAdapter] = {}
        pools_by_id = {}
        try:
            for pool in pools:
                for sym in (pool.token_a, pool.token_b):
                    if sym not in tokens:
                        tokens[sym] = self.registry.token(sym)
                if pool.venue_id not in pools_by_id:
                    pools_by_id[pool.venue_id] = pool
                if isinstance(pool, ConstantProductPool):
                    obs = cp_pool_to_observation(
                        pool, tokens[pool.token_a], tokens[pool.token_b], ctx, provenance
                    )
                else:
                    obs = v3_pool_to_observation(
                        pool, tokens[pool.token_a], tokens[pool.token_b], ctx, provenance
                    )  # type: ignore[arg-type]
                observations.append(obs)
                adapters[pool.venue_id] = (
                    SushiV2Adapter(obs)
                    if obs.venue.kind.value == "constant_product"
                    else UniswapV3Adapter(obs)
                )
        except Exception as exc:  # noqa: BLE001 - malformed data -> invalid, never crash run
            return [
                self._decision(
                    None, DecisionState.REJECTED_INVALID, (f"observation build failed: {exc}",), provenance
                )
            ]
        if self.store is not None:
            for obs in observations:
                self.store.append_observation(obs)
        try:
            require_same_block([o.block for o in observations])
            require_fresh(ctx, ref_ts, cfg.max_observation_age_seconds)
        except CrossBlockObservationError as exc:
            return [self._decision(None, DecisionState.REJECTED_INVALID, (str(exc),), provenance)]
        except StaleObservationError as exc:
            return [self._decision(None, DecisionState.REJECTED_STALE, (str(exc),), provenance)]

        routes = build_routes(observations, cfg.borrow_token)
        if not routes:
            return [
                self._decision(
                    None,
                    DecisionState.REJECTED_NO_ROUTE,
                    (f"no two-venue route for {cfg.borrow_token}",),
                    provenance,
                )
            ]
        route_by_pair = {(r.buy_venue.venue_id, r.sell_venue.venue_id): r for r in routes}
        assumptions = cfg.to_cost_assumptions(gas_price_wei=snap.gas_price_wei)
        evals = self.scanner.scan(
            pools, cfg.borrow_token, cfg.token_decimals, assumptions, cfg.max_evals_per_direction
        )
        if not evals:
            return [
                self._decision(
                    None, DecisionState.REJECTED_NO_ROUTE, ("scanner found no quotable cycle",), provenance
                )
            ]
        cost_model = SingleCycleCostModel(assumptions, basis)
        backend = self.backend_factory(adapters, tokens)
        out: list[OpportunityDecision] = []
        for ev in evals:
            route = route_by_pair.get((ev.buy_venue, ev.sell_venue))
            if route is None:
                out.append(
                    self._decision(
                        None,
                        DecisionState.REJECTED_NO_ROUTE,
                        (f"no route for pair {ev.buy_venue}->{ev.sell_venue}",),
                        provenance,
                    )
                )
                continue
            costs = cost_model.evaluate(
                buy_pool=pools_by_id[ev.buy_venue],
                sell_pool=pools_by_id[ev.sell_venue],
                borrow_token=cfg.borrow_token,
                amount_in=ev.borrow_amount,
                token_decimals=cfg.token_decimals,
                block=ctx,
            )
            candidate = OpportunityCandidate(
                route=route,
                size=TradeSizeCandidate(cfg.borrow_token, ev.borrow_amount),
                quote_mid=ev.mid_amount,
                quote_out=ev.gross_out,
                costs=costs,
                block=ctx,
                provenance=provenance,
            )
            out.append(self._decide(candidate, backend))
        return out

    def _decide(self, candidate: OpportunityCandidate, backend: SimulationBackend) -> OpportunityDecision:
        cfg = self.config
        provenance = candidate.provenance
        if not candidate.costs.complete:
            return self._decision(
                candidate,
                DecisionState.COST_INCOMPLETE,
                (f"L1 basis {candidate.costs.l1_basis.value}: missing L1/L2 costs cannot be cost-complete",),
                provenance,
            )
        assert candidate.costs.net_profit is not None
        if candidate.costs.net_profit < cfg.min_profit_smallest:
            return self._decision(
                candidate,
                DecisionState.REJECTED_NO_NET_EDGE,
                (
                    (
                        f"net {candidate.costs.net_profit} < floor {cfg.min_profit_smallest} "
                        "under complete conservative costs"
                    ),
                ),
                provenance,
            )
        request = SimulationRequest(
            route=candidate.route,
            amount_in=candidate.size.amount,
            amount_out_min_a=candidate.quote_mid,
            amount_out_min_b=candidate.quote_out,
            min_profit=cfg.min_profit_smallest,
            deadline=candidate.block.block_timestamp + cfg.simulation_deadline_seconds,
            block=candidate.block,
            backend=SimulationBackendKind.FIXTURE,
            provenance=provenance,
            premium_ppm=cfg.premium_ppm,
        )
        d = OpportunityDecision(candidate=candidate, state=DecisionState.RAW, provenance=provenance)
        d = self.machine.transition(
            d, DecisionState.SIMULATION_REQUIRED, "complete-cost net above floor; simulation required"
        )
        result = backend.run(request)
        mapping = {
            SimulationStatus.NOT_RUN: DecisionState.SIMULATION_NOT_RUN,
            SimulationStatus.REVERT: DecisionState.SIMULATED_REVERT,
            SimulationStatus.NO_EDGE: DecisionState.SIMULATED_NO_EDGE,
            SimulationStatus.NET_POSITIVE: DecisionState.SIMULATED_NET_POSITIVE,
            SimulationStatus.ERROR: DecisionState.SIMULATED_REVERT,
        }
        state = mapping[result.status]
        d = self.machine.transition(d, state, result.reason, simulation=result)
        d = self.machine.transition(
            d, DecisionState.EXECUTION_DISABLED, "execution disabled by design; simulation only"
        )
        if self.store is not None:
            self.store.append_decision(d)
        return d


__all__ = ["OfflinePipeline"]
