"""Simulation backend protocol. Backends return SimulationResult with an
explicit label; no backend may claim live execution or realized profit."""

from __future__ import annotations

from typing import Protocol

from ..domain.models import SimulationRequest, SimulationResult


class SimulationBackend(Protocol):
    def run(self, request: SimulationRequest) -> SimulationResult: ...


__all__ = ["SimulationBackend"]
