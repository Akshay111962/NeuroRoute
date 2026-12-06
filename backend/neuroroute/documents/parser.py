"""Read a seekable PDF from stdin and write a bounded UTF-8 JSON result to stdout."""

import sys
from time import perf_counter
from typing import BinaryIO
from uuid import uuid4

from pypdf import PdfReader, apply_configuration
from pypdf.errors import DependencyError, FileNotDecryptedError, LimitReachedError, PdfReadError

from neuroroute.documents.errors import DocumentRejected, ParseIssue
from neuroroute.documents.schemas import ExtractionStatus, ParsedDocument, ParsedPage


STREAM_BYTES = 16 * 1024 * 1024
MAX_CHARACTERS = 1_000_000
METADATA_KEYS = ("Title", "Author", "Subject", "Creator", "Producer", "CreationDate", "ModDate")


def native_page(page, number: int) -> ParsedPage:
    started = perf_counter()
    substantial_image = False
    area = abs(float(page.cropbox.width) * float(page.cropbox.height))

    def inspect_image(operator, operands, matrix, _text_matrix):
        nonlocal substantial_image
        if substantial_image or operator not in (b"Do", b"INLINE IMAGE") or not area:
            return
        # A painted image occupies the transformed unit square in PDF user space.
        if abs(matrix[0] * matrix[3] - matrix[1] * matrix[2]) < 0.20 * area:
            return
        if operator == b"INLINE IMAGE":
            substantial_image = True
        elif operands:
            resources = page.get_inherited("/Resources", {})
            objects = resources.get("/XObject") if resources else None
            image = objects.get_object().get(operands[0]) if objects else None
            substantial_image = bool(image and image.get_object().get("/Subtype") == "/Image")

    try:
        text = page.extract_text(extraction_mode="plain", visitor_operand_before=inspect_image)
    except LimitReachedError:
        raise
    except (PdfReadError, DependencyError, ValueError, KeyError, TypeError, IndexError):
        text, status = "", ExtractionStatus.FAILED
    else:
        status = ExtractionStatus.TEXT_EXTRACTED if any(c.isalnum() for c in text) else ExtractionStatus.OCR_REQUIRED
    warnings = []
    if substantial_image and status == ExtractionStatus.TEXT_EXTRACTED:
        status = ExtractionStatus.PARTIALLY_EXTRACTED
        warnings.append("POSSIBLE_SCANNED_REGION")
    return ParsedPage(page_number=number, text=text, character_count=len(text), status=status,
                      extraction_method="native" if text else None, warnings=warnings,
                      processing_time_ms=round((perf_counter() - started) * 1000))


def document_status(pages: list[ParsedPage]) -> ExtractionStatus:
    states = {page.status for page in pages}
    if len(states) == 1:
        return pages[0].status
    if states & {ExtractionStatus.TEXT_EXTRACTED, ExtractionStatus.PARTIALLY_EXTRACTED}:
        return ExtractionStatus.PARTIALLY_EXTRACTED
    return ExtractionStatus.FAILED


def extract_document(stream: BinaryIO, max_pages: int) -> ParsedDocument:
    header = stream.read(5)
    if not header:
        raise DocumentRejected(ParseIssue.EMPTY_FILE)
    if header != b"%PDF-":
        raise DocumentRejected(ParseIssue.UNSUPPORTED_MEDIA)
    stream.seek(0)
    with apply_configuration(
        maximum_declared_stream_length=STREAM_BYTES,
        array_based_stream_maximum_output_length=STREAM_BYTES,
        zlib_maximum_output_length=STREAM_BYTES,
        lzw_maximum_output_length=STREAM_BYTES,
        run_length_maximum_output_length=STREAM_BYTES,
        stream_decoding_work_maximum_length=4 * STREAM_BYTES,
        page_tree_maximum_entries=max_pages * 4 + 64,
        page_tree_maximum_page_entries=max_pages * 64 + 256,
        jbig2dec_binary=None,
    ):
        try:
            reader = PdfReader(stream, strict=True, xref_stream_maximum_entries=100_000)
        except (FileNotDecryptedError, DependencyError):
            # Initializing an encrypted reader can request the optional crypto package.
            raise DocumentRejected(ParseIssue.ENCRYPTED_PDF) from None
        if reader.is_encrypted:
            raise DocumentRejected(ParseIssue.ENCRYPTED_PDF)
        count = len(reader.pages)
        if not count:
            raise DocumentRejected(ParseIssue.INVALID_PDF)
        if count > max_pages:
            raise DocumentRejected(ParseIssue.LIMIT_EXCEEDED)
        info = reader.metadata or {}
        metadata = {}
        for key in METADATA_KEYS:
            value = info.get("/" + key)
            if isinstance(value, str):
                if len(value) > 4096:
                    raise DocumentRejected(ParseIssue.LIMIT_EXCEEDED)
                metadata[key] = value

        pages = []
        characters = 0
        for number, page in enumerate(reader.pages, start=1):
            parsed = native_page(page, number)
            characters += parsed.character_count
            if characters > MAX_CHARACTERS:
                raise DocumentRejected(ParseIssue.LIMIT_EXCEEDED)
            pages.append(parsed)

    return ParsedDocument(document_id=uuid4(), metadata=metadata, page_count=count,
                          character_count=characters, status=document_status(pages), pages=pages)


def main() -> int:
    try:
        document = extract_document(sys.stdin.buffer, int(sys.argv[1]))
        sys.stdout.buffer.write(document.model_dump_json().encode("utf-8"))
    except DocumentRejected as exc:
        return exc.issue
    except (LimitReachedError, MemoryError, RecursionError):
        return ParseIssue.LIMIT_EXCEEDED
    except Exception:
        # Malformed objects can raise outside the pypdf exception hierarchy.
        return ParseIssue.INVALID_PDF
    return 0


if __name__ == "__main__":
    sys.exit(main())
