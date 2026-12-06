from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from neuroroute.core.contracts import Contract, Count, FiniteDecimal
from neuroroute.documents.schemas import SourceEvidence
from neuroroute.invoices.schemas import InvoiceExtractionResult


class ValidationRequest(InvoiceExtractionResult):
    """Accept the existing extraction response without a second copy of the pages."""

    @field_validator("fields", mode="before")
    @classmethod
    def require_exact_numbers(cls, fields):
        if isinstance(fields, dict):
            rows = fields.get("line_items")
            if isinstance(rows, list) and len(rows) > 100:
                raise ValueError("Too many invoice rows")
            for group in [fields, *(rows if isinstance(rows, list) else [])]:
                if isinstance(group, dict):
                    for field in group.values():
                        if isinstance(field, dict) and isinstance(field.get("value"), float):
                            raise ValueError("Send decimal values as strings")
        return fields

    @model_validator(mode="after")
    def check_execution(self):
        if self.execution.status != "completed":
            raise ValueError("Expected a completed extraction")
        characters = count = 0
        for group in [self.fields, *(self.fields.line_items or [])]:
            for name in type(group).model_fields:
                field = getattr(group, name)
                if name == "line_items" or field is None:
                    continue
                for ref in field.evidence:
                    count += 1
                    characters += len(ref.quote)
                    if count > 2500 or characters > 1_000_000:
                        raise ValueError("Too many or oversized citations")
        return self


Status = Literal["PASS", "WARNING", "FAIL", "NOT_CHECKABLE"]
Kind = Literal["evidence", "financial", "consistency"]


class ValidationCheck(Contract):
    check_id: str
    field_path: str
    check_type: Kind
    status: Status
    severity: Literal["INFO", "WARNING", "ERROR"]
    expected_value: str | None = None
    actual_value: str | None = None
    difference: FiniteDecimal | None = None
    tolerance: FiniteDecimal | None = None
    currency: str | None = None
    explanation: str
    evidence_reference: list[SourceEvidence] = Field(default_factory=list)
    requires_human_review: bool


def check(kind: Kind, rule: str, path: str, status: Status, reason: str, **details) -> ValidationCheck:
    return ValidationCheck(
        check_id=f"{rule}:{path}", field_path=path, check_type=kind, status=status,
        severity={"PASS": "INFO", "FAIL": "ERROR"}.get(status, "WARNING"),
        explanation=reason, requires_human_review=status != "PASS", **details,
    )


class ValidationReport(Contract):
    document_id: UUID
    task_id: UUID
    outcome: Literal["VERIFIED", "REVIEW_REQUIRED", "REJECTED"]
    requires_human_review: bool
    elapsed_ms: Count
    checks: list[ValidationCheck]
