import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from anyio import CapacityLimiter
from fastapi import Depends, FastAPI
from httpx import AsyncClient

from neuroroute.api import documents, health, inference, invoices
from neuroroute.api.errors import register_exception_handlers
from neuroroute.core.config import Settings
from neuroroute.documents.errors import DocumentRejected
from neuroroute.documents.store import DocumentStore
from neuroroute.execution.history import ExecutionHistory
from neuroroute.providers.base import ProviderAdapter, ProviderError
from neuroroute.providers.groq import GroqCloud
from neuroroute.providers.registry import ExecutionService
from neuroroute.routing.contracts import Catalog
from neuroroute.providers.ollama import LocalOllama
from neuroroute.security.dependencies import require_scopes, security_error
from neuroroute.security.jwks import KeyCache
from neuroroute.security.policy import AccessDenied, InvalidToken, KeysUnavailable
from neuroroute.security.tokens import TokenVerifier


logger = logging.getLogger("neuroroute")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Application started", extra={"event": "application_started"})
    try:
        yield
    finally:
        if app.state.settings.workflows_enabled:
            app.state.workflows.close()
        if getattr(app.state, "demo_workflows", None) is not None:
            app.state.demo_workflows.close()
        app.state.history.clear()
        app.state.documents.clear()
        await app.state.engine.close()
        logger.info("Application stopped", extra={"event": "application_stopped"})


@asynccontextmanager
async def remote_lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = app.state.settings
    async with AsyncClient(
        timeout=settings.auth_http_timeout_seconds, trust_env=False, follow_redirects=False
    ) as client:
        key_cache = KeyCache(settings, client)
        app.state.verifier = TokenVerifier(settings, key_cache)
        logger.info("Application started", extra={"event": "application_started"})
        try:
            async with AsyncExitStack() as stack:
                if settings.remote_uploads_enabled:
                    from neuroroute.database.storage import resources

                    app.state.services = await stack.enter_async_context(resources("nr_web"))
                    app.state.pdf_slots = CapacityLimiter(2)
                    if settings.remote_mcp_enabled:
                        app.state.mcp_db = app.state.services[1]
                if settings.remote_mcp_enabled:
                    from neuroroute.database.pool import load_mcp_database, mcp_database_pool
                    from neuroroute.mcp.remote import create_mcp_verifier

                    if not hasattr(app.state, "mcp_db"):
                        db_cfg = load_mcp_database()
                        app.state.mcp_db = (
                            await stack.enter_async_context(mcp_database_pool(db_cfg))
                            if db_cfg is not None
                            else None
                        )
                    app.state.mcp_verifier = create_mcp_verifier(settings, key_cache)
                    await stack.enter_async_context(app.state.mcp_session_manager.run())
                yield
        finally:
            if hasattr(app.state, "mcp_db"):
                del app.state.mcp_db
            if hasattr(app.state, "services"):
                del app.state.services
            if hasattr(app.state, "mcp_verifier"):
                del app.state.mcp_verifier
            del app.state.verifier
            logger.info("Application stopped", extra={"event": "application_stopped"})


def create_app(
    settings: Settings | None = None, *, provider_adapters: dict[str, ProviderAdapter] | None = None,
) -> FastAPI:
    settings = settings or Settings()
    if settings.auth_mode != "local":
        app = FastAPI(
            title="NeuroRoute", version="1", lifespan=remote_lifespan, redirect_slashes=False,
            openapi_url=None, docs_url=None, redoc_url=None,
        )
        app.state.settings = Settings.model_validate(settings.model_dump())
        register_exception_handlers(app)
        for error in (InvalidToken, AccessDenied, KeysUnavailable):
            app.add_exception_handler(error, security_error)
        # Explicit handlers. Future additions to local routers cannot leak into remote mode.
        app.add_api_route("/health", health.health, methods=["GET"])
        app.add_api_route(
            "/api/v1/health", health.health, methods=["GET"],
            dependencies=[Depends(require_scopes("service:read"))],
        )
        if app.state.settings.remote_uploads_enabled:
            from neuroroute.api.uploads import router

            app.include_router(router, prefix="/api/v1")
        if app.state.settings.remote_mcp_enabled:
            from neuroroute.mcp.remote import register_remote_mcp

            app.state.mcp_session_manager = register_remote_mcp(app, app.state.settings)
        return app

    app = FastAPI(
        title="NeuroRoute",
        version="1",
        lifespan=lifespan,
        redirect_slashes=False,
        swagger_ui_oauth2_redirect_url=None,
    )
    register_exception_handlers(app)
    app.state.settings = settings
    app.state.pdf_slots = CapacityLimiter(2)
    app.state.documents = DocumentStore(app.state.settings.document_ttl_seconds)
    app.state.history = ExecutionHistory()
    if provider_adapters is None:
        provider_adapters = {
            "ollama": LocalOllama(app.state.settings), "groq": GroqCloud(app.state.settings),
        }
    app.state.engine = ExecutionService(app.state.settings, provider_adapters)
    app.state.provider = app.state.engine
    path = app.state.settings.routing_catalog
    app.state.catalog = Catalog.model_validate_json(path.read_bytes()) if path else Catalog()
    app.add_exception_handler(ProviderError, inference.provider_error)
    app.include_router(inference.router, prefix="/api/v1")
    app.add_exception_handler(DocumentRejected, documents.document_error)
    app.include_router(health.router, include_in_schema=False)
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1")
    app.include_router(invoices.router, prefix="/api/v1")
    if app.state.settings.workflows_enabled:
        from neuroroute.api.workflows import register

        register(app)
    if app.state.settings.dashboard_enabled:
        from neuroroute.api.dashboard import register_dashboard

        register_dashboard(app)
    return app
