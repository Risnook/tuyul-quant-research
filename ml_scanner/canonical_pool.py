"""Project-specific derivation of PumpSwap/SOL pool candidates, index 0.
Matching an address is not proof of a successful on-chain migration.
"""

import hashlib

SOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
PUMP = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
SWAP = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
ALPH = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
P = 2**255 - 19
D = -121665 * pow(121666, -1, P) % P


def encode(raw):
    x, s = int.from_bytes(raw, "big"), ""
    while x:
        x, rem = divmod(x, 58)
        s = ALPH[rem] + s
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + s


def decode(key):
    if not isinstance(key, str) or not 32 <= len(key) <= 44:
        raise ValueError("Invalid address length")
    n = 0
    for ch in key:
        n = n * 58 + ALPH.index(ch)
    if n.bit_length() > 256 or encode(n.to_bytes(32, "big")) != key:
        raise ValueError("Invalid address")
    return n.to_bytes(32, "big")


def derive(program, *seeds):
    for bump in range(255, -1, -1):
        raw = hashlib.sha256(
            b"".join(seeds) + bytes([bump]) + decode(program) + b"ProgramDerivedAddress"
        ).digest()
        y = int.from_bytes(raw, "little") % (2**255)
        den = (D * y * y + 1) % P
        if not den or pow((y * y - 1) * den, (P - 1) // 2, P) == P - 1:
            return raw
    raise ValueError("PDA derivation failed")


def pool(mint):
    base = decode(mint)
    authority = derive(PUMP, b"pool-authority", base)
    return encode(derive(SWAP, b"pool", bytes(2), authority, base, decode(SOL)))
