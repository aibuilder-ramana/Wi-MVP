"""The Wi Expert carousel as an approved WhatsApp message template.

Meta only lets a carousel template send the exact number of cards it was
created with, so there are two: one for 2 experts and one for 3 (a single
expert goes out as a text with the link). Carousel templates must be
MARKETING category.

Each card:
  header  the expert's picture, the same file the website shows
          (wi_common.experts.avatar_url)
  body    "*{{1}}*  {{2}}  Why Wi picked them: {{3}}"
          = name / title, rating and price / the one-line reason
  button  "See their answer" -> https://beta.getwi.app/expert/{{1}}

definition() is what scripts/create_wi_expert_templates.py submits to Meta;
template_cards() is what whatsapp/webhook.py fills in at send time. Keep the two
in step: the send must match the approved structure exactly.
"""
from typing import Any, Dict, List

from wi_common.experts import EXPERTS, Expert, avatar_url
from wi_common.experts.generated import for_card

LANGUAGE = "en"
TEMPLATE_NAMES = {2: "wi_expert_2_v1", 3: "wi_expert_3_v1"}

TOP_BODY = "Here are experts who can help with your question. Tap a card to see how each one would answer it."
CARD_BODY = "*{{1}}*\n{{2}}\n\nWhy Wi picked them: {{3}}"
BUTTON_TEXT = "See their answer"

# Meta's limit on card body text, variables included.
_CARD_BODY_MAX = 160
_CARD_BODY_FIXED = len(CARD_BODY) - 3 * len("{{1}}")


def _line(expert: Expert) -> str:
    return f"{expert.title} · ⭐ {expert.rating} · {expert.price} / {expert.price_unit}"


def card_params(expert: Expert, reason: str) -> list[str]:
    """[{{1}}, {{2}}, {{3}}] for one card, cut so the card stays within 160
    characters. Single-line values only: newlines aren't allowed in
    template parameters."""
    name, line = expert.name, _line(expert)
    reason = " ".join((reason or f"{expert.years} years helping people with exactly this.").split())
    room = _CARD_BODY_MAX - _CARD_BODY_FIXED - len(name) - len(line)
    if len(reason) > room:
        reason = reason[: max(room - 3, 0)].rstrip() + "..."
    return [name, line, reason]


def template_cards(cards: list[dict[str, Any]], base_url: str) -> list[dict[str, Any]]:
    """Send-time cards for MetaWhatsAppClient.send_carousel_template."""
    out = []
    for card in cards:
        expert = for_card(card)
        if expert is None:
            continue
        out.append({
            "image_url": avatar_url(expert, base_url),
            "body_params": card_params(expert, card.get("reason", "")),
            "url_param": card["token"],
        })
    return out


def definition(card_count: int, header_handle: str, base_url: str = "https://beta.getwi.app") -> dict[str, Any]:
    """The template as submitted to Meta (POST /{waba-id}/message_templates)."""
    examples = EXPERTS[:card_count]
    return {
        "name": TEMPLATE_NAMES[card_count],
        "language": LANGUAGE,
        "category": "MARKETING",
        "components": [
            {"type": "BODY", "text": TOP_BODY},
            {
                "type": "CAROUSEL",
                "cards": [
                    {
                        "components": [
                            {"type": "HEADER", "format": "IMAGE", "example": {"header_handle": [header_handle]}},
                            {
                                "type": "BODY",
                                "text": CARD_BODY,
                                "example": {"body_text": [card_params(expert, f"Has helped hundreds of people with {expert.specialties[0].lower()}.")]},
                            },
                            {
                                "type": "BUTTONS",
                                "buttons": [{
                                    "type": "URL",
                                    "text": BUTTON_TEXT,
                                    "url": f"{base_url.rstrip('/')}/expert/{{{{1}}}}",
                                    "example": ["Qj1D0rYssX4xhlidxm6jgg"],
                                }],
                            },
                        ],
                    }
                    for expert in examples
                ],
            },
        ],
    }
