"""Argon2id password hashing, verification, and usability-safe strength policy."""

from __future__ import annotations

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings
from app.core.exceptions import BadRequestError


class PasswordService:
    """Handles Argon2id password hashing, verification, and length/strength validation."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._hasher = PasswordHasher(
            time_cost=settings.PASSWORD_ARGON2_TIME_COST,
            memory_cost=settings.PASSWORD_ARGON2_MEMORY_COST_KIB,
            parallelism=settings.PASSWORD_ARGON2_PARALLELISM,
            hash_len=32,
            salt_len=16,
            type=Type.ID,
        )

    def validate_password_policy(self, password: str) -> None:
        """Enforce sensible length and entropy bounds without arbitrary complexity traps."""
        if not isinstance(password, str):
            raise BadRequestError("Password must be a string.")
        if len(password) < self._settings.PASSWORD_MIN_LENGTH:
            raise BadRequestError(
                f"Password must be at least {self._settings.PASSWORD_MIN_LENGTH} characters long."
            )
        if len(password) > self._settings.PASSWORD_MAX_LENGTH:
            raise BadRequestError(
                f"Password must not exceed {self._settings.PASSWORD_MAX_LENGTH} characters."
            )
        if len(password.encode("utf-8")) > 1024:
            raise BadRequestError("Password byte length exceeds maximum allowed limit.")
        if not password.strip():
            raise BadRequestError("Password cannot be blank or whitespace only.")
        if len(set(password)) < 4:
            raise BadRequestError("Password must contain at least 4 distinct characters.")

    def hash_password(self, password: str) -> str:
        """Validate policy and return an Argon2id PHC hash string."""
        self.validate_password_policy(password)
        return self._hasher.hash(password)

    def verify_password(self, password: str, password_hash: str) -> bool:
        """Constant-time verification rejecting oversized inputs safely."""
        if not password or not password_hash:
            return False
        if len(password) > self._settings.PASSWORD_MAX_LENGTH:
            return False
        if len(password.encode("utf-8")) > 1024:
            return False
        try:
            return bool(self._hasher.verify(password_hash, password))
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def needs_rehash(self, password_hash: str) -> bool:
        """Return True if stored hash parameters trail current Argon2id settings."""
        try:
            return bool(self._hasher.check_needs_rehash(password_hash))
        except InvalidHashError:
            return True
