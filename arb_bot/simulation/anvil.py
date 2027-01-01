"""Anvil fork simulation backend.

Fully wired request/command construction, but execution only proceeds
when ALL prerequisites exist (anvil binary, forge, fork URL via env,
explicit allow flag). Otherwise returns NOT_RUN with the missing
prerequisites named. The RPC URL value is never placed in results,
logs, or raised errors (env var name only).

This backend never signs, broadcasts, deploys, or funds anything: the
fork runs locally against a pinned block via the existing gated
ForkArb.t.sol harness (FORK_EXECUTE=1 local attempt).
"""

from __future__ import annotations

import os
import shutil
import subprocess

from ..domain.enums import Provenance, SimulationBackendKind, SimulationStatus
from ..domain.models import SimulationRequest, SimulationResult

RPC_ENV = "ARBITRUM_RPC_URL"  # env var NAME only; value never recorded


def anvil_prerequisites(allow: bool) -> list[str]:
    """Missing prerequisites (empty = ready). Presence booleans only."""
    missing: list[str] = []
    if not allow:
        missing.append("allow_anvil_simulation=False in config")
    if shutil.which("anvil") is None:
        missing.append("anvil binary not found on PATH")
    if shutil.which("forge") is None:
        missing.append("forge binary not found on PATH")
    if not os.environ.get(RPC_ENV, "").strip():
        missing.append(f"{RPC_ENV} env var not set")
    return missing


def build_forge_command(request: SimulationRequest) -> list[str]:
    """Command to run the gated local-fork harness at the request's pinned
    block. The fork URL is passed via environment by the caller — never
    embedded in argv (argv is loggable)."""
    return ["forge", "test", "--match-contract", "ForkArbTest", "-vv"]


def swap_params_preview(
    request: SimulationRequest, router_a: str, router_b: str, path_a: tuple[str, ...], path_b: tuple[str, ...]
) -> dict:
    """Executor SwapParams mapping for operator inspection (no broadcast)."""
    return request.to_swap_params(router_a, router_b, path_a, path_b)


class AnvilSimulationBackend:
    def __init__(self, allow: bool = False, timeout_seconds: int = 300) -> None:
        self._allow = allow
        self._timeout = timeout_seconds

    def run(self, request: SimulationRequest) -> SimulationResult:
        missing = anvil_prerequisites(self._allow)
        if missing:
            return SimulationResult(
                SimulationBackendKind.ANVIL,
                SimulationStatus.NOT_RUN,
                "prerequisites unavailable: " + "; ".join(missing),
                request.block,
                Provenance.FORK,
            )
        env = dict(os.environ)
        env["FORK_EXECUTE"] = "1"
        env["FORK_BLOCK_NUMBER"] = str(request.block.block_number)
        try:
            proc = subprocess.run(
                build_forge_command(request),
                capture_output=True,
                text=True,
                timeout=self._timeout,
                env=env,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return SimulationResult(
                SimulationBackendKind.ANVIL,
                SimulationStatus.ERROR,
                f"forge invocation failed: {type(exc).__name__}",
                request.block,
                Provenance.FORK,
            )
        # Output is treated as untrusted evidence: only a clean exit with an
        # explicit success marker may be reported, and even then it remains a
        # local-fork simulation label — never realized profit.
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode == 0 and "ForkExecuteOutcome" in out and "succeeded: true" in out:
            return SimulationResult(
                SimulationBackendKind.ANVIL,
                SimulationStatus.NET_POSITIVE,
                "local Anvil fork cycle completed with positive delta "
                "(simulation only; requires trace review before any reliance)",
                request.block,
                Provenance.FORK,
            )
        return SimulationResult(
            SimulationBackendKind.ANVIL,
            SimulationStatus.REVERT,
            f"local fork attempt did not demonstrate a profitable cycle "
            f"(forge exit {proc.returncode}); no-edge/revert is a failure path",
            request.block,
            Provenance.FORK,
            executor_would_revert=True,
        )


__all__ = [
    "RPC_ENV",
    "AnvilSimulationBackend",
    "anvil_prerequisites",
    "build_forge_command",
    "swap_params_preview",
]
