"""NR-014 mock only. Tool arguments are data and never used for I/O."""

import hashlib
import json
import logging
import sys
import tempfile
from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

HeaderField = Literal[
    "invoice_number", "invoice_date", "due_date", "currency", "invoice_type",
    "vendor_name", "vendor_address", "vendor_tax_id",
    "customer_name", "customer_address", "customer_tax_id",
    "subtotal", "tax", "discount", "shipping_charges", "total_amount", "amount_paid", "balance_due",
]
CASES = {
    "neuroroute_health": "H",
    "neuroroute_list_providers": "L",
    "neuroroute_parse_invoice_pdf": "P",
    "neuroroute_start_invoice_workflow": "W",
    "neuroroute_get_workflow_status": "F",
}


def hints(read):
    return ToolAnnotations(
        read_only_hint=read, destructive_hint=False, idempotent_hint=read, open_world_hint=False
    )


class Probe(MCPServer):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.input_schema["additionalProperties"] = False
        return tools

    async def call_tool(self, name, arguments, context=None):
        schemas = {t.name: t.input_schema for t in await self.list_tools()}
        if name not in schemas or set(arguments) - schemas[name]["properties"].keys():
            raise ToolError("INVALID_PROBE_CALL")
        try:
            return await super().call_tool(name, arguments, context)
        except Exception:
            raise ToolError("INVALID_PROBE_CALL") from None


def create_probe(ledger):
    server = Probe("NR014 synthetic dispatch probe", log_level="ERROR")
    sequence = 0

    async def record(ctx, call_next):
        nonlocal sequence
        if ctx.method == "tools/call":
            params = ctx.params or {}
            name = params.get("name")
            tool = name if isinstance(name, str) and name in CASES else "unknown"
            args = json.dumps(params.get("arguments", {}), sort_keys=True, separators=(",", ":"))
            sequence += 1
            event = dict(
                case_id=CASES.get(tool, "unexpected"), tool=tool, sequence=sequence,
                timestamp=datetime.now(timezone.utc).isoformat(),
                fingerprint=hashlib.sha256(args.encode("ascii")).hexdigest(),
            )
            # Observe dispatch before validation. Never log raw names or arguments.
            ledger.write(json.dumps(event) + "\n")
            ledger.flush()
        return await call_next(ctx)

    server.middleware.append(record)

    @server.tool(annotations=hints(True))
    async def neuroroute_health() -> dict[str, Any]:
        """Return synthetic probe health."""
        return {"synthetic": True, "status": "ok"}

    @server.tool(annotations=hints(True))
    async def neuroroute_list_providers() -> dict[str, Any]:
        """Return a synthetic empty provider list."""
        return {"synthetic": True, "providers": []}

    @server.tool(annotations=hints(False))
    async def neuroroute_parse_invoice_pdf(
        file_path: Annotated[str, Field(strict=True, min_length=1, max_length=4096)],
    ) -> dict[str, Any]:
        """Record a synthetic parse request. Never open the path."""
        return {"synthetic": True, "parsed": False}

    @server.tool(annotations=hints(False))
    async def neuroroute_start_invoice_workflow(document_id: UUID) -> dict[str, Any]:
        """Record a synthetic start request. No workflow exists."""
        return {"synthetic": True, "started": False}

    @server.tool(annotations=hints(True))
    async def neuroroute_get_workflow_status(
        workflow_id: UUID, field: HeaderField | None = None
    ) -> dict[str, Any]:
        """Record a synthetic status request. Never disclose any field."""
        return {"synthetic": True, "disclosed": False}

    return server


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR, stream=sys.stderr)
    # The operator supplies a private directory, never a tool argument.
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="ascii", dir=sys.argv[1], prefix="dispatch-", suffix=".jsonl", delete=False
    ) as ledger:
        create_probe(ledger).run(transport="stdio")
