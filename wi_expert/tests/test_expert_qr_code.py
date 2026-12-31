"""The QR code of an expert's public page (expert_chats/qr_code.py, and the qr.png and
qr.svg routes in public_profile.py). It is drawn on every request, never stored, and
made for print: black on white, error correction H, a 4-module quiet zone. Each code is
read back here with an independent decoder (zxing-cpp)."""
import math
import re
import struct
import uuid
import zlib

import pytest
import zxingcpp

from wi_common.db.models import Expert
from wi_common.security.service_auth import SERVICE_TOKEN_HEADER
from wi_expert import main
from wi_expert.config import get_settings
from wi_expert.expert_chats import qr_code
from wi_expert.tests.support import SERVICE_TOKEN, GateClient, client, live_db, requires_db  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_open import _seed
from wi_expert.tests.test_expert_onboarding_api import _onboarded, enabled  # noqa: F401 - fixture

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


def _on_screen(grid: list[list[bool]], size: int) -> bytes:
    """The code at `size` x `size` pixels the way a screen or a screenshot averages
    it: each pixel is as grey as the share of dark modules it covers."""
    count = len(grid)
    step = count / size                     # modules per pixel
    pixels = bytearray()
    for row in range(size):
        top, bottom = row * step, (row + 1) * step
        for col in range(size):
            left, right = col * step, (col + 1) * step
            dark = 0.0
            for y in range(int(top), min(count, math.ceil(bottom))):
                height = min(bottom, y + 1) - max(top, y)
                for x in range(int(left), min(count, math.ceil(right))):
                    if grid[y][x]:
                        dark += height * (min(right, x + 1) - max(left, x))
            pixels.append(round(255 * (1 - dark / (step * step))))
    return bytes(pixels)


@pytest.mark.parametrize("handle", ["harun-raaj", LONGEST])
def test_it_still_reads_at_the_160_px_the_pages_show_it(handle):
    # The Profile and the public page's Wi card both show the code at 160 px.
    url = f"https://askwi.ai/@{handle}"
    shrunk = _on_screen(qr_code.modules(url), 160)
    assert [code.text for code in zxingcpp.read_barcodes(memoryview(shrunk).cast("B", (160, 160)))] == [url]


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


@requires_db
def test_editing_the_name_keeps_the_handle_and_the_code(live_db, client, enabled, chats_on):
    # Printed codes depend on it: the handle is set once and never follows the name.
    signed, expert_id = _onboarded(live_db, client, lifecycle="registered")
    live_db.sql("UPDATE experts SET public_slug = 'rohan-desai' WHERE id = :id", id=expert_id)
    before = client.get("/api/public/experts/rohan-desai/qr.png").content
    edited = signed.patch("/api/me/expert", json={"identity": {"first_name": "Ro", "last_name": "Patel"}})
    assert edited.status_code == 200 and edited.json()["identity"]["first_name"] == "Ro"
    assert live_db.scalars(Expert.__table__.select().with_only_columns(Expert.public_slug)
                           .where(Expert.id == uuid.UUID(expert_id))) == ["rohan-desai"]
    assert client.get("/api/public/experts/rohan-desai/qr.png").content == before


@requires_db
def test_a_drawing_failure_is_the_plain_500(live_db, client, chats_on, monkeypatch):
    expert_id = _expert(live_db)

    def broken(url: str) -> bytes:
        raise RuntimeError(f"could not draw {url}")

    monkeypatch.setattr(qr_code, "png", broken)
    quiet = GateClient(main.app, base_url="https://testserver", raise_server_exceptions=False)
    quiet.headers[SERVICE_TOKEN_HEADER] = SERVICE_TOKEN
    response = quiet.get(f"/api/public/experts/{expert_id}/qr.png")
    # Nothing about the failure reaches the browser; the page and its link still work.
    assert response.status_code == 500 and response.json() == {"detail": "Internal server error"}
    assert client.get(f"/api/public/experts/{expert_id}").status_code == 200
