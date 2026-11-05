"""Encryption at rest for OAuth tokens (GoogleConnection.encrypted_refresh_token)."""
import base64
import json
from typing import Any, Dict

from cryptography.fernet import Fernet

from wi_common.config import get_settings


def _to_fernet_key(raw_key: str) -> bytes:
    """Accept either a 44-char urlsafe-base64 Fernet key or a 32-byte raw secret."""
    if len(raw_key) == 44:
        return raw_key.encode("utf-8")
    return base64.urlsafe_b64encode(raw_key.encode("utf-8"))


class TokenEncryption:
    """Encrypts/decrypts small JSON-serializable payloads (refresh tokens, etc.)."""

    def __init__(self):
        settings = get_settings()
        self._fernet = Fernet(_to_fernet_key(settings.encryption.key))

    def encrypt(self, payload: Dict[str, Any]) -> str:
        raw = json.dumps(payload).encode("utf-8")
        return self._fernet.encrypt(raw).decode("utf-8")

    def decrypt(self, token: str) -> Dict[str, Any]:
        raw = self._fernet.decrypt(token.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))
