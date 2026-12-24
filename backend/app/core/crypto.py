"""Application-level AEAD (AES-256-GCM) encryption/decryption with key_id versioning."""

from __future__ import annotations

import base64
import binascii
import os
import re

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.types import Text, TypeDecorator

ENC_PREFIX = "enc:"
_KEY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_DEV_TEST_ENVIRONMENTS = frozenset({"development", "dev", "local", "test", "testing"})

# Deterministic 32-byte key used strictly in explicit dev/test environments when APP_ENCRYPTION_KEYS is unset.
_DEV_FALLBACK_KEY = b"markethub-dev-only-aes256-key-32"


def _decode_aes256_key(raw_key: str) -> bytes:
    """Decode a 32-byte AES-256 key from 64-char hex or 32-byte base64/urlsafe-base64."""
    cleaned = raw_key.strip()
    if len(cleaned) == 64:
        try:
            key = bytes.fromhex(cleaned)
            if len(key) == 32:
                return key
        except ValueError:
            pass
    try:
        padded = cleaned + "=" * (-len(cleaned) % 4)
        key = base64.urlsafe_b64decode(padded.encode("ascii"))
        if len(key) == 32:
            return key
    except (binascii.Error, UnicodeEncodeError):
        pass
    raise ValueError("Encryption key must decode to exactly 32 bytes (64 hex chars or 32-byte base64).")


def parse_encryption_keys(raw_keys: str) -> dict[str, bytes]:
    """Parse comma-separated `key_id:key` pairs into a validated 32-byte keyring."""
    keyring: dict[str, bytes] = {}
    for entry in (raw_keys or "").split(","):
        item = entry.strip()
        if not item:
            continue
        if ":" not in item:
            raise ValueError("APP_ENCRYPTION_KEYS entries must follow 'key_id:key' format.")
        key_id, raw_secret = item.split(":", 1)
        clean_id = key_id.strip()
        if not _KEY_ID_RE.fullmatch(clean_id):
            raise ValueError("Invalid encryption key_id (expected 1-32 chars of A-Za-z0-9_-).")
        if clean_id in keyring:
            raise ValueError(f"Duplicate encryption key_id '{clean_id}'.")
        keyring[clean_id] = _decode_aes256_key(raw_secret)
    return keyring


def get_encryption_keyring() -> tuple[str, dict[str, bytes]]:
    """Return (active_key_id, keyring) enforcing fail-closed validation outside dev/test."""
    env_mode = os.getenv("ENVIRONMENT", "development").strip().lower()
    raw_keys = os.getenv("APP_ENCRYPTION_KEYS", "").strip()
    active_key_id = (os.getenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1") or "v1").strip()

    if not _KEY_ID_RE.fullmatch(active_key_id):
        raise RuntimeError("Invalid APP_ENCRYPTION_ACTIVE_KEY_ID format.")

    if env_mode not in _DEV_TEST_ENVIRONMENTS:
        if not raw_keys:
            raise RuntimeError(
                f"MarketHub startup failed ({env_mode}): APP_ENCRYPTION_KEYS is required."
            )
        keyring = parse_encryption_keys(raw_keys)
        if not keyring:
            raise RuntimeError(
                f"MarketHub startup failed ({env_mode}): APP_ENCRYPTION_KEYS contains no valid keys."
            )
        if active_key_id not in keyring:
            raise RuntimeError(
                f"MarketHub startup failed ({env_mode}): APP_ENCRYPTION_ACTIVE_KEY_ID '{active_key_id}' "
                "is not present in APP_ENCRYPTION_KEYS."
            )
        return active_key_id, keyring

    if not raw_keys:
        return "v1", {"v1": _DEV_FALLBACK_KEY}

    keyring = parse_encryption_keys(raw_keys)
    if not keyring or active_key_id not in keyring:
        raise RuntimeError(
            f"APP_ENCRYPTION_ACTIVE_KEY_ID '{active_key_id}' is not present in APP_ENCRYPTION_KEYS."
        )
    return active_key_id, keyring


def validate_encryption_config() -> None:
    """Validate encryption keyring configuration at application startup."""
    get_encryption_keyring()


def is_encrypted_value(value: str | None) -> bool:
    """Return True if value carries the versioned AEAD envelope prefix."""
    return isinstance(value, str) and value.startswith(ENC_PREFIX)


def encrypt_value(plaintext: str, *, aad: bytes | None = None) -> str:
    """Encrypt a plaintext string with AES-256-GCM, a 96-bit random nonce, and optional AAD."""
    active_key_id, keyring = get_encryption_keyring()
    nonce = os.urandom(12)
    ct = AESGCM(keyring[active_key_id]).encrypt(nonce, plaintext.encode("utf-8"), aad)
    encoded = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    return f"{ENC_PREFIX}{active_key_id}:{encoded}"


def is_strict_decrypt_enabled() -> bool:
    """Return True when unprefixed legacy plaintext must be rejected on decrypt."""
    return os.getenv("APP_ENCRYPTION_STRICT_DECRYPT", "false").strip().lower() in ("true", "1", "yes")


def decrypt_value(stored: str, *, aad: bytes | None = None, strict: bool | None = None) -> str:
    """Decrypt a versioned AEAD envelope, or return legacy plaintext unless strict mode is enabled."""
    if not is_encrypted_value(stored):
        strict_mode = strict if strict is not None else is_strict_decrypt_enabled()
        if strict_mode:
            raise ValueError("Unencrypted plaintext value rejected in strict decrypt mode.")
        return stored
    parts = stored.split(":", 2)
    if len(parts) != 3 or not parts[1] or not parts[2]:
        raise ValueError("Malformed encrypted value envelope.")
    _, key_id, encoded = parts
    _, keyring = get_encryption_keyring()
    if key_id not in keyring:
        raise ValueError(f"Unknown encryption key_id '{key_id}'.")
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise ValueError("Malformed base64 encrypted payload.") from exc
    if len(raw) < 13:
        raise ValueError("Encrypted payload is truncated.")
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(keyring[key_id]).decrypt(nonce, ct, aad).decode("utf-8")


class EncryptedString(TypeDecorator):
    """SQLAlchemy TypeDecorator transparently encrypting non-empty strings at rest."""

    impl = Text
    cache_ok = True

    def __init__(self, context: str | None = None):
        super().__init__()
        self.context = context
        self._aad = context.encode("utf-8") if context else None

    def process_bind_param(self, value, dialect):
        if value is None or value == "":
            return value
        return encrypt_value(str(value), aad=self._aad)

    def process_result_value(self, value, dialect):
        if value is None or value == "":
            return value
        return decrypt_value(str(value), aad=self._aad)
