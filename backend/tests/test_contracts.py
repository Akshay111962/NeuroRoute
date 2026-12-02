import json
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from neuroroute.documents.schemas import DocumentProcessingRequest
from neuroroute.execution.schemas import ProcessingStatus, TaskExecutionMetadata
from neuroroute.invoices.schemas import ExtractedInvoiceFields, InvoiceExtractionResult
from neuroroute.providers.schemas import ProviderUsageMetadata


DOCUMENT_ID = "2c2b828e-1721-4006-81a3-003ca0b951e4"
TASK_ID = "58ba2678-7ff5-4364-89bf-d19a93a68dea"


def test_document_request():
    request = DocumentProcessingRequest(document_id=DOCUMENT_ID, task_type=" invoice_extraction ")
    assert request.document_id == UUID(DOCUMENT_ID)
    assert request.task_type == "invoice_extraction"


@pytest.mark.parametrize("payload", [
    {"task_type": "invoice_extraction"},
    {"document_id": "invalid", "task_type": "invoice_extraction"},
    {"document_id": DOCUMENT_ID, "task_type": "  "},
    {"document_id": DOCUMENT_ID},
    {"document_id": DOCUMENT_ID, "task_type": "invoice_extraction", "unexpected": 1},
])
def test_invalid_document_requests(payload):
    with pytest.raises(ValidationError):
        DocumentProcessingRequest.model_validate(payload)


def test_invoice_result_round_trip():
    evidence = {"quote": "  Total EUR 12.30", "page_number": 2}
    fields = {
        "invoice_number": {"value": "INV-0007"},
        "vendor_name": {"value": "Example Co"},
        "invoice_date": {"value": "2026-12-01"},
        "currency": {"value": "EUR"},
        "subtotal": {"value": "10.00"},
        "tax": {"value": "2.30"},
        "total_amount": {"value": "12.30", "evidence": [evidence]},
        "line_items": [{
            "description": {"value": "Service", "evidence": [{"quote": "Service"}]},
            "quantity": {"value": "1.00"},
            "unit_price": {"value": "10.00"},
            "amount": {"value": "10.00"},
        }],
    }
    usage = {
        "provider": "example", "model": "fixture", "input_tokens": 120, "output_tokens": 48,
        "cost": {"amount": "0.0031", "basis": "reported", "currency": "USD"},
    }
    execution = {"task_id": TASK_ID, "status": "completed", "elapsed_ms": 12, "provider_usage": [usage]}
    result = InvoiceExtractionResult.model_validate_json(json.dumps({
        "document_id": DOCUMENT_ID, "execution": execution, "fields": fields,
    }))
    assert result.execution.status is ProcessingStatus.COMPLETED
    assert result.fields.invoice_date.value == date(2026, 12, 1)
    assert result.fields.total_amount.value == Decimal("12.30")
    assert result.fields.total_amount.evidence[0].model_dump() == evidence
    assert result.fields.line_items[0].description.evidence[0].page_number is None
    assert result.execution.provider_usage[0].cost.amount == Decimal("0.0031")
    encoded = result.model_dump_json()
    assert json.loads(encoded)["fields"]["total_amount"]["value"] == "12.30"
    assert InvoiceExtractionResult.model_validate_json(encoded) == result


def test_missing_fields_unknown_measurements_and_known_zero():
    execution = TaskExecutionMetadata(task_id=TASK_ID, status="completed")
    empty = InvoiceExtractionResult(document_id=DOCUMENT_ID, execution=execution, fields={})
    assert all(value is None for value in empty.fields.model_dump().values())
    assert execution.provider_usage is None and execution.elapsed_ms is None
    partial = ExtractedInvoiceFields(vendor_name=None, line_items=[], tax={"value": "0.00"})
    assert partial.vendor_name is None and partial.line_items == []
    assert partial.tax.value == 0 and partial.tax.evidence == []
    line = ExtractedInvoiceFields(line_items=[{"description": {"value": "Credit"}}])
    assert line.line_items[0].amount is None
    usage = ProviderUsageMetadata(provider="example", model="fixture", output_tokens=0)
    assert usage.input_tokens is None and usage.cost is None and usage.output_tokens == 0


@pytest.mark.parametrize("fields", [
    {"invoice_date": {"value": "2026-02-30"}},
    {"invoice_date": {"value": 0}},
    {"currency": {"value": "$"}},
    {"total_amount": {"value": "NaN"}},
    {"tax": {"value": "not a number"}},
    {"vendor_name": {"value": "  "}},
    {"invoice_number": {"value": "INV", "evidence": [{"quote": "  "}]}},
    {"subtotal": {"value": "0", "evidence": [{"quote": "0", "page_number": 0}]}},
    {"line_items": [{"quantity": {"value": "two"}}]},
    {"total_amunt": {"value": 10}},
])
def test_invalid_invoice_fields(fields):
    with pytest.raises(ValidationError):
        ExtractedInvoiceFields.model_validate(fields)


@pytest.mark.parametrize("usage", [
    {"input_tokens": -1}, {"output_tokens": True},
    {"cost": {"amount": "-1", "basis": "estimated", "currency": "USD"}},
    {"cost": {"amount": "1", "basis": "reported"}},
])
def test_invalid_usage(usage):
    with pytest.raises(ValidationError):
        ProviderUsageMetadata(provider="example", model="fixture", **usage)


def test_result_requires_document_fields_and_valid_execution_state():
    with pytest.raises(ValidationError):
        InvoiceExtractionResult(fields={})
    with pytest.raises(ValidationError):
        InvoiceExtractionResult(document_id=DOCUMENT_ID, execution={"task_id": TASK_ID, "status": "queued"})
    with pytest.raises(ValidationError):
        TaskExecutionMetadata(task_id=TASK_ID, status="verified")
