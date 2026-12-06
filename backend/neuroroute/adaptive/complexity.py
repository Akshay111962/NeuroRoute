"""Version 1 structural risk heuristics, independent of invoice values."""

from neuroroute.documents.schemas import ParsedDocument

from .features import extract_features
from .schemas import ComplexityEstimate, ComplexityFeatures


def assess(f: ComplexityFeatures) -> ComplexityEstimate:
    rules = (
        (f.incomplete, 5, "incomplete or unreliable source"),
        (bool(f.missing_headers), 5, "missing required header"),
        (f.page_count > 1, 2, "multiple pages"),
        (f.rows > 1, 2, "multiple items"),
        (f.tables != 1 or not f.rows or not f.table_ended, 2, "ambiguous table"),
        (not f.closed_layout, 2, "unrecognized layout"),
        (f.repeated_headers > 0, 3, "repeated header"),
        (f.currency_markers > 1, 3, "multiple currency markers"),
        (not f.tax_exclusive, 1, "tax basis unclear"),
        (f.ocr_pages > 0, 2, "OCR text"),
        (f.ocr_unscored_pages > 0 or (
            f.ocr_min_confidence is not None and f.ocr_min_confidence < 0.90
        ), 3, "uncertain OCR"),
    )
    score = sum(weight for enabled, weight, _ in rules if enabled)
    return ComplexityEstimate(
        level="LOW" if score < 2 else "MEDIUM" if score < 5 else "HIGH",
        score=score, features=f,
        reasons=tuple(f"+{weight} {reason}" for enabled, weight, reason in rules if enabled),
    )


def estimate_complexity(document: ParsedDocument) -> ComplexityEstimate:
    return assess(extract_features(document))
