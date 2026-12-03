from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from neuroroute.core.contracts import Contract, Text


class DocumentProcessingRequest(Contract):
    """Identify the input document and the requested workload."""

    document_id: UUID
    task_type: Text


class SourceEvidence(Contract):
    """A verbatim excerpt from the result's document, optionally located by page."""

    quote: Annotated[str, Field(pattern=r"\S")]
    page_number: Annotated[int, Field(strict=True, ge=1)] | None = None
    bounding_boxes: list[tuple[int, int, int, int]] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class ExtractionStatus(StrEnum):
    TEXT_EXTRACTED = "TEXT_EXTRACTED"
    PARTIALLY_EXTRACTED = "PARTIALLY_EXTRACTED"
    OCR_REQUIRED = "OCR_REQUIRED"
    FAILED = "FAILED"


OcrMode = Literal["auto", "disabled", "force"]
Confidence = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
OcrStatus = Literal["not_needed", "disabled", "succeeded", "unavailable", "failed",
                    "empty", "limit_reached", "timeout"]


class TextBlock(Contract):
    text: str
    bounding_box: tuple[int, int, int, int] | None = None
    confidence: Confidence | None = None


class ParsedPage(Contract):
    page_number: int
    text: str
    character_count: int
    status: ExtractionStatus
    extraction_method: Literal["native", "ocr"] | None = None
    extracted_text: str | None = None
    extraction_status: ExtractionStatus | None = None
    text_blocks: list[TextBlock] | None = None
    ocr_confidence: Confidence | None = None
    ocr_status: OcrStatus = "not_needed"
    ocr_engine: str | None = None
    ocr_model: str | None = None
    image_size: tuple[int, int] | None = None
    native_text: str | None = None
    processing_time_ms: int | None = None
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def synchronize_text_and_status(self):
        self.extracted_text = self.text or None
        self.extraction_status = self.status
        return self


class ParsedDocument(Contract):
    document_id: UUID
    metadata: dict[str, str]
    page_count: int
    character_count: int
    status: ExtractionStatus
    pages: list[ParsedPage]
