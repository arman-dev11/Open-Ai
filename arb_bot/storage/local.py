"""Local JSONL storage with resume + duplicate handling.

Files live in a caller-chosen directory under the configured namespace
(default `architecture-dev-` prefix) so architecture-dev outputs never
collide with frozen collector data (`data/raw_observations.jsonl`).
Dedupe key = SHA-256 of canonical JSON; existing keys are reloaded on
open (resume), duplicates are skipped and counted.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..domain.errors import StorageError
from ..domain.models import OpportunityDecision, PoolObservation


def _key(record: dict) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class LocalJsonlStore:
    def __init__(self, root: Path, namespace: str = "architecture-dev-") -> None:
        self.root = Path(root)
        self.namespace = namespace
        self.root.mkdir(parents=True, exist_ok=True)
        self.observations_path = self.root / f"{namespace}observations.jsonl"
        self.decisions_path = self.root / f"{namespace}decisions.jsonl"
        self.skipped_duplicates = 0
        self._seen: dict[str, set[str]] = {
            "observations": self._load_keys(self.observations_path),
            "decisions": self._load_keys(self.decisions_path),
        }

    def _load_keys(self, path: Path) -> set[str]:
        keys: set[str] = set()
        if not path.exists():
            return keys
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                keys.add(_key(json.loads(line)))
            except ValueError as exc:
                raise StorageError(f"corrupt JSONL line in {path}: {exc}") from exc
        return keys

    def _append(self, kind: str, path: Path, record: dict) -> bool:
        key = _key(record)
        if key in self._seen[kind]:
            self.skipped_duplicates += 1
            return False
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        self._seen[kind].add(key)
        return True

    def append_observation(self, observation: PoolObservation) -> bool:
        return self._append("observations", self.observations_path, observation.to_dict())

    def append_decision(self, decision: OpportunityDecision) -> bool:
        return self._append("decisions", self.decisions_path, decision.to_dict())

    def load_decisions(self) -> list[OpportunityDecision]:
        decisions: list[OpportunityDecision] = []
        if not self.decisions_path.exists():
            return decisions
        for line in self.decisions_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                decisions.append(OpportunityDecision.from_dict(json.loads(line)))
        return decisions


__all__ = ["LocalJsonlStore"]
