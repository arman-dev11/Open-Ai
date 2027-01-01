"""Storage layer (local append-only JSONL; resumable, deduped)."""

from .base import ResultStore
from .local import LocalJsonlStore

__all__ = ["LocalJsonlStore", "ResultStore"]
