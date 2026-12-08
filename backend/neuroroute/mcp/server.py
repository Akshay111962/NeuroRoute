import json
from contextlib import asynccontextmanager
from typing import Annotated, Any
from uuid import UUID, uuid4

import anyio
import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from neuroroute.invoices.schemas import HeaderField
from neuroroute.mcp import authorization as grants, views
from neuroroute.mcp.access import AdapterError, Config

START = "/api/v1/workflows/invoices/start"
READ = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)
WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)


class StrictServer(MCPServer):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.input_schema["additionalProperties"] = False
        return tools

    async def call_tool(self, name, arguments, context=None):
        schemas = {t.name: t.input_schema for t in await self.list_tools()}
        if name not in schemas or set(arguments) - schemas[name].get("properties", {}).keys():
            raise ToolError("INVALID_TOOL_OR_ARGUMENTS")
        try:
            return await super().call_tool(name, arguments, context)
        except Exception as exc:
            # Never let SDK validation errors echo submitted paths, arguments or API bodies.
            cause = exc.__cause__
            if isinstance(cause, AdapterError):
                raise ToolError(str(cause)) from None
            raise ToolError("INVALID_INPUT_OR_API_RESPONSE") from None


def create_server(config: Config, transport=None, *, include_analytics: bool = False):
    @asynccontextmanager
    async def lifespan(_):
        nonlocal client
        async with httpx.AsyncClient(
            base_url=config.api_url,
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(config.request_timeout_seconds, connect=3),
            limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
        ) as client:
            yield {}

    client = None
    server = StrictServer("NeuroRoute", lifespan=lifespan, log_level="ERROR")
    uploads = anyio.CapacityLimiter(2)

    async def api(path, **kwargs):
        try:
            with anyio.fail_after(config.request_timeout_seconds):
                async with client.stream("POST" if kwargs else "GET", path, **kwargs) as response:
                    if response.status_code != 200:
                        code = {
                            404: "NOT_FOUND_OR_EXPIRED",
                            409: "WORKFLOW_CONFLICT",
                            410: "EXPIRED",
                            413: "INPUT_TOO_LARGE",
                            422: "API_REJECTED_INPUT",
                            429: "API_BUSY",
                            503: "API_UNAVAILABLE",
                            504: "API_TIMEOUT",
                        }.get(response.status_code, "API_ERROR")
                        raise AdapterError(code)
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(content) + len(chunk) > 32 * 1024 * 1024:
                            raise AdapterError("API_RESPONSE_TOO_LARGE")
                        content.extend(chunk)
                    return json.loads(content)
        except (TimeoutError, httpx.TimeoutException):
            raise AdapterError("API_TIMEOUT") from None
        except httpx.RequestError:
            raise AdapterError("API_UNAVAILABLE") from None

    @server.tool(annotations=READ)
    async def neuroroute_health() -> dict[str, Any]:
        """Check local API liveness. No provider probes."""
        data = await api("/health")
        if data.get("status") != "ok":
            raise AdapterError("INVALID_API_RESPONSE")
        return dict(service="NeuroRoute", status="ok", api_available=True, api_version=None)

    @server.tool(annotations=READ)
    async def neuroroute_list_providers() -> dict[str, Any]:
        """List configured providers without checking live availability."""
        return views.providers(await api("/api/v1/providers"))

    @server.tool(annotations=WRITE)
    async def neuroroute_parse_invoice_pdf(
        file_path: Annotated[str, Field(strict=True, min_length=1, max_length=4096)],
    ) -> dict[str, Any]:
        """Ask the human first. Parse a selected absolute PDF path from an allowed folder."""
        async with uploads:
            pdf = await anyio.to_thread.run_sync(grants.consume, config, grants.parse(config, file_path))
            return views.parsed(
                await api("/api/v1/documents/parse", files={"file": ("invoice.pdf", pdf, "application/pdf")})
            )

    @server.tool(annotations=WRITE)
    async def neuroroute_start_invoice_workflow(document_id: UUID) -> dict[str, Any]:
        """Ask the human first. Start once with the API default policy and local models only."""
        await anyio.to_thread.run_sync(grants.consume, config, grants.start(config, document_id))
        spec = await api("/openapi.json")
        if "post" not in spec.get("paths", {}).get(START, {}):
            raise AdapterError("WORKFLOWS_DISABLED")
        key = uuid4()
        try:
            data = await api(
                START, json=dict(document_id=str(document_id), workflow_id=str(key), local_only=True)
            )
            return views.workflow(data, key, starting=True)
        except AdapterError as exc:
            if str(exc) in {"NOT_FOUND_OR_EXPIRED", "WORKFLOW_CONFLICT", "API_REJECTED_INPUT", "API_BUSY"}:
                raise
        except (ValueError, TypeError, KeyError):
            pass
        raise AdapterError(f"START_UNCERTAIN. Check workflow {key} before retrying.")

    @server.tool(annotations=READ)
    async def neuroroute_get_workflow_status(
        workflow_id: UUID, field: HeaderField | None = None
    ) -> dict[str, Any]:
        """Read status. Only with explicit human permission request one sensitive invoice header and evidence."""
        if field:
            await anyio.to_thread.run_sync(grants.consume, config, grants.status(config, workflow_id, field))
        return views.workflow(await api(f"/api/v1/workflows/{workflow_id}"), workflow_id, field)

    if include_analytics or config.analytics_enabled:

        @server.tool(annotations=READ)
        async def neuroroute_get_analytics() -> dict[str, Any]:
            """Read sanitized aggregate execution, cost, and quality analytics from local dashboard API."""
            return views.analytics(await api("/api/v1/analytics/summary"))

    return server
