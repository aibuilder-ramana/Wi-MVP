"""Tiny url-shortener table: short_link.code -> target_url. Exists today
only for WhatsApp's people-recommendation addendum (wi_super_root/
main.py's _attach_contact_links): a wa.me link with a prefilled greeting
is long, and WhatsApp always renders a link's visible text as its own
URL (no hidden-text hyperlinks) - so the only way to keep the inline link
short AND still open a chat with a prefilled message is to move that
length onto the server and hand back a short redirect instead.
"""
import secrets

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import BaseModel


def generate_short_code() -> str:
    return secrets.token_urlsafe(5)


class ShortLink(BaseModel):
    __tablename__ = "short_links"

    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    target_url: Mapped[str] = mapped_column(Text, nullable=False)
