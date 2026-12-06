"""Only the demo MCP app is mounted. No API or persistence services are imported at runtime."""

from contextlib import asynccontextmanager
from typing import Any

import anyio
import httpx
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from neuroroute.core.config import Settings, trusted_origin
from neuroroute.hackathon.demo import Scenario, run_fixture
from neuroroute.mcp.access import AdapterError
from neuroroute.mcp.server import READ, StrictServer
from neuroroute.security.jwks import KeyCache
from neuroroute.security.policy import AccessDenied, InvalidToken, KeysUnavailable
from neuroroute.security.tokens import TokenVerifier

SCOPE = "demo:run"
PATH = "/mcp"
PORT = 8765


class DemoTokenVerifier:
    verifier: TokenVerifier | None = None

    async def verify_token(self, token: str) -> AccessToken | None:
        if self.verifier is None:
            return None
        try:
            principal = await self.verifier.verify(token)
        except (AccessDenied, InvalidToken, KeysUnavailable):
            return None
        return AccessToken(
            token=token,
            client_id=principal.client_id,
            scopes=sorted(principal.scopes),
            subject=principal.subject,
            expires_at=principal.expires_at,
            resource=principal.audience,
        )


class BearerHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != PATH:
            await self.app(scope, receive, send)
            return

        async def prevent_caching(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        if len(Headers(scope=scope).getlist("authorization")) > 1:
            response = JSONResponse({"error": "invalid_request"}, status_code=400)
            await response(scope, receive, prevent_caching)
            return
        await self.app(scope, receive, prevent_caching)


def create_http_app(*, port: int = PORT, settings: Settings | None = None, jwks_transport=None):
    bearer = None
    auth = None
    host = f"127.0.0.1:{port}"
    protocol = "http"
    if settings is not None:
        if settings.auth_mode != "remote" or settings.remote_uploads_enabled:
            raise ValueError("Use dedicated demo authentication settings")
        # Revalidate before the verifier sees any caller-supplied settings object.
        settings = Settings.model_validate(settings.model_dump())
        resource = settings.auth_audience
        host = trusted_origin(resource)
        protocol = "https"
        if resource != f"https://{host}{PATH}":
            raise ValueError("The audience must be the canonical HTTPS MCP URL ending in /mcp")
        bearer = DemoTokenVerifier()
        auth = AuthSettings(
            issuer_url=settings.auth_issuer_url,
            resource_server_url=resource,
            required_scopes=[SCOPE],
            validate_token_resource=True,
        )
        if str(auth.issuer_url) != settings.auth_issuer_url:
            raise ValueError("The issuer URL must already be canonical")

    server = StrictServer(
        "NeuroRoute Hackathon", auth=auth, token_verifier=bearer, log_level="ERROR"
    )
    slots = anyio.CapacityLimiter(2)

    @server.tool(annotations=READ, structured_output=True)
    async def run_invoice_demo(scenario: Scenario) -> dict[str, Any]:
        """Process one predefined synthetic fixture with scripted responses. Never calls a live provider."""
        try:
            slots.acquire_nowait()
        except anyio.WouldBlock:
            raise AdapterError("DEMO_BUSY") from None
        try:
            with anyio.fail_after(40):
                return await run_fixture(scenario)
        finally:
            slots.release()

    app = server.streamable_http_app(
        streamable_http_path=PATH,
        stateless_http=True,
        json_response=True,
        max_request_body_size=8192,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[host],
            allowed_origins=[f"{protocol}://{host}"],
        ),
    )
    app.router.redirect_slashes = False
    if bearer is not None:
        sdk_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def lifespan(application):
            async with httpx.AsyncClient(
                transport=jwks_transport,
                timeout=settings.auth_http_timeout_seconds,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                bearer.verifier = TokenVerifier(settings, KeyCache(settings, client))
                try:
                    async with sdk_lifespan(application):
                        yield
                finally:
                    bearer.verifier = None

        app.router.lifespan_context = lifespan

        app.add_middleware(BearerHeaders)

    return app
