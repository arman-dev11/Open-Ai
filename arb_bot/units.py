"""Token-unit conversions. All money math in this project is integer smallest units;
these helpers convert at the edges (config/CLI/human display) only."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


def parse_units(text: str, decimals: int) -> int:
    """'1.5' with 6 decimals -> 1500000. Rejects anything not exactly representable."""
    if decimals < 0:
        raise ValueError("decimals must be >= 0")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"invalid decimal amount: {text!r}") from exc
    scaled = value * (10**decimals)
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{text!r} is not representable with {decimals} decimals")
    result = int(scaled)
    return result


def format_units(value: int, decimals: int) -> str:
    """1500000 with 6 decimals -> '1.5' (trailing zeros trimmed for display)."""
    if decimals < 0:
        raise ValueError("decimals must be >= 0")
    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    if decimals == 0:
        return f"{sign}{magnitude}"
    whole, frac = divmod(magnitude, 10**decimals)
    frac_str = str(frac).rjust(decimals, "0").rstrip("0")
    return f"{sign}{whole}.{frac_str}" if frac_str else f"{sign}{whole}"


def ceil_div(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return -(-numerator // denominator)
