"""Outbound send for the direct Meta Graph API WhatsApp integration -
thin wrapper around wi_meta's shared client, bound to this service's own
config (same real WhatsApp Business number wi_super_root sends through,
read from the same env vars, independently per deployment).
"""
from wi_meta import MetaWhatsAppClient

from .config import get_settings

_client = MetaWhatsAppClient(get_settings().meta_whatsapp)


def send_text_message(to_number: str, body: str) -> str | None:
    return _client.send_text_message(to_number, body)
