"""Encryption at rest for OAuth tokens (GoogleConnection.encrypted_refresh_token).

MultiFernet over every key in ENCRYPTION_KEY (comma-separated): the first
key encrypts, all of them decrypt, so a key can be rotated without
downtime - see EncryptionConfig and scripts/rotate_encryption_key.py.
"""
import base64
import json
from typing import Any, Dict

from cryptography.fernet import Fernet, MultiFernet

from wi_common.config import PLACEHOLDER_ENCRYPTION_KEY, get_settings


def _to_fernet_key(raw_key: str) -> bytes:
    """Accept either a 44-char urlsafe-base64 Fernet key or a 32-byte raw secret."""
    if len(raw_key) == 44:
        return raw_key.encode("utf-8")
    return base64.urlsafe_b64encode(raw_key.encode("utf-8"))


class TokenEncryption:
    """Encrypts/decrypts small JSON-serializable payloads (refresh tokens, etc.)."""

    def __init__(self) -> None:
        settings = get_settings()
        keys = settings.encryption.keys
        # The default is a valid key that is committed to git: outside
        # development, refuse to encrypt anything with it (CASA 1.2.1, 6.7.1).
        if settings.app.env != "development" and PLACEHOLDER_ENCRYPTION_KEY in keys:
            raise RuntimeError("ENCRYPTION_KEY must be set to a real key when APP_ENV is not 'development'")
        self._fernet = MultiFernet([Fernet(_to_fernet_key(key)) for key in keys])

    def encrypt(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload).encode("utf-8")
        return self._fernet.encrypt(raw).decode("utf-8")

    def decrypt(self, token: str) -> dict[str, Any]:
        raw = self._fernet.decrypt(token.encode("utf-8"))
        payload: dict[str, Any] = json.loads(raw.decode("utf-8"))
        return payload

    def rotate(self, token: str) -> str:
        """Re-encrypts a token under the current first key."""
        return self._fernet.rotate(token.encode("utf-8")).decode("utf-8")
