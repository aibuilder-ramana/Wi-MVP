"""The QR code of an expert's public page (expert_chats/qr_code.py, and the qr.png and
qr.svg routes in public_profile.py). It is drawn on every request, never stored, and
made for print: black on white, error correction H, a 4-module quiet zone. Each code is
read back here with an independent decoder (zxing-cpp)."""
import re
import struct
import uuid
import zlib

import pytest
import zxingcpp

from wi_expert.config import get_settings
from wi_expert.expert_chats import qr_code
from wi_expert.tests.support import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_open import _seed

LONGEST = "a" * 76 + "-999"     # 80 characters: the longest handle there can be
URL = "https://askwi.ai/@harun-raaj"


def _pixels(png: bytes) -> tuple[int, int, bytes]:
    """Width, height and grey values of one of our PNGs (8-bit greyscale, filter 0)."""
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    width, height, depth, colour = struct.unpack(">IIBB", png[16:26])
    assert (depth, colour) == (8, 0)
    idat, at = b"", 8
    while at < len(png):
        (length,) = struct.unpack(">I", png[at:at + 4])
        if png[at + 4:at + 8] == b"IDAT":
            idat += png[at + 8:at + 8 + length]
        at += 12 + length
    raw = zlib.decompress(idat)
    stride = width + 1
    return width, height, b"".join(raw[row * stride + 1:(row + 1) * stride] for row in range(height))


def _read(png: bytes) -> list:
    width, height, grey = _pixels(png)
    return zxingcpp.read_barcodes(memoryview(grey).cast("B", (height, width)))


@pytest.mark.parametrize("handle", ["harun-raaj", "priya-sharma-2", LONGEST])
def test_the_png_is_1024_square_black_on_white_and_reads_back_as_the_address(handle):
    url = f"https://askwi.ai/@{handle}"
    png = qr_code.png(url)
    width, height, grey = _pixels(png)
    assert (width, height) == (1024, 1024)
    assert set(grey) == {0, 255}
    [code] = _read(png)
    assert code.format == zxingcpp.BarcodeFormat.QRCode
    assert code.text == url
    assert code.ec_level == "H"


def test_at_least_four_white_modules_surround_the_code():
    module = 1024 // len(qr_code.modules(URL))     # pixels per module
    width, height, grey = _pixels(qr_code.png(URL))
    rows = [grey[y * width:(y + 1) * width] for y in range(height)]
    inked_rows = [y for y, row in enumerate(rows) if 0 in row]
    inked_cols = [x for x in range(width) if any(row[x] == 0 for row in rows)]
    margin = min(inked_rows[0], height - 1 - inked_rows[-1], inked_cols[0], width - 1 - inked_cols[-1])
    assert margin >= 4 * module


def test_the_svg_draws_the_same_code_and_scales_to_any_size():
    grid = qr_code.modules(URL)
    count = len(grid)
    svg = qr_code.svg(URL).decode()
    # A size of its own and a viewBox: it scales on a page and opens at 10 px a module.
    assert f'width="{count * 10}" height="{count * 10}" viewBox="0 0 {count} {count}"' in svg
    assert set(re.findall(r'fill="([^"]+)"', svg)) == {"#ffffff", "#000000"}
    assert "<script" not in svg
    drawn = [[False] * count for _ in range(count)]
    for x, y, w in re.findall(r"M(\d+) (\d+)h(\d+)v1h-\d+z", svg):
        for dx in range(int(w)):
            drawn[int(y)][int(x) + dx] = True
    assert drawn == grid


def test_the_same_address_always_gives_the_same_code_and_two_handles_two_codes():
    assert qr_code.png(URL) == qr_code.png(URL)
    assert qr_code.svg(URL) == qr_code.svg(URL)
    assert qr_code.png(URL) != qr_code.png(f"{URL}-2")


@pytest.fixture
def chats_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    # Production's base address: the code still says askwi.ai (public_hosts.SHARE_HOST).
    monkeypatch.setattr(get_settings().app, "public_base_url", "https://beta.getwi.app")


def _expert(live_db) -> uuid.UUID:
    expert_id = _seed(live_db)
    live_db.sql("UPDATE experts SET public_slug = 'priya-sharma'")
    return expert_id


@requires_db
@pytest.mark.parametrize("kind", ["png", "svg"])
def test_anyone_gets_the_code_of_the_page_by_id_or_handle(live_db, client, chats_on, kind):
    expert_id = _expert(live_db)
    by_id = client.get(f"/api/public/experts/{expert_id}/qr.{kind}")
    by_handle = client.get(f"/api/public/experts/priya-sharma/qr.{kind}")
    assert by_id.status_code == by_handle.status_code == 200
    assert by_id.content == by_handle.content
    expected = {"png": qr_code.png, "svg": qr_code.svg}[kind]("https://askwi.ai/@priya-sharma")
    assert by_id.content == expected
    assert by_id.headers["content-type"] == {"png": "image/png", "svg": "image/svg+xml"}[kind]
    assert by_id.headers["cache-control"] == "public, max-age=86400"
    assert by_id.headers["x-content-type-options"] == "nosniff"
    assert "content-disposition" not in by_id.headers
    if kind == "png":
        assert [code.text for code in _read(by_id.content)] == ["https://askwi.ai/@priya-sharma"]


@requires_db
@pytest.mark.parametrize("kind", ["png", "svg"])
def test_download_saves_it_as_wi_qr_and_the_handle(live_db, client, chats_on, kind):
    expert_id = _expert(live_db)
    response = client.get(f"/api/public/experts/{expert_id}/qr.{kind}?download=1")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == f'attachment; filename="wi-qr-priya-sharma.{kind}"'


@requires_db
@pytest.mark.parametrize("sql", [
    "UPDATE experts SET lifecycle='onboarding'",
    "UPDATE experts SET blocked_reason='fraud'",
    "UPDATE experts SET public_slug = NULL",      # finished without a handle: never a code for a UUID
])
def test_no_page_no_code(live_db, client, chats_on, sql):
    expert_id = _expert(live_db)
    live_db.sql(sql)
    for kind in ("png", "svg"):
        assert client.get(f"/api/public/experts/{expert_id}/qr.{kind}").status_code == 404


@requires_db
def test_an_unknown_expert_or_chats_off_is_a_404(live_db, client, monkeypatch):
    expert_id = _expert(live_db)
    assert client.get(f"/api/public/experts/{expert_id}/qr.png").status_code == 404       # chats off
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    assert client.get(f"/api/public/experts/{uuid.uuid4()}/qr.png").status_code == 404
    assert client.get("/api/public/experts/no-such-expert/qr.svg").status_code == 404
