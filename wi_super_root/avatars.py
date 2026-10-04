"""Generates a colored-initial placeholder avatar PNG on the fly - used as
the required card image for a WhatsApp carousel recommending people (see
meta_whatsapp_webhook.py), since ExpertisePerson has no photo field at all
(confirmed: no image/avatar column anywhere in wi_data_access/models/
expertise.py). WhatsApp's carousel card header needs a real, publicly
fetchable image URL, not CSS - so this renders the same "colored circle +
initial" look wi_web_service's Circle Intelligence already uses for
contacts (see app_ui.py's avatarHtml()), just as an actual image instead
of a <span>, and serves it from our own domain rather than sending real
contact names to a third-party avatar service.
"""
import hashlib
from io import BytesIO

from fastapi import APIRouter
from fastapi.responses import Response
from PIL import Image, ImageDraw, ImageFont

router = APIRouter()

# A small fixed palette, not a random color per request - same name should
# always render the same color (deterministic hash below), and these are
# chosen for readable white-text contrast.
_PALETTE = [
    "#4F46E5", "#059669", "#DC2626", "#D97706", "#7C3AED",
    "#0891B2", "#DB2777", "#65A30D", "#EA580C", "#2563EB",
]
_SIZE = 512


def _color_for(name: str) -> str:
    digest = hashlib.sha256(name.encode()).hexdigest()
    return _PALETTE[int(digest, 16) % len(_PALETTE)]


def _initial_for(name: str) -> str:
    stripped = name.strip()
    return stripped[0].upper() if stripped else "?"


def render_avatar_png(name: str) -> bytes:
    color = _color_for(name)
    initial = _initial_for(name)

    image = Image.new("RGB", (_SIZE, _SIZE), color)
    draw = ImageDraw.Draw(image)
    # load_default's size param (Pillow >=10.1) scales its built-in font -
    # avoids bundling/shipping a .ttf file just for one letter per avatar.
    font = ImageFont.load_default(size=int(_SIZE * 0.5))
    bbox = draw.textbbox((0, 0), initial, font=font)
    text_width, text_height = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(
        ((_SIZE - text_width) / 2 - bbox[0], (_SIZE - text_height) / 2 - bbox[1]),
        initial, font=font, fill="white",
    )

    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@router.get("/avatars/{name}")
async def get_avatar(name: str):
    png_bytes = render_avatar_png(name)
    return Response(content=png_bytes, media_type="image/png")
