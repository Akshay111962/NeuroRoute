import re
from datetime import date
from typing import Annotated, Generic, TypeVar
from uuid import UUID

from pydantic import BeforeValidator, Field

from neuroroute.core.contracts import Contract, CurrencyCode, FiniteDecimal, Text
from neuroroute.documents.schemas import SourceEvidence
from neuroroute.execution.schemas import TaskExecutionMetadata


T = TypeVar("T")


def calendar_date(value: object) -> date:
    """Accept a calendar date without interpreting a number as a Unix timestamp."""
    if type(value) is date:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return date.fromisoformat(value)
    raise ValueError("Use a calendar date in YYYY-MM-DD format")


InvoiceDate = Annotated[date, BeforeValidator(calendar_date)]


class InvoiceField(Contract, Generic[T]):
    value: T
    evidence: list[SourceEvidence] = Field(default_factory=list)


class InvoiceLineItem(Contract):
    description: InvoiceField[Text] | None = None
    quantity: InvoiceField[FiniteDecimal] | None = None
    unit_price: InvoiceField[FiniteDecimal] | None = None
    amount: InvoiceField[FiniteDecimal] | None = None


class ExtractedInvoiceFields(Contract):
    invoice_number: InvoiceField[Text] | None = None
    vendor_name: InvoiceField[Text] | None = None
    invoice_date: InvoiceField[InvoiceDate] | None = None
    currency: InvoiceField[CurrencyCode] | None = None
    subtotal: InvoiceField[FiniteDecimal] | None = None
    tax: InvoiceField[FiniteDecimal] | None = None
    total_amount: InvoiceField[FiniteDecimal] | None = None
    line_items: list[InvoiceLineItem] | None = None


class InvoiceExtractionResult(Contract):
    document_id: UUID
    execution: TaskExecutionMetadata
    fields: ExtractedInvoiceFields
