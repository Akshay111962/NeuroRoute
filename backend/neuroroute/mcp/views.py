"""Positive field selection. Unknown API properties never pass through to the host."""

import re
from datetime import datetime
from typing import Literal, get_args
from uuid import UUID

from pydantic import BaseModel, StrictBool, TypeAdapter

from neuroroute.core.contracts import Count
from neuroroute.documents.schemas import ExtractionStatus
from neuroroute.execution.history import AnalyticsSummary
from neuroroute.invoices.schemas import ExtractedInvoiceFields, HeaderField, ItemField
from neuroroute.mcp.access import AdapterError
from neuroroute.workflows.schemas import Action, Status

SECRET = re.compile(
    r"(?i)(?:api[_ -]?key|authorization|bearer\s|password|secret|private key|"
    r"gsk_|sk-|gh[pousr]_|github_pat_|AKIA|AIza|eyJ[A-Za-z0-9_-]{10,})"
)


class Provider(BaseModel):
    provider_id: Literal["groq", "ollama"]
    enabled: StrictBool
    default_model: str | None = None
    structured_output: StrictBool | None = None
    availability: Literal["unchecked", "disabled"]


def providers(data):
    result = []
    for p in TypeAdapter(list[Provider]).validate_python(data):
        if p.default_model and (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}", p.default_model)
            or SECRET.search(p.default_model)
        ):
            p.default_model = None
        result.append(p.model_dump())
    return {"providers": result}


class Parsed(BaseModel):
    document_id: UUID
    page_count: Count
    character_count: Count
    status: ExtractionStatus


WARNINGS = {
    "POSSIBLE_SCANNED_REGION",
    "NATIVE_TEXT_DIFFERS",
    "OCR_NO_MEANINGFUL_TEXT",
    "OCR_UNAVAILABLE",
    "OCR_FAILED",
    "OCR_TIMEOUT",
    "OCR_DISABLED",
    "OCR_LIMIT_REACHED",
}


def parsed(data):
    result = Parsed.model_validate(data).model_dump(mode="json")
    pages = data.get("pages", [])
    result["ocr_warnings"] = sorted(
        {w if w in WARNINGS else "PAGE_WARNING" for page in pages for w in page.get("warnings", [])}
    )
    result["metadata"] = {
        k + "_pages": sum(p.get("extraction_method") == k for p in pages) for k in ("native", "ocr")
    }
    return result


class Workflow(BaseModel):
    workflow_id: UUID
    workflow_status: Status
    validation_status: Literal["VERIFIED", "REJECTED", "REVIEW_REQUIRED"] | None = None
    review_required: StrictBool | None = None
    execution_trace_reference: UUID | None = None
    current_stage: Literal["resolve", "execute", "evaluate", "review", "finished"] | None = None
    human_decision: Action | None = None
    completion_time: datetime | None = None


REASONS = {
    "REVIEW_REQUIRED",
    "REJECTED",
    "NO_DOCUMENT_TEXT",
    "INPUT_TOO_LARGE",
    "INCOMPLETE_DOCUMENT",
    "NO_ELIGIBLE_MODEL",
    "EXECUTION_FAILED",
    "BUDGET_EXHAUSTED",
    "DEADLINE_EXCEEDED",
    "DOCUMENT_NOT_FOUND",
    "EXECUTION_UNCERTAIN",
    "WORKFLOW_UNCERTAIN",
    "DUPLICATE_EXECUTION_BLOCKED",
    "INCONSISTENT_OUTCOME",
}
RULES = {
    "source",
    "coverage",
    "alignment",
    "date_order",
    "currency",
    "sign",
    "quantity_times_price",
    "sum_lines",
    "net_total",
    "unpaid_balance",
}


def findings(data):
    output = []
    for c in data:
        rule, _, path = c["check_id"].partition(":")
        row = re.fullmatch(r"line_items\[\d{1,3}\](?:\.(\w+))?", path)
        if (
            rule in RULES
            and c["status"] in {"FAIL", "WARNING", "NOT_CHECKABLE"}
            and (
                path in (*get_args(HeaderField), "amounts", "document")
                or row
                and row[1] in (None, *get_args(ItemField))
            )
        ):
            output.append(dict(check_id=c["check_id"], status=c["status"]))
    return output[:50]


def workflow(data, key, field=None, starting=False):
    result = Workflow.model_validate(data).model_dump(mode="json")
    if result["workflow_id"] != str(key):
        raise AdapterError("INVALID_API_RESPONSE")
    for name in ("review_reason", "error_code"):
        raw = data.get(name)
        result[name] = raw if raw in REASONS else "UNSPECIFIED" if raw else None
    if starting:
        for k in ("current_stage", "human_decision", "completion_time"):
            result.pop(k)
        return result
    execution = data.get("execution") or {}
    trace = execution.get("trace") or {}
    result["metadata"] = {
        k: TypeAdapter(Count).validate_python(trace[k])
        for k in ("total_attempts", "total_latency_ms")
        if k in trace
    }
    payload = execution.get("result") or {}
    checks = (payload.get("validation") or {}).get("checks") or (data.get("review") or {}).get("findings", [])
    result["findings"] = findings(checks)
    if field:
        raw = (payload.get("invoice") or {}).get("fields", {}).get(field)
        if raw is None:
            raise AdapterError("FIELD_UNAVAILABLE")
        selected = getattr(ExtractedInvoiceFields.model_validate({field: raw}), field).model_dump(mode="json")
        if SECRET.search(str(selected)) or len(str(selected)) > 2000:
            raise AdapterError("FIELD_WITHHELD")
        result["fields"] = {field: selected}
    return result


def analytics(data):
    """Sanitized aggregate analytics view. Excludes raw document text and secrets."""
    summary = AnalyticsSummary.model_validate(data)
    if SECRET.search(summary.model_dump_json()):
        raise AdapterError("INVALID_API_RESPONSE")
    return summary.model_dump(mode="json")
