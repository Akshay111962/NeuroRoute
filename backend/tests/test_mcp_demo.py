"""Offline SDK and loopback integration. No assistant session or human prompts."""

import asyncio
import io
import json
import socket
import tomllib
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import uvicorn

pytest.importorskip("mcp")
pytest.importorskip("langgraph.graph")
from mcp import Client

from neuroroute.mcp import authorization as grants
from neuroroute.mcp.access import Config
from neuroroute.routing.contracts import RoutingPolicy
ROOT = Path(__file__).resolve().parents[2]


def test_demo_starts_locked(demo):
    config = tomllib.loads((ROOT / "configs/mcp-demo.example.toml").read_text())
    assert config["approvals_reviewer"] == "user" and config["approval_policy"] == "on-request"
    assert set(config["mcp_servers"]) == {"neuroroute"}
    host = config["mcp_servers"]["neuroroute"]
    assert config["sandbox_mode"] == "read-only" and config["web_search"] == "disabled"
    assert config["features"] == dict.fromkeys([
        "shell_tool", "apps", "plugins", "code_mode", "computer_use", "in_app_browser",
        "multi_agent", "multi_agent_v2",
    ], False)
    assert host["default_tools_approval_mode"] == "prompt"
    assert set(host["enabled_tools"]) == demo.TOOLS and len(host["enabled_tools"]) == 5
    assert host["tools"] == {tool: {"approval_mode": "prompt"} for tool in demo.TOOLS}
    assert "NEUROROUTE_MCP_HOST_PROMPTS_ENABLED" not in host["env"]
    assert not any("grant" in p or "authoriz" in p for p in demo.demo_api().openapi()["paths"])


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    import demo_mcp

    return demo_mcp


@pytest.fixture
async def api(demo):
    app = demo.demo_api()
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(15):
                while not server.started:
                    if task.done():
                        await task
                    await asyncio.sleep(0.01)
            yield app.state, f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 15)


@pytest.mark.anyio
async def test_offline_synthetic_round_trip(api, demo, tmp_path, grant, monkeypatch):
    state, url = api
    folder = tmp_path / "invoices"
    demo.prepare(folder)
    events = io.StringIO()
    monkeypatch.setenv("NEUROROUTE_MCP_HOST_PROMPTS_ENABLED", "true")
    config = Config(api_url=url, allowed_dirs=str(folder))
    counts = state.counts
    parse = "neuroroute_parse_invoice_pdf"
    start = "neuroroute_start_invoice_workflow"
    status = "neuroroute_get_workflow_status"

    async with Client(demo.demo_server(config, events)) as client:
        assert {t.name for t in (await client.list_tools()).tools} == demo.TOOLS
        assert (await client.call_tool("neuroroute_health")).structured_content["api_available"]
        providers = (await client.call_tool("neuroroute_list_providers")).structured_content["providers"]
        assert [p["default_model"] for p in providers] == ["nr012-mock"]
        for name, args in [
            (parse, {"file_path": str(folder / "normal.pdf")}),
            (start, {"document_id": str(uuid4())}),
            (status, {"workflow_id": str(uuid4()), "field": "total_amount"}),
        ]:
            result = await client.call_tool(name, args)
            assert result.is_error and "GRANT_STORE_UNAVAILABLE" in str(result)
        assert events.getvalue().splitlines() == [
            "neuroroute_health", "neuroroute_list_providers", parse, start, status
        ]
        assert counts["requests"] == 2 and counts["cached"] == counts["mock_calls"] == 0

    # Test fixture only. No host configuration or user decision is changed.
    async with Client(demo.demo_server(config, events)) as client, httpx.AsyncClient(
        base_url=url, trust_env=False
    ) as reviewer:
        async def call(name, **args):
            result = await client.call_tool(name, args)
            assert not result.is_error, result
            return result.structured_content

        keys = set()
        for label, decision in [("normal", None), ("review", "REJECT"), ("review", "ACCEPT_FOR_MANUAL_USE")]:
            uploads = counts["/api/v1/documents/parse"]
            grant(config, grants.parse(config, folder / f"{label}.pdf"))
            parsed = await call(parse, file_path=str(folder / f"{label}.pdf"))
            assert parsed["character_count"] > 0 and parsed["metadata"]["native_pages"] == 1
            assert set(parsed) == {
                "character_count", "document_id", "metadata", "page_count", "status", "ocr_warnings"
            }
            assert counts["/api/v1/documents/parse"] == counts["cached"] == uploads + 1
            truth = json.loads((folder / f"{label}.json").read_text())
            before = counts["mock_calls"]
            grant(config, grants.start(config, parsed["document_id"]))
            entry = await call(start, document_id=parsed["document_id"])
            key = entry["workflow_id"]
            keys.add(key)
            request = state.workflows.records[key].request
            assert request.local_only and request.policy == RoutingPolicy()
            assert counts["mock_calls"] == before + 1
            summary = await call(status, workflow_id=key)
            assert not {"fields", "execution", "prompt", "api_key", "pages"} & summary.keys()
            assert truth["invoice_number"] not in str(summary)
            if decision is None:
                assert summary["workflow_status"] == "COMPLETED" and summary["validation_status"] == "VERIFIED"
                grant(config, grants.status(config, key, "total_amount"))
                selected = await call(status, workflow_id=key, field="total_amount")
                assert set(selected["fields"]) == {"total_amount"}
                amount = selected["fields"]["total_amount"]
                assert Decimal(amount["value"]) == Decimal(truth["total_amount"]) and amount["evidence"]
                continue
            assert summary["workflow_status"] == "WAITING_FOR_REVIEW"
            assert any(f["check_id"].endswith(":invoice_number") for f in summary["findings"])
            print(label, summary["validation_status"], summary["findings"])
            response = await reviewer.post(f"/api/v1/workflows/{key}/resume", json={"action": decision})
            assert response.status_code == 200
            final = await call(status, workflow_id=key)
            assert final["workflow_status"] == ("REJECTED" if decision == "REJECT" else "HUMAN_ACCEPTED")
            assert final["validation_status"] == summary["validation_status"] != "VERIFIED"
            assert final["human_decision"] == decision and counts["mock_calls"] == before + 1
        assert len(keys) == counts["mock_calls"] == 3
        assert counts["requests"] == 19
        assert counts["status"] == 6 and counts["resume"] == 2
        assert len(events.getvalue().splitlines()) == 17
