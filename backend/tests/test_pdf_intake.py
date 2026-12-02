from io import BytesIO
from tempfile import SpooledTemporaryFile
from uuid import UUID

import anyio
import httpx
import pytest
from pypdf import PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from neuroroute.core.config import Settings
from neuroroute.documents import parser
from neuroroute.documents.errors import DocumentRejected, ParseIssue
from neuroroute.documents.schemas import ExtractionStatus
from neuroroute.main import create_app


URL = "/api/v1/documents/parse"


def pdf(*pages: str | None, password: str | None = None, image_width: int = 0) -> bytes:
    """Generate native WinAnsi text or a tiny grayscale image on each page."""
    writer = PdfWriter()
    writer.add_metadata({"/Title": "Synthetic invoice"})
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
    })
    for text in pages:
        page = writer.add_blank_page(width=300, height=200)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        if text is None:
            stream.set_data(b"q 100 0 0 100 20 20 cm BI /W 2 /H 2 /BPC 8 /CS /G ID \x00\xff\xff\x00 EI Q")
        else:
            encoded = text.encode("cp1252").hex().encode("ascii")
            content = b"BT /F1 12 Tf 20 40 Td <" + encoded + b"> Tj ET"
            if image_width:
                content += f"\nq {image_width} 0 0 {image_width} 0 0 cm ".encode()
                content += b"BI /W 2 /H 2 /BPC 8 /CS /G ID \x00\xff\xff\x00 EI Q"
            stream.set_data(content)
        page.replace_contents(stream)
    if password is not None:
        writer.encrypt(password, algorithm="RC4-128")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def spools(monkeypatch):
    opened = []

    def track(*args, **kwargs):
        spool = SpooledTemporaryFile(*args, **kwargs)
        opened.append(spool)
        return spool

    monkeypatch.setattr("starlette.formparsers.SpooledTemporaryFile", track)
    yield opened
    assert all(spool.closed for spool in opened)


def client(**settings):
    app = create_app(Settings(_env_file=None, **settings))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def test_native_text_metadata_and_character_counts():
    text = "Total €1,234.50 / £9.00"
    document = parser.extract_document(BytesIO(pdf(text, "Tax 0.00")), max_pages=2)
    assert document.metadata["Title"] == "Synthetic invoice"
    assert document.page_count == 2
    assert document.status == ExtractionStatus.TEXT_EXTRACTED
    assert [p.page_number for p in document.pages] == [1, 2]
    assert document.pages[0].text == text
    assert document.pages[1].text == "Tax 0.00"
    assert [p.character_count for p in document.pages] == [len(text), len("Tax 0.00")]
    assert document.character_count == sum(p.character_count for p in document.pages)


@pytest.mark.parametrize("content,expected,pages", [
    ([None], "OCR_REQUIRED", ["OCR_REQUIRED"]),
    (["  "], "OCR_REQUIRED", ["OCR_REQUIRED"]),
    (["0", None], "PARTIALLY_EXTRACTED", ["TEXT_EXTRACTED", "OCR_REQUIRED"]),
])
def test_page_statuses(content, expected, pages):
    result = parser.extract_document(BytesIO(pdf(*content)), max_pages=2)
    assert result.status == expected
    assert [page.status for page in result.pages] == pages
    if None in content:
        assert result.pages[content.index(None)].text == ""


def test_unreadable_page_is_failed(monkeypatch):
    def broken_page(*args, **kwargs):
        raise PdfReadError("synthetic read error")

    monkeypatch.setattr("pypdf._page.PageObject.extract_text", broken_page)
    result = parser.extract_document(BytesIO(pdf("field")), max_pages=1)
    assert result.status == result.pages[0].status == "FAILED"
    assert result.character_count == 0


def test_response_limit_rejects_without_truncating(monkeypatch):
    monkeypatch.setattr(parser, "MAX_CHARACTERS", 6)
    with pytest.raises(DocumentRejected) as error:
        parser.extract_document(BytesIO(pdf("1234", "5678")), max_pages=2)
    assert error.value.issue == ParseIssue.LIMIT_EXCEEDED


@pytest.mark.anyio
async def test_real_worker_mixed_pages_and_opaque_id(spools):
    data = pdf("Total $12.30", None)
    async with client(pdf_max_bytes=len(data), pdf_max_pages=2) as api:
        # Neither the filename nor the declared media type is authoritative.
        files = {"file": ("../../private.txt", data, "application/octet-stream")}
        first = await api.post(URL, params={"ocr_mode": "disabled"}, files=files)
        second = await api.post(URL, params={"ocr_mode": "disabled"}, files=files)
    assert first.status_code == second.status_code == 200
    result = first.json()
    assert UUID(result["document_id"]) != UUID(second.json()["document_id"])
    assert result["metadata"]["Title"] == "Synthetic invoice"
    assert result["status"] == "PARTIALLY_EXTRACTED"
    assert result["pages"][0]["text"] == "Total $12.30"
    scanned = result["pages"][1]
    assert (scanned["page_number"], scanned["text"], scanned["character_count"], scanned["status"]) == (
        2, "", 0, "OCR_REQUIRED")
    assert scanned["ocr_status"] == "disabled" and scanned["ocr_confidence"] is None
    assert "private.txt" not in first.text
    assert len(spools) == 2 and all(spool.closed for spool in spools)


@pytest.mark.anyio
@pytest.mark.parametrize("data,settings,status,code", [
    (b"", {}, 400, "EMPTY_FILE"),
    (b"private-test-input", {}, 415, "UNSUPPORTED_MEDIA"),
    (b"%PDF-1.7\nprivate-test-input", {}, 422, "INVALID_PDF"),
    (pdf(), {}, 422, "INVALID_PDF"),
    (pdf("data", password="private-test-input"), {}, 422, "ENCRYPTED_PDF"),
    (pdf("data", password=""), {}, 422, "ENCRYPTED_PDF"),
    (pdf("data"), {"pdf_max_bytes": 12}, 413, "LIMIT_EXCEEDED"),
    (pdf("one", "two"), {"pdf_max_pages": 1}, 413, "LIMIT_EXCEEDED"),
    (pdf("valid"), {"pdf_timeout_seconds": 0.05}, 504, "PARSE_TIMEOUT"),
], ids=["empty", "non-pdf", "corrupt", "zero-pages", "encrypted", "empty-password", "size", "pages", "timeout"])
async def test_rejected_uploads(data, settings, status, code, spools, caplog):
    async with client(**settings) as api:
        response = await api.post(URL, files={"file": ("secret.pdf", data, "application/pdf")})
    assert response.status_code == status
    assert response.json() == {"status": "FAILED", "code": code}
    assert "private-test-input" not in caplog.text
    assert len(spools) == 1 and spools[0].closed


@pytest.mark.anyio
async def test_chunked_oversize_and_incomplete_form_close_open_spools(spools):
    prefix = b'--x\r\nContent-Disposition: form-data; name="file"; filename="x.pdf"\r\n\r\n'

    async def chunks(payload):
        yield prefix
        yield payload

    headers = {"content-type": "multipart/form-data; boundary=x"}
    async with client(pdf_max_bytes=100) as api:
        oversized = await api.post(URL, headers=headers, content=chunks(bytes(70_000)))
        incomplete = await api.post(URL, headers=headers, content=chunks(b"unfinished"))
    assert oversized.status_code == 413
    assert incomplete.status_code == 400
    assert len(spools) == 2 and all(spool.closed for spool in spools)


@pytest.mark.anyio
async def test_single_multipart_file_required(spools):
    async with client() as api:
        wrong_type = await api.post(URL, content=b"body")
        wrong_name = await api.post(URL, files={"other": ("x.pdf", pdf("x"))})
        pair = [("file", ("a.pdf", b"a")), ("file", ("b.pdf", b"b"))]
        too_many = await api.post(URL, files=pair)
    assert wrong_type.status_code == 415
    assert wrong_name.status_code == too_many.status_code == 400
    assert spools and all(spool.closed for spool in spools)


@pytest.mark.anyio
async def test_stalled_upload_deadline_releases_spool(spools):
    async def stalled():
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="x"\r\n\r\na'
        await anyio.sleep_forever()

    async with client(pdf_timeout_seconds=0.1) as api:
        response = await api.post(URL, headers={"content-type": "multipart/form-data; boundary=x"}, content=stalled())
    assert response.status_code == 408
    assert response.json()["code"] == "UPLOAD_TIMEOUT"
    assert len(spools) == 1 and spools[0].closed


@pytest.mark.anyio
async def test_busy_service_rejects_before_spooling(spools):
    app = create_app()
    slots = app.state.pdf_slots
    slots.acquire_on_behalf_of_nowait("first")
    slots.acquire_on_behalf_of_nowait("second")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        response = await api.post(URL, files={"file": ("x.pdf", pdf("x"))})
        assert response.status_code == 503
        assert response.json()["code"] == "BUSY"
        assert not spools
        slots.release_on_behalf_of("first")
        slots.release_on_behalf_of("second")
        retry = await api.post(URL, files={"file": ("x.pdf", pdf("x"))})
        assert retry.status_code == 200
        assert slots.borrowed_tokens == 0
