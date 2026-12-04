import json
from time import perf_counter
from uuid import uuid4

from pydantic import ValidationError

from neuroroute.documents.schemas import ExtractionStatus, ParsedDocument
from neuroroute.execution.schemas import ProcessingStatus, TaskExecutionMetadata
from neuroroute.invoices.evidence import ground, source_lines
from neuroroute.invoices.prompts import INSTRUCTIONS
from neuroroute.invoices.schemas import InvoiceExtractionResult, InvoiceProposals
from neuroroute.providers.base import InvalidOutput, StructuredProvider


SCHEMA = InvoiceProposals.model_json_schema()
MAX_PROMPT_BYTES = 11_000


class InvoiceInputError(Exception):
    """A fixed code that is safe to return to the client."""


def reject_duplicate_keys(pairs):
    # JSON parsers otherwise silently keep the last value for a repeated key.
    if len(dict(pairs)) != len(pairs):
        raise InvalidOutput()


async def extract_invoice(document: ParsedDocument, provider: StructuredProvider,
                          page_numbers: list[int] | None = None) -> InvoiceExtractionResult:
    start = perf_counter()
    prepared = prepare(document, page_numbers)
    reply = await provider.generate(INSTRUCTIONS, prepared[0], SCHEMA)
    return finish(document, prepared, reply, start)


def prepare(document, page_numbers=None):
    pages = document.pages
    warnings = []
    if page_numbers is not None:
        selected = set(page_numbers)
        pages = [page for page in pages if page.page_number in selected]
        if len(pages) != len(page_numbers):
            raise InvoiceInputError("INVALID_PAGES")
        if len(pages) < document.page_count:
            warnings.append("PAGE_SUBSET")
    if any(page.status != ExtractionStatus.TEXT_EXTRACTED for page in pages):
        warnings.append("INCOMPLETE_DOCUMENT")
    count = sum(len(page.text) for page in pages)
    if count > MAX_PROMPT_BYTES:
        raise InvoiceInputError("INPUT_TOO_LARGE")
    if not any(c.isalnum() for page in pages for c in page.text):
        raise InvoiceInputError("NO_DOCUMENT_TEXT")

    lines = source_lines(pages)
    data = json.dumps(
        [{"line_id": i, "page": line.page, "text": line.text} for i, line in enumerate(lines, 1)],
        ensure_ascii=False, separators=(",", ":"),
    )
    if len(data.encode("utf-8")) + len(INSTRUCTIONS.encode("utf-8")) > MAX_PROMPT_BYTES:
        raise InvoiceInputError("INPUT_TOO_LARGE")
    return data, count, lines, warnings


def finish(document, prepared, reply, start):
    _, count, lines, warnings = prepared
    if len(reply.content) > 128_000:
        raise InvalidOutput()
    try:
        proposals = InvoiceProposals.model_validate_json(reply.content)
        json.loads(reply.content, object_pairs_hook=reject_duplicate_keys)
        if not proposals.fields and not proposals.line_items:
            raise InvoiceInputError("NO_INVOICE_FIELDS")
        fields, evidence_warnings = ground(proposals, lines)
    except (ValidationError, json.JSONDecodeError):
        raise InvalidOutput() from None
    execution = TaskExecutionMetadata(
        task_id=uuid4(), status=ProcessingStatus.COMPLETED, input_characters=count,
        elapsed_ms=round((perf_counter() - start) * 1000), provider_usage=[reply.usage],
    )
    return InvoiceExtractionResult(
        document_id=document.document_id, execution=execution, fields=fields,
        warnings=warnings + evidence_warnings,
    )
