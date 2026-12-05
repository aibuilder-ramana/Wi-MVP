"""Pure rules for finishing the onboarding and getting verified: what
`complete` still needs, which ID documents each market takes, file types
detected from the bytes, and the local mock of the real-person check. No I/O.
"""
from . import rules
from .state import ExpertBundle, active_consents, profile_complete

ID_DOCUMENTS = {
    "IN": ("aadhaar", "pan", "passport", "driving_licence"),
    "US": ("state_id", "passport", "driving_licence"),
}
MAX_ID_PHOTO_BYTES = 10 * 1024 * 1024
MAX_CERTIFICATE_BYTES = 5 * 1024 * 1024        # decision log D15
RECHECK_AFTER_DAYS = 365                       # contract §6.10: yearly, or on expiry

_HEIC_BRANDS = (b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1", b"hevc")


def missing_to_complete(b: ExpertBundle) -> list[str]:
    """What POST /complete still needs (contract §6.6), in onboarding order.
    `about_you` may be skipped, so it's never listed."""
    e = b.expert
    missing = []
    if not (e.first_name and e.email):
        missing.append("identity")
    if b.source is None:
        missing.append("source")
    if not profile_complete(e.profile):
        missing.append("profile")
    if not b.offerings:
        missing.append("offerings")
    consents = active_consents(b)
    for kind in rules.REQUIRED_TO_START:
        accepted = consents.get(kind)
        if accepted is None or accepted.version != rules.CURRENT_CONSENTS[e.market][kind]:
            missing.append(kind)
    return missing


def image_type(data: bytes) -> str | None:
    """The content type of an ID photo, from its first bytes."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[4:8] == b"ftyp" and data[8:12] in _HEIC_BRANDS:
        return "image/heic"
    return None


def certificate_type(data: bytes) -> str | None:
    """A certificate may be a photo (JPEG/PNG) or a PDF; HEIC isn't taken
    because our team opens these in a browser."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    kind = image_type(data)
    return kind if kind in ("image/jpeg", "image/png") else None


def mock_identity_result(file_name: str | None) -> str | None:
    """Local mode only (EXPERT_IDENTITY_MODE=mock): the failure to simulate,
    picked from the uploaded file's name, or None for `verified`."""
    name = (file_name or "").lower()
    for marker, failure in (("unreadable", "unreadable"), ("fake", "not_genuine"), ("mismatch", "name_mismatch"),
                            ("expired", "expired"), ("fail", "other")):
        if marker in name:
            return failure
    return None


def full_name(first: str | None, last: str | None) -> str:
    return " ".join(p for p in (first, last) if p)
