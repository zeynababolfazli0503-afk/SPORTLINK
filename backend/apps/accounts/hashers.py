"""Django PasswordHasher wrapper for existing Node.js scrypt hashes."""

from __future__ import annotations

from django.contrib.auth.hashers import BasePasswordHasher, mask_hash

from apps.accounts.scrypt_utils import (
    SCRYPT_ALGORITHM,
    SCRYPT_N,
    SCRYPT_P,
    SCRYPT_R,
    generate_node_compatible_salt,
    hash_node_scrypt,
    is_valid_node_scrypt_format,
    verify_node_scrypt,
)


class ScryptNodePasswordHasher(BasePasswordHasher):
    """Verify and produce `scrypt$<32-hex-salt>$<128-hex-hash>` strings."""

    algorithm = SCRYPT_ALGORITHM

    def salt(self) -> str:
        return generate_node_compatible_salt()

    def encode(self, password: str, salt: str) -> str:
        assert password is not None
        assert salt and "$" not in salt
        return hash_node_scrypt(password, salt)

    def verify(self, password: str, encoded: str) -> bool:
        return verify_node_scrypt(password, encoded)

    def safe_summary(self, encoded: str) -> dict[str, object]:
        parts = encoded.split("$")
        salt_part = parts[1] if len(parts) == 3 else ""
        hash_part = parts[2] if len(parts) == 3 else ""
        return {
            "algorithm": self.algorithm,
            "parameters": f"N={SCRYPT_N}, r={SCRYPT_R}, p={SCRYPT_P}",
            "salt": mask_hash(salt_part),
            "hash": mask_hash(hash_part),
        }

    def must_update(self, encoded: str) -> bool:
        return not is_valid_node_scrypt_format(encoded)

    def harden_runtime(self, password: str, encoded: str) -> None:
        return None
