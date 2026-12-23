"""Password hashing and random tokens."""

import hashlib
import secrets

import anyio
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# OWASP's argon2id settings with the smallest memory use. Each hash needs 19 MB, and the free
# server has 512 MB, so only two run at a time. The rest wait.
_hasher = PasswordHasher(time_cost=2, memory_cost=19_456, parallelism=1)
_slots = anyio.CapacityLimiter(2)

# Checked when the email is unknown, so that both failures take the same time.
_dummy_hash = _hasher.hash(secrets.token_urlsafe())


async def hash_password(password: str) -> str:
    return await anyio.to_thread.run_sync(_hasher.hash, password, limiter=_slots)


async def password_matches(password: str, password_hash: str | None) -> bool:
    def check() -> bool:
        try:
            return _hasher.verify(password_hash or _dummy_hash, password)
        except (VerificationError, InvalidHashError):
            return False

    matches = await anyio.to_thread.run_sync(check, limiter=_slots)
    return matches and password_hash is not None


def new_token() -> str:
    """256 random bits."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    """A fast hash is enough: a random token cannot be guessed, unlike a password."""
    return hashlib.sha256(token.encode()).digest()
