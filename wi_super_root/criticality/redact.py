"""Masks personal identifiers in text before it leaves Wi: email addresses,
links (a profile link identifies a person) and runs of seven or more digits
(phone, account, card and id numbers).

Stricter than llm_gateway.pii, which is built for logs: it also catches
phone numbers written without "+". It cannot remove names, or health or
money details written in words.
"""
import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_LINK = re.compile(
    r"(?i)(?:\bhttps?://|\bwww\.)[^\s<>\"']+"
    r"|\b(?:[a-z0-9\-]+\.)+(?:com|org|net|in|io|co|me|app|ai|ly|gl)/[^\s<>\"']*"
)
_DIGITS = re.compile(r"\+?\(?\d(?:[\d \-().]*\d)?")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MIN_DIGITS = 7


def _mask_number(match: re.Match[str]) -> str:
    text = match.group(0)
    if sum(c.isdigit() for c in text) < _MIN_DIGITS or _ISO_DATE.fullmatch(text):
        return text
    return "[number]"


def redact(text: str) -> str:
    text = _EMAIL.sub("[email]", text)
    text = _LINK.sub("[link]", text)
    return _DIGITS.sub(_mask_number, text)
