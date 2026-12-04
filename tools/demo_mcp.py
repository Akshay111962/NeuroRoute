"""Opt-in NR-012 synthetic demo. Ordinary NeuroRoute entry points never import this file."""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from uuid import uuid4

import uvicorn

from neuroroute.benchmarking.dataset import encode, generate, pdf_bytes
from neuroroute.benchmarking.mock import Mock
from neuroroute.core.config import Settings
from neuroroute.main import create_app
from neuroroute.mcp.access import Config
from neuroroute.mcp.server import create_server
from neuroroute.routing.contracts import Model

DEMO = Path(__file__).resolve().parents[1] / "artifacts" / "nr012"
TOOLS = {
    "neuroroute_health", "neuroroute_list_providers", "neuroroute_parse_invoice_pdf",
    "neuroroute_start_invoice_workflow", "neuroroute_get_workflow_status",
}
ROUTES = {
    "/health", "/openapi.json", "/api/v1/providers", "/api/v1/documents/parse",
    "/api/v1/workflows/invoices/start",
}


def prepare(folder):
    folder.mkdir(parents=True, exist_ok=False)
    for label, index in (("normal", 17), ("review", 14)):
        truth, pages, _ = generate(index)
        (folder / f"{label}.pdf").write_bytes(pdf_bytes(pages))
        (folder / f"{label}.json").write_bytes(encode(truth))


class SyntheticProvider(Mock):
    model = "nr012-mock"
    calls = 0

    async def execute(self, request):
        self.calls += 1
        reply = await super().execute(request)
        return reply.model_copy(update={"provider_id": "ollama"})


def demo_api():
    # Use declared defaults only. Never import credentials or a real catalog from .env.
    app = create_app(Settings.model_construct(workflows_enabled=True, ocr_mode="disabled"))
    provider = SyntheticProvider()
    app.state.engine.adapters = {"ollama": provider}
    app.state.catalog.models.append(Model(
        provider_id="ollama", model_id=provider.model, location="local", source="simulation",
        tier=1, workloads=["invoice"], structured=True, context_window=16384,
        maximum_output_tokens=4096, observed_latency_ms=1,
        pricing=dict(source="simulation", version="nr012", currency="USD", method="runtime",
                     effective="2020-01-01", verified="2020-01-01", valid_through="2099-01-01",
                     per_second="0"),
    ))
    counts = app.state.counts = Counter()

    @app.middleware("http")
    async def observe(request, call_next):
        counts["requests"] += 1
        try:
            return await call_next(request)
        finally:
            # Included routers may drop the prefix in scope['route']. Never log raw paths.
            path = request.scope["path"]
            route = path if path in ROUTES else "other"
            if re.fullmatch(r"/api/v1/workflows/[0-9a-f-]{36}(/resume)?", path):
                route = "resume" if path.endswith("/resume") else "status"
            counts[route] += 1
            counts["cached"] = len(app.state.documents.entries)
            counts["mock_calls"] = provider.calls
            print(json.dumps(counts), file=sys.stderr, flush=True)

    return app


def demo_server(config, events):
    server = create_server(config)

    async def observe(ctx, call_next):
        if ctx.method == "tools/call":
            name = (ctx.params or {}).get("name")
            print(name if isinstance(name, str) and name in TOOLS else "unknown", file=events, flush=True)
        return await call_next(ctx)

    server.middleware.append(observe)
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "api", "mcp"])
    action = parser.parse_args().action
    if action == "prepare":
        prepare(DEMO / "invoices")
    elif action == "api":
        print("Synthetic provider only. No real inference.", file=sys.stderr)
        uvicorn.run(demo_api(), host="127.0.0.1", port=8000, access_log=False, log_level="error")
    else:
        try:
            with (DEMO / f"dispatch-{uuid4()}.txt").open("x", encoding="utf-8") as events:
                demo_server(Config(), events).run(transport="stdio")
        except Exception:
            raise SystemExit("Check demo folder and MCP settings.") from None


if __name__ == "__main__":
    main()
