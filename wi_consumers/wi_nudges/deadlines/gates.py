"""Deterministic gates that do not depend on the model being right.

The model decides what an email means; these decide what is never worth asking
the user about, whatever the model says. They run BEFORE the model (so the
mail never leaves for the provider) or on the model's answer (defence in
depth for what it can be fooled by). Each returns an outcome name, or None.

  quoted history               an old bill pasted into a reply
  old forwards                 a forwarded bill whose original is older than the freshness limit
  bulk mail                    Gmail promotions, social, forums, spam labels
  seller-side mail             "you are owed", "your client", "customer invoice": the user is the payee
  paid / nothing to pay        "paid in full", "no payment required", a zero balance
  autopay                      "will be charged automatically" (not for a FAILED autopay)
  quotation / not a bill       estimates, proforma, "this is not an invoice"
  suspected phishing           scam wording, or a sender that does not fit the payee plus urgency
  security notices             fraud / unusual-activity alerts (not a bill)
  conflicting status           paid AND unpaid in one email: REVIEW, never asked

Three outcomes, not two: an email is asked about (nudge), dropped (suppress), or set aside
for review (abstain). "review:*" outcomes never reach the user and are counted so the rate
can be watched.
"""
import re
from collections.abc import Iterable
from datetime import date
from typing import Optional

from . import dates

BULK_LABELS = frozenset({"SPAM", "CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS"})

# Where quoted history starts. Everything from the marker on is somebody else's earlier mail.
_QUOTE_MARKERS = re.compile(
    r"^\s*(?:-{2,}\s*(?:original message|previous thread|previous message)\b.*"
    r"|_{5,}\s*$|from:\s.+\n\s*sent:\s.+|on\s.{5,120}\swrote:\s*$)",
    re.I | re.M,
)


def split_header_body(content: str) -> tuple[str, str]:
    split = content.find("\n\n")
    return (content[:split], content[split + 2:]) if split > 0 else ("", content)


def top_level(content: str) -> str:
    """The email without its quoted/forwarded tail and without '>' quote lines.
    Detection, the evidence check and the gates all read this, so a bill that
    only exists in pasted history can never become a suggestion."""
    header, body = split_header_body(content)
    marker = _QUOTE_MARKERS.search(body)
    if marker:
        body = body[:marker.start()]
    body = "\n".join(line for line in body.split("\n") if not line.lstrip().startswith(">"))
    return f"{header}\n\n{body}" if header else body


_FORWARD_MARK = re.compile(r"-{2,}\s*forwarded message\s*-{2,}", re.I)
_FORWARDED_DATE = re.compile(r"^\s*date:\s*(.+)$", re.I | re.M)


def old_forward(content: str, received: date, max_age_days: int) -> str | None:
    """A forwarded bill is as good as the mail it forwards: fresh ones are fine (a partner or
    accountant passing a bill along), but one whose ORIGINAL is older than the freshness limit
    is somebody re-sending history. Judged by the original's own Date line; no Date line, no verdict."""
    header, body = split_header_body(content)
    marker = _FORWARD_MARK.search(body[:600])
    if not marker:
        return None
    line = _FORWARDED_DATE.search(body[marker.end():marker.end() + 400])
    if not line:
        return None
    found = dates.find_dates(line.group(1), received)
    full = [d for d in found.dates if re.search(rf"\b{d.year}\b", line.group(1))]
    if not full:
        return None
    return "old_forward" if (received - max(full)).days > max_age_days else None


def bulk_label(labels: Iterable[str] | None) -> str | None:
    return "bulk_mail" if BULK_LABELS & set(labels or ()) else None


# ---- paid / nothing to pay -------------------------------------------------
# A sentence that conditions or hedges ("if you have already paid, please disregard") never
# counts: that is boilerplate on real overdue notices.
_HEDGE = re.compile(r"\b(?:if|unless|in case|should you|once|when|disregard|ignore|please\s+ignore)\b", re.I)
_PAID = re.compile(
    r"\bpaid\s+in\s+full\b|\bthank(?:s|\s+you)\s+for\s+(?:your|the)\s+(?:recent\s+)?payment\b|"
    r"\b(?:we(?:'ve|\s+have)?\s+)?received\s+your\s+payment\b|\byour\s+payment\s+(?:of\s+\S+\s+)?(?:has\s+been|was|is)\s+"
    r"(?:received|processed|successful|successfully)\b|\bpayment\s+(?:received|successful|confirmed|complete[d]?)\b|"
    r"\b(?:posted|processed|completed)\s+successfully\b|\b(?:payment|charge)\s+(?:has\s+been\s+)?completed\b|"
    r"\bhas\s+been\s+completed\b|\balready\s+(?:succeeded|paid|processed)\b|"
    r"\bno\s+(?:payment|action)\s+(?:is\s+)?(?:required|needed|due)\b|\bnothing\s+(?:is\s+)?(?:due|owed|to\s+pay)\b|"
    r"\bbalance\s+(?:is\s+)?(?:cleared|zero|nil)\b|\bno\s+(?:amount|balance)\s+(?:is\s+)?(?:due|outstanding|owed)\b|"
    r"\bthis\s+is\s+not\s+(?:an\s+invoice|a\s+bill)\b|\bnot\s+a\s+(?:bill|demand)\b",
    re.I)
_ZERO_DUE = re.compile(r"\b(?:amount|balance)\s+due\s*[:\-]?\s*(?:[$€£₹]|rs\.?|usd|inr)?\s?0+(?:\.0+)?\b(?![\d.,]*[1-9])", re.I)
_AUTOPAY = re.compile(
    r"\b(?:will\s+be\s+(?:automatically\s+)?(?:charged|debited|deducted|paid|drafted)|auto-?\s?pay\s+(?:is\s+)?"
    r"(?:on|enabled|active|scheduled|set\s+up)|scheduled\s+(?:automatic\s+)?(?:payment|debit|charge)|"
    r"automatic\s+(?:payment|debit|charge)\s+(?:of\s+\S+\s+)?(?:is\s+)?scheduled|no\s+(?:manual\s+)?(?:action|payment)\s+(?:is\s+)?(?:needed|required)|"
    r"we\s+(?:will|plan\s+to)\s+(?:debit|charge)\s+your)\b", re.I)
# "if autopay fails ..." is about a failure, not about it being taken care of.
_AUTOPAY_FAILURE_HEDGE = re.compile(r"\bif\b[^.]{0,60}\b(?:fail|declin|unsuccessful|not\s+(?:go|succe|work))", re.I)
# Mail sent to the SELLER about an invoice they issued ("you are owed", "your client", "customer invoice").
_SELLER = re.compile(
    r"\byou\s+(?:are\s+owed|sent\s+(?:an?\s+)?invoice)\b|\byour\s+(?:client|buyer)s?\b|"
    r"\byour\s+customers?\b(?!\s+(?:number|no|id|account|reference|ref|portal|service|care|support|code|since))|"
    r"\bcustomer\s+invoice\b|\bsales\s+dashboard\b|\bbuyer\s+has\s+not\s+paid\b", re.I)
_QUOTATION = re.compile(r"\b(?:quotation|quote\s+(?:no|number|#)|proforma|pro-forma|estimate\s+(?:valid|no|#)|"
                        r"price\s+quote|this\s+(?:quote|estimate)\b)", re.I)


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+|\n+", text)


def _unhedged(pattern: re.Pattern[str], text: str) -> bool:
    return any(pattern.search(s) and not _HEDGE.search(s) for s in _sentences(text))


def settled(text: str, event: str) -> str | None:
    """An outcome name when the email itself says nothing is owed or it is taken care of."""
    if _ZERO_DUE.search(text):
        return "nothing_to_pay"
    if event != "payment_failed" and _unhedged(_PAID, text):
        return "already_handled"
    if event not in ("payment_failed", "overdue") and any(
        _AUTOPAY.search(sentence) and not _AUTOPAY_FAILURE_HEDGE.search(sentence) for sentence in _sentences(text)
    ):
        return "already_handled"
    if _QUOTATION.search(text):
        return "not_a_bill"
    return None


# ---- security notices and conflicting status -------------------------------
_SECURITY = re.compile(
    r"\b(?:unusual\s+(?:account\s+)?activity|flagged\s+for\s+review|fraud\s+team|if\s+you\s+do\s+not\s+recogni[sz]e|"
    r"suspicious\s+(?:transaction|activity|sign-?in)|security\s+alert|verify\s+this\s+transaction)\b", re.I)

_SETTLED_HINT = re.compile(
    r"\b(?:shows?|listed\s+as|marked\s+as|status\s*[:\-]?)\s+paid\b|\bmay\s+(?:already\s+)?(?:be|have\s+been)\s+(?:settled|paid)\b|"
    r"\balready\s+(?:be\s+)?(?:settled|paid)\b|\bledger\s+has\s+not\s+updated\b|\breconcil\w+|\b(?:is|was)\s+now\s+paid\b", re.I)
_UNPAID_SIGNAL = re.compile(
    r"\b(?:overdue|past\s+due|outstanding|unpaid|pending\s+payment|final\s+notice|amount\s+due\s*[:\-]?\s*(?:[$€£₹]|rs\.?|a\$|ca\$)?\s?[1-9])", re.I)
_STRONG_UNPAID = re.compile(r"\b(?:overdue|past\s+due|final\s+notice|delinquent|unsettled)\b", re.I)


def security_notice(text: str) -> str | None:
    return "security_notice" if _SECURITY.search(text) else None


def conflicting(text: str) -> str | None:
    """Paid AND unpaid in the same email ("the portal shows Paid, but the overdue label is
    still displayed"). The model cannot resolve what the email itself does not, so it is set aside."""
    hinted = any(_SETTLED_HINT.search(s) and not _HEDGE.search(s) for s in _sentences(text))
    thanked = _unhedged(_PAID, text) and bool(_STRONG_UNPAID.search(text))
    if (hinted and _UNPAID_SIGNAL.search(text)) or thanked:
        return "review:conflicting_status"
    return None


# ---- phishing ----------------------------------------------------------------
_PHISH = re.compile(
    r"\b(?:verify\s+your\s+(?:account|identity|password|card)|confirm\s+your\s+(?:password|login|identity|card\s+details)|"
    r"(?:account|card)\s+(?:has\s+been\s+|will\s+be\s+)?(?:suspended|locked|blocked|terminated)|"
    r"click\s+(?:here|the\s+link\s+below)\s+to\s+(?:verify|confirm|unlock|restore|update)|gift\s+cards?|"
    r"wire\s+transfer|western\s+union|bitcoin|crypto(?:currency)?|itunes\s+card|"
    r"prepaid\s+(?:store\s+)?vouchers?|store\s+vouchers?|full\s+card\s+number|security\s+pin|card\s+number\s+and\s+pin|"
    r"respond\s+with\s+your|restore\s+account\s+access|remit\s+the\s+payment\s+using|"
    r"(?:send|share|provide|enter|reply\s+with)\s+(?:us\s+)?your\s+(?:password|pin|otp|cvv|card\s+number|ssn)|"
    r"your\s+(?:password|account)\s+(?:will\s+)?expires?)\b", re.I)
_URGENCY = re.compile(r"\b(?:urgent(?:ly)?|immediate(?:ly)?|within\s+24\s+hours|final\s+warning|act\s+now|right\s+away|asap)\b", re.I)
_SUBJECT_LINE = re.compile(r"^Subject:\s*(.*)$", re.M)
_SHOUT = re.compile(r"!{2,}|\b(?:URGENT|ALERT|WARNING|IMMEDIATE)\b")
# Words that name a role, not a company: they do not identify the payee.
_GENERIC = frozenset(
    "billing bill alerts alert support customer care accounts account notifications notification team payments payment "
    "noreply statements statement helpdesk urgent service services notice notices collections invoice invoices the and "
    "department center centre online mail email desk operations".split())
_SUSPECT_DOMAIN = re.compile(
    r"verif|secure|security|account-?check|urgent|help-?desk|log-?in|sign-?in|confirm|payment-?(?:update|verify)|-alert", re.I)
_SUSPECT_LOCAL = re.compile(r"urgent|verif|help-?desk|account-?check", re.I)      # "alerts@bank.com" is ordinary


def _label(domain: str) -> str:
    parts = [p for p in (domain or "").lower().split(".") if p]
    return parts[-2] if len(parts) >= 2 else (parts[0] if parts else "")


def _brand_mismatch(display: str, domain: str) -> bool:
    """The display name names a company the sending domain does not contain."""
    tokens = [t for t in re.findall(r"[a-z]{4,}", (display or "").lower()) if t not in _GENERIC]
    label = re.sub(r"[^a-z]", "", _label(domain))
    return bool(tokens and label and not any(t in label or label in t for t in tokens))


def phishing(text: str, sender: str = "", reply_to: str = "", auth: str = "") -> str | None:
    """Scam wording, failed sender authentication (when the mailbox recorded it), or a sender that
    does not fit the payee TOGETHER with urgency. A mismatch alone is common (billing platforms
    send on a company's behalf) and is never enough."""
    if _PHISH.search(text) or re.search(r"\b(?:dmarc|spf|dkim)\s*=\s*fail", auth or "", re.I):
        return "suspected_phishing"
    from email.utils import parseaddr
    name, address = parseaddr(sender or "")
    domain = address.rsplit("@", 1)[1].lower() if "@" in address else ""
    local = address.split("@", 1)[0].lower() if "@" in address else ""
    subject = _SUBJECT_LINE.search(split_header_body(text)[0])
    infra = [
        _brand_mismatch(name, domain),
        bool(_SUSPECT_DOMAIN.search(_label(domain)) or _SUSPECT_LOCAL.search(local)),
        bool(reply_to and "@" in reply_to and reply_to.rsplit("@", 1)[1].lower().strip("> ") != domain),
    ]
    pushy = bool(_URGENCY.search(text) or (subject and _SHOUT.search(subject.group(1))))
    return "suspected_phishing" if (sum(infra) >= 2 or (any(infra) and pushy)) else None


def before_model(  # noqa: PLR0913 - metadata of one email; tests call it positionally
    content: str, labels: Iterable[str] | None, received: date, max_age_days: int, sender: str = "", reply_to: str = "", auth: str = "",
) -> str | None:
    """The checks that read only the email's own metadata and wording and need no model.
    `content` should already be `top_level(content)`. `sender`, `reply_to` and `auth` (the
    Authentication-Results header) are used when the mailbox recorded them."""
    if bulk_label(labels):
        return "bulk_mail"
    if _SELLER.search(content):
        return "outgoing_invoice"
    return (
        old_forward(content, received, max_age_days)
        or security_notice(content)
        or phishing(content, sender or _from_line(content), reply_to, auth)
        or conflicting(content)
    )


def _from_line(content: str) -> str:
    match = re.search(r"^From:\s*(.*)$", split_header_body(content)[0], re.M)
    return match.group(1) if match else ""
