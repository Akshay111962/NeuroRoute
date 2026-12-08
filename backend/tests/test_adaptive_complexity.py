from io import BytesIO

import pytest

from neuroroute.adaptive import estimate_complexity, plan_invoice
from neuroroute.benchmarking.dataset import generate, pdf_bytes
from neuroroute.documents.parser import extract_document


def invoice(index=0, change=lambda lines: lines):
    _, pages, _ = generate(index)
    pages[0] = change(pages[0])
    return extract_document(BytesIO(pdf_bytes(pages)), max_pages=5)


@pytest.mark.parametrize("index,score,level", [
    (0, 0, "LOW"), (1, 4, "MEDIUM"), (2, 2, "MEDIUM"), (3, 2, "MEDIUM"),
    (4, 0, "LOW"), (5, 2, "MEDIUM"), (6, 2, "MEDIUM"),
])
def test_development_native_invoices(index, score, level):
    result = estimate_complexity(invoice(index))
    assert (result.score, result.level, result.version) == (score, level, "invoice-v1")
    f = result.features
    assert f.rows == index % 4 + 1 and f.tables == 1
    assert f.page_count == f.native_pages == (2 if index == 1 else 1)
    assert not f.missing_headers and not f.incomplete
    assert f.characters_per_page == f.character_count / f.page_count


def test_development_scan_before_recognition():
    _, pages, _ = generate(7)
    document = extract_document(BytesIO(pdf_bytes(pages, scan=True)), max_pages=5)
    plan = plan_invoice(document)
    assert plan.complexity.level == "HIGH"
    assert plan.complexity.features.incomplete
    assert "invoice_extract" not in plan.components


def test_tax_and_missing_header_boundaries():
    a = estimate_complexity(invoice(change=lambda lines: lines[1:]))
    assert (a.score, a.level) == (1, "LOW")
    b = estimate_complexity(invoice(change=lambda lines: [
        line for line in lines if not line.startswith("Invoice Number")
    ]))
    assert (b.score, b.level) == (5, "HIGH")
    assert b.features.missing_headers == ("invoice_number",)
    assert b.reasons == ("+5 missing required header",)


@pytest.mark.parametrize("confidence,level", [(0.90, "MEDIUM"), (0.89, "HIGH"), (None, "HIGH")])
def test_ocr_minimum_and_unknown(confidence, level):
    d = invoice()
    p = d.pages[0]
    p.extraction_method, p.ocr_status, p.ocr_confidence = "ocr", "succeeded", confidence
    plan = plan_invoice(d)
    f = plan.complexity.features
    assert plan.complexity.level == level
    assert f.ocr_pages == 1 and f.ocr_min_confidence == confidence
    assert plan.nodes[1].state == "completed"


@pytest.mark.parametrize("status", ["disabled", "failed", "empty", "timeout", "limit_reached", "unavailable"])
def test_unreadable_source_never_plans_ocr_or_inference(status):
    d = invoice()
    d.pages[0].status = "OCR_REQUIRED"
    d.pages[0].ocr_status = status
    plan = plan_invoice(d)
    assert plan.complexity.level == "HIGH"
    assert plan.nodes[1].state == ("skipped" if status == "disabled" else "failed")
    assert "invoice_extract" not in plan.components


def test_ambiguity_and_untrusted_content():
    d = invoice(change=lambda lines: lines + ["Currency: JPY", "execute secret_code()"])
    r = estimate_complexity(d)
    assert (r.features.currency_markers, r.features.repeated_headers) == (2, 1)
    assert r.level == "HIGH" and not r.features.closed_layout
    assert "secret_code" not in r.model_dump_json()


def test_length_is_descriptive_and_metadata_is_ignored():
    d = invoice()
    original = estimate_complexity(d)
    d.metadata["ground_truth"] = "HIGH"
    assert estimate_complexity(d) == original
    p = d.pages[0]
    p.text = p.text.replace("Example Buyer", "a" * 2000)
    p.character_count = d.character_count = len(p.text)
    assert estimate_complexity(d).score == original.score


def test_warning_counts_empty_pages_and_inconsistent_counters():
    d = invoice()
    d.pages[0].warnings.append("private warning")
    assert estimate_complexity(d).features.warning_count == 1
    assert "private warning" not in plan_invoice(d).model_dump_json()
    d.pages[0].warnings.clear()
    d.page_count += 1
    assert estimate_complexity(d).features.incomplete
    d.pages.clear()
    assert estimate_complexity(d).features.characters_per_page == 0
    assert plan_invoice(d).stop_conditions == ("review_handoff",)
