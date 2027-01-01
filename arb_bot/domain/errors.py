"""Domain error hierarchy (all ValueError subclasses for ergonomic handling)."""

from __future__ import annotations


class ArbBotError(ValueError):
    """Base for architecture-domain errors."""


class ConfigError(ArbBotError):
    """Invalid or unsafe configuration (including non-disabled execution)."""


class InvalidTransitionError(ArbBotError):
    """Decision state machine rejected a transition."""


class StaleObservationError(ArbBotError):
    """Observation older than the configured maximum age."""


class CrossBlockObservationError(ArbBotError):
    """Dependent observations pinned to different blocks (phantom-spread risk)."""


class VenueQuoteError(ArbBotError):
    """Venue adapter could not produce a quote (empty/malformed pool state)."""


class RegistryValidationError(ArbBotError):
    """Verified registry failed validation (addresses/decimals)."""


class StorageError(ArbBotError):
    """Local storage failure (corrupt line, IO)."""
