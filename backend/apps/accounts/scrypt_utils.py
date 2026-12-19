"""Pure-Python scrypt helpers compatible with Node.js `crypto.scryptSync` in `db/ids.ts`.

`db/ids.ts` generates a 16-byte random salt encoded as a 32-character lowercase hex
string (`randomBytes(16).toString('hex')`) and passes that ASCII hex string directly as
the `salt` argument to `crypto.scryptSync(secretInput, salt, 64)`.

Output format:
    scrypt$<32-char-hex-salt>$<128-char-hex-derived-key>
Parameters:
    N = 16384, r = 8, p = 1, dklen = 64
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

SCRYPT_ALGORITHM = "scrypt"
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 64
SCRYPT_SALT_BYTES = 16
SCRYPT_SALT_HEX_LEN = SCRYPT_SALT_BYTES * 2
SCRYPT_DERIVED_HEX_LEN = SCRYPT_DKLEN * 2

_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")


def generate_node_compatible_salt() -> str:
    """Return a 32-char lowercase hex string matching Node `randomBytes(16).toString('hex')`."""
    return secrets.token_bytes(SCRYPT_SALT_BYTES).hex()


def derive_node_scrypt_hex(raw_secret: str, salt_str: str) -> str:
    """Derive 64-byte scrypt key using UTF-8 bytes of both secret and salt string."""
    if not isinstance(raw_secret, str):
        raise TypeError("raw_secret must be a string")
    if not isinstance(salt_str, str) or not salt_str:
        raise ValueError("salt_str must be a non-empty string")
    derived = hashlib.scrypt(
        raw_secret.encode("utf-8"),
        salt=salt_str.encode("utf-8"),
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return derived.hex()


def hash_node_scrypt(raw_secret: str, salt_str: str | None = None) -> str:
    """Produce a `scrypt$<salt>$<derived>` string identical to `db/ids.ts`."""
    salt = salt_str if salt_str is not None else generate_node_compatible_salt()
    if "$" in salt:
        raise ValueError("salt_str cannot contain '$'")
    derived_hex = derive_node_scrypt_hex(raw_secret, salt)
    return f"{SCRYPT_ALGORITHM}${salt}${derived_hex}"


def is_valid_node_scrypt_format(encoded: str) -> bool:
    if not isinstance(encoded, str):
        return False
    parts = encoded.split("$")
    if len(parts) != 3:
        return False
    prefix, salt_str, derived_hex = parts
    return (
        prefix == SCRYPT_ALGORITHM
        and len(salt_str) == SCRYPT_SALT_HEX_LEN
        and bool(_HEX_RE.match(salt_str))
        and len(derived_hex) == SCRYPT_DERIVED_HEX_LEN
        and bool(_HEX_RE.match(derived_hex))
    )


def verify_node_scrypt(raw_secret: str, encoded: str) -> bool:
    """Verify a password or token against `scrypt$<salt>$<derived>` in constant time."""
    if not isinstance(raw_secret, str) or not isinstance(encoded, str):
        return False
    parts = encoded.split("$")
    if len(parts) != 3:
        return False
    prefix, salt_str, expected_hex = parts
    if prefix != SCRYPT_ALGORITHM or not salt_str:
        return False
    if len(expected_hex) != SCRYPT_DERIVED_HEX_LEN or not _HEX_RE.match(expected_hex):
        return False
    actual_hex = derive_node_scrypt_hex(raw_secret, salt_str)
    return hmac.compare_digest(actual_hex, expected_hex.lower())
