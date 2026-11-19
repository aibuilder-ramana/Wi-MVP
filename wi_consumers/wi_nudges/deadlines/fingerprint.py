"""Telling a repeat of the same bill from a different bill.

A deadline is the same one only when sender, due date AND the amount and
account (where both emails state them) agree. Nothing here guesses by
similarity or date proximity: two cards from one bank, or electricity and
gas from one provider, stay separate because their amounts or accounts
differ.
"""
import hashlib
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from email.utils import parseaddr
from typing import Optional

# Second-level labels that make a country suffix two labels long (co.uk).
_SECOND_LEVEL = frozenset({"co", "com", "org", "net", "gov", "edu", "ac", "ne", "or"})


def sender_address(sender_header: str) -> str:
    return parseaddr(sender_header or "")[1].strip().lower()


def sender_domain(sender_header: str) -> str | None:
    """The registrable domain of a From header, so billing.acme.com and
    mail.acme.com are one sender."""
    address = sender_address(sender_header)
    if "@" not in address:
        return None
    labels = [label for label in address.rsplit("@", 1)[1].split(".") if label]
    if len(labels) < 2:
        return None
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


_CURRENCIES = {
    "$": "USD", "usd": "USD", "us$": "USD", "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP", "₹": "INR", "inr": "INR",
    "cad": "CAD", "c$": "CAD", "aud": "AUD", "a$": "AUD", "chf": "CHF", "jpy": "JPY", "¥": "JPY", "cny": "CNY", "mxn": "MXN",
}


def normalize_amount(raw: str | None) -> str | None:
    """"$1,234.5" -> "USD 1234.50"; "84.2" -> "84.20" (no currency stated).
    The currency is part of the identity: $100 and 100 EUR are different bills."""
    if not raw:
        return None
    match = re.search(r"\d[\d,]*(?:\.\d+)?", raw)
    if not match:
        return None
    try:
        number = f"{Decimal(match.group(0).replace(',', '')):.2f}"
    except InvalidOperation:
        return None
    symbol = re.search(r"(us\$|c\$|a\$|[$€£₹¥]|\b(?:usd|eur|gbp|inr|cad|aud|chf|jpy|cny|mxn)\b)", raw.lower())
    currency = _CURRENCIES.get(symbol.group(1)) if symbol else None
    return f"{currency} {number}" if currency else number


def _split_amount(norm: str | None) -> tuple[str | None, str | None]:
    if norm is None:
        return None, None
    parts = norm.split()
    return (parts[0], parts[1]) if len(parts) == 2 else (None, parts[0])


def normalize_account_ref(raw: str | None) -> str | None:
    """"account ending 4417", "xxxx-4417" -> "4417"; a reference with
    fewer than four digits is kept as its alphanumerics."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) >= 4:
        return digits[-4:]
    plain = re.sub(r"[^a-z0-9]", "", raw.lower())
    return plain or None


def deadline_key(domain: str | None, due: date, amount_norm: str | None, account_ref: str | None) -> str:
    material = f"{domain or ''}|{due.isoformat()}|{amount_norm or ''}|{account_ref or ''}"
    return hashlib.sha1(material.encode(), usedforsecurity=False).hexdigest()[:40]


def _amounts(a: str | None, b: str | None) -> str:
    """match | conflict | unknown - the same number in a different currency conflicts."""
    if a is None or b is None:
        return "unknown"
    (cur_a, num_a), (cur_b, num_b) = _split_amount(a), _split_amount(b)
    if num_a != num_b or (cur_a and cur_b and cur_a != cur_b):
        return "conflict"
    return "match"


def _accounts(a: str | None, b: str | None) -> str:
    if a is None or b is None:
        return "unknown"
    return "match" if a == b else "conflict"


def same_deadline(  # noqa: PLR0913 - compares two bills field by field; tests call it positionally
    domain_a: str | None, due_a: date | None, amount_a: str | None, account_a: str | None,
    domain_b: str | None, due_b: date | None, amount_b: str | None, account_b: str | None,
    same_thread: bool = False,
) -> bool:
    """The same bill only when sender and due day agree AND nothing
    contradicts it AND something positively ties the two together: a
    matching amount or account, the same Gmail thread, or neither email
    stating any identifier at all (a generic reminder). An email that adds
    nothing but a date to one that carried an amount or account is NOT
    assumed to be the same bill - asking twice is cheaper than silently
    dropping a second obligation."""
    if domain_a is None or domain_a != domain_b or due_a is None or due_a != due_b:
        return False
    relations = (_amounts(amount_a, amount_b), _accounts(account_a, account_b))
    if "conflict" in relations:
        return False
    if "match" in relations or same_thread:
        return True
    return amount_a is None and account_a is None and amount_b is None and account_b is None
