"""Versioned, typed domain models for the offline pipeline.

Rules enforced here:
- token amounts are integers only (smallest units, explicit decimals);
- every profitability-relevant observation carries full BlockContext
  provenance (chain, block number/hash/timestamp, observation time, source);
- cost completeness is explicit: a CostBreakdown is complete only when an
  L1 basis exists (observed/estimated/assumed); MISSING => net is None;
- serialization is versioned (schema_version) and rejects newer schemas.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .enums import (
    DecisionState,
    L1CostBasis,
    Provenance,
    SimulationBackendKind,
    SimulationStatus,
    VenueKind,
)
from .errors import ArbBotError

SCHEMA_VERSION = 1


def _check_schema(data: dict) -> None:
    version = int(data.get("schema_version", 1))
    if version > SCHEMA_VERSION:
        raise ArbBotError(f"unsupported schema_version {version} > {SCHEMA_VERSION}")


@dataclass(frozen=True)
class TokenRef:
    symbol: str
    address: str | None
    decimals: int

    def __post_init__(self) -> None:
        if not self.symbol:
            raise ArbBotError("token symbol required")
        if not (0 <= self.decimals <= 255):
            raise ArbBotError(f"decimals out of range [0,255]: {self.decimals}")

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "symbol": self.symbol,
            "address": self.address,
            "decimals": self.decimals,
        }

    @classmethod
    def from_dict(cls, data: dict) -> TokenRef:
        _check_schema(data)
        return cls(str(data["symbol"]), data.get("address"), int(data["decimals"]))


@dataclass(frozen=True)
class VenueRef:
    venue_id: str
    kind: VenueKind
    fee_ppm: int

    def __post_init__(self) -> None:
        if not self.venue_id:
            raise ArbBotError("venue_id required")
        if not (0 <= self.fee_ppm < 1_000_000):
            raise ArbBotError(f"fee_ppm out of range: {self.fee_ppm}")

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "venue_id": self.venue_id,
            "kind": self.kind.value,
            "fee_ppm": self.fee_ppm,
        }

    @classmethod
    def from_dict(cls, data: dict) -> VenueRef:
        _check_schema(data)
        return cls(str(data["venue_id"]), VenueKind(str(data["kind"])), int(data["fee_ppm"]))


@dataclass(frozen=True)
class BlockContext:
    """Provenance anchor for every observation. Hash is None only when the
    source genuinely lacks it (e.g. legacy fixtures) — never invented."""

    chain_id: int
    block_number: int
    block_hash: str | None
    block_timestamp: int
    observed_at: int
    source: str
    collector_version: str | None = None

    def __post_init__(self) -> None:
        if self.chain_id <= 0:
            raise ArbBotError(f"chain_id must be positive: {self.chain_id}")
        if self.block_number < 0:
            raise ArbBotError(f"block_number negative: {self.block_number}")
        if self.block_timestamp <= 0:
            raise ArbBotError("block_timestamp must be positive")
        if not self.source:
            raise ArbBotError("block context source required")

    @property
    def age_seconds(self) -> int:
        return self.observed_at - self.block_timestamp

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "chain_id": self.chain_id,
            "block_number": self.block_number,
            "block_hash": self.block_hash,
            "block_timestamp": self.block_timestamp,
            "observed_at": self.observed_at,
            "source": self.source,
            "collector_version": self.collector_version,
        }

    @classmethod
    def from_dict(cls, data: dict) -> BlockContext:
        _check_schema(data)
        return cls(
            int(data["chain_id"]),
            int(data["block_number"]),
            data.get("block_hash"),
            int(data["block_timestamp"]),
            int(data["observed_at"]),
            str(data["source"]),
            data.get("collector_version"),
        )


@dataclass(frozen=True)
class PoolObservation:
    venue: VenueRef
    token_a: TokenRef
    token_b: TokenRef
    block: BlockContext
    provenance: Provenance
    reserve_a: int | None = None
    reserve_b: int | None = None
    price_b_per_a: str | None = None  # "num/den" for V3-spot approximations
    depth_a: int | None = None

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "venue": self.venue.to_dict(),
            "token_a": self.token_a.to_dict(),
            "token_b": self.token_b.to_dict(),
            "block": self.block.to_dict(),
            "provenance": self.provenance.value,
            "reserve_a": self.reserve_a,
            "reserve_b": self.reserve_b,
            "price_b_per_a": self.price_b_per_a,
            "depth_a": self.depth_a,
        }

    @classmethod
    def from_dict(cls, data: dict) -> PoolObservation:
        _check_schema(data)
        return cls(
            VenueRef.from_dict(data["venue"]),
            TokenRef.from_dict(data["token_a"]),
            TokenRef.from_dict(data["token_b"]),
            BlockContext.from_dict(data["block"]),
            Provenance(str(data["provenance"])),
            data.get("reserve_a"),
            data.get("reserve_b"),
            data.get("price_b_per_a"),
            data.get("depth_a"),
        )


@dataclass(frozen=True)
class QuoteObservation:
    venue: VenueRef
    token_in: str
    token_out: str
    amount_in: int
    amount_out: int
    block: BlockContext
    provenance: Provenance

    def __post_init__(self) -> None:
        if self.amount_in < 0 or self.amount_out < 0:
            raise ArbBotError("quote amounts must be non-negative integers")

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "venue": self.venue.to_dict(),
            "token_in": self.token_in,
            "token_out": self.token_out,
            "amount_in": self.amount_in,
            "amount_out": self.amount_out,
            "block": self.block.to_dict(),
            "provenance": self.provenance.value,
        }

    @classmethod
    def from_dict(cls, data: dict) -> QuoteObservation:
        _check_schema(data)
        return cls(
            VenueRef.from_dict(data["venue"]),
            str(data["token_in"]),
            str(data["token_out"]),
            int(data["amount_in"]),
            int(data["amount_out"]),
            BlockContext.from_dict(data["block"]),
            Provenance(str(data["provenance"])),
        )


@dataclass(frozen=True)
class ArbRoute:
    """Two-leg cycle: borrow token -> buy venue -> mid token -> sell venue -> borrow token."""

    borrow_token: str
    mid_token: str
    buy_venue: VenueRef
    sell_venue: VenueRef

    def __post_init__(self) -> None:
        if self.buy_venue.venue_id == self.sell_venue.venue_id:
            raise ArbBotError("route venues must differ")
        if self.borrow_token == self.mid_token:
            raise ArbBotError("route tokens must differ")

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "borrow_token": self.borrow_token,
            "mid_token": self.mid_token,
            "buy_venue": self.buy_venue.to_dict(),
            "sell_venue": self.sell_venue.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> ArbRoute:
        _check_schema(data)
        return cls(
            str(data["borrow_token"]),
            str(data["mid_token"]),
            VenueRef.from_dict(data["buy_venue"]),
            VenueRef.from_dict(data["sell_venue"]),
        )


@dataclass(frozen=True)
class TradeSizeCandidate:
    token: str
    amount: int  # smallest units, > 0

    def __post_init__(self) -> None:
        if self.amount <= 0:
            raise ArbBotError(f"trade size must be positive: {self.amount}")

    def to_dict(self) -> dict:
        return {"schema_version": SCHEMA_VERSION, "token": self.token, "amount": self.amount}

    @classmethod
    def from_dict(cls, data: dict) -> TradeSizeCandidate:
        _check_schema(data)
        return cls(str(data["token"]), int(data["amount"]))


@dataclass(frozen=True)
class CostBreakdown:
    gross_out: int
    borrow_amount: int
    flash_fee: int
    gas_cost: int
    l1_cost: int | None
    uncertainty_cost: int | None
    slippage_buffer: int
    net_profit: int | None
    l1_basis: L1CostBasis

    @property
    def complete(self) -> bool:
        return self.l1_cost is not None and self.uncertainty_cost is not None and self.net_profit is not None

    def __post_init__(self) -> None:
        if self.l1_basis is L1CostBasis.MISSING and self.complete:
            raise ArbBotError("missing L1 basis cannot be cost-complete")
        if self.l1_basis is not L1CostBasis.MISSING and self.l1_cost is None:
            raise ArbBotError("non-missing L1 basis requires an l1_cost value")

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "gross_out": self.gross_out,
            "borrow_amount": self.borrow_amount,
            "flash_fee": self.flash_fee,
            "gas_cost": self.gas_cost,
            "l1_cost": self.l1_cost,
            "uncertainty_cost": self.uncertainty_cost,
            "slippage_buffer": self.slippage_buffer,
            "net_profit": self.net_profit,
            "l1_basis": self.l1_basis.value,
            "complete": self.complete,
        }

    @classmethod
    def from_dict(cls, data: dict) -> CostBreakdown:
        _check_schema(data)
        return cls(
            int(data["gross_out"]),
            int(data["borrow_amount"]),
            int(data["flash_fee"]),
            int(data["gas_cost"]),
            data.get("l1_cost"),
            data.get("uncertainty_cost"),
            int(data["slippage_buffer"]),
            data.get("net_profit"),
            L1CostBasis(str(data["l1_basis"])),
        )


@dataclass(frozen=True)
class OpportunityCandidate:
    route: ArbRoute
    size: TradeSizeCandidate
    quote_mid: int
    quote_out: int
    costs: CostBreakdown
    block: BlockContext
    provenance: Provenance

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "route": self.route.to_dict(),
            "size": self.size.to_dict(),
            "quote_mid": self.quote_mid,
            "quote_out": self.quote_out,
            "costs": self.costs.to_dict(),
            "block": self.block.to_dict(),
            "provenance": self.provenance.value,
        }

    @classmethod
    def from_dict(cls, data: dict) -> OpportunityCandidate:
        _check_schema(data)
        return cls(
            ArbRoute.from_dict(data["route"]),
            TradeSizeCandidate.from_dict(data["size"]),
            int(data["quote_mid"]),
            int(data["quote_out"]),
            CostBreakdown.from_dict(data["costs"]),
            BlockContext.from_dict(data["block"]),
            Provenance(str(data["provenance"])),
        )


@dataclass(frozen=True)
class SimulationRequest:
    """Everything a simulation backend needs. Maps 1:1 onto the executor's
    SwapParams (routerA/routerB/pathA/pathB/amountOutMinA/amountOutMinB/
    minProfit/deadline) — see simulation/anvil.py; construction only,
    never signing or broadcasting."""

    route: ArbRoute
    amount_in: int
    amount_out_min_a: int
    amount_out_min_b: int
    min_profit: int
    deadline: int  # unix timestamp (executor compares block.timestamp)
    block: BlockContext
    backend: SimulationBackendKind
    provenance: Provenance
    premium_ppm: int = 500  # flash-loan premium basis for repayment simulation

    def to_swap_params(
        self, router_a: str, router_b: str, path_a: tuple[str, ...], path_b: tuple[str, ...]
    ) -> dict:
        """Executor SwapParams mapping (addresses supplied by the caller from
        the verified registry; this method performs no I/O)."""
        return {
            "routerA": router_a,
            "routerB": router_b,
            "pathA": list(path_a),
            "pathB": list(path_b),
            "amountOutMinA": self.amount_out_min_a,
            "amountOutMinB": self.amount_out_min_b,
            "minProfit": self.min_profit,
            "deadline": self.deadline,
        }

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "route": self.route.to_dict(),
            "amount_in": self.amount_in,
            "amount_out_min_a": self.amount_out_min_a,
            "amount_out_min_b": self.amount_out_min_b,
            "min_profit": self.min_profit,
            "deadline": self.deadline,
            "block": self.block.to_dict(),
            "backend": self.backend.value,
            "provenance": self.provenance.value,
            "premium_ppm": self.premium_ppm,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SimulationRequest:
        _check_schema(data)
        return cls(
            ArbRoute.from_dict(data["route"]),
            int(data["amount_in"]),
            int(data["amount_out_min_a"]),
            int(data["amount_out_min_b"]),
            int(data["min_profit"]),
            int(data["deadline"]),
            BlockContext.from_dict(data["block"]),
            SimulationBackendKind(str(data["backend"])),
            Provenance(str(data["provenance"])),
            int(data.get("premium_ppm", 500)),
        )


@dataclass(frozen=True)
class SimulationResult:
    backend: SimulationBackendKind
    status: SimulationStatus
    reason: str
    block: BlockContext
    provenance: Provenance
    final_balance_delta: int | None = None
    executor_would_revert: bool = False

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "backend": self.backend.value,
            "status": self.status.value,
            "reason": self.reason,
            "block": self.block.to_dict(),
            "provenance": self.provenance.value,
            "final_balance_delta": self.final_balance_delta,
            "executor_would_revert": self.executor_would_revert,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SimulationResult:
        _check_schema(data)
        return cls(
            SimulationBackendKind(str(data["backend"])),
            SimulationStatus(str(data["status"])),
            str(data["reason"]),
            BlockContext.from_dict(data["block"]),
            Provenance(str(data["provenance"])),
            data.get("final_balance_delta"),
            bool(data.get("executor_would_revert", False)),
        )


@dataclass(frozen=True)
class OpportunityDecision:
    candidate: OpportunityCandidate | None
    state: DecisionState
    reasons: tuple[str, ...] = ()
    simulation: SimulationResult | None = None
    provenance: Provenance = Provenance.FIXTURE

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "candidate": self.candidate.to_dict() if self.candidate else None,
            "state": self.state.value,
            "reasons": list(self.reasons),
            "simulation": self.simulation.to_dict() if self.simulation else None,
            "provenance": self.provenance.value,
        }

    @classmethod
    def from_dict(cls, data: dict) -> OpportunityDecision:
        _check_schema(data)
        return cls(
            OpportunityCandidate.from_dict(data["candidate"]) if data.get("candidate") else None,
            DecisionState(str(data["state"])),
            tuple(str(r) for r in data.get("reasons", [])),
            SimulationResult.from_dict(data["simulation"]) if data.get("simulation") else None,
            Provenance(str(data.get("provenance", "fixture"))),
        )


@dataclass(frozen=True)
class PipelineRunSummary:
    run_label: str
    config_digest: str
    execution_mode: str
    counts_by_state: dict[str, int]
    decisions: tuple[OpportunityDecision, ...] = field(default_factory=tuple)
    provenance_summary: dict[str, int] = field(default_factory=dict)
    simulation_counts: dict[str, int] = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "run_label": self.run_label,
            "config_digest": self.config_digest,
            "execution_mode": self.execution_mode,
            "counts_by_state": dict(self.counts_by_state),
            "decisions": [d.to_dict() for d in self.decisions],
            "provenance_summary": dict(self.provenance_summary),
            "simulation_counts": dict(self.simulation_counts),
        }
