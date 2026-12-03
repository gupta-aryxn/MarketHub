"""Backward-compatible re-export shim for authentication and security."""

from app.core.security import (
    ALGORITHM,
    ACCESS_TOKEN_EXPIRE_MINUTES,
    JWT_SECRET_KEY,
    password_hash,
    hash_password,
    verify_password,
    create_access_token,
    compute_token_hash,
    revoke_token,
    is_token_revoked,
    decode_access_token,
)

__all__ = [
    "ALGORITHM",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "JWT_SECRET_KEY",
    "password_hash",
    "hash_password",
    "verify_password",
    "create_access_token",
    "compute_token_hash",
    "revoke_token",
    "is_token_revoked",
    "decode_access_token",
]
