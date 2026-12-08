import anyio
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic_core import to_jsonable_python

from neuroroute.invoices.process import ProcessRequest, process

from neuroroute.invoices.schemas import InvoiceExtractionRequest, InvoiceExtractionResult
from neuroroute.invoices.service import InvoiceInputError, extract_invoice
from neuroroute.providers.base import InvalidOutput, ProviderUnavailable
from neuroroute.validation.schemas import ValidationReport, ValidationRequest
from neuroroute.validation.service import validate_invoice


router = APIRouter()


@router.post("/invoices/process", tags=["invoices"])
async def routed_invoice(request: Request, body: ProcessRequest):
    state = request.app.state
    document = state.documents.get(body.document_id)
    if document is None:
        return error(404, "DOCUMENT_NOT_FOUND")
    report = await process(document, body, state.catalog, state.engine,
                           state.settings.validation_tolerance_minor_units)
    history = getattr(state, "history", None)
    if history is not None:
        history.record_routed(report, source="invoice_process")
    return to_jsonable_python(report)


def error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"status": "FAILED", "code": code}, status_code=status)


@router.post("/invoices/extract", response_model=InvoiceExtractionResult, tags=["invoices"],
             responses={404: {"description": "Unknown or expired document"},
                        413: {"description": "Input exceeds the single-call budget"},
                        422: {"description": "Invalid request or no usable invoice data"},
                        502: {"description": "Invalid or unsupported model output"},
                        503: {"description": "Local model unavailable"},
                        504: {"description": "Inference timed out"}})
async def extract(request: Request, body: InvoiceExtractionRequest):
    document = request.app.state.documents.get(body.document_id)
    if document is None:
        return error(404, "DOCUMENT_NOT_FOUND")
    try:
        return await extract_invoice(document, request.app.state.provider, body.pages)
    except InvoiceInputError as exc:
        return error(413 if str(exc) == "INPUT_TOO_LARGE" else 422, str(exc))
    except ProviderUnavailable:
        return error(503, "MODEL_UNAVAILABLE")
    except TimeoutError:
        return error(504, "MODEL_TIMEOUT")
    except InvalidOutput:
        return error(502, "INVALID_MODEL_OUTPUT")


@router.post("/invoices/validate", response_model=ValidationReport, tags=["invoices"],
             responses={404: {"description": "Unknown or expired document"},
                        413: {"description": "Document exceeds validation limits"}})
async def validate(request: Request, body: ValidationRequest):
    document = request.app.state.documents.get(body.document_id)
    if document is None:
        return error(404, "DOCUMENT_NOT_FOUND")
    if document.character_count > 100_000:
        return error(413, "INPUT_TOO_LARGE")
    return await anyio.to_thread.run_sync(
        validate_invoice, body, document, request.app.state.settings.validation_tolerance_minor_units,
    )
