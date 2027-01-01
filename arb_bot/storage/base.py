"""Storage protocols: append-only observation/decision persistence."""

from __future__ import annotations

from typing import Protocol

from ..domain.models import OpportunityDecision, PoolObservation


class ResultStore(Protocol):
    def append_observation(self, observation: PoolObservation) -> bool:
        """Append if new (dedupe by canonical content). True if written."""
        ...

    def append_decision(self, decision: OpportunityDecision) -> bool: ...

    def load_decisions(self) -> list[OpportunityDecision]: ...


__all__ = ["ResultStore"]
