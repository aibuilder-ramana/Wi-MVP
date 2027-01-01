"""The QR code of an expert's public page, drawn on each request (owner, 2026-12-31:
"option 2" - no stored images, no backfill).

A QR code is a pure function of its address, and the address of a handle that never
changes (expert_onboarding/slugs.py), so the same expert always gets the same image
and there is nothing to store or keep in step. The Profile, the public page's Wi card,
the downloads and anything that links to the image all get this one code.

Made for print: black on white, square modules, a 4-module quiet zone, error
correction H, no logo. segno (BSD) does the encoding; both files are drawn here from
its grid of modules. The PNG is exactly 1024 x 1024: every module is a whole number
of pixels, and the pixels left over widen the white margin. The SVG has a size and a
viewBox, so it scales to any size on a page and opens at a sensible size on its own.
"""
import struct
import zlib

import segno

BORDER = 4          # modules of white around the code: the QR standard's minimum
PNG_SIZE = 1024     # pixels, square
SVG_SCALE = 10      # the SVG's own width and height per module

_DARK, _LIGHT = b"\x00", b"\xff"


def modules(url: str) -> list[list[bool]]:
    """The code's grid of modules, quiet zone included: True is a dark module.
    Always a full QR code (never a Micro QR), always at error correction H."""
    symbol = segno.make_qr(url, error="h", boost_error=False)
    return [[bool(dark) for dark in row] for row in symbol.matrix_iter(scale=1, border=BORDER)]


def png(url: str) -> bytes:
    """`url` as a 1024 x 1024 greyscale PNG."""
    grid = modules(url)
    count = len(grid)
    scale = PNG_SIZE // count
    before = (PNG_SIZE - scale * count) // 2
    after = PNG_SIZE - scale * count - before
    blank = b"\x00" + _LIGHT * PNG_SIZE        # each scanline starts with filter type 0
    lines = [blank] * before
    for row in grid:
        pixels = b"".join((_DARK if dark else _LIGHT) * scale for dark in row)
        lines += [b"\x00" + _LIGHT * before + pixels + _LIGHT * after] * scale
    lines += [blank] * after
    return _png_file(PNG_SIZE, b"".join(lines))


def svg(url: str) -> bytes:
    """`url` as an SVG: one black path of the dark runs on each row, on white."""
    grid = modules(url)
    count = len(grid)
    runs = []
    for y, row in enumerate(grid):
        x = 0
        while x < count:
            if not row[x]:
                x += 1
                continue
            start = x
            while x < count and row[x]:
                x += 1
            runs.append(f"M{start} {y}h{x - start}v1h-{x - start}z")
    size = count * SVG_SCALE
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 {count} {count}" shape-rendering="crispEdges">'
        f'<rect width="{count}" height="{count}" fill="#ffffff"/>'
        f'<path fill="#000000" d="{"".join(runs)}"/></svg>'
    ).encode()


def file_name(handle: str, kind: str) -> str:
    """What a download is saved as: wi-qr-<handle>.png or .svg."""
    return f"wi-qr-{handle}.{kind}"


def _png_file(size: int, scanlines: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0)   # 8-bit greyscale, no interlace
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b"")
