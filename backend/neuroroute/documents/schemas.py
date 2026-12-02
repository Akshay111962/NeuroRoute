from typing import Annotated
from uuid import UUID

from pydantic import Field

from neuroroute.core.contracts import Contract, Text


class DocumentProcessingRequest(Contract):
    """Identify the input document and the requested workload."""

    document_id: UUID
    task_type: Text


class SourceEvidence(Contract):
    """A verbatim excerpt from the result's document, optionally located by page."""

    quote: Annotated[str, Field(pattern=r"\S")]
    page_number: Annotated[int, Field(strict=True, ge=1)] | None = None
