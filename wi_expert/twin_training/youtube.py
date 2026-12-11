"""YouTube transcripts for X07c (A4's default: public videos only).

The expert pastes a video link; Wi reads the public caption track, never a
private video and never a playlist (a playlist is refused, the expert can paste
one link at a time). The page and the timedtext URL go through the same safe
fetch as every other source (SSRF, size, time, robots).
"""
import html
import json
import re

from defusedxml import ElementTree

from . import fetch

MAX_TRANSCRIPT_CHARS = 100_000
_VIDEO = re.compile(r"(?:youtube\.com/watch\?[^ ]*v=|youtu\.be/|youtube\.com/shorts/)([A-Za-z0-9_-]{11})")
_CAPTIONS = re.compile(r'"captionTracks"\s*:\s*(\[.*?\])', re.DOTALL)


class NoTranscript(Exception):
    """No public caption track on this video."""


def video_id(url: str) -> str | None:
    match = _VIDEO.search(url)
    return match.group(1) if match else None


def _title(page: bytes) -> str:
    match = re.search(rb"<title>(.*?)</title>", page, re.DOTALL)
    return html.unescape(match.group(1).decode("utf-8", errors="ignore")).strip()[:500] if match else "Video"


def _caption_url(page: bytes) -> str | None:
    match = _CAPTIONS.search(page.decode("utf-8", errors="ignore"))
    if not match:
        return None
    try:
        tracks = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    urls = [item.get("baseUrl") for item in tracks if isinstance(item, dict) and item.get("baseUrl")]
    if not urls:
        return None
    for item in tracks:
        if isinstance(item, dict) and item.get("baseUrl") and str(item.get("languageCode", "")).startswith("en"):
            return str(item["baseUrl"])
    return str(urls[0])


async def transcript(url: str, *, getter: fetch.Getter = fetch._request, resolver: fetch.Resolver = fetch.resolve,
                     robots: fetch.Robots = fetch.robots_allowed) -> tuple[str, str]:
    if video_id(url) is None:
        raise NoTranscript
    page = await fetch.fetch(url, getter=getter, resolver=resolver, robots=robots)
    caption_url = _caption_url(page.body)
    if caption_url is None:
        raise NoTranscript
    captions = await fetch.fetch(caption_url, getter=getter, resolver=resolver, robots=robots)
    try:
        root = ElementTree.fromstring(captions.body)
    except ElementTree.ParseError as error:
        raise NoTranscript from error
    parts = [html.unescape(node.text or "") for node in root.iter() if node.tag.endswith("text")]
    text = re.sub(r"\s+", " ", " ".join(parts)).strip()[:MAX_TRANSCRIPT_CHARS]
    if len(text) < 100:
        raise NoTranscript
    return _title(page.body), text
