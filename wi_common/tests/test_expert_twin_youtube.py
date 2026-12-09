"""YouTube transcript parsing (X07c), with fake pages: no network."""
import asyncio

import pytest

from wi_web_service.twin_training import fetch, youtube
from wi_web_service.twin_training.fetch import FetchedPage

PUBLIC = "93.184.216.34"
VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
CAPTIONS = "https://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ&lang=en"


async def allowed(*args, **kwargs):
    return True


def _resolver(url):
    return url, PUBLIC


def test_video_ids_from_the_usual_forms():
    assert youtube.video_id(VIDEO) == "dQw4w9WgXcQ"
    assert youtube.video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube.video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube.video_id("https://www.youtube.com/playlist?list=PL123") is None


def test_a_public_caption_track_is_read():
    page = (b'<html><title>Ear care talk</title><script>var x = {"captionTracks": '
            b'[{"baseUrl": "' + CAPTIONS.encode() + b'", "languageCode": "en"}]};</script></html>')
    captions = (b'<?xml version="1.0"?><transcript><text start="0">Ask about the </text>'
                b'<text start="1">pet&#39;s age and symptoms.</text>'
                b'<text start="2">Check how long it has lasted and what the pet eats.</text>'
                b'<text start="3">See a vet today if there is pain or discharge.</text></transcript>')
    pages = {VIDEO: FetchedPage(VIDEO, "text/html", page, 200),
             CAPTIONS: FetchedPage(CAPTIONS, "text/xml", captions, 200)}

    async def getter(url, ip, *, max_bytes=fetch.MAX_BYTES):
        return pages[url]

    title, text = asyncio.run(youtube.transcript(VIDEO, getter=getter, resolver=_resolver, robots=allowed))
    assert title == "Ear care talk"
    assert "Ask about the pet's age and symptoms." in text


def test_a_playlist_or_a_video_without_captions_is_refused():
    with pytest.raises(youtube.NoTranscript):
        asyncio.run(youtube.transcript("https://www.youtube.com/playlist?list=PL123"))

    page = b"<html><title>No captions</title></html>"

    async def getter(url, ip, *, max_bytes=fetch.MAX_BYTES):
        return FetchedPage(url, "text/html", page, 200)

    with pytest.raises(youtube.NoTranscript):
        asyncio.run(youtube.transcript(VIDEO, getter=getter, resolver=_resolver, robots=allowed))
