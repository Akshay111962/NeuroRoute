from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from neuroroute.invoices.schemas import InvoiceExtractionRequest, InvoiceExtractionResult
from neuroroute.invoices.service import InvoiceInputError, extract_invoice
from neuroroute.providers.base import InvalidOutput, ProviderUnavailable


router = APIRouter()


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
