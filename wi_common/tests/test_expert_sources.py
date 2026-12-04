"""The expert's source (wi_web_service/expert_onboarding): a PDF or .docx
résumé turned into text in the backend, or a LinkedIn link through the
existing connector. Pure parser tests always run; the API tests need the
disposable Postgres (fixtures in test_web_live_db).
"""
import io
import json
import zipfile
from xml.sax.saxutils import escape

import pytest
from pypdf import PdfWriter

from wi_common.tests.test_web_live_db import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_connectors.wi_linkedin.schemas import LinkedInProfile, WorkExperienceEntry
from wi_web_service.config import get_settings
from wi_web_service.expert_onboarding import resume
from wi_web_service.expert_onboarding import router as expert_router

CV = ("Dr. Rohan Desai, BVSc & AH, MVSc - Small-animal Veterinarian at PawsFirst Clinic, Pune. "
      "12 years caring for dogs and cats: behaviour changes, diet by breed and age, vaccination schedules, "
      "senior dogs and puppy care. Registered with the Maharashtra State Veterinary Council.")


def pdf_with_text(text: str) -> bytes:
    """A one-page PDF whose page really contains `text` (built by hand)."""
    content = f"BT /F1 9 Tf 20 700 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


def blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def docx_with(xml: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", xml)
    return out.getvalue()


def docx_paragraphs(*paragraphs: str) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in paragraphs)
    return docx_with(f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')


# ---------------------------------------------------------------- parsers

def test_a_pdf_with_text_is_read():
    kind, text = resume.extract_text(pdf_with_text(CV))
    assert kind == "pdf" and "Maharashtra State Veterinary Council" in text


def test_a_docx_is_read_paragraph_by_paragraph():
    kind, text = resume.extract_text(docx_paragraphs("Rohan Desai", CV))
    assert kind == "docx" and text.startswith("Rohan Desai\n") and "PawsFirst Clinic" in text


def test_a_scanned_pdf_has_no_text():
    with pytest.raises(resume.NoText):
        resume.extract_text(blank_pdf())


@pytest.mark.parametrize("data", [
    b"just some text that claims to be a resume",
    b"\x89PNG\r\n\x1a\n" + b"0" * 100,                    # an image
    b"%PDF-1.4 this is not really a pdf",                   # a broken PDF
    docx_with("<not closed"),                               # a broken DOCX
])
def test_anything_else_is_unsupported(data):
    with pytest.raises(resume.UnsupportedFile):
        resume.extract_text(data)


def test_a_zip_that_isnt_word_is_unsupported():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("content.xml", "<x/>")   # an .odt, say
    with pytest.raises(resume.UnsupportedFile):
        resume.extract_text(out.getvalue())


def test_xml_entities_are_refused():
    # A "billion laughs" style DOCX: defusedxml refuses entity declarations.
    xml = '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaaaaaaaa">]><d>&a;&a;</d>'
    with pytest.raises(resume.UnsupportedFile):
        resume.extract_text(docx_with(xml))


def test_text_is_normalized_and_capped():
    assert resume.normalize("a  \t b\n\n\n\nc") == "a b\n\nc"
    assert len(resume.normalize("x" * 20_000)) == resume.MAX_TEXT_CHARS


# ---------------------------------------------------------------- the API

V = "2026-12-01"
START = {"consents": [{"kind": "terms", "version": V}, {"kind": "privacy_notice", "version": V}]}


@pytest.fixture
def expert(live_db, client, monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_enabled", True)
    monkeypatch.setattr(app, "expert_markets", "IN,US")
    user = live_db.user(phone_number="+919822061234")
    signed = sign_in(client, user.id)
    assert signed.post("/api/me/expert", json=START).status_code == 201
    return signed, user


def upload(signed, data: bytes, name: str = "cv.pdf"):
    return signed.post("/api/me/expert/source/resume", files={"file": (name, data, "application/octet-stream")})


@requires_db
def test_a_resume_becomes_the_source_and_the_file_is_not_kept(expert):
    signed, _ = expert
    body = upload(signed, docx_paragraphs(CV), "Rohan_CV.docx").json()
    assert body["source"]["kind"] == "resume" and body["source"]["file_name"] == "Rohan_CV.docx"
    assert body["source"]["text_chars"] > 200
    assert body["next_action"] == "connect_google"   # no Google identity yet in this test


@requires_db
@pytest.mark.parametrize("data,status,code", [
    (b"plain text", 415, "unsupported_file"),
    (None, 422, "no_text"),                                  # scanned PDF
    (b"%PDF-" + b"0" * (5 * 1024 * 1024), 413, "file_too_large"),
])
def test_bad_resumes_are_refused(expert, data, status, code):
    signed, _ = expert
    response = upload(signed, blank_pdf() if data is None else data)
    assert response.status_code == status and response.json()["detail"]["code"] == code


@requires_db
def test_a_new_source_clears_what_was_built_from_the_old_one(expert, live_db):
    signed, _ = expert
    upload(signed, docx_paragraphs(CV))
    live_db.sql("UPDATE experts SET about_you=CAST(:a AS jsonb), profile=CAST(:p AS jsonb)",
                a=json.dumps({"ideas": ["x"], "answer": "hi", "input_mode": "text", "skipped": False}),
                p=json.dumps({"headline": "Vet", "about": "a" * 50, "city": "Pune", "expertise": ["Vets"]}))
    assert signed.get("/api/me/expert").json()["about_you"] is not None

    # The same file again changes nothing.
    assert upload(signed, docx_paragraphs(CV)).json()["about_you"] is not None
    body = upload(signed, pdf_with_text(CV + " Now also teaches first aid for pets.")).json()
    assert body["about_you"] is None and body["profile"] is None


@requires_db
def test_from_registered_on_a_new_source_keeps_the_profile(expert, live_db):
    signed, _ = expert
    upload(signed, docx_paragraphs(CV))
    live_db.sql("UPDATE experts SET lifecycle='registered', about_you=CAST(:a AS jsonb), profile=CAST(:p AS jsonb)",
                a=json.dumps({"ideas": ["x"], "answer": "hi", "input_mode": "text", "skipped": False}),
                p=json.dumps({"headline": "Vet", "about": "a" * 50, "city": "Pune", "expertise": ["Vets"]}))
    body = upload(signed, pdf_with_text(CV + " Now also teaches first aid for pets.")).json()
    assert body["profile"]["headline"] == "Vet"
    assert body["about_you"]["ideas"] == [] and body["about_you"]["answer"] == "hi"


def _profile(url: str) -> LinkedInProfile:
    return LinkedInProfile(
        linkedin_url=url, found=True, source="llm_search_v2", name="Rohan Desai",
        headline="Small-animal vet", location="Pune, India", summary="Dogs and cats.",
        work_experience=[WorkExperienceEntry(company="PawsFirst Clinic", title="Lead Veterinarian", dates="2018-")],
        skills=["Pet nutrition"],
    )


@requires_db
def test_linkedin_uses_the_existing_connector_and_connects_the_account(expert, live_db, monkeypatch):
    from wi_common.db.models import User

    signed, user = expert
    calls = []

    async def lookup(url, *, user_id):
        calls.append(url)
        return _profile(url)

    monkeypatch.setattr(expert_router, "lookup_linkedin_profile", lookup)
    body = signed.put("/api/me/expert/source", json={"kind": "linkedin", "linkedin_url": "linkedin.com/in/rohan"}).json()
    assert body["source"]["kind"] == "linkedin"
    assert body["source"]["linkedin_url"] == "https://linkedin.com/in/rohan"
    assert calls == ["https://linkedin.com/in/rohan"]
    assert live_db.get(User, user.id).linkedin_url == "https://linkedin.com/in/rohan"

    # The same link again reuses the stored lookup: no second paid search.
    signed.put("/api/me/expert/source", json={"kind": "linkedin", "linkedin_url": "https://linkedin.com/in/rohan"})
    assert calls == ["https://linkedin.com/in/rohan"]


@requires_db
@pytest.mark.parametrize("behaviour,status,code", [
    ("not_found", 422, "linkedin_not_found"),
    ("error", 502, "provider_failed"),
])
def test_linkedin_failures(expert, monkeypatch, behaviour, status, code):
    signed, _ = expert

    async def lookup(url, *, user_id):
        if behaviour == "error":
            raise RuntimeError("search provider down")
        return LinkedInProfile(linkedin_url=url, found=False, source="llm_search_v2")

    monkeypatch.setattr(expert_router, "lookup_linkedin_profile", lookup)
    response = signed.put("/api/me/expert/source", json={"kind": "linkedin", "linkedin_url": "linkedin.com/in/x"})
    assert response.status_code == status and response.json()["detail"]["code"] == code


@requires_db
def test_a_link_that_isnt_linkedin_is_refused(expert):
    signed, _ = expert
    response = signed.put("/api/me/expert/source", json={"kind": "linkedin", "linkedin_url": "https://example.com/me"})
    assert response.status_code == 422
