"""
    Word Check Code of a BIP39 mnemonic (experimental draft, specification served by the site as spec.html): six
    capitals in two groups ("RGN KXR"), written on the page with the words. Same computation as the reference
    implementation of the draft and as the reader on the signing device.

    Two parity symbols of a shortened Reed-Solomon code over GF(4096) (x^12 + x^6 + x^4 + x + 1), generator
    (x - a)(x - a^2), message [0x5C1, n, w0 .. wn-1] (word indices); each 12-bit symbol is written as three letters
    of 4 bits from the alphabet GHJKMNPQRSTUWXYZ. The code is as secret as the words.
"""
from embit.wordlists.bip39 import WORDLIST

ALPHABET = "GHJKMNPQRSTUWXYZ"
VERSION_TAG = 0x5C1
_POLY = 0x1053          # x^12 + x^6 + x^4 + x + 1
_INDEX = {w: i for i, w in enumerate(WORDLIST)}


def _mul(a: int, b: int) -> int:
    out = 0
    for _ in range(12):
        if b & 1:
            out ^= a
        b >>= 1
        a <<= 1
        if a & 0x1000:
            a ^= _POLY
    return out


def _parity(symbols: list[int]) -> tuple[int, int]:
    """Remainder of m(x) * x^2 divided by g(x) = (x - a)(x - a^2) = x^2 + 6x + 8 in GF(4096)."""
    g1, g0 = 2 ^ 4, _mul(2, 4)            # a + a^2, a * a^2 (characteristic 2: minus is plus)
    r1 = r0 = 0
    for s in symbols:
        feedback = s ^ r1
        r1 = r0 ^ _mul(feedback, g1)
        r0 = _mul(feedback, g0)
    return r1, r0


def check_code(words: list[str]) -> str:
    """Check code of 12 to 24 English BIP39 words (by 3), e.g. 'RGN KXR'. The BIP39 checksum is not checked."""
    if len(words) not in (12, 15, 18, 21, 24):
        raise ValueError("a check code needs 12 to 24 words, by 3")
    try:
        indices = [_INDEX[w] for w in words]
    except KeyError:
        raise ValueError("not a BIP39 word") from None
    groups = []
    for p in _parity([VERSION_TAG, len(words), *indices]):
        groups.append("".join(ALPHABET[(p >> shift) & 0xF] for shift in (8, 4, 0)))
    return " ".join(groups)
