"""Block-context construction and provenance checks (staleness / cross-block).

The frozen collector's pinned-block discipline is mirrored here as pure
checks over BlockContext values: dependent observations for one decision
must share chain+block, and age is measured against a caller-supplied
reference time (deterministic for fixture replay — never wall-clock).
"""

from __future__ import annotations

from typing import Protocol

from ..domain.errors import CrossBlockObservationError, StaleObservationError
from ..domain.models import BlockContext


class BlockContextProvider(Protocol):
    def context_for(self, block_number: int) -> BlockContext: ...


class FixtureBlockContextProvider:
    """Serves contexts derived from fixture snapshots (hash unavailable —
    recorded as None, never invented)."""

    def __init__(self, contexts: dict[int, BlockContext]) -> None:
        self._contexts = dict(contexts)

    def context_for(self, block_number: int) -> BlockContext:
        try:
            return self._contexts[block_number]
        except KeyError:
            raise CrossBlockObservationError(f"no fixture block context for block {block_number}") from None


def make_fixture_context(
    chain_id: int, block_number: int, timestamp: int, source: str = "fixture_snapshot"
) -> BlockContext:
    return BlockContext(
        chain_id=chain_id,
        block_number=block_number,
        block_hash=None,
        block_timestamp=timestamp,
        observed_at=timestamp,
        source=source,
        collector_version=None,
    )


def require_same_block(contexts: list[BlockContext]) -> BlockContext:
    """All dependent observations must be pinned to one block."""
    if not contexts:
        raise CrossBlockObservationError("no block contexts supplied")
    first = contexts[0]
    for ctx in contexts[1:]:
        if ctx.chain_id != first.chain_id or ctx.block_number != first.block_number:
            raise CrossBlockObservationError(
                f"cross-block observations: {first.block_number} vs {ctx.block_number} "
                f"(chain {first.chain_id} vs {ctx.chain_id})"
            )
        if first.block_hash is not None and ctx.block_hash is not None and ctx.block_hash != first.block_hash:
            raise CrossBlockObservationError(
                f"same number but different hashes at block {first.block_number}"
            )
    return first


def require_fresh(ctx: BlockContext, reference_ts: int, max_age_seconds: int) -> None:
    """Staleness: block timestamp too far behind the reference time."""
    age = reference_ts - ctx.block_timestamp
    if age > max_age_seconds:
        raise StaleObservationError(
            f"block {ctx.block_number} stale: age {age}s > max {max_age_seconds}s "
            f"(block_ts={ctx.block_timestamp} ref={reference_ts})"
        )


__all__ = [
    "BlockContextProvider",
    "FixtureBlockContextProvider",
    "make_fixture_context",
    "require_fresh",
    "require_same_block",
]
