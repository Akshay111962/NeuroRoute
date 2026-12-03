import re
from datetime import date
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BeforeValidator, Field, model_validator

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
    value: T | None
    status: Literal["FOUND", "NOT_FOUND", "AMBIGUOUS"] = "FOUND"
    evidence: list[SourceEvidence] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_value_status(self):
        if (self.status == "FOUND") != (self.value is not None):
            raise ValueError("Only a found field may have a value")
        return self


class InvoiceLineItem(Contract):
    description: InvoiceField[Text] | None = None
    quantity: InvoiceField[FiniteDecimal] | None = None
    unit_price: InvoiceField[FiniteDecimal] | None = None
    tax_rate: InvoiceField[FiniteDecimal] | None = None
    amount: InvoiceField[FiniteDecimal] | None = None


class ExtractedInvoiceFields(Contract):
    invoice_number: InvoiceField[Text] | None = None
    vendor_name: InvoiceField[Text] | None = None
    vendor_address: InvoiceField[Text] | None = None
    vendor_tax_id: InvoiceField[Text] | None = None
    customer_name: InvoiceField[Text] | None = None
    customer_address: InvoiceField[Text] | None = None
    customer_tax_id: InvoiceField[Text] | None = None
    invoice_date: InvoiceField[InvoiceDate] | None = None
    due_date: InvoiceField[InvoiceDate] | None = None
    invoice_type: InvoiceField[Text] | None = None
    currency: InvoiceField[CurrencyCode] | None = None
    subtotal: InvoiceField[FiniteDecimal] | None = None
    tax: InvoiceField[FiniteDecimal] | None = None
    discount: InvoiceField[FiniteDecimal] | None = None
    shipping_charges: InvoiceField[FiniteDecimal] | None = None
    total_amount: InvoiceField[FiniteDecimal] | None = None
    amount_paid: InvoiceField[FiniteDecimal] | None = None
    balance_due: InvoiceField[FiniteDecimal] | None = None
    line_items: list[InvoiceLineItem] | None = None


class InvoiceExtractionResult(Contract):
    document_id: UUID
    execution: TaskExecutionMetadata
    fields: ExtractedInvoiceFields
    warnings: list[str] = Field(default_factory=list)


PositiveNumber = Annotated[int, Field(strict=True, ge=1)]


class InvoiceExtractionRequest(Contract):
    document_id: UUID
    pages: list[PositiveNumber] | None = Field(default=None, min_length=1, max_length=1000)


HeaderField = Literal[
    "invoice_number", "invoice_date", "due_date", "currency", "invoice_type",
    "vendor_name", "vendor_address", "vendor_tax_id",
    "customer_name", "customer_address", "customer_tax_id",
    "subtotal", "tax", "discount", "shipping_charges", "total_amount", "amount_paid", "balance_due",
]
ItemField = Literal["description", "quantity", "unit_price", "tax_rate", "amount"]


class Proposal(Contract, Generic[T]):
    field: T
    line_id: PositiveNumber
    value: Annotated[str, Field(min_length=1, max_length=1000)]


class InvoiceProposals(Contract):
    """Only printed literals and source references may be supplied by the model."""

    fields: list[Proposal[HeaderField]] = Field(max_length=128)
    line_items: list[Annotated[list[Proposal[ItemField]], Field(min_length=1, max_length=20)]] = Field(max_length=100)
