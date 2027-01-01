"""Domain enumerations for the modular offline pipeline.

These are plain string enums so serialized records stay JSON-stable.
No enum value enables real execution: the terminal state is always
EXECUTION_DISABLED for simulated paths (see domain/transitions.py).
"""

from __future__ import annotations

from enum import Enum


class VenueKind(str, Enum):
    CONSTANT_PRODUCT = "constant_product"
    V3_SPOT_APPROX = "v3_spot_approx"


class Provenance(str, Enum):
    FIXTURE = "fixture"
    LIVE = "live"
    MOCK = "mock"
    FORK = "fork"


class L1CostBasis(str, Enum):
    """How the L1 posting-fee input was obtained (cost completeness)."""

    OBSERVED = "observed"  # exact observed L1 basefee at the pinned block
    OBSERVED_ESTIMATE = "observed_estimate"  # ArbGasInfo estimate at the pin
    ASSUMED = "assumed"  # explicit offline assumption (fixture replay only)
    MISSING = "missing"  # no basis -> cost-incomplete, never zero-cost


class DecisionState(str, Enum):
    RAW = "RAW"
    REJECTED_INVALID = "REJECTED_INVALID"
    REJECTED_STALE = "REJECTED_STALE"
    REJECTED_NO_ROUTE = "REJECTED_NO_ROUTE"
    REJECTED_NO_NET_EDGE = "REJECTED_NO_NET_EDGE"
    COST_INCOMPLETE = "COST_INCOMPLETE"
    SIMULATION_REQUIRED = "SIMULATION_REQUIRED"
    SIMULATION_NOT_RUN = "SIMULATION_NOT_RUN"
    SIMULATED_REVERT = "SIMULATED_REVERT"
    SIMULATED_NO_EDGE = "SIMULATED_NO_EDGE"
    SIMULATED_NET_POSITIVE = "SIMULATED_NET_POSITIVE"
    EXECUTION_DISABLED = "EXECUTION_DISABLED"


class SimulationBackendKind(str, Enum):
    FIXTURE = "fixture"
    ANVIL = "anvil"


class SimulationStatus(str, Enum):
    NOT_RUN = "NOT_RUN"
    REVERT = "REVERT"
    NO_EDGE = "NO_EDGE"
    NET_POSITIVE = "NET_POSITIVE"
    ERROR = "ERROR"
