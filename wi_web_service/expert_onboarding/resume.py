"""Turns an uploaded résumé into plain text, here in the backend: the file
never leaves Wi and is never stored, only the text the AI later reads (Wi
Experts API contract §6.4). Two formats, and the UI asks for exactly these:
PDF and Word (.docx). Anything else is refused.

The type is decided by the file's bytes, never its name or the browser's
Content-Type. Both parsers run on untrusted input, so: the upload is capped
before parsing, a PDF is read up to MAX_PDF_PAGES, a DOCX's XML is capped
before it is decompressed and parsed with defusedxml.
"""
import io
import re
import zipfile

from defusedxml import ElementTree
from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_TEXT_CHARS = 8_000           # the AI input cap
MIN_TEXT_CHARS = 200             # less than this: a scan or an empty file
MAX_PDF_PAGES = 10
MAX_DOCX_XML_BYTES = 10 * 1024 * 1024

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class UnsupportedFile(Exception):
    """Not a PDF or a .docx."""


class NoText(Exception):
    """Readable format but (almost) no text in it: usually a scanned PDF."""


def kind_of(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" in archive.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
    raise UnsupportedFile


def _pdf_text(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UnsupportedFile
        pages = reader.pages[:MAX_PDF_PAGES]
        return "\n".join(page.extract_text() or "" for page in pages)
    except UnsupportedFile:
        raise
    except PdfReadError as error:
        raise UnsupportedFile from error
    except Exception as error:  # noqa: BLE001 - a malformed PDF can raise almost anything; it's just unreadable
        raise UnsupportedFile from error


def _docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > MAX_DOCX_XML_BYTES:   # a zip bomb, or not a résumé
            raise UnsupportedFile
        root = ElementTree.fromstring(archive.read(info))
    paragraphs = []
    for paragraph in root.iter(f"{_W}p"):
        parts = []
        for node in paragraph.iter():
            if node.tag == f"{_W}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{_W}tab":
                parts.append(" ")
        paragraphs.append("".join(parts))
    return "\n".join(paragraphs)


def normalize(text: str) -> str:
    """Spaces collapsed, blank lines at most one, capped."""
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in text.splitlines()]
    joined = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return joined[:MAX_TEXT_CHARS]


def extract_text(data: bytes) -> tuple[str, str]:
    """(kind, text) of a résumé. Raises UnsupportedFile or NoText."""
    kind = kind_of(data)
    try:
        raw = _pdf_text(data) if kind == "pdf" else _docx_text(data)
    except (KeyError, ValueError, zipfile.BadZipFile, ElementTree.ParseError) as error:
        raise UnsupportedFile from error
    text = normalize(raw)
    if len(text) < MIN_TEXT_CHARS:
        raise NoText
    return kind, text
