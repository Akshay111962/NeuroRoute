from collections.abc import AsyncGenerator
from typing import Literal

import anyio
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from neuroroute.core.contracts import Contract
from neuroroute.documents.errors import DocumentRejected, ParseIssue
from neuroroute.documents.schemas import OcrMode, ParsedDocument
from neuroroute.documents.service import parse_upload


router = APIRouter()


class ParseErrorResponse(Contract):
    status: Literal["FAILED"] = "FAILED"
    code: str


HTTP_STATUS = {
    ParseIssue.EMPTY_FILE: 400, ParseIssue.INVALID_MULTIPART: 400,
    ParseIssue.UNSUPPORTED_MEDIA: 415, ParseIssue.INVALID_PDF: 422,
    ParseIssue.ENCRYPTED_PDF: 422, ParseIssue.LIMIT_EXCEEDED: 413,
    ParseIssue.UPLOAD_TIMEOUT: 408, ParseIssue.PARSE_TIMEOUT: 504, ParseIssue.BUSY: 503,
}


async def document_error(request: Request, exc: DocumentRejected) -> JSONResponse:
    body = ParseErrorResponse(code=exc.issue.name)
    return JSONResponse(body.model_dump(), status_code=HTTP_STATUS[exc.issue])


class PdfFormParser(MultiPartParser):
    """Bound the actual request stream, including uploads without Content-Length."""

    def __init__(self, request: Request, max_bytes: int):
        self.complete = False
        stream = self.bounded_stream(request, max_bytes + 64 * 1024)
        super().__init__(request.headers, stream, max_files=1, max_fields=0)

    def on_end(self) -> None:
        self.complete = True

    async def bounded_stream(self, request: Request, budget: int) -> AsyncGenerator[bytes, None]:
        async for chunk in request.stream():
            budget -= len(chunk)
            if budget < 0:
                raise DocumentRejected(ParseIssue.LIMIT_EXCEEDED)
            yield chunk
        if not self.complete:
            # Raise inside Starlette's parser so partially written spools close too.
            raise MultiPartException("Incomplete multipart upload")


@router.post(
    "/documents/parse", tags=["documents"],
    responses={code: {"model": ParseErrorResponse} for code in set(HTTP_STATUS.values())},
    openapi_extra={"requestBody": {"required": True, "content": {"multipart/form-data": {
        "schema": {"type": "object", "required": ["file"], "properties": {
            "file": {"type": "string", "format": "binary"}
        }}
    }}}},
)
async def parse_document(request: Request, ocr_mode: OcrMode | None = None) -> ParsedDocument:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "multipart/form-data":
        raise DocumentRejected(ParseIssue.UNSUPPORTED_MEDIA)
    settings = request.app.state.settings
    slots = request.app.state.pdf_slots
    try:
        slots.acquire_nowait()
    except anyio.WouldBlock:
        raise DocumentRejected(ParseIssue.BUSY) from None
    try:
        try:
            with anyio.fail_after(settings.pdf_timeout_seconds):
                form = await PdfFormParser(request, settings.pdf_max_bytes).parse()
        except (MultiPartException, ValueError):
            raise DocumentRejected(ParseIssue.INVALID_MULTIPART) from None
        except TimeoutError:
            raise DocumentRejected(ParseIssue.UPLOAD_TIMEOUT) from None
        try:
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                raise DocumentRejected(ParseIssue.INVALID_MULTIPART)
            if not upload.size:
                raise DocumentRejected(ParseIssue.EMPTY_FILE)
            if upload.size > settings.pdf_max_bytes:
                raise DocumentRejected(ParseIssue.LIMIT_EXCEEDED)
            result = await anyio.to_thread.run_sync(parse_upload, upload.file, settings, ocr_mode)
            request.app.state.documents.add(result)
            return result
        finally:
            with anyio.CancelScope(shield=True):
                await form.close()
    finally:
        slots.release()
