"""Read-only JSON-RPC client + ABI codecs for live (operator-supplied RPC) quotes.

Status honesty: encoding/decoding is unit-tested offline against synthetic return data.
No live call has been executed from the authoring sandbox (network policy allows only
allowlisted hosts there) — run one read-only quote on your own RPC and compare against
a block explorer / Tenderly-style simulation before trusting sizes. See GO_NO_GO.md.
This module NEVER sends transactions and never handles private keys.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable

from .addresses import CONTRACTS, TOKENS
from .keccak import function_selector


class RpcError(RuntimeError):
    pass


# --- ABI encoding helpers (static types only, plus one dynamic array) -----------


def _u256(value: int) -> bytes:
    if value < 0 or value >= 1 << 256:
        raise ValueError(f"uint256 out of range: {value}")
    return value.to_bytes(32, "big")


def _addr_word(address: str) -> bytes:
    addr = address.lower().removeprefix("0x")
    if len(addr) != 40:
        raise ValueError(f"bad address: {address!r}")
    return b"\x00" * 12 + bytes.fromhex(addr)


def encode_get_amounts_out(amount_in: int, path: list[str]) -> bytes:
    """IUniswapV2Router02/SushiRouter.getAmountsOut(uint256,address[])"""
    if len(path) < 2:
        raise ValueError("path needs >= 2 addresses")
    head = _u256(amount_in) + _u256(64)  # offset to tail: 2 words after selector
    tail = _u256(len(path)) + b"".join(_addr_word(p) for p in path)
    return function_selector("getAmountsOut(uint256,address[])") + head + tail


def encode_quote_exact_input_single(
    token_in: str,
    token_out: str,
    fee_ppm: int,
    amount_in: int,
    sqrt_price_limit_x96: int = 0,
) -> bytes:
    """IQuoterV2.quoteExactInputSingle((address,address,uint256,uint24,uint160)).

    Deployed QuoterV2 struct order is (tokenIn, tokenOut, amountIn, fee,
    sqrtPriceLimitX96) — NO recipient field (that is SwapRouter02's struct).
    Verified against Uniswap v3-periphery IQuoterV2 source after wrong-guess
    encodings reverted live from CI (V1 selector f7729d43, then a
    recipient-inserted 6-word struct 505980ab). QuoterV2 hardcodes
    recipient=itself internally.
    """
    # V3 uint24 fee equals fee_ppm for standard tiers: 100 (0.01%), 500 (0.05%), 3000 (0.3%).
    fee = fee_ppm
    if not (0 < fee < 1_000_000):
        raise ValueError(f"V3 fee out of range: {fee}")
    return (
        function_selector("quoteExactInputSingle((address,address,uint256,uint24,uint160))")
        + _addr_word(token_in)
        + _addr_word(token_out)
        + _u256(amount_in)
        + _u256(fee)
        + _u256(sqrt_price_limit_x96)
    )


def encode_get_reserves() -> bytes:
    return function_selector("getReserves()")


def encode_slot0() -> bytes:
    return function_selector("slot0()")


def encode_factory() -> bytes:
    return function_selector("factory()")


def encode_flashloan_premium_total() -> bytes:
    return function_selector("FLASHLOAN_PREMIUM_TOTAL()")


def encode_decimals() -> bytes:
    return function_selector("decimals()")


def encode_get_pair(token_a: str, token_b: str) -> bytes:
    return function_selector("getPair(address,address)") + _addr_word(token_a) + _addr_word(token_b)


def encode_token0() -> bytes:
    return function_selector("token0()")


def encode_token1() -> bytes:
    return function_selector("token1()")


def encode_liquidity() -> bytes:
    return function_selector("liquidity()")


def encode_balance_of(account: str) -> bytes:
    return function_selector("balanceOf(address)") + _addr_word(account)


# --- ABI decoding helpers ---------------------------------------------------------


def decode_uint256_first(data: bytes) -> int:
    if len(data) < 32:
        raise RpcError(f"returndata too short for uint256: {len(data)} bytes")
    return int.from_bytes(data[:32], "big")


def decode_address_first(data: bytes) -> str:
    if len(data) < 32:
        raise RpcError("returndata too short for address")
    return "0x" + data[12:32].hex()


def decode_get_reserves(data: bytes) -> tuple[int, int, int]:
    if len(data) < 96:
        raise RpcError(f"getReserves returndata too short: {len(data)} bytes")
    return tuple(int.from_bytes(data[i * 32 : (i + 1) * 32], "big") for i in range(3))  # type: ignore[return-value]


def decode_slot0(data: bytes) -> tuple[int, int]:
    """(sqrtPriceX96 uint160, tick int24 sign-extended) — first two slot0 words."""
    if len(data) < 64:
        raise RpcError(f"slot0 returndata too short: {len(data)} bytes")
    sqrt_price = int.from_bytes(data[:32], "big")
    tick = int.from_bytes(data[32:64], "big", signed=True)
    return sqrt_price, tick


def decode_amounts_out(data: bytes) -> list[int]:
    """Decode uint256[] return (offset, length, elements...)."""
    if len(data) < 64:
        raise RpcError("getAmountsOut returndata too short")
    offset = int.from_bytes(data[:32], "big")
    if offset + 32 > len(data):
        raise RpcError("getAmountsOut offset out of bounds")
    length = int.from_bytes(data[offset : offset + 32], "big")
    amounts = []
    for i in range(length):
        word = data[offset + 32 + i * 32 : offset + 64 + i * 32]
        if len(word) < 32:
            raise RpcError("getAmountsOut truncated")
        amounts.append(int.from_bytes(word, "big"))
    return amounts


# --- Client ------------------------------------------------------------------------

Transport = Callable[[dict], dict]


USER_AGENT = "open-ai-arb/0.1 (+https://github.com/arman-dev11/Open-Ai)"


def _urllib_transport_factory(url: str, timeout: float) -> Transport:
    def transport(payload: dict) -> dict:
        # Explicit User-Agent: the urllib default ("Python-urllib/x") is
        # rejected with HTTP 403 by Cloudflare-fronted public RPC endpoints
        # (observed against arb1.arbitrum.io from CI). Identify honestly.
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    return transport


class JsonRpcClient:
    def __init__(self, url: str, timeout: float = 15.0, transport: Transport | None = None):
        if not url and transport is None:
            raise ValueError("RPC url required (set ARBITRUM_RPC_URL); refusing empty endpoint")
        self._url = url
        self._transport = transport or _urllib_transport_factory(url, timeout)
        self._next_id = 1

    def call(self, method: str, params: list) -> object:
        payload = {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params}
        self._next_id += 1
        try:
            response = self._transport(payload)
        except Exception as exc:  # network/HTTP failures surface as RpcError, never silent
            raise RpcError(f"transport failed for {method}: {exc}") from exc
        if "error" in response:
            ctx = method
            if method == "eth_call" and params and isinstance(params[0], dict):
                # Target + 4-byte selector identify the reverting call without
                # leaking anything sensitive (public chain data). Essential for
                # diagnosing live verification failures from CI annotations.
                ctx = (
                    f"eth_call(to={params[0].get('to', '?')}, selector={str(params[0].get('data', ''))[:10]})"
                )
            raise RpcError(f"RPC error for {ctx}: {response['error']}")
        if "result" not in response:
            raise RpcError(f"RPC response missing result for {method}: {response!r}")
        return response["result"]

    def _hex_int(self, method: str) -> int:
        result = self.call(method, [])
        if not isinstance(result, str):
            raise RpcError(f"{method} returned non-string result: {result!r}")
        return int(result, 16)

    def block_number(self) -> int:
        return self._hex_int("eth_blockNumber")

    def gas_price_wei(self) -> int:
        return self._hex_int("eth_gasPrice")

    def eth_call(self, to: str, data: bytes, block: str = "latest") -> bytes:
        result = self.call("eth_call", [{"to": to, "data": "0x" + data.hex()}, block])
        if not isinstance(result, str) or not result.startswith("0x"):
            raise RpcError(f"unexpected eth_call result: {result!r}")
        return bytes.fromhex(result[2:])


ARB_SYS_ADDRESS = "0x0000000000000000000000000000000000000064"  # ArbSys precompile
ARB_GASINFO_ADDRESS = "0x000000000000000000000000000000000000006c"  # ArbGasInfo precompile


class LiveQuoteSource:
    """Read-only live quotes. Requires an operator-supplied Arbitrum RPC URL.

    Every read accepts a pinned ``block`` (hex quantity or "latest"): dependent
    quotes/reserves/state for one observation MUST be taken at the same block —
    "latest" across sequential calls on a 0.25s-block chain silently mixes
    blocks and can manufacture phantom spreads (see collect_live.py).
    """

    def __init__(self, client: JsonRpcClient):
        self._client = client

    def sushi_amounts_out(
        self, amount_in: int, path_addresses: list[str], block: str = "latest"
    ) -> list[int]:
        router = CONTRACTS["SUSHI_V2_ROUTER"].address
        data = encode_get_amounts_out(amount_in, path_addresses)
        return decode_amounts_out(self._client.eth_call(router, data, block))

    def uniswap_v3_quote(
        self,
        token_in: str,
        token_out: str,
        fee_ppm: int,
        amount_in: int,
        block: str = "latest",
    ) -> int:
        quoter = CONTRACTS["UNISWAP_V3_QUOTERV2"].address
        data = encode_quote_exact_input_single(token_in, token_out, fee_ppm, amount_in)
        return decode_uint256_first(self._client.eth_call(quoter, data, block))

    def aave_flashloan_premium_ppm(self, block: str = "latest") -> int:
        """FLASHLOAN_PREMIUM_TOTAL is expressed in bps (Aave docs); ppm = bps * 100.

        Default 5 bps -> 500 ppm (0.05%). Read on-chain; never trust the default live.
        """
        pool = CONTRACTS["AAVE_V3_POOL"].address
        bps = decode_uint256_first(self._client.eth_call(pool, encode_flashloan_premium_total(), block))
        return bps * 100

    def arb_l1_basefee_wei(self, block: str = "latest") -> int:
        """ArbSys getL1BaseFee(): L1 basefee estimate ArbOS charges for posting data.

        Feeds the L1-fee component of the cost model (profit.l1_fee_in_token).
        Precompile eth_call only; fails closed (raises) if unsupported.
        """
        return decode_uint256_first(
            self._client.eth_call(ARB_SYS_ADDRESS, function_selector("getL1BaseFee()"), block)
        )

    def arb_gasinfo_l1_basefee_estimate(self, block: str = "latest") -> int:
        """ArbGasInfo.getL1BaseFeeEstimate() (0xf5d6ded7): maintained replacement
        for the removed ArbSys.getL1BaseFee (absent from current nitro IArbSys
        dispatch — unknown selectors burn-all-gas revert). Returns the ArbOS
        L1-price estimate in wei; an ESTIMATE (lags spikes), so cost use must
        stay behind the uncertainty uplift and be labelled as estimate-based.
        """
        return decode_uint256_first(
            self._client.eth_call(ARB_GASINFO_ADDRESS, function_selector("getL1BaseFeeEstimate()"), block)
        )

    def arb_l1_block_number(self, block: str = "latest") -> int:
        """ArbSys getL1BlockNumber(): L1 block associated with an L2 block.

        Provenance diagnostic for fork block-number semantics (see
        scripts/fork_provenance.py).
        """
        return decode_uint256_first(
            self._client.eth_call(ARB_SYS_ADDRESS, function_selector("getL1BlockNumber()"), block)
        )

    def router_factory(self, router_address: str, block: str = "latest") -> str:
        return decode_address_first(self._client.eth_call(router_address, encode_factory(), block))

    def verify_sushi_router(self, block: str = "latest") -> bool:
        """DECISIONS.md D2 gate: router.factory() must equal the expected Sushi factory.

        Fail-closed: a reverting factory() (wrong/EOA disputed router address)
        returns False rather than raising — the collector then records a raw
        observation with sushi_router_verified=false and refuses any derived
        Sushi snapshot. Never treats an unverifiable router as verified.
        """
        try:
            actual = self.router_factory(CONTRACTS["SUSHI_V2_ROUTER"].address, block).lower()
        except RpcError:
            return False
        expected = CONTRACTS["SUSHI_V2_FACTORY"].address.lower()
        return actual == expected


def weth_usdc_paths() -> dict[str, list[str]]:
    """Convenience address paths for the v1 pair (native USDC — DECISIONS.md D3)."""
    weth = TOKENS["WETH"].address
    usdc = TOKENS["USDC"].address
    return {"USDC->WETH": [usdc, weth], "WETH->USDC": [weth, usdc]}
