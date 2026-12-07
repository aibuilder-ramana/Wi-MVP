"""The expert's public profile for the user of a chat (00-producto.md §5.5,
§5.6; stage E08): only what any user may see. Never the email, phone, Google
id, documents, identity checks, consents or the market's credential rules."""
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertChat, User
from wi_web_service.expert_onboarding import state

from .access import first_name_of
from .schemas import ExpertiseOut, ExpertProfileOut, OfferingOut
from .views import NO_NAME_EXPERT, avatar

CURRENCY_SYMBOLS = {"INR": "₹", "USD": "$"}
_PAISE_PER_RUPEE = 100


def _group(digits: str, currency: str) -> str:
    if currency != "INR" or len(digits) <= 3:  # noqa: PLR2004 - thousands
        return f"{int(digits):,}"
    # Indian grouping: the last three digits, then pairs (₹1,50,000).
    head, tail = digits[:-3], digits[-3:]
    pairs: list[str] = []
    while head:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*pairs, tail])


def format_price(minor: int, currency: str) -> str:
    """"₹1,500" / "$40" / "$40.50": whole units without decimals."""
    units, cents = divmod(minor, _PAISE_PER_RUPEE)
    symbol = CURRENCY_SYMBOLS.get(currency, f"{currency} ")
    return f"{symbol}{_group(str(units), currency)}" + (f".{cents:02d}" if cents else "")


async def load_expert_profile(session: AsyncSession, chat: ExpertChat) -> ExpertProfileOut:
    expert = await session.get(Expert, chat.expert_id)
    if expert is None:
        raise LookupError("expert gone")
    account = await session.get(User, expert.user_id)
    bundle = await state.load(session, expert)
    profile = expert.profile or {}
    full = (" ".join(p for p in (expert.first_name, expert.last_name) if p)
            or (account.name if account else None) or NO_NAME_EXPERT)
    years = profile.get("years_experience")
    expertises = []
    for link, taxonomy, credential in bundle.expertises:
        if link.status != "confirmed":
            continue
        status = state.credential_status(bundle, taxonomy, credential)
        expertises.append(ExpertiseOut(id=link.expertise_id, name=link.title or taxonomy.name, verified=status == "verified",
                                       credential_required=status != "not_required"))
    return ExpertProfileOut(
        first_name=first_name_of(expert.first_name, account.name if account else None), name=full,
        headline=profile.get("headline") or None, city=profile.get("city") or None,
        years_experience=years if isinstance(years, int) else None, about=profile.get("about") or None,
        avatar=avatar(expert.avatar_url or (account.avatar_url if account else None), full),
        expertises=expertises,
        offerings=[OfferingOut(duration_minutes=o.duration_minutes, price=format_price(o.price_minor, o.currency),
                               price_minor=o.price_minor, currency=o.currency) for o in bundle.offerings],
    )
