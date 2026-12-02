import os
import subprocess
import sys
from importlib.util import find_spec
from statistics import fmean
from tempfile import TemporaryDirectory

from neuroroute.core.config import Settings
from neuroroute.documents.errors import DocumentRejected, ParseIssue
from neuroroute.documents.ocr.base import PageRecognition
from neuroroute.documents.ocr.paddle_adapter import models_present
from neuroroute.documents.parser import MAX_CHARACTERS, document_status
from neuroroute.documents.schemas import ExtractionStatus, OcrMode, ParsedDocument, ParsedPage


def run_worker(stream, numbers: list[int], settings: Settings) -> dict[int, PageRecognition]:
    if not models_present(settings.ocr_model_root) or any(
        find_spec(name) is None for name in ("pypdfium2", "paddleocr", "paddle", "numpy")
    ):
        return {n: PageRecognition(page_number=n, status="unavailable") for n in numbers}
    stream.seek(0)
    options = settings.model_dump_json(include={key for key in type(settings).model_fields if key.startswith("ocr_")})
    missing_status = "failed"
    with TemporaryDirectory(prefix="neuroroute-ocr-") as scratch:
        env = {**os.environ, "PADDLE_PDX_CACHE_HOME": scratch, "PADDLE_HOME": scratch,
               "HF_HUB_OFFLINE": "1", "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}
        try:
            process = subprocess.run(
                [sys.executable, "-m", "neuroroute.documents.ocr.worker", ",".join(map(str, numbers)), options],
                stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                timeout=settings.ocr_timeout_seconds, check=False,
            )
            output = process.stdout
        except subprocess.TimeoutExpired as exc:
            output = exc.output or b""
            missing_status = "timeout"
    results = {n: PageRecognition(page_number=n, status=missing_status) for n in numbers}
    # A process killed during a write may end with a partial record. Keep completed pages.
    for line in output.split(b"\n")[:-1]:
        try:
            record = PageRecognition.model_validate_json(line)
        except ValueError:
            # A malformed worker record must not erase native evidence or reach logs.
            continue
        if record.page_number in results:
            results[record.page_number] = record
    return results


def combine(page: ParsedPage, result: PageRecognition) -> ParsedPage:
    data = page.model_dump()
    data.update(ocr_status=result.status, ocr_engine=result.engine, ocr_model=result.model,
                image_size=result.image_size,
                processing_time_ms=(page.processing_time_ms or 0) + (result.elapsed_ms or 0))
    if result.status == "succeeded":
        text = "\n".join(block.text for block in result.blocks)
        scores = [block.confidence for block in result.blocks if block.confidence is not None]
        data.update(extraction_method="ocr", text=text, character_count=len(text),
                    status=ExtractionStatus.TEXT_EXTRACTED, text_blocks=result.blocks,
                    ocr_confidence=fmean(scores) if scores else None)
        # Publish one canonical page text. Preserve native evidence separately when
        # OCR omits a native line, including a differing amount or punctuation.
        compact = " " + " ".join(text.split()) + " "
        native_lines = (" ".join(line.split()) for line in page.text.splitlines() if line.strip())
        if any(f" {line} " not in compact for line in native_lines):
            data.update(native_text=page.text, status=ExtractionStatus.PARTIALLY_EXTRACTED)
            data["warnings"].append("NATIVE_TEXT_DIFFERS")
    elif result.status == "empty":
        data["text_blocks"] = result.blocks
        data["warnings"].append("OCR_NO_MEANINGFUL_TEXT")
    else:
        data["warnings"].append("OCR_" + result.status.upper())
    return ParsedPage.model_validate(data)


def apply_ocr(document: ParsedDocument, stream, settings: Settings, mode: OcrMode,
              *, recognize=run_worker) -> ParsedDocument:
    candidates = [p.page_number for p in document.pages
                  if mode == "force" or p.status != ExtractionStatus.TEXT_EXTRACTED]
    if not candidates:
        return document
    if mode == "disabled":
        results = {n: PageRecognition(page_number=n, status="disabled") for n in candidates}
    else:
        selected = candidates[:settings.ocr_max_pages]
        try:
            results = recognize(stream, selected, settings)
        except OSError:
            # A local scratch or process-start failure leaves native pages usable.
            results = {n: PageRecognition(page_number=n, status="failed") for n in selected}
        for n in candidates[settings.ocr_max_pages:]:
            results[n] = PageRecognition(page_number=n, status="limit_reached")
    pages = [combine(p, results[p.page_number]) if p.page_number in results else p for p in document.pages]
    characters = sum(p.character_count for p in pages)
    if characters > MAX_CHARACTERS:
        raise DocumentRejected(ParseIssue.LIMIT_EXCEEDED)
    return document.model_copy(update={"pages": pages, "character_count": characters, "status": document_status(pages)})
