import subprocess
from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from neuroroute.core.config import Settings
from neuroroute.documents.ocr import paddle_adapter, renderer, service, worker
from neuroroute.documents.ocr.base import OcrLimit, OcrUnavailable, PageRecognition
from neuroroute.documents.parser import extract_document
from neuroroute.documents.schemas import TextBlock
from neuroroute.main import create_app
from test_pdf_intake import URL, pdf


def process(data, mode="auto", recognize=None, **options):
    stream = BytesIO(data)
    native = extract_document(stream, 10)
    settings = Settings(_env_file=None, **options)
    return service.apply_ocr(native, stream, settings, mode, recognize=recognize or service.run_worker)


def recognized(number, text):
    return PageRecognition(page_number=number, status="succeeded", engine="fixture", model="fixture-1",
                           blocks=[TextBlock(text=line, confidence=0.8) for line in text.splitlines()])


def test_native_text_and_small_logo_bypass_ocr():
    recognizer = Mock(side_effect=AssertionError("Unexpected render"))
    page = process(pdf("Total 42.50", image_width=12), recognize=recognizer).pages[0]
    assert page.text == page.extracted_text == "Total 42.50"
    assert page.extraction_method == "native" and page.ocr_status == "not_needed"
    assert page.text_blocks is None and page.ocr_confidence is None
    recognizer.assert_not_called()


def test_mixed_document_selects_only_scans_in_order_and_bounds_pages():
    def recognize(stream, numbers, settings):
        assert numbers == [2]
        return {2: recognized(2, "Scanned total 42.50")}

    doc = process(pdf("Cover", None, None), recognize=recognize, ocr_max_pages=1)
    assert [p.page_number for p in doc.pages] == [1, 2, 3]
    assert [p.ocr_status for p in doc.pages] == ["not_needed", "succeeded", "limit_reached"]
    assert doc.pages[1].text == doc.pages[1].extracted_text == "Scanned total 42.50"
    assert doc.pages[1].ocr_confidence == 0.8 and doc.pages[1].extraction_method == "ocr"
    assert doc.pages[2].text == "" and doc.pages[2].ocr_confidence is None
    assert doc.status == "PARTIALLY_EXTRACTED" and doc.character_count == sum(len(p.text) for p in doc.pages)


@pytest.mark.parametrize("seen,expected,retained", [
    ("Header\nTotal 42.50", "TEXT_EXTRACTED", None),
    ("Total 42.50", "PARTIALLY_EXTRACTED", "Header"),
])
def test_mixed_content_on_one_page(seen, expected, retained):
    recognize = Mock(return_value={1: recognized(1, seen)})
    result = process(pdf("Header", image_width=190), recognize=recognize)
    page = result.pages[0]
    assert page.text == seen and page.status == expected
    assert page.native_text == retained and "POSSIBLE_SCANNED_REGION" in page.warnings
    assert result.status == page.extraction_status
    recognize.assert_called_once()


@pytest.mark.parametrize("status", ["unavailable", "failed", "empty", "timeout", "limit_reached"])
def test_force_error_preserves_native_evidence(status):
    result = process(pdf("Tax 0.00"), mode="force",
                     recognize=Mock(return_value={1: PageRecognition(page_number=1, status=status)}))
    page = result.pages[0]
    assert page.ocr_status == status and page.extraction_method == "native"
    assert page.text == "Tax 0.00" and page.ocr_confidence is None and page.warnings


def test_no_weights_or_runtime_dependency(monkeypatch, tmp_path):
    first = process(pdf(None), ocr_model_root=tmp_path).pages[0]
    assert first.status == "OCR_REQUIRED" and first.ocr_status == "unavailable"
    monkeypatch.setattr(service, "models_present", lambda root: True)
    monkeypatch.setattr(service, "find_spec", lambda name: None)
    second = process(pdf(None)).pages[0]
    assert second.ocr_status == "unavailable" and second.extracted_text is None


def test_disagreement_on_amount_preserves_original_native_line():
    page = process(pdf("12.30"), mode="force",
                   recognize=Mock(return_value={1: recognized(1, "112.300")})).pages[0]
    assert page.text == "112.300" and page.native_text == "12.30"
    assert page.status == "PARTIALLY_EXTRACTED"


def test_worker_start_failure_keeps_readable_pages():
    doc = process(pdf("Original", None), recognize=Mock(side_effect=OSError("private detail")))
    assert doc.pages[0].text == "Original" and doc.pages[1].ocr_status == "failed"
    assert "private detail" not in doc.model_dump_json()


def test_normalization_observed_coordinates_confidence_and_invalid_output():
    raw = {"rec_texts": ["Total"], "rec_boxes": [[4, 3, 20, 16]], "rec_scores": [0.91]}
    assert paddle_adapter.normalize(raw, 100, 100) == [
        TextBlock(text="Total", bounding_box=(4, 3, 20, 16), confidence=0.91)]
    assert paddle_adapter.normalize({"rec_texts": ["0"]}, 20, 20) == [TextBlock(text="0")]
    with pytest.raises(ValueError):
        paddle_adapter.normalize({**raw, "rec_scores": []}, 100, 100)
    with pytest.raises(OcrLimit):
        paddle_adapter.normalize({"rec_texts": ["x"] * 1025}, 20, 20)


def test_worker_reuses_one_engine_and_releases_each_raster_on_error():
    doc = Mock()
    active = []

    @contextmanager
    def render(document, number, settings):
        assert not active
        active.append(number)
        try:
            yield SimpleNamespace(shape=(20, 40, 3))
        finally:
            active.pop()

    engine = Mock(engine="test-engine", model="test-1")
    engine.recognize.side_effect = [[TextBlock(text="first")], RuntimeError("private content")]
    factory = Mock(return_value=engine)
    records = list(worker.recognize_pages(BytesIO(), [1, 2], Settings(), engine_factory=factory,
                                          renderer=render, opener=lambda stream: doc))
    assert [record.status for record in records] == ["succeeded", "failed"]
    assert records[0].image_size == (40, 20) and records[1].blocks == [] and not active
    assert "private content" not in records[1].model_dump_json()
    factory.assert_called_once()
    doc.close.assert_called_once()


def test_missing_model_initialization_classified_and_not_retried():
    doc = Mock()
    factory = Mock(side_effect=OcrUnavailable())

    @contextmanager
    def render(*args):
        yield object()

    records = list(worker.recognize_pages(None, [1, 2], Settings(), engine_factory=factory,
                                          renderer=render, opener=lambda stream: doc))
    assert [r.status for r in records] == ["unavailable", "unavailable"]
    factory.assert_called_once()
    doc.close.assert_called_once()


def test_renderer_checks_allocation_before_render_and_closes_handles(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "pypdfium2", SimpleNamespace(raw=SimpleNamespace(FPDFBitmap_BGR=2)))
    page = Mock()
    page.get_size.return_value = (3000, 4000)
    with pytest.raises(OcrLimit), renderer.render_page([page], 1, Settings()):
        pytest.fail("Oversized raster should never be allocated")
    page.render.assert_not_called()
    page.close.assert_called_once()
    page.get_size.return_value = (72, 72)
    with pytest.raises(RuntimeError), renderer.render_page([page], 1, Settings()):
        raise RuntimeError("recognition interrupted")
    page.render.return_value.close.assert_called_once()
    assert page.close.call_count == 2


def test_timeout_preserves_flushed_records(monkeypatch):
    monkeypatch.setattr(service, "models_present", lambda root: True)
    monkeypatch.setattr(service, "find_spec", lambda name: True)
    first = recognized(1, "done").model_dump_json().encode()
    error = subprocess.TimeoutExpired("worker", 1, output=b"invalid-record\n" + first + b"\n{")
    monkeypatch.setattr(service.subprocess, "run", Mock(side_effect=error))
    result = process(pdf(None, None))
    assert [p.ocr_status for p in result.pages] == ["succeeded", "timeout"]


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_api_mode_override_and_default_fallback(anyio_backend, tmp_path):
    app = create_app(Settings(ocr_model_root=tmp_path))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        files = {"file": ("scan.pdf", pdf(None))}
        for query, expected in [("", "unavailable"), ("?ocr_mode=disabled", "disabled")]:
            response = await client.post(URL + query, files=files)
            assert response.status_code == 200 and response.json()["pages"][0]["ocr_status"] == expected
        assert (await client.post(URL + "?ocr_mode=invalid", files=files)).status_code == 422
