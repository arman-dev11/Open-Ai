"""Read-only RPC boundary.

`ReadOnlyRpc` is the protocol the architecture depends on. The only
implementation shipped is an adapter over the existing `JsonRpcClient`
(arb_bot.rpc) — no parallel client. There is deliberately NO send/sign
method anywhere in this interface.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..rpc import JsonRpcClient, LiveQuoteSource


@runtime_checkable
class ReadOnlyRpc(Protocol):
    def eth_call(self, to: str, data: str, block: str = "latest") -> str:
        """Raw eth_call returning 0x-prefixed hex data (read-only)."""
        ...

    def block_number(self) -> int: ...

    def chain_id(self) -> int: ...


class JsonRpcReadOnlyAdapter:
    """Wraps the existing JsonRpcClient behind the ReadOnlyRpc protocol."""

    def __init__(self, client: JsonRpcClient) -> None:
        self._client = client

    def eth_call(self, to: str, data: str, block: str = "latest") -> str:
        raw = bytes.fromhex(data.removeprefix("0x"))
        result = self._client.eth_call(to, raw, block)
        return "0x" + result.hex()

    def block_number(self) -> int:
        return self._client.block_number()

    def chain_id(self) -> int:
        result = self._client.call("eth_chainId", [])
        return int(result, 16) if isinstance(result, str) else 0


def live_quote_source(rpc: ReadOnlyRpc) -> LiveQuoteSource:
    """Bridge to the existing live-quote reader (only valid for the adapter)."""
    if not isinstance(rpc, JsonRpcReadOnlyAdapter):
        raise TypeError("LiveQuoteSource requires JsonRpcReadOnlyAdapter")
    return LiveQuoteSource(rpc._client)


__all__ = ["JsonRpcClient", "JsonRpcReadOnlyAdapter", "LiveQuoteSource", "ReadOnlyRpc", "live_quote_source"]
