"""Explicit decision state machine.

Graph (terminal states have no outgoing edges):

  RAW -> REJECTED_INVALID | REJECTED_STALE | REJECTED_NO_ROUTE |
         COST_INCOMPLETE | REJECTED_NO_NET_EDGE | SIMULATION_REQUIRED
  SIMULATION_REQUIRED -> SIMULATION_NOT_RUN | SIMULATED_REVERT |
         SIMULATED_NO_EDGE | SIMULATED_NET_POSITIVE
  SIMULATION_NOT_RUN | SIMULATED_* -> EXECUTION_DISABLED

Invariants encoded by the pipeline (machine enforces the graph only):
- missing L1 basis can never reach SIMULATION_REQUIRED (COST_INCOMPLETE);
- SIMULATED_NO_EDGE is a failure-path result (atomic revert), never success;
- SIMULATED_NET_POSITIVE is a simulation label, never realized profit;
- EXECUTION_DISABLED is the only post-simulation terminal — no state
  enables signing, broadcast, deployment, or live trading.
"""

from __future__ import annotations

from dataclasses import replace

from .enums import DecisionState
from .errors import InvalidTransitionError
from .models import OpportunityDecision

_ALLOWED: dict[DecisionState, frozenset[DecisionState]] = {
    DecisionState.RAW: frozenset(
        {
            DecisionState.REJECTED_INVALID,
            DecisionState.REJECTED_STALE,
            DecisionState.REJECTED_NO_ROUTE,
            DecisionState.COST_INCOMPLETE,
            DecisionState.REJECTED_NO_NET_EDGE,
            DecisionState.SIMULATION_REQUIRED,
        }
    ),
    DecisionState.SIMULATION_REQUIRED: frozenset(
        {
            DecisionState.SIMULATION_NOT_RUN,
            DecisionState.SIMULATED_REVERT,
            DecisionState.SIMULATED_NO_EDGE,
            DecisionState.SIMULATED_NET_POSITIVE,
        }
    ),
    DecisionState.SIMULATION_NOT_RUN: frozenset({DecisionState.EXECUTION_DISABLED}),
    DecisionState.SIMULATED_REVERT: frozenset({DecisionState.EXECUTION_DISABLED}),
    DecisionState.SIMULATED_NO_EDGE: frozenset({DecisionState.EXECUTION_DISABLED}),
    DecisionState.SIMULATED_NET_POSITIVE: frozenset({DecisionState.EXECUTION_DISABLED}),
    DecisionState.REJECTED_INVALID: frozenset(),
    DecisionState.REJECTED_STALE: frozenset(),
    DecisionState.REJECTED_NO_ROUTE: frozenset(),
    DecisionState.REJECTED_NO_NET_EDGE: frozenset(),
    DecisionState.COST_INCOMPLETE: frozenset(),
    DecisionState.EXECUTION_DISABLED: frozenset(),
}

TERMINAL_STATES = frozenset(s for s, outs in _ALLOWED.items() if not outs)


class DecisionStateMachine:
    """Validates and applies state transitions to OpportunityDecision."""

    def can_transition(self, current: DecisionState, target: DecisionState) -> bool:
        return target in _ALLOWED.get(current, frozenset())

    def transition(
        self,
        decision: OpportunityDecision,
        target: DecisionState,
        *reasons: str,
        simulation: object = None,
    ) -> OpportunityDecision:
        if not self.can_transition(decision.state, target):
            raise InvalidTransitionError(f"invalid transition {decision.state.value} -> {target.value}")
        return replace(
            decision,
            state=target,
            reasons=decision.reasons + tuple(reasons),
            simulation=simulation if simulation is not None else decision.simulation,  # type: ignore[arg-type]
        )
