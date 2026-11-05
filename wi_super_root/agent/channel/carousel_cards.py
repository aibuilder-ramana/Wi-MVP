"""Builds WhatsApp carousel cards from the raw recommendation data
(RecommendationResult.finalists/candidates - see agent/recommendations/result.py)
- kept separate from meta_tool.py (the raw Meta API calls) and from
pipeline.py (channel-agnostic orchestration), since this is the one
place that actually knows both Meta's card shape AND the recommendations' finalist/
candidate shape. Copied forward from the old wi_super_root/meta/
webhook.py (2026-10, when wi_super_root became agent-only, then revived
the same day once the demo branch started producing real recommendations
again) - card fields/avatar sources unchanged, proven correct there.

Lives directly under agent/, not agent/tools/ - this only ever runs from
meta_webhook.py's _send_recommendation_carousel/_send_social_match_carousel,
called after pipeline.py's real agent/LangGraph branch has already
produced its own answer (see pipeline.py's module docstring: the
carousel is additive, sourced from agent/recommendations/, not
part of what the agent itself decided to say). Living inside tools/
would wrongly imply it's part of the agent's own toolkit.
"""
import hashlib
import uuid
from typing import Any, Dict, List, Tuple
from urllib.parse import quote

from ..helpers.meta_tool import CarouselCard, CarouselReplyCard

# Every synthetic Circle finalist shares this one stand-in number when a
# carousel's "Message" button opens a wa.me chat - there's no real phone
# behind a synthetic person, so this is who actually receives the intro
# message a user sends from tapping a card.
_DEMO_CONTACT_NUMBER = "16509067224"


def _realistic_avatar_url(seed: str) -> str:
    """A pravatar.cc avatar, deterministic per person id - Circle only
    (see _illustrated_avatar_url for Social). Circle's finalists are
    themselves already fictional/synthetic names (see agent/recommendations/circle's
    step04c_generate_synthetic_match.py), so a realistic-looking stock
    photo is fine here; nothing claims to be a real identified person.
    """
    return f"https://i.pravatar.cc/512?u={quote(seed)}"


_MALE_AVATAR_SEEDS = ["candidate1", "candidate2", "candidate3", "candidate5", "candidate7", "candidate9", "candidate12", "candidate15"]
_FEMALE_AVATAR_SEEDS = ["candidate4", "candidate8", "candidate11", "alpha", "beta", "gamma", "theta"]


def _illustrated_avatar_url(seed: str, gender: str = "") -> str:
    """A DiceBear "notionists" avatar - Social only. Candidates here are
    mock/LLM-generated, not real people, so an illustration never risks
    looking like a claimed real photo. Picks deterministically from
    _MALE_AVATAR_SEEDS/_FEMALE_AVATAR_SEEDS (never the real seed/name)
    based on a hash of the opaque match_id, so the same candidate always
    gets the same avatar while still varying across different candidates
    within the correct gender's pool.
    """
    pool = _MALE_AVATAR_SEEDS if gender.strip().lower() == "man" else _FEMALE_AVATAR_SEEDS
    index = int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(pool)
    avatar_seed = pool[index]
    return (
        f"https://api.dicebear.com/9.x/notionists/png?seed={quote(avatar_seed)}&size=512"
        f"&backgroundColor=b6e3f4,c0aede,d1d4f9,ffd5dc,ffdfbf"
    )


def build_circle_cards(finalists: List[Dict[str, Any]], question: str) -> List[CarouselCard]:
    """Turns Circle's raw ctx.finalists ([{"person": ExpertisePerson,
    "reason": str}, ...]) into one swipeable card per person. Caller's
    job to only call this when len(finalists) >= 2 (the Carousel API's
    own minimum) - fewer than that should fall back to plain addendum
    text instead. Capped at 3 - mirrors step04_rerank_candidates.py's
    own _FINALIST_COUNT, so this stays correct even if a caller ever
    passes a longer list from somewhere else.
    """
    cards: List[CarouselCard] = []
    for finalist in finalists[:3]:
        person = finalist["person"]
        reason = finalist.get("reason", "")
        if not reason:
            reason = (person.relationship or {}).get("type", "").replace("_", " ")
        # 160-char hard API limit on card body text.
        body_text = f"*{person.name}*" + (f"\n{reason}" if reason else "")
        if len(body_text) > 160:
            body_text = body_text[:157] + "..."

        prefill = f"Hi {person.name}, Wi mentioned you might be able to help with: {question}"
        cards.append({
            "image_url": _realistic_avatar_url(str(person.id)),
            "body_text": body_text,
            "button_text": "Message",
            "button_url": f"https://wa.me/{_DEMO_CONTACT_NUMBER}?text={quote(prefill)}",
        })
    return cards


def _social_card_text(candidate: Dict[str, Any], max_length: int = 160) -> str:
    # No name here, on purpose - the carousel's own intro text promises
    # "your name and number stay private unless you accept," and that
    # promise has to hold for the candidate's identity too, not just the
    # asking user's. _handle_social_button_tap's "Yes" acknowledgment is
    # the one place the name is ever revealed, and only after accepting.
    # Found live (2026-11-02): the card itself was showing the full name
    # up front, directly contradicting the intro text right above it.
    bio = candidate.get("bio", "")
    tags = candidate.get("tags") or []
    tags_line = f"Interests: {', '.join(tags)}" if tags else ""
    body_text = (
        f"*{candidate['age']}* - {candidate['location_label']}\n\n"
        f"{bio}\n\n"
        f"{tags_line}"
    )
    if len(body_text) <= max_length:
        return body_text
    overflow = len(body_text) - max_length + 3  # +3 for the "..." marker
    bio = bio[: max(0, len(bio) - overflow)].rstrip() + "..."
    return (
        f"*{candidate['age']}* - {candidate['location_label']}\n\n"
        f"{bio}"
    )


def build_social_cards(
    candidates: List[Dict[str, Any]],
) -> Tuple[List[CarouselReplyCard], Dict[str, Dict[str, Any]]]:
    """Turns Social's raw candidate dicts into one swipeable card each,
    with its own Yes/No quick-reply buttons. Returns (cards,
    match_id -> candidate) - the caller (meta_webhook.py) needs the
    second value to remember what a later "social_yes:<match_id>" /
    "social_no:<match_id>" button tap was actually about, since the
    button payload only carries the opaque match_id, not the candidate
    itself.
    """
    cards: List[CarouselReplyCard] = []
    matches: Dict[str, Dict[str, Any]] = {}
    for candidate in candidates:
        match_id = uuid.uuid4().hex[:8]
        matches[match_id] = candidate
        cards.append({
            "image_url": _illustrated_avatar_url(match_id, candidate.get("gender", "")),
            "body_text": _social_card_text(candidate),
            "buttons": [
                {"id": f"social_yes:{match_id}", "title": "Yes"},
                {"id": f"social_no:{match_id}", "title": "No"},
            ],
        })
    return cards, matches
