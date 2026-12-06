import asyncio
import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from ollama import AsyncClient

from neuroroute.core.config import Settings
from neuroroute.documents.schemas import ParsedDocument, ParsedPage, TextBlock
from neuroroute.documents.store import DocumentStore
from neuroroute.invoices.schemas import InvoiceProposals
from neuroroute.invoices.service import extract_invoice
from neuroroute.main import create_app
from neuroroute.providers.base import StructuredReply
from neuroroute.providers.schemas import ProviderUsageMetadata
from test_pdf_intake import pdf


URL = "/api/v1/invoices/extract"
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def doc(*texts):
    pages = [ParsedPage(page_number=n, text=t, character_count=len(t),
                        status="TEXT_EXTRACTED" if t else "OCR_REQUIRED", extraction_method="native")
             for n, t in enumerate(texts, 1)]
    return ParsedDocument(document_id=uuid4(), metadata={}, page_count=len(pages), pages=pages,
                          character_count=sum(map(len, texts)), status="TEXT_EXTRACTED")


def observation(field, line, raw):
    return {"field": field, "line_id": line, "value": raw}


class MockProvider:
    def __init__(self, fields, rows=None):
        self.output = json.dumps({"fields": fields, "line_items": rows or []})
        self.inputs = []

    async def generate(self, instructions, data, schema):
        assert schema == InvoiceProposals.model_json_schema()
        self.inputs.append(json.loads(data))
        usage = ProviderUsageMetadata(provider="mock", model="fixture")
        return StructuredReply(self.output, usage)


async def test_invoice_and_multiple_rows():
    lines = [
        ("invoice_number", "Invoice No:", "INV-7"), ("invoice_date", "Invoice date:", "21/11/2026"),
        ("due_date", "Due date:", "2026-12-31"), ("currency", "Currency:", "€"),
        ("invoice_type", "Invoice type:", "Tax invoice"),
        ("vendor_name", "Vendor:", "Example Co"), ("vendor_address", "Vendor address:", "1 Sample Way"),
        ("vendor_tax_id", "Vendor tax id:", "T-10"), ("customer_name", "Customer:", "Buyer"),
        ("customer_address", "Customer address:", "2 Sample Way"), ("customer_tax_id", "Customer tax id:", "B-3"),
        ("subtotal", "Subtotal:", "1.234,50"), ("tax", "Tax:", "0,00"),
        ("discount", "Discount:", "5,00"), ("shipping_charges", "Shipping:", "2,00"),
        ("total_amount", "Total:", "1.231,50"), ("amount_paid", "Paid:", "1.000,00"),
        ("balance_due", "Balance due:", "231,50"),
    ]
    source = "\n".join(f"{label} {raw}" for field, label, raw in lines)
    fields = [observation(name, i, raw) for i, (name, _, raw) in enumerate(lines, 1)]
    names = ["description", "quantity", "unit_price", "tax_rate", "amount"]
    row = [observation(field, 19, value) for field, value in zip(names, ["A", "2", "1.00", "5%", "2.00"])]
    model = MockProvider(fields, [row, row, [observation("description", 20, "B")]])
    result = await extract_invoice(doc(source, "A 2 1.00 5% 2.00\nB"), model)
    assert len(model.inputs) == 1 and not result.warnings
    invoice = result.fields
    assert all(getattr(invoice, name).status == "FOUND" for name, _, _ in lines)
    assert invoice.invoice_date.value == date(2026, 11, 21)
    assert invoice.currency.value == "EUR" and invoice.tax.value == Decimal("0.00")
    assert invoice.total_amount.value == Decimal("1231.50")
    assert invoice.invoice_number.evidence[0].quote == "Invoice No: INV-7"
    assert len(invoice.line_items) == 2 and invoice.line_items[0].amount.evidence[0].page_number == 2
    assert invoice.line_items[0].tax_rate.value == 5 and invoice.line_items[1].quantity.status == "NOT_FOUND"
    assert result.execution.status == "completed" and result.execution.elapsed_ms >= 0
    assert result.execution.provider_usage[0].cost is None


async def test_missing_and_fabricated_fields_preserve_ocr_boxes():
    source = doc("", "Total 42.50")
    page = source.pages[1]
    page.extraction_method = "ocr"
    page.text_blocks = [TextBlock(text=page.text, bounding_box=(1, 4, 50, 60))]
    model = MockProvider([observation("total_amount", 2, "42.50"), observation("tax", 2, "0.00"),
                          observation("vendor_name", 999, "Invented")])
    result = await extract_invoice(source, model)
    assert result.fields.total_amount.evidence[0].bounding_boxes == [(1, 4, 50, 60)]
    assert result.fields.total_amount.evidence[0].page_number == 2
    for field in (result.fields.invoice_number, result.fields.vendor_name, result.fields.tax):
        assert field.status == "NOT_FOUND" and field.value is None and field.evidence == []
    assert result.fields.line_items is None
    assert set(result.warnings) == {"INCOMPLETE_DOCUMENT", "EVIDENCE_REJECTED:tax", "EVIDENCE_REJECTED:vendor_name"}


@pytest.mark.parametrize("field,literal,expected", [
    ("currency", "₹", "INR"), ("currency", "US$", "USD"), ("currency", "$", None),
    ("currency", "usd", "USD"), ("currency", "TAX", None),
    ("invoice_date", "04/05/2025", None), ("invoice_date", "Nov 21, 2026", date(2026, 11, 21)),
    ("total_amount", "1,234.56", Decimal("1234.56")), ("total_amount", "₹1,23,456.78", Decimal("123456.78")),
    ("total_amount", "(€1.200,50)", Decimal("-1200.50")), ("total_amount", "0.001", Decimal("0.001")),
    ("total_amount", "1,234", None), ("total_amount", "12345678901234567890.0198", Decimal("12345678901234567890.0198")),
])
async def test_literal_normalization(field, literal, expected):
    source = f"Printed {literal}"
    result = await extract_invoice(doc(source), MockProvider([observation(field, 1, literal)]))
    actual = getattr(result.fields, field)
    assert actual.value == expected
    assert actual.status == ("AMBIGUOUS" if expected is None else "FOUND")
    assert actual.evidence[0].quote == source and actual.evidence[0].bounding_boxes is None


async def test_partial_grouped_total_is_never_returned():
    result = await extract_invoice(doc("Total: 1 234.50"), MockProvider([observation("total_amount", 1, "234.50")]))
    assert result.fields.total_amount.status == "AMBIGUOUS"
    assert result.fields.total_amount.value is None


async def test_conflicts_detected_across_pages_even_if_model_omits_one():
    result = await extract_invoice(doc("Grand total: USD 12.00", "Total amount: USD 21.00"),
                                   MockProvider([observation("total_amount", 1, "12.00")]))
    total = result.fields.total_amount
    assert total.value is None and total.status == "AMBIGUOUS"
    assert [quote.page_number for quote in total.evidence] == [1, 2]


async def test_subset_and_wrapped_address_preserve_original_page_number():
    model = MockProvider([observation("vendor_address", 1, "21 Sample St\nCity")])
    result = await extract_invoice(doc("excluded", "21 Sample St\nCity"), model, [2])
    assert "PAGE_SUBSET" in result.warnings
    assert [line["page"] for line in model.inputs[0]] == [2, 2]
    assert result.fields.vendor_address.evidence[0].quote == "21 Sample St\nCity"


async def test_document_eviction_expiry_and_disabled_retention():
    first, second = doc("first"), doc("second")
    cache = DocumentStore(0.01, capacity=1)
    cache.add(first)
    cache.add(second)
    assert cache.get(first.document_id) is None and cache.get(second.document_id) is second
    await asyncio.sleep(0.02)
    assert not cache.entries
    cache = DocumentStore(0)
    cache.add(first)
    assert cache.get(first.document_id) is None


def mock_ollama(monkeypatch, handler):
    def client(**kwargs):
        return AsyncClient(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr("neuroroute.providers.ollama.AsyncClient", client)


def chat_reply(content, **extra):
    return httpx.Response(200, json={
        "done": True, "model": "fixture", "message": {"role": "assistant", "content": content},
        "prompt_eval_count": 27, "eval_count": 16, "total_duration": 12_500_000, **extra,
    })


async def test_parse_then_extract_via_ollama_client(monkeypatch):
    requests = []
    monkeypatch.setenv("OLLAMA_API_KEY", "synthetic-secret")
    monkeypatch.setenv("OLLAMA_HOST", "https://example.invalid")

    def handler(request):
        requests.append(request.url.path)
        assert request.url.host == "127.0.0.1" and "authorization" not in request.headers
        body = json.loads(request.content)
        if request.url.path == "/api/show":
            assert "messages" not in body
            return httpx.Response(200, json={"model_info": {"general.architecture": "local"}})
        assert body["format"] == InvoiceProposals.model_json_schema()
        assert body["options"]["temperature"] == 0 and body["model"] == "fixture"
        assert json.loads(body["messages"][1]["content"])[0]["text"] == "Invoice No: INV-7"
        return chat_reply(MockProvider([observation("invoice_number", 1, "INV-7")]).output)

    mock_ollama(monkeypatch, handler)
    app = create_app(Settings(ollama_model="fixture"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as api:
            parsed = await api.post("/api/v1/documents/parse", files={"file": ("x.pdf", pdf("Invoice No: INV-7"))})
            key = parsed.json()["document_id"]
            result = await api.post(URL, json={"document_id": key})
    assert not app.state.documents.entries and requests == ["/api/show", "/api/chat"]
    assert result.status_code == 200
    data = result.json()
    assert data["document_id"] == key and data["fields"]["invoice_number"]["value"] == "INV-7"
    assert data["execution"]["input_characters"] == 17
    assert data["execution"]["provider_usage"] == [{
        "model": "fixture", "provider": "ollama", "input_tokens": 27, "output_tokens": 16,
        "cost": None, "model_time_ms": 12,
    }]


@pytest.mark.parametrize("case,expected", [
    ("missing-document", 404), ("empty-page", 422), ("bad-pages", 422), ("large", 413),
    ("missing-model", 503), ("unavailable", 503), ("remote", 503), ("timeout", 504),
    ("invalid-json", 502), ("duplicate-key", 502), ("invalid-schema", 502), ("no-evidence", 502),
    ("wrong-label", 502), ("partial-amount", 502), ("truncated", 502), ("empty", 422),
])
async def test_invoice_failures_are_redacted(monkeypatch, case, expected, caplog):
    marker = "synthetic-private-marker"

    def handler(request):
        if case == "unavailable":
            raise httpx.ConnectError(marker)
        if case == "timeout":
            raise httpx.ReadTimeout(marker)
        if case == "remote":
            assert request.url.path == "/api/show"
            return httpx.Response(200, json={"remote_model": "remote", "model_info": {"type": "test"}})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"model_info": {"general.architecture": "local"}})
        if case == "truncated":
            return chat_reply("{}", done_reason="length")
        outputs = {
            "invalid-json": marker,
            "duplicate-key": '{"fields":[],"fields":[{"field":"subtotal","line_id":1,"value":"110.00"}],"line_items":[]}',
            "invalid-schema": '{"fields":[{"field":"tax","value":"0"}],"line_items":[]}',
            "no-evidence": MockProvider([observation("subtotal", 1, "9.00")]).output,
            "wrong-label": MockProvider([observation("total_amount", 1, "110.00")]).output,
            "partial-amount": MockProvider([observation("subtotal", 1, "10.00")]).output,
            "empty": MockProvider([]).output,
        }
        return chat_reply(outputs[case])

    mock_ollama(monkeypatch, handler)
    app = create_app(Settings(ollama_model="" if case == "missing-model" else "fixture"))
    text = {"empty-page": "", "large": "x" * 12_000}.get(case, "Subtotal: 110.00")
    source = doc(text)
    if case != "missing-document":
        app.state.documents.add(source)
    payload = {"document_id": str(source.document_id)}
    if case == "bad-pages":
        payload["pages"] = [2]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as api:
        result = await api.post(URL, json=payload)
    assert result.status_code == expected
    assert result.json()["status"] == "FAILED" and result.json()["code"]
    assert marker not in result.text + caplog.text
