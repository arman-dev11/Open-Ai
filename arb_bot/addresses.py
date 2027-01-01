"""Verified Arbitrum One (42161) contract registry.

Every entry names its source. `status` is either:
- "verified_official_docs": confirmed in the protocol's own docs (Uniswap / Arbitrum / Aave).
- "verify_onchain_before_live": secondary-source conflict or address-book-only provenance;
  MUST be confirmed with an on-chain read (e.g. router.factory()) before any live use.

Tokens: native USDC and bridged USDC.e are DIFFERENT tokens (see DECISIONS.md D3).
"""

from __future__ import annotations

from dataclasses import dataclass

from .keccak import checksum_address

CHAIN_ID = 42161
CHAIN_NAME = "Arbitrum One"

VERIFIED = "verified_official_docs"
VERIFY_ONCHAIN = "verify_onchain_before_live"


@dataclass(frozen=True)
class Token:
    symbol: str
    address: str  # as published by the source (case preserved)
    decimals: int
    notes: str = ""


@dataclass(frozen=True)
class ContractEntry:
    name: str
    address: str  # as published by the source (case preserved)
    source_url: str
    status: str
    notes: str = ""


# --- Tokens (official sources) -------------------------------------------------
# WETH: Uniswap Arbitrum deployments page (Wrapped Native Token table).
# USDC / USDC.e: Arbitrum Bridge docs ("USDC on Arbitrum One" table).
TOKENS = {
    "WETH": Token(
        "WETH",
        "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1",
        18,
        "Wrapped native ETH on Arbitrum.",
    ),
    "USDC": Token(
        "USDC",
        "0xaf88d065e77c8cC2239327C5EDb3A432268e5831",
        6,
        "Arbitrum-native USDC (Circle). v1 cycle numeraire.",
    ),
    "USDC.e": Token(
        "USDC.e",
        "0xff970a61a04b1ca14834a43f5de4533ebddb5cc8",
        6,
        "Bridged USDC from Ethereum. Distinct token from native USDC — do not mix in v1 cycles.",
    ),
}

_UNISWAP_V3_PAGE = "https://docs.uniswap.org/contracts/v3/reference/deployments/arbitrum-deployments"
_UNISWAP_V2_PAGE = "https://docs.uniswap.org/contracts/v2/reference/smart-contracts/v2-deployments"

CONTRACTS = {
    "UNISWAP_V3_FACTORY": ContractEntry(
        "UniswapV3Factory",
        "0x1F98431c8aD98523631AE4a59f267346ea31F984",
        _UNISWAP_V3_PAGE,
        VERIFIED,
        "getPool(tokenA, tokenB, fee) derives each V3 pool address.",
    ),
    "UNISWAP_V3_QUOTERV2": ContractEntry(
        "Uniswap V3 QuoterV2",
        "0x61fFE014bA17989E743c5F6cB21bF9697530B21e",
        _UNISWAP_V3_PAGE,
        VERIFIED,
        "Read-only quoting via eth_call: quoteExactInputSingle. REQUIRED for live V3 sizing.",
    ),
    "UNISWAP_V3_SWAPROUTER02": ContractEntry(
        "Uniswap SwapRouter02",
        "0x68b3465833fb72A70ecDF485E0e4C7bD8665Fc45",
        _UNISWAP_V3_PAGE,
        VERIFIED,
        "V2+V3 multicall swap router.",
    ),
    "UNISWAP_V2_FACTORY": ContractEntry(
        "UniswapV2Factory (Arbitrum)",
        "0xf1D7CC64Fb4452F05c498126312eBE29f30Fbcf9",
        _UNISWAP_V2_PAGE,
        VERIFIED,
    ),
    "UNISWAP_V2_ROUTER02": ContractEntry(
        "UniswapV2 Router02 (Arbitrum)",
        "0x4752ba5dbc23f44d87826276bf6fd6b1c372ad24",
        _UNISWAP_V2_PAGE,
        VERIFIED,
        "getAmountsOut / swapExactTokensForTokens.",
    ),
    "SUSHI_V2_FACTORY": ContractEntry(
        "SushiSwap V2 Factory (Arbitrum)",
        "0xc35DADB65012eC5796536bD9864eD8773aBc74C4",
        "https://docs.eco.com/sauce-sdk/reference/protocols/sushiswap-v2",
        VERIFY_ONCHAIN,
        "Standard Sushi deployment across Fantom/Polygon/BSC/Arbitrum. Confirm via router.factory().",
    ),
    "SUSHI_V2_ROUTER": ContractEntry(
        "SushiSwap V2 Router (Arbitrum)",
        "0x1b02dA8Cb0d097eB8D57A175b88c7D8b47997506",
        "https://docs.eco.com/sauce-sdk/reference/protocols/sushiswap-v2",
        VERIFY_ONCHAIN,
        "CONFLICT: a secondary source lists 0xf2614A233c7C3e7f08b1F887Ba133a13f1eb2c55. "
        "MUST verify router.factory() on-chain before any use (DECISIONS.md D2).",
    ),
    "AAVE_V3_POOL": ContractEntry(
        "Aave V3 Pool (Arbitrum)",
        "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
        "https://aave.com/docs/aave-v3/smart-contracts/pool",
        VERIFY_ONCHAIN,
        "flashLoanSimple receiver pattern. Premium is governance-set (default 0.05% = 5 bps); "
        "read FLASHLOAN_PREMIUM_TOTAL() on-chain before live sizing.",
    ),
}

# Aave V3 default flash-loan premium (Aave docs: 0.05%). Governance-changeable — see above.
AAVE_FLASH_PREMIUM_DEFAULT_PPM = 500


def token(symbol: str) -> Token:
    try:
        return TOKENS[symbol]
    except KeyError:
        raise KeyError(f"unknown token symbol {symbol!r}; known: {sorted(TOKENS)}") from None


def contract(name: str) -> ContractEntry:
    try:
        return CONTRACTS[name]
    except KeyError:
        raise KeyError(f"unknown contract {name!r}; known: {sorted(CONTRACTS)}") from None


def validate_registry() -> list[str]:
    """Return a list of problems (empty == registry internally consistent).

    Checks: every address is 20 bytes, checksum round-trips (checksum(checksum(x)) == checksum(x)
    and lowercase matches the published value), and no two entries share an address.
    Note: `is_valid_checksum(published)` may be False when a source publishes all-lowercase —
    what matters is that the EIP-55 form derives from the same 20 bytes.
    """
    problems: list[str] = []
    seen: dict[str, str] = {}
    entries = [(t.symbol, t.address) for t in TOKENS.values()] + [
        (c.name, c.address) for c in CONTRACTS.values()
    ]
    for name, address in entries:
        try:
            summed = checksum_address(address)
        except ValueError as exc:
            problems.append(f"{name}: {exc}")
            continue
        if summed.lower() != address.lower():
            problems.append(f"{name}: checksum derives different bytes than published address")
        if checksum_address(summed) != summed:
            problems.append(f"{name}: EIP-55 checksum is not idempotent")
        key = address.lower()
        if key in seen:
            problems.append(f"{name}: duplicates {seen[key]} ({address})")
        seen[key] = name
    return problems
