"""Client-agnostic Streamable HTTP Remote MCP Server (NR-026)."""

from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from mcp.server.auth.middleware.auth_context import AuthContextMiddleware, auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.routes import build_resource_metadata_url, create_protected_resource_routes
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import (
    RequestBodyLimitMiddleware,
    TransportSecurityMiddleware,
    TransportSecuritySettings,
)
from pydantic import AnyHttpUrl
import psycopg
from psycopg_pool import PoolTimeout
from starlette.authentication import AuthCredentials, AuthenticationBackend, AuthenticationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import HTTPConnection, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from neuroroute.core.config import Settings
from neuroroute.database.pool import one, owned
from neuroroute.mcp import views
from neuroroute.mcp.access import AdapterError
from neuroroute.mcp.server import READ, StrictServer
from neuroroute.providers.groq import STRICT_MODELS
from neuroroute.security.policy import (
    AccessDenied,
    AuthorizationPolicy,
    InsufficientScope,
    InvalidToken,
    KeysUnavailable,
    SecurityPrincipal,
)
from neuroroute.security.tokens import TokenVerifier

MCP_PATH = "/mcp"
MAX_BODY_BYTES = 16 * 1024

ASSISTANT_SCOPES: tuple[str, ...] = (
    "service:read",
    "workflow:read",
    "workflow:start",
    "invoice:disclose",
)
# NR-026 exposes only already-implemented read-only capabilities.
ACTIVE_REMOTE_SCOPES: tuple[str, ...] = ("service:read", "workflow:read")
HUMAN_ONLY_SCOPES: frozenset[str] = frozenset(
    {"document:upload", "operation:approve", "workflow:review", "document:delete"}
)


class PrincipalAccessToken(AccessToken):
    """AccessToken carrying verified SecurityPrincipal without raw JWT string retention."""

    principal: SecurityPrincipal


class _McpAuthError(AuthenticationError):
    def __init__(self, status_code: int, error: str, description: str, *, include_metadata: bool):
        super().__init__(description)
        self.status_code = status_code
        self.error = error
        self.description = description
        self.include_metadata = include_metadata


def _mcp_auth_settings(settings: Settings) -> Settings:
    """Build an isolated Settings copy targeting ONLY the remote MCP resource URI."""
    payload = settings.model_dump()
    payload["auth_audience"] = settings.remote_mcp_resource_uri
    payload["remote_mcp_enabled"] = False
    payload["remote_uploads_enabled"] = False
    return Settings.model_validate(payload)


def _security_settings(settings: Settings) -> TransportSecuritySettings:
    origins = (
        list(settings.remote_mcp_allowed_origins)
        if settings.remote_mcp_allowed_origins
        else [f"https://{host}" for host in settings.remote_mcp_allowed_hosts]
    )
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(settings.remote_mcp_allowed_hosts),
        allowed_origins=origins,
    )


def _auth_error_response(
    status_code: int,
    error: str,
    description: str,
    resource_metadata_url: str | None = None,
) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if status_code in (401, 403):
        parts = [f'error="{error}"', f'error_description="{description}"']
        if resource_metadata_url:
            parts.append(f'resource_metadata="{resource_metadata_url}"')
        headers["WWW-Authenticate"] = f"Bearer {', '.join(parts)}"
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=status_code,
        headers=headers,
    )


class RemoteBearerAuthBackend(AuthenticationBackend):
    """MCP SDK AuthenticationBackend backed by NeuroRoute's TokenVerifier."""

    def __init__(self, app, resource_url: str):
        self.app = app
        self.resource_url = resource_url.removesuffix("/")

    async def authenticate(self, conn: HTTPConnection):
        values = conn.headers.getlist("authorization")
        if not values:
            return None
        if len(values) != 1:
            raise _McpAuthError(400, "invalid_request", "Duplicate Authorization header", include_metadata=False)
        scheme, _, token = values[0].partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise _McpAuthError(401, "invalid_token", "Authentication required", include_metadata=True)
        verifier = getattr(self.app.state, "mcp_verifier", None)
        if verifier is None:
            raise _McpAuthError(
                503, "temporarily_unavailable", "Authentication unavailable", include_metadata=False
            )
        try:
            principal = await verifier.verify(token)
        except InvalidToken:
            raise _McpAuthError(401, "invalid_token", "Unauthorized", include_metadata=True) from None
        except AccessDenied:
            raise _McpAuthError(403, "access_denied", "Forbidden", include_metadata=False) from None
        except KeysUnavailable:
            raise _McpAuthError(
                503, "temporarily_unavailable", "Authentication unavailable", include_metadata=False
            ) from None

        if principal.audience.removesuffix("/") != self.resource_url:
            raise _McpAuthError(401, "invalid_token", "Unauthorized", include_metadata=True)

        access_token = PrincipalAccessToken(
            token="",
            client_id=principal.client_id,
            scopes=sorted(principal.scopes),
            expires_at=principal.expires_at,
            resource=principal.audience,
            subject=principal.subject,
            claims={"iss": principal.issuer},
            principal=principal,
        )
        return AuthCredentials(access_token.scopes), AuthenticatedUser(access_token)


class _EdgeGuardMiddleware:
    """Enforce Host/Origin DNS-rebinding checks, 16 KiB limit, duplicate auth denial, and no-store."""

    def __init__(self, app, security: TransportSecuritySettings, max_body_size: int = MAX_BODY_BYTES):
        self.transport_security = TransportSecurityMiddleware(security)
        self.app = RequestBodyLimitMiddleware(app, max_body_size)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def no_store_send(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        if len(Headers(scope=scope).getlist("authorization")) > 1:
            response = JSONResponse(
                {"error": "invalid_request", "error_description": "Duplicate Authorization header"},
                status_code=400,
            )
            await response(scope, receive, no_store_send)
            return

        request = Request(scope, receive)
        if not self.transport_security._validate_host(request.headers.get("host")):
            response = JSONResponse({"error": "invalid_host"}, status_code=421)
            await response(scope, receive, no_store_send)
            return
        if not self.transport_security._validate_origin(request.headers.get("origin")):
            response = JSONResponse({"error": "invalid_origin"}, status_code=403)
            await response(scope, receive, no_store_send)
            return
        if request.method == "POST" and not self.transport_security._validate_content_type(
            request.headers.get("content-type")
        ):
            response = JSONResponse({"error": "invalid_content_type"}, status_code=400)
            await response(scope, receive, no_store_send)
            return

        await self.app(scope, receive, no_store_send)


class _MetadataGuardMiddleware:
    """Enforce allowed Host validation and no-store on Protected Resource Metadata."""

    def __init__(self, app, security: TransportSecuritySettings):
        self.app = app
        self.transport_security = TransportSecurityMiddleware(security)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def no_store_send(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        request = Request(scope, receive)
        if not self.transport_security._validate_host(request.headers.get("host")):
            response = JSONResponse({"error": "invalid_host"}, status_code=421)
            await response(scope, receive, no_store_send)
            return

        await self.app(scope, receive, no_store_send)


class _RequireAssistantScopeMiddleware:
    """Verify authenticated principal holds at least one active assistant scope."""

    def __init__(self, app, allowed_scopes: Iterable[str], resource_metadata_url: str):
        self.app = app
        self.allowed_scopes = frozenset(allowed_scopes)
        self.resource_metadata_url = resource_metadata_url

    async def __call__(self, scope, receive, send):
        user = scope.get("user")
        if not isinstance(user, AuthenticatedUser) or not isinstance(
            user.access_token, PrincipalAccessToken
        ):
            response = _auth_error_response(
                401, "invalid_token", "Authentication required", self.resource_metadata_url
            )
            await response(scope, receive, send)
            return

        principal = user.access_token.principal
        if not (principal.scopes & self.allowed_scopes):
            response = _auth_error_response(
                403,
                "insufficient_scope",
                "Missing required assistant scope",
                self.resource_metadata_url,
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


def _require_tool_principal(policy: AuthorizationPolicy, *scopes: str) -> SecurityPrincipal:
    if any(scope in HUMAN_ONLY_SCOPES for scope in scopes):
        raise AdapterError("SCOPE_NOT_PERMITTED")
    user = auth_context_var.get()
    if not isinstance(user, AuthenticatedUser) or not isinstance(
        user.access_token, PrincipalAccessToken
    ):
        raise AdapterError("UNAUTHORIZED")
    try:
        return policy.require(user.access_token.principal, *scopes)
    except InsufficientScope:
        raise AdapterError("INSUFFICIENT_SCOPE") from None
    except (InvalidToken, AccessDenied):
        raise AdapterError("ACCESS_DENIED") from None


def _static_provider_configs(settings: Settings) -> list[dict[str, Any]]:
    groq_enabled = bool(settings.groq_api_key and settings.groq_api_key.get_secret_value().strip())
    groq_model = settings.groq_model or None
    ollama_model = (settings.ollama_model or "").strip() or None
    ollama_enabled = settings.auth_mode == "local" and bool(ollama_model)
    return [
        {
            "provider_id": "groq",
            "enabled": groq_enabled,
            "default_model": groq_model,
            "structured_output": (groq_model in STRICT_MODELS) if groq_model else None,
            "availability": "unchecked" if groq_enabled else "disabled",
        },
        {
            "provider_id": "ollama",
            "enabled": ollama_enabled,
            "default_model": ollama_model,
            "structured_output": (
                bool(ollama_model) and not ollama_model.lower().endswith((":cloud", "-cloud"))
            )
            if ollama_model
            else None,
            "availability": "unchecked" if ollama_enabled else "disabled",
        },
    ]


def _sanitize_workflow_row(row: dict[str, Any], workflow_id: UUID) -> dict[str, Any]:
    if row.get("status") == "UNCERTAIN":
        raise AdapterError("WORKFLOW_UNCERTAIN")
    execution = dict(row.get("execution") or {})
    result = dict(execution.get("result") or {})
    validation = dict(result.get("validation") or {})
    verdict = validation.get("overall_status") or validation.get("status")
    decision = row.get("decision") or {}
    status = row["status"]
    review_required = (
        True
        if status == "WAITING_FOR_REVIEW"
        else False
        if status in ("COMPLETED", "HUMAN_ACCEPTED", "REJECTED", "FAILED", "CANCELLED", "EXPIRED")
        else None
    )
    sanitized = {
        "workflow_id": row["id"],
        "workflow_status": status,
        "current_stage": row.get("stage"),
        "validation_status": verdict if verdict in ("VERIFIED", "REJECTED", "REVIEW_REQUIRED") else None,
        "review_required": review_required,
        "human_decision": decision.get("action") if isinstance(decision, dict) else None,
        "execution": {
            "trace": execution.get("trace") or {},
            # Omit extracted invoice fields completely; NR-026 does not authorize disclosure.
            "result": {"validation": validation},
        },
    }
    return views.workflow(sanitized, workflow_id, field=None)


def create_remote_mcp_server(app, settings: Settings, policy: AuthorizationPolicy) -> StrictServer:
    """Create the client-agnostic Streamable HTTP MCP server exposing read-only tools only."""
    server = StrictServer("NeuroRoute Remote MCP", log_level="ERROR")

    @server.tool(annotations=READ, structured_output=True)
    async def neuroroute_health() -> dict[str, Any]:
        """Check remote MCP service liveness without probing downstream providers."""
        _require_tool_principal(policy, "service:read")
        return {
            "service": "NeuroRoute",
            "status": "ok",
            "mode": "remote",
            "contract_version": "1",
        }

    @server.tool(annotations=READ, structured_output=True)
    async def neuroroute_list_providers() -> dict[str, Any]:
        """List configured provider capabilities without credentials or live network probes."""
        _require_tool_principal(policy, "service:read")
        return views.providers(_static_provider_configs(settings))

    @server.tool(annotations=READ, structured_output=True)
    async def neuroroute_get_workflow_status(workflow_id: UUID) -> dict[str, Any]:
        """Read sanitized workflow status and validation summary without invoice field disclosure."""
        principal = _require_tool_principal(policy, "workflow:read")
        connections = getattr(app.state, "mcp_db", None)
        if connections is None:
            services = getattr(app.state, "services", None)
            connections = services[1] if services else None
        if connections is None:
            raise AdapterError("SERVICE_UNAVAILABLE")
        try:
            async with owned(connections, principal, read_only=True) as db:
                row = await one(
                    db,
                    """select id, status, stage, execution, decision
                    from nr.workflows
                    where id=%s
                      and (tenant_id, owner_id) in (select * from nr.context())""",
                    (workflow_id,),
                )
        except AccessDenied:
            raise AdapterError("NOT_FOUND_OR_DENIED") from None
        except (psycopg.Error, PoolTimeout, TimeoutError, OSError):
            raise AdapterError("SERVICE_UNAVAILABLE") from None
        if row is None:
            raise AdapterError("NOT_FOUND_OR_DENIED")
        return _sanitize_workflow_row(row, workflow_id)

    return server


def create_mcp_verifier(settings: Settings, key_cache) -> TokenVerifier:
    """Instantiate a TokenVerifier bound strictly to the remote MCP resource URI audience."""
    return TokenVerifier(_mcp_auth_settings(settings), key_cache)


def register_remote_mcp(app, settings: Settings):
    """Mount /mcp and /.well-known/oauth-protected-resource/mcp on the remote FastAPI app."""
    security = _security_settings(settings)
    resource_url = AnyHttpUrl(settings.remote_mcp_resource_uri)
    issuer_url = AnyHttpUrl(settings.auth_issuer_url)
    metadata_url = str(build_resource_metadata_url(resource_url))

    # Validate SDK AuthSettings compatibility before constructing routes.
    AuthSettings(
        issuer_url=issuer_url,
        resource_server_url=resource_url,
        required_scopes=list(ACTIVE_REMOTE_SCOPES),
        validate_token_resource=True,
    )

    policy = AuthorizationPolicy(_mcp_auth_settings(settings))
    server = create_remote_mcp_server(app, settings, policy)
    sdk_app = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        json_response=True,
        stateless_http=True,
        max_request_body_size=MAX_BODY_BYTES,
        transport_security=security,
    )
    streamable_endpoint = next(
        route.endpoint for route in sdk_app.routes if getattr(route, "path", None) == MCP_PATH
    )

    def on_auth_error(_conn: HTTPConnection, exc: AuthenticationError):
        if isinstance(exc, _McpAuthError):
            return _auth_error_response(
                exc.status_code,
                exc.error,
                exc.description,
                metadata_url if exc.include_metadata else None,
            )
        return _auth_error_response(401, "invalid_token", "Unauthorized", metadata_url)

    protected_mcp = _RequireAssistantScopeMiddleware(
        streamable_endpoint, ACTIVE_REMOTE_SCOPES, metadata_url
    )
    with_context = AuthContextMiddleware(protected_mcp)
    authenticated = AuthenticationMiddleware(
        with_context,
        backend=RemoteBearerAuthBackend(app, settings.remote_mcp_resource_uri),
        on_error=on_auth_error,
    )
    mcp_asgi = _EdgeGuardMiddleware(authenticated, security, max_body_size=MAX_BODY_BYTES)
    app.router.routes.append(Route(MCP_PATH, endpoint=mcp_asgi, include_in_schema=False))

    metadata_routes = create_protected_resource_routes(
        resource_url=resource_url,
        authorization_servers=[issuer_url],
        scopes_supported=list(ACTIVE_REMOTE_SCOPES),
        resource_name="NeuroRoute Remote MCP",
    )
    for route in metadata_routes:
        if urlsplit(str(metadata_url)).path == route.path:
            app.router.routes.append(
                Route(
                    route.path,
                    endpoint=_MetadataGuardMiddleware(route.endpoint, security),
                    methods=route.methods,
                    include_in_schema=False,
                )
            )
    return server.session_manager
