"""Standalone MCP transport for predefined synthetic invoices."""

import re
from contextlib import asynccontextmanager
from ipaddress import ip_address
from typing import Any

import anyio
import httpx
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from neuroroute.core.config import Settings, trusted_origin
from neuroroute.hackathon.demo import (
    FIXTURES,
    SCENARIO_DESCRIPTIONS,
    Scenario,
    run_fixture,
)
from neuroroute.mcp.access import AdapterError
from neuroroute.mcp.server import READ, StrictServer
from neuroroute.security.jwks import KeyCache
from neuroroute.security.policy import AccessDenied, InvalidToken, KeysUnavailable
from neuroroute.security.tokens import TokenVerifier

SCOPE = "demo:run"
PATH = "/mcp"
PORT = 8001
LIST_TOOL = "neuroroute_demo_list_scenarios"
RUN_TOOL = "neuroroute_demo_run_scenario"
DNS_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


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


def transport_security(bind_host: str, port: int, allowed_hostnames: tuple[str, ...]):
    try:
        address = ip_address(bind_host)
    except ValueError:
        address = None
    loopback = bind_host == "localhost" or (address is not None and address.is_loopback)
    if not loopback and not allowed_hostnames:
        raise ValueError("Non-loopback binding requires at least one --allow-host hostname")
    for name in allowed_hostnames:
        if not re.fullmatch(rf"{DNS_LABEL}(?:\.{DNS_LABEL})*", name):
            raise ValueError(
                "Use exact lowercase hostnames in --allow-host, without ports or wildcards"
            )
    hosts = list(allowed_hostnames)
    if loopback:
        hosts.append(f"[{bind_host}]" if ":" in bind_host else bind_host)
    return TransportSecuritySettings(
        allowed_hosts=[value for host in hosts for value in (host, f"{host}:{port}")],
        allowed_origins=[
            origin for host in hosts for origin in (f"http://{host}:{port}", f"https://{host}")
        ],
    )


def create_demo_server(*, auth=None, bearer=None):
    server = StrictServer(
        "NeuroRoute Hackathon", auth=auth, token_verifier=bearer, log_level="ERROR"
    )
    slots = anyio.CapacityLimiter(2)

    @server.tool(name=LIST_TOOL, annotations=READ, structured_output=True)
    async def list_scenarios() -> dict[str, Any]:
        """List the synthetic invoices available for deterministic simulation."""
        return {
            "scenarios": [
                {
                    "name": scenario,
                    "fixture_index": index,
                    "description": SCENARIO_DESCRIPTIONS[scenario],
                }
                for scenario, index in FIXTURES.items()
            ]
        }

    @server.tool(name=RUN_TOOL, annotations=READ, structured_output=True)
    async def run_scenario(scenario: Scenario) -> dict[str, Any]:
        """Process one predefined synthetic invoice through the real validation pipeline."""
        try:
            slots.acquire_nowait()
        except anyio.WouldBlock:
            raise AdapterError("DEMO_BUSY") from None
        try:
            with anyio.fail_after(40):
                return await run_fixture(scenario)
        finally:
            slots.release()

    return server


def create_http_app(
    *,
    bind_host: str = "127.0.0.1",
    port: int = PORT,
    allowed_hostnames: tuple[str, ...] = (),
    settings: Settings | None = None,
    jwks_transport=None,
):
    bearer = None
    auth = None
    security = transport_security(bind_host, port, allowed_hostnames)
    if settings is not None:
        if settings.auth_mode != "remote" or settings.remote_uploads_enabled:
            raise ValueError("Use dedicated demo authentication settings")
        # Revalidate before the verifier sees any caller-supplied settings object.
        settings = Settings.model_validate(settings.model_dump())
        resource = settings.auth_audience
        host = trusted_origin(resource)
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
        security = TransportSecuritySettings(
            allowed_hosts=[host], allowed_origins=[f"https://{host}"]
        )

    app = create_demo_server(auth=auth, bearer=bearer).streamable_http_app(
        streamable_http_path=PATH,
        stateless_http=True,
        json_response=True,
        max_request_body_size=8192,
        transport_security=security,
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
