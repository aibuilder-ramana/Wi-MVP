"""Builds WhatsApp carousel cards from the raw recommendation data
(RecommendationResult.finalists/candidates - see agent/recommendations/result.py)
- kept separate from whatsapp/send.py (the raw Meta API calls) and from
whatsapp/turns.py (channel-agnostic orchestration), since this is the one
place that actually knows both Meta's card shape AND the recommendations' finalist/
candidate shape. Copied forward from the old wi_super_root/meta/
webhook.py (2026-10, when wi_super_root became agent-only, then revived
the same day once the demo branch started producing real recommendations
again) - card fields/avatar sources unchanged, proven correct there.

Lives directly under agent/, not agent/tools/ - this only ever runs from
whatsapp/webhook.py's _send_recommendation_carousel/_send_expert_carousel,
called after whatsapp/turns.py's real agent/LangGraph branch has already
produced its own answer (see whatsapp/turns.py's module docstring: the
carousel is additive, sourced from agent/recommendations/, not
part of what the agent itself decided to say). Living inside tools/
would wrongly imply it's part of the agent's own toolkit.
"""
from typing import Any, Dict, List
from urllib.parse import quote

from wi_common.experts import Expert, avatar_url
from wi_common.experts.generated import for_card
from wi_super_root.whatsapp.send import CarouselCard

# Every synthetic Circle finalist shares this one stand-in number when a
# carousel's "Message" button opens a wa.me chat - there's no real phone
# behind a synthetic person, so this is who actually receives the intro
# message a user sends from tapping a card.
_DEMO_CONTACT_NUMBER = "16509067224"


def _realistic_avatar_url(seed: str) -> str:
    """A pravatar.cc avatar, deterministic per person id - Circle only
    (Wi Expert uses illustrated avatars, see wi_common.experts). Circle's finalists are
    themselves already fictional/synthetic names (see agent/recommendations/circle's
    step04c_generate_synthetic_match.py), so a realistic-looking stock
    photo is fine here; nothing claims to be a real identified person.
    """
    return f"https://i.pravatar.cc/512?u={quote(seed)}"


def build_circle_cards(finalists: list[dict[str, Any]], question: str) -> list[CarouselCard]:
    """Turns Circle's raw ctx.finalists ([{"person": ExpertisePerson,
    "reason": str}, ...]) into one swipeable card per person. Caller's
    job to only call this when len(finalists) >= 2 (the Carousel API's
    own minimum) - fewer than that should fall back to plain addendum
    text instead. Capped at 3 - mirrors step04_rerank_candidates.py's
    own _FINALIST_COUNT, so this stays correct even if a caller ever
    passes a longer list from somewhere else.
    """
    cards: list[CarouselCard] = []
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


def _expert_card_text(expert: Expert, reason: str, max_length: int = 160) -> str:
    """Name, title, rating and price, then why they fit. Meta's hard limit
    on card body text is 160 characters, so the reason is cut to fit."""
    head = (
        f"*{expert.name}* - {expert.title}\n"
        f"\u2b50 {expert.rating} \u00b7 {expert.price} / {expert.price_unit}"
    )
    if not reason:
        return head[:max_length]
    room = max_length - len(head) - 2
    if room < 12:
        return head[:max_length]
    if len(reason) > room:
        reason = reason[: room - 3].rstrip() + "..."
    return f"{head}\n\n{reason}"


def expert_page_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}/expert/{token}"


def build_expert_cards(cards: list[dict[str, Any]], base_url: str) -> list[CarouselCard]:
    """Wi Expert's cards ({"token", "expert_id", "reason"}, see
    demo/expert.py) into one card each. The "Ask {name}" button opens the
    expert chat on wi-web-service, where their digital twin answers the
    question, with the paid "schedule a call" step and their profile.
    Unknown expert ids are skipped."""
    built: list[CarouselCard] = []
    for card in cards:
        expert = for_card(card)
        if expert is None:
            continue
        built.append({
            "image_url": avatar_url(expert, base_url),
            "body_text": _expert_card_text(expert, card.get("reason", "")),
            "button_text": f"Ask {expert.first_name}"[:20],
            "button_url": expert_page_url(base_url, card["token"]),
        })
    return built
