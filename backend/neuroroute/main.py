import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from neuroroute.api import health
from neuroroute.api.errors import register_exception_handlers


logger = logging.getLogger("neuroroute")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Application started", extra={"event": "application_started"})
    try:
        yield
    finally:
        logger.info("Application stopped", extra={"event": "application_stopped"})


def create_app() -> FastAPI:
    app = FastAPI(
        title="NeuroRoute",
        version="1",
        lifespan=lifespan,
        redirect_slashes=False,
        swagger_ui_oauth2_redirect_url=None,
    )
    register_exception_handlers(app)
    app.include_router(health.router, include_in_schema=False)
    app.include_router(health.router, prefix="/api/v1")
    return app
