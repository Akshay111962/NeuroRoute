from time import perf_counter_ns
from typing import get_args

from neuroroute.documents.schemas import ExtractionStatus, ParsedDocument
from neuroroute.invoices.schemas import HeaderField, InvoiceExtractionResult, ItemField
from neuroroute.validation.evidence import Source, verify
from neuroroute.validation.financial import financial_checks
from neuroroute.validation.schemas import ValidationReport, check


REQUIRED = {"invoice_number", "invoice_date", "currency", "vendor_name", "customer_name", "total_amount"}


def validate_invoice(invoice: InvoiceExtractionResult, document: ParsedDocument,
                     tolerance_units: int = 0) -> ValidationReport:
    start = perf_counter_ns()
    if invoice.document_id != document.document_id or invoice.execution.status != "completed":
        raise ValueError("Expected a completed extraction of this document")
    if type(tolerance_units) is not int or not 0 <= tolerance_units <= 5:
        raise ValueError("Invalid tolerance in minor units")

    source = Source(document)
    checks = []
    values = {}
    references = {}
    complete = (not invoice.warnings and document.status == ExtractionStatus.TEXT_EXTRACTED
                and all(p.status == ExtractionStatus.TEXT_EXTRACTED and not p.warnings for p in document.pages))
    if not complete:
        checks.append(check("consistency", "coverage", "document", "WARNING",
                            "Extraction or source coverage is incomplete or has warnings."))

    def inspect(path, name, field):
        finding, indices = verify(source, path, name, field)
        checks.append(finding)
        if finding.status == "PASS":
            values[path] = field.value
            references[path] = finding.evidence_reference
        return indices

    def observed(field):
        return field is not None and (field.status != "NOT_FOUND" or field.evidence)

    fields = invoice.fields
    for name in get_args(HeaderField):
        field = getattr(fields, name)
        if name in REQUIRED or name in source.headers or observed(field):
            inspect(name, name, field)

    row_indices = []
    for n, item in enumerate(fields.line_items or ()):
        path = f"line_items[{n}]"
        indices = set()
        for name in get_args(ItemField):
            field = getattr(item, name)
            if name != "tax_rate" or observed(field):
                indices.update(inspect(f"{path}.{name}", name, field))
        index = next(iter(indices)) if len(indices) == 1 else None
        if index not in source.rows or index in row_indices:
            checks.append(check("consistency", "alignment", path, "WARNING",
                                "Cannot identify a distinct source row for all item fields."))
            index = None
        row_indices.append(index)

    if "invoice_date" in values and "due_date" in values:
        ordered = values["invoice_date"] <= values["due_date"]
        checks.append(check("consistency", "date_order", "due_date", "PASS" if ordered else "WARNING",
                            "Dates are ordered." if ordered else "Due date precedes invoice date.",
                            actual_value=str(values["due_date"]), evidence_reference=references["due_date"]))

    checks.extend(financial_checks(source, values, references, row_indices, complete, tolerance_units))
    review = any(c.requires_human_review for c in checks)
    outcome = "REVIEW_REQUIRED" if review else "VERIFIED"
    if any(c.status == "FAIL" for c in checks):
        outcome = "REJECTED"
    return ValidationReport(
        document_id=document.document_id, task_id=invoice.execution.task_id, outcome=outcome,
        requires_human_review=review, checks=checks, elapsed_ms=(perf_counter_ns() - start) // 1_000_000,
    )
