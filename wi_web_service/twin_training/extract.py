"""Turn a fetched page or an uploaded file into text, chunks and learned points (X07b)."""
import hashlib
import json
import logging
import re
import uuid
from typing import Any

from bs4 import BeautifulSoup

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature
from wi_web_service.expert_onboarding import resume

from . import llm

MAX_TEXT_CHARS = 100_000
MAX_CHUNK_CHARS = 1_200
MAX_CHUNKS = 100
MAX_POINTS = 12
POINT_MAX_CHARS = 400
logger = logging.getLogger("wi_web_service.twin_training.extract")


class NoText(Exception):
    """The page/file had nothing useful to teach."""


def html_page(data: bytes) -> tuple[str, str]:
    soup = BeautifulSoup(data, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "iframe", "svg"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = re.sub(r"\n{3,}", "\n\n", main.get_text("\n", strip=True))[:MAX_TEXT_CHARS].strip()
    if len(text) < 100:
        raise NoText
    return title[:500] or "Web page", text


def file_text(data: bytes) -> str:
    try:
        _, text = resume.extract_text(data)
    except (resume.UnsupportedFile, resume.NoText) as error:
        raise NoText from error
    return text


def chunks(text: str) -> list[str]:
    """Paragraphs/sentences packed into <= 1,200-char pieces, up to MAX_CHUNKS."""
    pieces: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = " ".join(paragraph.split())
        if not paragraph:
            continue
        if len(paragraph) <= MAX_CHUNK_CHARS:
            pieces.append(paragraph)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        buffer = ""
        for sentence in sentences:
            # A single very long sentence (or an unpunctuated paragraph) must be
            # sliced: the DB column is 1,500 and the docstring promises 1,200.
            if len(sentence) > MAX_CHUNK_CHARS:
                if buffer:
                    pieces.append(buffer.strip())
                    buffer = ""
                pieces.extend(sentence[i:i + MAX_CHUNK_CHARS]
                              for i in range(0, len(sentence), MAX_CHUNK_CHARS))
                continue
            if len(buffer) + len(sentence) + 1 > MAX_CHUNK_CHARS and buffer:
                pieces.append(buffer.strip())
                buffer = ""
            buffer = f"{buffer} {sentence}".strip()
        if buffer:
            pieces.append(buffer.strip())
    return pieces[:MAX_CHUNKS]


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _mock_points(text: str) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", " ".join(text.split())) if len(s.strip()) >= 20]
    points = []
    for sentence in sentences:
        if sentence[:POINT_MAX_CHARS] not in points:
            points.append(sentence[:POINT_MAX_CHARS])
        if len(points) == MAX_POINTS:
            break
    if len(points) < 5:
        raise NoText
    return points


POINTS_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "twin_learned_points",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"points": {"type": "array", "items": {"type": "string"}, "minItems": 5,
                                      "maxItems": MAX_POINTS}},
            "required": ["points"],
            "additionalProperties": False,
        },
    },
}


async def points(text: str, *, expert_user_id: uuid.UUID, live: bool,
                 feature: Feature = Feature.EXPERT_TWIN_TRAINING) -> list[str]:
    """5–12 concrete points the expert can keep or drop; never invented."""
    if not live:
        return _mock_points(text)
    system = (
        "You read a source an expert gave their AI twin. Extract 5 to 12 short, concrete points from it, in "
        "English (or the language of the source if it is not English), each under 400 characters. Use only "
        "what the source says; do not add advice or invent anything. Return JSON only."
    )
    try:
        raw = await acomplete(llm.chat_client(expert_user_id, feature=feature), system, text[:30_000],
                              800, POINTS_FORMAT, 0.2)
        data = json.loads(raw)
        values = data.get("points") if isinstance(data, dict) else None
        if isinstance(values, list):
            cleaned = [str(value).strip()[:POINT_MAX_CHARS] for value in values if str(value).strip()]
            if len(cleaned) >= 5:
                return cleaned[:MAX_POINTS]
    except Exception as error:  # noqa: BLE001 - the source can still be reviewed with the fallback points
        logger.warning("twin training: point extraction failed", extra={"error": type(error).__name__})
    return _mock_points(text)
