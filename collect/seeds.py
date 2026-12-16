"""
    Test seeds handed out to contributors: generation and fingerprint.
"""
import secrets

from embit import bip32, bip39

LENGTHS = (12, 24)


def generate(length: int) -> list[str]:
    """
        Random valid BIP39 seed of 12 or 24 words.
    """
    if length not in LENGTHS:
        raise ValueError("length must be 12 or 24")
    return bip39.mnemonic_from_bytes(secrets.token_bytes(length * 4 // 3)).split()


def fingerprint(words: list[str]) -> str:
    """
        Master key fingerprint of the words alone (8 hexadecimal digits), as SeedSigner shows it.
    """
    root = bip32.HDKey.from_seed(bip39.mnemonic_to_seed(" ".join(words)))
    return root.my_fingerprint.hex()
