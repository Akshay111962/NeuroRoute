import logging
from http import HTTPMethod, HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException


logger = logging.getLogger("neuroroute")


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    try:
        detail = HTTPStatus(exc.status_code).phrase
    except ValueError:
        detail = "HTTP error"
    headers = {}
    if exc.status_code == 405:
        allow = Headers(exc.headers).get("allow", "")
        methods = [method.strip() for method in allow.split(",")]
        headers["Allow"] = ", ".join(method for method in methods if method in HTTPMethod.__members__)
    return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=headers)


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Unhandled application error", extra={"event": "unhandled_error"})
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(Exception, unexpected_error)
