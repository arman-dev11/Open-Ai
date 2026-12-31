"""Pure-Python Keccak-256 (NOT SHA3-256) and EIP-55 address checksums.

Implemented in-tree so the address registry can be validated with zero third-party
dependencies. Pinned by published test vectors in tests/test_keccak_addresses.py:

- keccak256("")    = c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470
- keccak256("abc") = 4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45
- transfer(address,uint256) selector = a9059cbb (well-known ERC-20 selector)
"""

from __future__ import annotations

_MASK64 = (1 << 64) - 1


def _rc_bit(t: int) -> int:
    """rc(t) from the Keccak spec LFSR (polynomial x^8+x^6+x^5+x^4+1)."""
    if t % 255 == 0:
        return 1
    reg = 0x01
    for _ in range(t % 255):
        reg <<= 1
        if reg & 0x100:
            reg ^= 0x171
        reg &= 0x1FF
    return reg & 1


def _generate_round_constants() -> list[int]:
    """RC[i] bit (2^j - 1) = rc(j + 7i). Generated, never transcribed: a hand-typed
    table previously shipped two nibble-dropped constants (indices 11-12) that made
    every digest wrong while staying internally self-consistent. Test vectors caught it."""
    constants = []
    for i in range(24):
        value = 0
        for j in range(7):
            if _rc_bit(j + 7 * i):
                value |= 1 << ((1 << j) - 1)
        constants.append(value)
    return constants


_RC = _generate_round_constants()

_RATE = 136  # bytes; Keccak-256 uses capacity 512 -> rate 1088 bits


def _rol(x: int, n: int) -> int:
    n %= 64
    if n == 0:
        return x & _MASK64
    return ((x << n) | (x >> (64 - n))) & _MASK64


# Rotation offsets r[x][y] from the Keccak specification (FIPS 202 Table 2).
_R = [
    [0, 36, 3, 41, 18],
    [1, 44, 10, 45, 2],
    [62, 6, 43, 15, 61],
    [28, 55, 25, 21, 56],
    [27, 20, 39, 8, 14],
]


def _keccak_f1600(state: list[int]) -> None:
    """Keccak-f[1600] permutation, spec form. Lane (x, y) lives at state[x + 5*y]."""

    def lane(x: int, y: int) -> int:
        return state[x + 5 * y]

    for rnd in range(24):
        # Theta: C[x] = XOR_y A[x][y]; D[x] = C[x-1] ^ ROT(C[x+1], 1); A[x][y] ^= D[x]
        c = [lane(x, 0) ^ lane(x, 1) ^ lane(x, 2) ^ lane(x, 3) ^ lane(x, 4) for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                state[x + 5 * y] ^= d[x]
        # Rho + Pi: B[y][2x+3y mod 5] = ROT(A[x][y], r[x][y])
        b = [0] * 25
        for x in range(5):
            for y in range(5):
                b[y + 5 * ((2 * x + 3 * y) % 5)] = _rol(lane(x, y), _R[x][y])
        # Chi: A[x][y] = B[x][y] ^ (~B[x+1][y] & B[x+2][y])  (mask to 64 bits via & operand)
        for x in range(5):
            for y in range(5):
                state[x + 5 * y] = b[x + 5 * y] ^ ((~b[((x + 1) % 5) + 5 * y]) & b[((x + 2) % 5) + 5 * y])
        # Iota
        state[0] ^= _RC[rnd]


def keccak256(data: bytes) -> bytes:
    """Keccak-256 digest (Ethereum flavour, pad10*1 with 0x01 domain separator)."""
    state = [0] * 25
    # Padding pad10*1 (Keccak delimited suffix bit '1' == first pad bit => 0x01):
    # append 0x01, zero-fill to a rate multiple, then set the top bit of the final
    # byte. The |= form merges to 0x81 when only one padding byte remains
    # (len(data) % rate == rate-1) — a naive append-0x80 version hashes wrong there.
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % _RATE != 0:
        padded.append(0x00)
    padded[-1] |= 0x80
    for off in range(0, len(padded), _RATE):
        block = padded[off : off + _RATE]
        for i in range(_RATE // 8):
            state[i] ^= int.from_bytes(block[i * 8 : (i + 1) * 8], "little")
        _keccak_f1600(state)
    out = bytearray()
    while len(out) < 32:
        for i in range(_RATE // 8):
            out += state[i].to_bytes(8, "little")
        if len(out) < 32:
            _keccak_f1600(state)
    return bytes(out[:32])


def function_selector(signature: str) -> bytes:
    """First 4 bytes of keccak256(signature), e.g. 'transfer(address,uint256)'."""
    return keccak256(signature.encode("utf-8"))[:4]


def checksum_address(address: str) -> str:
    """EIP-55 mixed-case checksum encoding of a 20-byte hex address."""
    addr = address.lower()
    addr = addr.removeprefix("0x")
    if len(addr) != 40 or any(c not in "0123456789abcdef" for c in addr):
        raise ValueError(f"not a 20-byte hex address: {address!r}")
    digest = keccak256(addr.encode("ascii")).hex()
    out = []
    for i, ch in enumerate(addr):
        out.append(ch.upper() if ch.isalpha() and int(digest[i], 16) >= 8 else ch)
    return "0x" + "".join(out)


def is_valid_checksum(address: str) -> bool:
    return address == checksum_address(address)
