import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx2
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from neuroroute.core.config import Settings
from neuroroute.hackathon.demo import FIXTURES, run_fixture
from neuroroute.hackathon.server import LIST_TOOL, PATH, PORT, RUN_TOOL, create_http_app


async def demo(scenario):
    """Exercise the same HTTP transport in-process without a listener or credentials."""
    app = create_http_app()
    url = f"http://127.0.0.1:{PORT}{PATH}"
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app), trust_env=False, timeout=50
        ) as client,
        streamable_http_client(url, http_client=client) as streams,
        ClientSession(*streams) as session,
    ):
        init = await session.initialize()
        tools = await session.list_tools()
        scenarios = await session.call_tool(LIST_TOOL, {})
        if scenarios.is_error or scenarios.structured_content is None:
            raise RuntimeError("MCP scenario discovery failed")
        reports = []
        for name in FIXTURES if scenario == "all" else [scenario]:
            reply = await session.call_tool(RUN_TOOL, {"scenario": name})
            if reply.is_error or reply.structured_content is None:
                raise RuntimeError(f"MCP fixture failed: {name}")
            reports.append(reply.structured_content)
    return {
        "transport": "streamable-http",
        "server": init.server_info.name,
        "tools": [tool.name for tool in tools.tools],
        "scenarios": scenarios.structured_content["scenarios"],
        "reports": reports,
    }


async def benchmark():
    from neuroroute.benchmarking.dataset import freeze, generate, pdf_bytes
    from neuroroute.benchmarking.report import report
    from neuroroute.benchmarking.runner import Experiment, experiment

    entries = []
    for index in FIXTURES.values():
        truth, pages, _ = generate(index)
        entries.append((truth, pdf_bytes(pages), "dev", {}))
    with TemporaryDirectory() as directory:
        root = Path(directory) / "fixtures"
        out = Path(directory) / "comparison"
        freeze(root, "nr019-3-fixtures", entries, "synthetic")
        await experiment(root, out, Experiment(max_documents=3, max_calls=15), dry=False)
        report(root, out)
        return (out / "final_report.md").read_text(encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Run the NeuroRoute synthetic invoice demo")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("demo")
    run.add_argument("scenario", choices=["all", *FIXTURES], nargs="?", default="all")
    live = commands.add_parser("live-local")
    live.add_argument("scenario", choices=FIXTURES)
    live.add_argument("--model", required=True, help="Explicitly authorized installed Ollama model")
    commands.add_parser("benchmark")
    serve = commands.add_parser("serve")
    serve.add_argument("--protected", action="store_true")
    args = parser.parse_args()

    if args.command == "serve":
        settings = Settings(_env_file=None) if args.protected else None
        uvicorn.run(
            create_http_app(settings=settings),
            host="127.0.0.1",
            port=PORT,
            access_log=False,
            proxy_headers=False,
            log_level="error",
        )
        return
    if args.command == "benchmark":
        print(asyncio.run(benchmark()))
        return
    if args.command == "demo":
        output = asyncio.run(demo(args.scenario))
    else:
        output = asyncio.run(run_fixture(args.scenario, local_model=args.model))
    print(json.dumps(output, indent=2))
    if args.command == "live-local" and not any(
        attempt["provider_outcome"] == "completed" for attempt in output["attempts"]
    ):
        raise SystemExit("The selected local model produced no completed response.")


if __name__ == "__main__":
    main()
