from decimal import Decimal, localcontext
from uuid import uuid4

import httpx
import pytest

from neuroroute.core.config import Settings
from neuroroute.documents.schemas import TextBlock
from neuroroute.invoices.schemas import InvoiceExtractionResult
from neuroroute.main import create_app
from neuroroute.validation.service import validate_invoice
from test_invoice_extraction import MockProvider, doc, observation
from test_pdf_intake import pdf


URL = "/api/v1/invoices/validate"
COLUMNS = "Description | Qty | Unit price | Line total"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def fixture(*, regime="Prices exclude tax", rows=None, extra="", **changes):
    values = dict(invoice_number="INV-7", vendor_name="Café", customer_name="Buyer",
                  invoice_date="2026-10-23", due_date="2026-11-20", currency="USD",
                  subtotal="20.00", tax="3.00", discount="1.00", shipping_charges="2.00",
                  total_amount="24.00", amount_paid="5.00", balance_due="19.00")
    values.update(changes)
    lines = [regime]
    fields = {"line_items": []}

    def entry(value, quote):
        return {"value": value, "evidence": [{"quote": quote, "page_number": 1}]}

    for name, value in values.items():
        if name == "subtotal":
            lines.append(COLUMNS)
            for parts in rows if rows is not None else [("Widget", "2", "10.00", "20.00")]:
                quote = " | ".join(parts)
                lines.append(quote)
                fields["line_items"].append(dict(zip(
                    ("description", "quantity", "unit_price", "amount"),
                    [entry(v, quote) for v in parts],
                )))
        if value is not None:
            quote = f"{name.replace('_', ' ').title()}: {value}"
            lines.append(quote)
            fields[name] = entry(value, quote)
    lines.append(extra)
    source = doc("\n".join(lines))
    invoice = InvoiceExtractionResult(document_id=source.document_id, fields=fields,
                                      execution={"task_id": uuid4(), "status": "completed"})
    return invoice, source


def finding(report, key):
    return next(item for item in report.checks if item.check_id == key)


def test_complete_invoice_without_modification():
    invoice, source = fixture(rows=[("A", "2", "5.00", "10.00"), ("B", "1", "10.00", "10.00")])
    before = invoice.model_dump_json(), source.model_dump_json()
    report = validate_invoice(invoice, source)
    assert report.outcome == "VERIFIED" and not report.requires_human_review
    assert all(c.status == "PASS" for c in report.checks)
    assert report.elapsed_ms >= 0 and report.task_id == invoice.execution.task_id
    assert before == (invoice.model_dump_json(), source.model_dump_json())
    assert len({c.check_id for c in report.checks}) == len(report.checks)


@pytest.mark.parametrize("args,key,expected,difference", [
    ({"total_amount": "25.00"}, "net_total:total_amount", "24.00", "1"),
    ({"tax": "8.00"}, "net_total:total_amount", "29.00", "-5"),
    ({"rows": [("Widget", "2", "11.00", "20.00")]}, "quantity_times_price:line_items[0].amount", "22.00", "-2"),
    ({"subtotal": "22.00"}, "sum_lines:subtotal", "20.00", "2"),
    ({"amount_paid": "6.00"}, "unpaid_balance:balance_due", "18.00", "1"),
])
def test_grounded_math_mismatch(args, key, expected, difference):
    report = validate_invoice(*fixture(**args))
    c = finding(report, key)
    assert report.outcome == "REJECTED" and report.requires_human_review
    assert c.status == "FAIL" and c.severity == "ERROR"
    assert c.expected_value == expected and c.difference == Decimal(difference)
    assert c.tolerance == 0 and c.currency == "USD" and c.evidence_reference


@pytest.mark.parametrize("case", ["page", "missing-page", "amount", "label", "digit", "boxes", "no-proof", "duplicate"])
def test_unsupported_evidence_never_passes(case):
    invoice, source = fixture()
    field = invoice.fields.tax
    ref = field.evidence[0]
    if case == "page":
        ref.page_number = 2
    elif case == "missing-page":
        ref.page_number = None
    elif case == "amount":
        field.value = Decimal("30.00")
    elif case == "label":
        field.evidence = invoice.fields.discount.evidence
        field.value = invoice.fields.discount.value
    elif case == "digit":
        ref.quote = "Tax: 30.00"
    elif case == "boxes":
        ref.bounding_boxes = [(1, 2, 3, 4)]
    elif case == "duplicate":
        field.evidence.append(ref)
    else:
        field.evidence.clear()
    report = validate_invoice(invoice, source)
    assert report.outcome != "VERIFIED"
    expected = "NOT_CHECKABLE" if case in ("no-proof", "missing-page", "duplicate") else "FAIL"
    assert finding(report, "source:tax").status == expected
    assert finding(report, "net_total:total_amount").status == "NOT_CHECKABLE"


def test_unicode_whitespace_and_real_boxes_from_canonical_text():
    invoice, source = fixture()
    page = source.pages[0]
    page.extraction_method = "ocr"
    page.text_blocks = [TextBlock(text=line, bounding_box=(1, n, 2, n + 1))
                        for n, line in enumerate(page.text.split("\n"))]
    invoice.fields.vendor_name.evidence[0].quote = "Vendor   Name:\u00a0Cafe\u0301"
    report = validate_invoice(invoice, source)
    c = finding(report, "source:vendor_name")
    assert c.status == "PASS" and c.evidence_reference[0].quote == "Vendor Name: Café"
    assert c.evidence_reference[0].bounding_boxes == [(1, 2, 2, 3)]


@pytest.mark.parametrize("args", [
    {"regime": "Tax inclusive"}, {"regime": ""}, {"extra": "Service fee: 2.00"},
    {"extra": "Tax: 1.00"}, {"extra": "GST: 2.00\nVAT: 1.00"}, {"extra": "Line discount: 3"},
    {"regime": "Credit note", "total_amount": "-24.00"}, {"currency": "ZZZ"},
    {"discount": None}, {"tax": None}, {"extra": "Total: 28.00"},
])
def test_unsafe_total_is_never_asserted(args):
    report = validate_invoice(*fixture(**args))
    assert report.outcome == "REVIEW_REQUIRED"
    assert finding(report, "net_total:total_amount").status == "NOT_CHECKABLE"


@pytest.mark.parametrize("kind", ["missing", "omitted", "mixed", "duplicate"])
def test_partial_or_misaligned_rows(kind):
    invoice, source = fixture(rows=[("A", "1", "10", "10"), ("B", "2", "5", "10")])
    rows = invoice.fields.line_items
    if kind == "missing":
        rows[0].amount = None
    elif kind == "omitted":
        rows.pop()
    elif kind == "mixed":
        rows[0].amount = rows[1].amount
    else:
        rows[1] = rows[0]
    report = validate_invoice(invoice, source)
    assert report.outcome == "REVIEW_REQUIRED"
    assert finding(report, "sum_lines:subtotal").status == "NOT_CHECKABLE"


@pytest.mark.parametrize("currency,price,amount,quantum", [
    ("JPY", "10.5", "11", "1"), ("KWD", "0.1255", "0.126", "0.001"),
    ("USD", "0.125", "0.13", "0.01"),
])
def test_minor_units_and_half_up(currency, price, amount, quantum):
    data = fixture(currency=currency, rows=[("A", "1", price, amount)])
    c = finding(validate_invoice(*data, 1), "quantity_times_price:line_items[0].amount")
    assert c.status == "PASS" and c.expected_value == amount and c.tolerance == Decimal(quantum)


def test_tolerance_boundary_and_exact_large_product():
    data = fixture(rows=[("A", "2", "123456789012345678901234567890.12", "246913578024691357802469135780.25")])
    key = "quantity_times_price:line_items[0].amount"
    with localcontext() as ctx:
        ctx.prec = 5
        strict = finding(validate_invoice(*data), key)
        allowed = finding(validate_invoice(*data, 1), key)
    assert strict.status == "FAIL" and allowed.status == "PASS"
    assert strict.difference == allowed.difference == Decimal("0.01")


def test_currency_conflict_and_date_order():
    invoice, source = fixture(due_date="2026-01-01")
    ref = invoice.fields.tax.evidence[0]
    source.pages[0].text = source.pages[0].text.replace(ref.quote, "Tax: EUR 3.00")
    ref.quote = "Tax: EUR 3.00"
    report = validate_invoice(invoice, source)
    assert finding(report, "currency:currency").status == "NOT_CHECKABLE"
    assert finding(report, "date_order:due_date").status == "WARNING"
    assert report.outcome == "REVIEW_REQUIRED"


def test_partial_document_and_missing_payment():
    invoice, source = fixture(amount_paid=None)
    invoice.warnings = ["PAGE_SUBSET"]
    report = validate_invoice(invoice, source)
    assert finding(report, "unpaid_balance:balance_due").status == "NOT_CHECKABLE"
    assert report.outcome == "REVIEW_REQUIRED"


def test_discount_before_subtotal_cannot_be_subtracted_again():
    invoice, source = fixture()
    page = source.pages[0]
    page.text = "Discount: 1.00\n" + page.text.replace("Discount: 1.00\n", "")
    report = validate_invoice(invoice, source)
    assert report.outcome == "REVIEW_REQUIRED"
    assert finding(report, "net_total:total_amount").status == "NOT_CHECKABLE"


def test_unlabelled_text_alone_does_not_verify_meaning():
    invoice, source = fixture()
    ref = invoice.fields.total_amount.evidence[0]
    source.pages[0].text = source.pages[0].text.replace(ref.quote, "24.00")
    ref.quote = "24.00"
    report = validate_invoice(invoice, source)
    assert report.outcome == "REVIEW_REQUIRED"
    assert finding(report, "source:total_amount").status == "NOT_CHECKABLE"


def test_currency_on_price_column_is_supported():
    invoice, source = fixture()
    item = invoice.fields.line_items[0]
    raw = item.amount.evidence[0].quote
    printed = raw.replace("10.00", "USD 10.00")
    source.pages[0].text = source.pages[0].text.replace(raw, printed)
    for field in (item.amount, item.unit_price, item.quantity, item.description, invoice.fields.currency):
        field.evidence[0].quote = printed
    assert validate_invoice(invoice, source).outcome == "VERIFIED"


@pytest.mark.anyio
async def test_complete_nr004_response_can_be_verified():
    app = create_app(Settings())
    invoice, source = fixture()
    lines = source.pages[0].text.split("\n")

    def proposals(group):
        return [observation(name, lines.index(field["evidence"][0]["quote"]) + 1, field["value"])
                for name, field in group.items() if field and name != "line_items"]

    fields = invoice.fields.model_dump(mode="json")
    model = MockProvider(proposals(fields), [proposals(row) for row in fields["line_items"]])
    app.state.provider = model
    app.state.documents.add(source)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as api:
        result = await api.post("/api/v1/invoices/extract", json={"document_id": str(source.document_id)})
        assert result.status_code == 200
        report = await api.post(URL, json=result.json())
    assert len(model.inputs) == 1 and report.status_code == 200
    assert report.json()["outcome"] == "VERIFIED"


@pytest.mark.anyio
async def test_parse_extract_validate_with_no_second_inference():
    app = create_app(Settings())
    model = MockProvider([observation("invoice_number", 1, "INV-7")])
    app.state.provider = model
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as api:
        parsed = await api.post("/api/v1/documents/parse", files={"file": ("test.pdf", pdf("Invoice No: INV-7"))})
        extraction = await api.post("/api/v1/invoices/extract", json={"document_id": parsed.json()["document_id"]})
        result = await api.post(URL, json=extraction.json())
    assert len(model.inputs) == 1
    assert result.status_code == 200 and result.json()["outcome"] == "REVIEW_REQUIRED"
    assert result.json()["checks"][0]["status"] == "PASS"


@pytest.mark.anyio
async def test_http_validation_config_expiry_and_redaction(caplog):
    app = create_app(Settings(validation_tolerance_minor_units=1))
    invoice, source = fixture(total_amount="24.01")
    body = invoice.model_dump(mode="json")
    app.state.documents.add(source)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as api:
        result = await api.post(URL, json=body)
        assert result.status_code == 200 and result.json()["outcome"] == "VERIFIED"
        app.state.documents.clear()
        assert (await api.post(URL, json=body)).status_code == 404
        body["fields"]["tax"]["value"] = 3.1
        assert (await api.post(URL, json=body)).status_code == 422
        body["fields"]["tax"]["value"] = "SYNTHETIC_PRIVATE_MARKER"
        invalid = await api.post(URL, json=body)
        assert invalid.status_code == 422
        assert "SYNTHETIC_PRIVATE_MARKER" not in caplog.text + invalid.text
