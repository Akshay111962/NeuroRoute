"""Summarize only the parser output. Never retain excerpts or metadata."""

from neuroroute.documents.schemas import ExtractionStatus, ParsedDocument
from neuroroute.validation.evidence import Source
from neuroroute.validation.service import REQUIRED

from .schemas import ComplexityFeatures


def extract_features(document: ParsedDocument, *, source: Source | None = None) -> ComplexityFeatures:
    pages = document.pages
    count = len(pages)
    characters = sum(len(p.text) for p in pages)
    ocr = [p for p in pages if p.extraction_method == "ocr" or p.ocr_status == "succeeded"]
    failed = sum(p.ocr_status not in ("not_needed", "succeeded", "disabled") for p in pages)
    warnings = sum(len(p.warnings) for p in pages)
    complete = ExtractionStatus.TEXT_EXTRACTED
    incomplete = (
        not count or document.page_count != count or document.character_count != characters
        or document.status != complete or failed > 0 or warnings > 0
        or any(p.page_number != i or p.status != complete or not p.text.strip()
               or p.character_count != len(p.text) for i, p in enumerate(pages, 1))
    )
    source = source if source is not None else Source(document)
    covered = set(source.headers)
    if source.marks:
        covered.add("currency")
    return ComplexityFeatures(
        page_count=count, character_count=characters,
        characters_per_page=characters / count if count else 0,
        status=document.status, incomplete=incomplete,
        native_pages=sum(p.extraction_method == "native" for p in pages),
        ocr_pages=len(ocr), ocr_failed_pages=failed,
        ocr_disabled_pages=sum(p.ocr_status == "disabled" for p in pages),
        ocr_min_confidence=min((p.ocr_confidence for p in ocr if p.ocr_confidence is not None),
                               default=None),
        ocr_unscored_pages=sum(p.ocr_confidence is None for p in ocr),
        warning_count=warnings, tables=source.tables, rows=len(source.rows),
        table_ended=source.end_of_table, closed_layout=source.closed_layout,
        tax_exclusive=source.tax_exclusive, currency_markers=len(source.marks),
        missing_headers=tuple(sorted(REQUIRED - covered)),
        repeated_headers=sum(len(lines) > 1 for lines in source.headers.values()),
    )
