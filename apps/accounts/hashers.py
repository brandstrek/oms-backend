import hashlib

from django.contrib.auth.hashers import Argon2PasswordHasher


class LegacyKeyHasher(Argon2PasswordHasher):
    """Argon2 over the legacy SHA-256 digest.

    Old staff keys keep working after import, without storing the fast digest.
    Django replaces the hash with plain Argon2 at the first successful sign-in.
    """

    algorithm = "argon2_legacy_key"

    def encode_digest(self, digest: str, salt: str) -> str:
        return super().encode(digest, salt)

    def encode(self, password, salt):
        return self.encode_digest(hashlib.sha256(password.encode()).hexdigest(), salt)

    def verify(self, password, encoded):
        return super().verify(hashlib.sha256(password.encode()).hexdigest(), encoded)
