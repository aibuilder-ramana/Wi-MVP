"""Who a sent email was to, read from the stored headers - never from the model.
The text the nudges worker reads starts with Subject / From / To / Cc lines, a
blank line, then the (quote-stripped) body.
"""
import re
from dataclasses import dataclass
from email.utils import getaddresses
from typing import Dict, Iterable, List, Optional, Set, Tuple


@dataclass(frozen=True)
class Person:
    name: str          # display name, or the address when the header has none
    address: str       # lower-cased

    @property
    def has_name(self) -> bool:
        return bool(self.name) and self.name.lower() != self.address


def split_message(content: str) -> Tuple[Dict[str, str], str]:
    """(headers, body). Headers are the leading `Key: value` lines up to the first blank line."""
    head, sep, body = (content or "").partition("\n\n")
    if not sep:
        head, body = "", content or ""
    headers: Dict[str, str] = {}
    for line in head.splitlines():
        key, colon, value = line.partition(":")
        key = key.strip().lower()
        if colon and key in ("subject", "from", "to", "cc") and key not in headers:
            headers[key] = value.strip()
    return headers, body


def _people(value: str) -> List[Person]:
    out: List[Person] = []
    for name, address in getaddresses([value or ""]):
        address = address.strip().lower()
        if "@" not in address:
            continue
        out.append(Person(name.strip().strip('"') or address, address))
    return out


def sender_address(headers: Dict[str, str]) -> str:
    people = _people(headers.get("from", ""))
    return people[0].address if people else ""


def recipients(headers: Dict[str, str], own: Iterable[str]) -> List[Person]:
    """To and Cc people who are not the user, in header order, each once."""
    mine: Set[str] = {a.lower() for a in own if a}
    sender = sender_address(headers)
    if sender:
        mine.add(sender)
    seen: Set[str] = set()
    out: List[Person] = []
    for person in _people(headers.get("to", "")) + _people(headers.get("cc", "")):
        if person.address in mine or person.address in seen:
            continue
        seen.add(person.address)
        out.append(person)
    return out


def _tokens(text: str) -> Set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(t) > 1}


def pick_recipient(hint: Optional[str], people: List[Person]) -> Optional[Person]:
    """The recipient the user's wording refers to, or None when it is unclear.
    One recipient is always them. With several, `hint` (as the user wrote it) must
    match exactly one person by display name, a part of it, or the address's local
    part - the name shown to the user always comes from the header."""
    if len(people) == 1:
        return people[0]
    wanted = _tokens(hint or "")
    if not wanted or not people:
        return None
    # A person with no display name has their address as `name`; only its local part may match,
    # never the domain (a hint of "acme" must not pick whoever is at acme.com).
    matched = [p for p in people if wanted & ((_tokens(p.name) if p.has_name else set()) | _tokens(p.address.split("@")[0]))]
    return matched[0] if len(matched) == 1 else None


_FORWARD = re.compile(
    r"^[ \t>]*(?:-{2,}\s*forwarded message\s*-{2,}|begin forwarded message:?|-{2,}\s*original message\s*-{2,}"
    r"|_{5,}\s*$|from:\s.+\n\s*sent:\s)", re.I | re.M)


def authored_text(body: str) -> str:
    """The part of the body the user wrote: everything before a forwarded block."""
    match = _FORWARD.search(body or "")
    return (body or "")[:match.start()] if match else (body or "")


_AUTO_SUBJECT = re.compile(
    r"^\s*(?:automatic reply|auto(?:matic)?[- ]?reply|out of office|ooo|undeliverable|delivery status notification|mail delivery)", re.I)
_AUTO_BODY = re.compile(
    r"\b(?:i am|i'm) (?:currently )?(?:out of (?:the )?office|on (?:vacation|leave|holiday)|away from (?:my )?(?:email|desk))"
    r"|this is an automatic(?:ally generated)? (?:reply|response|message)|automatic reply", re.I)


def is_auto_reply(headers: Dict[str, str], body: str) -> bool:
    return bool(_AUTO_SUBJECT.search(headers.get("subject", ""))) or bool(_AUTO_BODY.search((body or "")[:1500]))


def is_quoted_line(text: str, evidence: str) -> bool:
    """True when the evidence sits on a line that starts with `>`."""
    for line in (text or "").splitlines():
        if evidence in line and line.lstrip().startswith(">"):
            return True
    return False
